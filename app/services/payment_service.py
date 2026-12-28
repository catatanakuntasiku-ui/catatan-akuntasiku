from flask import abort
from app.database.connection import get_db, now_str, today_str
from app.utils import (
    ENTRY_TYPES,
    PAYMENT_METHODS,
    compute_receivable_metrics,
    create_notification,
    format_rupiah,
    generate_next_code,
    log_activity,
    parse_rupiah_int,
    record_attachment,
    save_attachment_with_meta,
    validate_date_str,
)


def list_open_receivables(scoped_store_id: int | None = None) -> list[dict]:
    """Mengambil transaksi piutang aktif yang masih memiliki sisa tagihan (> 0)."""
    db = get_db()
    where = "WHERE r.is_cancelled = 0"
    params = []
    if scoped_store_id is not None:
        where += " AND r.store_id = ?"
        params.append(scoped_store_id)

    rows = db.execute(
        f"""
        SELECT
            r.*,
            s.name AS store_name,
            d.debtor_code,
            d.name AS debtor_name,
            COALESCE(SUM(CASE WHEN p.is_voided = 0 THEN p.amount ELSE 0 END), 0) AS total_paid
        FROM receivables r
        JOIN stores s ON s.id = r.store_id
        JOIN debtors d ON d.id = r.debtor_id
        LEFT JOIN payments p ON p.receivable_id = r.id
        {where}
        GROUP BY r.id, s.name, d.debtor_code, d.name
        ORDER BY r.due_date ASC, r.id DESC
        """,
        params,
    ).fetchall()

    ref = today_str()
    result = []
    for row in rows:
        item = dict(row)
        metrics = compute_receivable_metrics(
            item["total_amount"],
            item["down_payment"],
            item["total_paid"],
            item["due_date"],
            item["is_cancelled"],
            ref,
        )
        if metrics["remaining_balance"] > 0:
            item.update(metrics)
            result.append(item)
    return result


