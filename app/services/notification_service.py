from datetime import datetime
from flask import abort
from app.database.connection import get_db, now_str, today_str
from app.utils import ENTRY_TYPES, compute_receivable_metrics, create_notification, format_date_id, format_rupiah


def _classify_stage(days_to_due: int) -> tuple[str, str, str] | None:
    """Mengembalikan (stage_code, stage_label, severity) untuk pengingat otomatis."""
    if days_to_due < 0:
        return ("OVERDUE", f"Terlambat (H+{abs(days_to_due)})", "danger")
    if days_to_due == 0:
        return ("H", "Jatuh Tempo Hari Ini (H)", "danger")
    if 1 <= days_to_due <= 7:
        return ("H-7", f"Pengingat Penting (H-{days_to_due} / H-7)", "warning")
    if 8 <= days_to_due <= 14:
        return ("H-14", f"Pengingat Lanjutan (H-{days_to_due} / H-14)", "warning")
    if 15 <= days_to_due <= 30:
        return ("H-30", f"Pengingat Awal (H-{days_to_due} / H-30)", "info")
    return None


def generate_due_notifications(ref_date: str | None = None) -> int:
    """
    Menghasilkan pengingat jatuh tempo H-30, H-14, H-7, H, dan H+1+ secara otomatis
    dengan dedup per tanggal sehingga tidak pernah terkirim ganda pada tanggal yang sama.
    Hanya mengirim ke perusahaan yang berkepentingan dan Owner.
    """
    db = get_db()
    today = ref_date or today_str()
    d_today = datetime.strptime(today[:10], "%Y-%m-%d").date()
    created_count = 0

    db.begin_immediate()
    # 1. Hutang & Piutang (receivables table)
    rec_rows = db.execute(
        """
        SELECT r.*, d.name AS debtor_name, s.name AS store_name,
               COALESCE(SUM(CASE WHEN p.is_voided = 0 THEN p.amount ELSE 0 END), 0) AS total_paid
        FROM receivables r
        JOIN debtors d ON d.id = r.debtor_id
        JOIN stores s ON s.id = r.store_id
        LEFT JOIN payments p ON p.receivable_id = r.id
        WHERE r.is_cancelled = 0
        GROUP BY r.id, d.name, s.name
        """
    ).fetchall()

    for row in rec_rows:
        r = dict(row)
        metrics = compute_receivable_metrics(r["total_amount"], r["down_payment"], r["total_paid"], r["due_date"], 0, today)
        if metrics["remaining_balance"] <= 0:
            continue
        stage_info = _classify_stage(metrics["days_to_due"])
        if not stage_info:
            continue
        stage, stage_label, sev = stage_info
        entry_label = ENTRY_TYPES.get(r.get("entry_type") or "piutang", "Piutang")
        title = f"{stage_label}: {entry_label} {r['transaction_no']}"
        msg = (
            f"{entry_label} {r['store_name']} ({r['debtor_name']}) sisa {format_rupiah(metrics['remaining_balance'])}, "
            f"jatuh tempo {format_date_id(r['due_date'])}."
        )
        dedup_store = f"due:receivable:{r['id']}:{stage}:{today}:s{r['store_id']}"
        if create_notification(
            db=db,
            notif_type="due_reminder",
            title=title,
            message=msg,
            store_id=r["store_id"],
            for_owner=0,
            severity=sev,
            entity_type="receivable",
            entity_id=r["id"],
            link_url=f"/receivables/{r['id']}",
            reminder_stage=stage,
            reminder_date=today,
            dedup_key=dedup_store,
        ):
            created_count += 1

        dedup_owner = f"due:receivable:{r['id']}:{stage}:{today}:owner"
        if create_notification(
            db=db,
            notif_type="due_reminder",
            title=title,
            message=msg,
            store_id=None,
            for_owner=1,
            severity=sev,
            entity_type="receivable",
            entity_id=r["id"],
            link_url=f"/receivables/{r['id']}",
            reminder_stage=stage,
            reminder_date=today,
            dedup_key=dedup_owner,
        ):
            created_count += 1

    # 2. Transaksi Antarperusahaan
    inter_rows = db.execute(
        """
        SELECT t.*, ss.name AS source_name, ds.name AS dest_name,
               COALESCE(SUM(st.amount), 0) AS total_settled
        FROM inter_store_transactions t
        JOIN stores ss ON ss.id = t.source_store_id
        JOIN stores ds ON ds.id = t.destination_store_id
        LEFT JOIN inter_store_settlements st ON st.inter_store_transaction_id = t.id
        WHERE t.is_cancelled = 0
        GROUP BY t.id, ss.name, ds.name
        """
    ).fetchall()

    for row in inter_rows:
        t = dict(row)
        metrics = compute_receivable_metrics(t["amount"], 0, t["total_settled"], t["due_date"], 0, today)
        if metrics["remaining_balance"] <= 0:
            continue
        stage_info = _classify_stage(metrics["days_to_due"])
        if not stage_info:
            continue
        stage, stage_label, sev = stage_info
        title = f"{stage_label}: Antarperusahaan {t['transaction_no']}"
        msg = (
            f"{t['source_name']} → {t['dest_name']} sisa {format_rupiah(metrics['remaining_balance'])}, "
            f"jatuh tempo {format_date_id(t['due_date'])}."
        )
        for sid in (t["source_store_id"], t["destination_store_id"]):
            dedup = f"due:inter_store:{t['id']}:{stage}:{today}:s{sid}"
            if create_notification(
                db=db,
                notif_type="due_reminder",
                title=title,
                message=msg,
                store_id=sid,
                for_owner=0,
                severity=sev,
                entity_type="inter_store_transaction",
                entity_id=t["id"],
                link_url=f"/inter-store/{t['id']}",
                reminder_stage=stage,
                reminder_date=today,
                dedup_key=dedup,
            ):
                created_count += 1
        dedup_owner = f"due:inter_store:{t['id']}:{stage}:{today}:owner"
        if create_notification(
            db=db,
            notif_type="due_reminder",
            title=title,
            message=msg,
            store_id=None,
            for_owner=1,
            severity=sev,
            entity_type="inter_store_transaction",
            entity_id=t["id"],
            link_url=f"/inter-store/{t['id']}",
            reminder_stage=stage,
            reminder_date=today,
            dedup_key=dedup_owner,
        ):
            created_count += 1

    # 3. Keterlambatan / Target Pengembalian Peminjaman Barang Antarperusahaan
    borrow_rows = db.execute(
        """
        SELECT b.*, os.name AS owner_name, bs.name AS borrower_name,
               COALESCE(SUM(bi.quantity_borrowed - bi.quantity_returned_good - bi.quantity_damaged - bi.quantity_lost), 0) AS unreturned
        FROM borrow_requests b
        JOIN stores os ON os.id = b.owner_store_id
        JOIN stores bs ON bs.id = b.borrower_store_id
        JOIN borrow_items bi ON bi.borrow_request_id = b.id
        WHERE b.status IN ('sedang_dipinjam', 'pengembalian_sebagian', 'terlambat', 'bermasalah')
        GROUP BY b.id, os.name, bs.name
        """
    ).fetchall()

    for row in borrow_rows:
        b = dict(row)
        if int(b["unreturned"] or 0) <= 0:
            continue
        try:
            d_target = datetime.strptime(b["target_return_date"][:10], "%Y-%m-%d").date()
            days_left = (d_target - d_today).days
        except ValueError:
            continue
        stage_info = _classify_stage(days_left)
        if not stage_info:
            continue
        stage, stage_label, sev = stage_info
        if stage in ("H-30", "H-14"):
            continue
        title = f"{stage_label}: Pengembalian Barang {b['request_no']}"
        msg = (
            f"{b['borrower_name']} masih meminjam {b['unreturned']} item dari {b['owner_name']}. "
            f"Target kembali: {format_date_id(b['target_return_date'])}."
        )
        for sid in (b["owner_store_id"], b["borrower_store_id"]):
            dedup = f"due:borrow:{b['id']}:{stage}:{today}:s{sid}"
            if create_notification(
                db=db,
                notif_type="borrow_overdue" if days_left < 0 else "borrow_due",
                title=title,
                message=msg,
                store_id=sid,
                for_owner=0,
                severity=sev,
                entity_type="borrow_request",
                entity_id=b["id"],
                link_url=f"/borrows/{b['id']}",
                reminder_stage=stage,
                reminder_date=today,
                dedup_key=dedup,
            ):
                created_count += 1
        dedup_owner = f"due:borrow:{b['id']}:{stage}:{today}:owner"
        if create_notification(
            db=db,
            notif_type="borrow_overdue" if days_left < 0 else "borrow_due",
            title=title,
            message=msg,
            store_id=None,
            for_owner=1,
            severity=sev,
            entity_type="borrow_request",
            entity_id=b["id"],
            link_url=f"/borrows/{b['id']}",
            reminder_stage=stage,
            reminder_date=today,
            dedup_key=dedup_owner,
        ):
            created_count += 1

    db.commit()
    return created_count