def create_payment(
    receivable_id_raw,
    payment_method: str,
    payment_date_raw: str,
    amount_raw,
    notes: str,
    attachment_file,
    actor_user: dict,
) -> tuple[int, str, dict]:
    """Mencatat pembayaran cicilan atau pelunasan dalam transaksi DB atomik dengan validasi kepemilikan toko."""
    if not receivable_id_raw or not str(receivable_id_raw).isdigit():
        raise ValueError("Silakan pilih transaksi piutang.")
    receivable_id = int(receivable_id_raw)

    method = (payment_method or "").strip()
    if method not in PAYMENT_METHODS:
        raise ValueError("Metode pembayaran tidak valid.")

    payment_date = validate_date_str(payment_date_raw or today_str(), "Tanggal pembayaran")
    amount = parse_rupiah_int(amount_raw, "Nominal pembayaran", allow_zero=False)
    clean_notes = (notes or "").strip()
    att_meta = save_attachment_with_meta(attachment_file, "payments")
    attachment_path = att_meta["file_path"] if att_meta else ""

    db = get_db()
    ts = now_str()
    ym = payment_date[:7].replace("-", "")

    db.begin_immediate()
    try:
        rec = db.execute(
            """
            SELECT r.*, d.name AS debtor_name
            FROM receivables r
            JOIN debtors d ON d.id = r.debtor_id
            WHERE r.id = ?
            """,
            (receivable_id,),
        ).fetchone()
        if not rec:
            raise ValueError("Transaksi piutang tidak ditemukan.")

        # Cegah keras pembayaran lintas toko oleh akun Manajemen!
        if actor_user["role"] == "manajemen" and int(rec["store_id"]) != int(actor_user["store_id"]):
            db.rollback()
            abort(403)

        if rec["is_cancelled"] == 1:
            raise ValueError("Transaksi piutang sudah dibatalkan sehingga tidak dapat dibayar.")
        if payment_date < rec["transaction_date"]:
            raise ValueError("Tanggal pembayaran tidak boleh lebih awal dari tanggal transaksi piutang.")

        paid_row = db.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total_paid FROM payments WHERE receivable_id = ? AND is_voided = 0",
            (receivable_id,),
        ).fetchone()
        total_paid = int(paid_row["total_paid"] or 0)
        before_metrics = compute_receivable_metrics(
            rec["total_amount"], rec["down_payment"], total_paid, rec["due_date"], rec["is_cancelled"], today_str()
        )
        remaining_before = before_metrics["remaining_balance"]
        if remaining_before <= 0:
            raise ValueError("Transaksi piutang ini sudah berstatus LUNAS.")
        if amount > remaining_before:
            raise ValueError(
                f"Nominal pembayaran ({format_rupiah(amount)}) melebihi sisa piutang ({format_rupiah(remaining_before)})."
            )

        payment_no = generate_next_code(db, "payments", "payment_no", "PAY-", pad=4)
        payment_id = db.insert_returning_id(
            """
            INSERT INTO payments (
                payment_no, receivable_id, store_id, payment_date, amount, payment_method,
                notes, attachment_path, is_voided, created_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                payment_no, receivable_id, rec["store_id"], payment_date, amount,
                method, clean_notes, attachment_path, actor_user["id"], ts,
            ),
        )
        record_attachment(db, "payment", payment_id, rec["store_id"], att_meta, actor_user["id"])
        after_metrics = compute_receivable_metrics(
            rec["total_amount"], rec["down_payment"], total_paid + amount, rec["due_date"], rec["is_cancelled"], today_str()
        )
        entry_label = ENTRY_TYPES.get(rec["entry_type"] if "entry_type" in rec.keys() else "piutang", "Piutang")
        log_activity(
            action="CREATE_PAYMENT",
            entity_type="payment",
            entity_id=payment_id,
            store_id=rec["store_id"],
            description=(
                f"Mencatat pembayaran {payment_no} untuk {entry_label} {rec['transaction_no']} ({rec['debtor_name']}) "
                f"sebesar {format_rupiah(amount)} via {PAYMENT_METHODS[method]}"
            ),
            details={
                "payment_no": payment_no,
                "receivable_id": receivable_id,
                "amount": amount,
                "payment_method": method,
                "remaining_before": remaining_before,
                "remaining_after": after_metrics["remaining_balance"],
                "new_status": after_metrics["status"],
            },
            db=db,
        )
        create_notification(
            db=db,
            notif_type="payment",
            title=f"Pembayaran {payment_no} ({after_metrics['status']})",
            message=f"Pembayaran {format_rupiah(amount)} dicatat untuk {entry_label} {rec['transaction_no']} ({rec['debtor_name']}). Sisa: {format_rupiah(after_metrics['remaining_balance'])}.",
            store_id=rec["store_id"],
            for_owner=1,
            severity="success" if after_metrics["remaining_balance"] == 0 else "info",
            entity_type="receivable",
            entity_id=receivable_id,
            link_url=f"/receivables/{receivable_id}",
        )
        db.commit()
        return payment_id, payment_no, after_metrics
    except Exception:
        db.rollback()
        raise


def void_payment_correction(payment_id: int, reason: str, actor_user: dict) -> int:
    """Mekanisme koreksi pembayaran tanpa menghapus baris historis (Admin wajib melalui pengajuan koreksi)."""
    if actor_user["role"] == "manajemen":
        abort(403)
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 5:
        raise ValueError("Alasan koreksi pembayaran wajib diisi minimal 5 karakter.")

    db = get_db()
    row = db.execute("SELECT * FROM payments WHERE id = ?", (payment_id,)).fetchone()
    if not row:
        raise ValueError("Data pembayaran tidak ditemukan.")
    if row["is_voided"] == 1:
        raise ValueError("Pembayaran ini sudah dikoreksi/dibatalkan sebelumnya.")

    ts = now_str()
    db.begin_immediate()
    try:
        db.execute(
            """
            UPDATE payments
            SET is_voided = 1, void_reason = ?, voided_by = ?, voided_at = ?
            WHERE id = ?
            """,
            (clean_reason, actor_user["id"], ts, payment_id),
        )
        log_activity(
            action="VOID_PAYMENT",
            entity_type="payment",
            entity_id=payment_id,
            store_id=row["store_id"],
            description=f"Koreksi (void) pembayaran {row['payment_no']} sebesar {format_rupiah(row['amount'])}. Alasan: {clean_reason}",
            details={"payment_no": row["payment_no"], "amount": row["amount"], "reason": clean_reason},
            db=db,
        )
        db.commit()
        return int(row["receivable_id"])
    except Exception:
        db.rollback()
        raise


def list_payments(
    scoped_store_id: int | None = None,
    search: str = "",
    payment_method: str = "",
    debtor_id: int | None = None,
    date_from: str = "",
    date_to: str = "",
) -> list[dict]:
    """Mengambil riwayat pembayaran sesuai batasan toko."""
    db = get_db()
    where_clauses = []
    params = []

    if scoped_store_id is not None:
        where_clauses.append("p.store_id = ?")
        params.append(scoped_store_id)
    if payment_method in PAYMENT_METHODS:
        where_clauses.append("p.payment_method = ?")
        params.append(payment_method)
    if debtor_id:
        where_clauses.append("r.debtor_id = ?")
        params.append(debtor_id)
    if date_from:
        where_clauses.append("p.payment_date >= ?")
        params.append(date_from)
    if date_to:
        where_clauses.append("p.payment_date <= ?")
        params.append(date_to)
    if search:
        kw = f"%{search.strip()}%"
        where_clauses.append(
            "(p.payment_no LIKE ? OR r.transaction_no LIKE ? OR d.name LIKE ? OR p.notes LIKE ?)"
        )
        params.extend([kw, kw, kw, kw])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    rows = db.execute(
        f"""
        SELECT
            p.*,
            s.name AS store_name,
            r.transaction_no,
            r.entry_type,
            r.receivable_type,
            r.is_cancelled AS receivable_cancelled,
            d.id AS debtor_id,
            d.debtor_code,
            d.name AS debtor_name,
            u.full_name AS admin_name
        FROM payments p
        JOIN stores s ON s.id = p.store_id
        JOIN receivables r ON r.id = p.receivable_id
        JOIN debtors d ON d.id = r.debtor_id
        LEFT JOIN users u ON u.id = p.created_by
        {where_sql}
        ORDER BY p.payment_date DESC, p.id DESC
        """,
        params,
    ).fetchall()

    results = []
    for r in rows:
        item = dict(r)
        item["method_label"] = PAYMENT_METHODS.get(item["payment_method"], item["payment_method"])
        results.append(item)
    return results


def get_payment_receipt(payment_id: int, actor_user: dict) -> dict | None:
    db = get_db()
    row = db.execute(
        """
        SELECT
            p.*,
            s.name AS store_name,
            s.address AS store_address,
            s.phone AS store_phone,
            r.transaction_no,
            r.entry_type,
            r.receivable_type,
            r.transaction_date,
            r.due_date,
            r.description AS receivable_description,
            r.total_amount,
            r.down_payment,
            r.is_cancelled,
            d.id AS debtor_id,
            d.debtor_code,
            d.name AS debtor_name,
            d.phone AS debtor_phone,
            u.full_name AS admin_name
        FROM payments p
        JOIN stores s ON s.id = p.store_id
        JOIN receivables r ON r.id = p.receivable_id
        JOIN debtors d ON d.id = r.debtor_id
        LEFT JOIN users u ON u.id = p.created_by
        WHERE p.id = ?
        """,
        (payment_id,),
    ).fetchone()
    if not row:
        return None

    item = dict(row)
    if actor_user["role"] == "manajemen" and int(item["store_id"]) != int(actor_user["store_id"]):
        abort(403)

    item["method_label"] = PAYMENT_METHODS.get(item["payment_method"], item["payment_method"])
    paid_up_to = db.execute(
        """
        SELECT COALESCE(SUM(amount), 0) AS s
        FROM payments
        WHERE receivable_id = ? AND is_voided = 0 AND (payment_date < ? OR (payment_date = ? AND id <= ?))
        """,
        (item["receivable_id"], item["payment_date"], item["payment_date"], item["id"]),
    ).fetchone()["s"]

    metrics_after = compute_receivable_metrics(
        item["total_amount"], item["down_payment"], paid_up_to, item["due_date"], item["is_cancelled"], today_str()
    )
    item["remaining_after_payment"] = metrics_after["remaining_balance"]
    item["status_after_payment"] = metrics_after["status"]
    return item