def count_unread_notifications(actor_user: dict) -> int:
    db = get_db()
    if actor_user["role"] == "owner":
        row = db.execute("SELECT COUNT(*) AS cnt FROM notifications WHERE for_owner = 1 AND is_read = 0").fetchone()
    else:
        row = db.execute(
            "SELECT COUNT(*) AS cnt FROM notifications WHERE store_id = ? AND is_read = 0",
            (int(actor_user["store_id"]),),
        ).fetchone()
    return int(row["cnt"] or 0)


def count_actionable_notifications(actor_user: dict) -> int:
    """Menghitung notifikasi yang perlu tindakan segera (OVERDUE, H, H-7, permintaan pinjam/koreksi)."""
    db = get_db()
    urgent_clause = (
        "(severity = 'danger' "
        "OR reminder_stage IN ('OVERDUE', 'H', 'H-7') "
        "OR notif_type IN ('borrow_request', 'borrow_overdue', 'borrow_due', 'correction_request'))"
    )
    if actor_user["role"] == "owner":
        row = db.execute(
            f"SELECT COUNT(*) AS cnt FROM notifications WHERE for_owner = 1 AND is_read = 0 AND {urgent_clause}"
        ).fetchone()
    else:
        row = db.execute(
            f"SELECT COUNT(*) AS cnt FROM notifications WHERE store_id = ? AND is_read = 0 AND {urgent_clause}",
            (int(actor_user["store_id"]),),
        ).fetchone()
    return int(row["cnt"] or 0)


def list_notifications(actor_user: dict, unread_only: bool = False, notif_type: str = "", limit: int = 150) -> list[dict]:
    db = get_db()
    clauses = []
    params = []
    if actor_user["role"] == "owner":
        clauses.append("n.for_owner = 1")
    else:
        clauses.append("n.store_id = ?")
        params.append(int(actor_user["store_id"]))
    if unread_only:
        clauses.append("n.is_read = 0")
    if notif_type:
        clauses.append("n.notif_type = ?")
        params.append(notif_type)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db.execute(
        f"""
        SELECT n.*, s.name AS store_name
        FROM notifications n
        LEFT JOIN stores s ON s.id = n.store_id
        {where}
        ORDER BY n.id DESC
        LIMIT ?
        """,
        (*params, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def mark_notification_read(notif_id: int, actor_user: dict) -> None:
    db = get_db()
    row = db.execute("SELECT * FROM notifications WHERE id = ?", (notif_id,)).fetchone()
    if not row:
        raise ValueError("Notifikasi tidak ditemukan.")
    if actor_user["role"] == "manajemen" and int(row["store_id"] or 0) != int(actor_user["store_id"]):
        abort(403)
    if actor_user["role"] == "owner" and int(row["for_owner"] or 0) != 1:
        abort(403)
    db.begin_immediate()
    try:
        db.execute(
            "UPDATE notifications SET is_read = 1, read_by = ?, read_at = ? WHERE id = ?",
            (actor_user["id"], now_str(), notif_id),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def mark_all_notifications_read(actor_user: dict) -> None:
    db = get_db()
    ts = now_str()
    db.begin_immediate()
    try:
        if actor_user["role"] == "owner":
            db.execute(
                "UPDATE notifications SET is_read = 1, read_by = ?, read_at = ? WHERE for_owner = 1 AND is_read = 0",
                (actor_user["id"], ts),
            )
        else:
            db.execute(
                "UPDATE notifications SET is_read = 1, read_by = ?, read_at = ? WHERE store_id = ? AND is_read = 0",
                (actor_user["id"], ts, int(actor_user["store_id"])),
            )
        db.commit()
    except Exception:
        db.rollback()
        raise
