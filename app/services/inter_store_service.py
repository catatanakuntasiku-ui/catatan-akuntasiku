from flask import abort
from app.database.connection import get_db, now_str, today_str
from app.utils import (
    INTERNAL_TYPES,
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


def list_inter_store_transactions(
    scoped_store_id: int | None = None,
    internal_type: str = "",
    status_filter: str = "",
    date_from: str = "",
    date_to: str = "",
    search: str = "",
    include_cancelled: bool = True,
) -> list[dict]:
    """
    Mengambil daftar piutang antar toko sendiri.
    - Owner: melihat seluruh transaksi antar 4 toko.
    - Manajemen: hanya melihat transaksi di mana tokonya menjadi pemberi atau penerima.
    """
    db = get_db()
    where_clauses = []
    params = []

    if scoped_store_id is not None:
        where_clauses.append("(t.source_store_id = ? OR t.destination_store_id = ?)")
        params.extend([scoped_store_id, scoped_store_id])
    if not include_cancelled:
        where_clauses.append("t.is_cancelled = 0")
    if internal_type in INTERNAL_TYPES:
        where_clauses.append("t.internal_type = ?")
        params.append(internal_type)
    if date_from:
        where_clauses.append("t.transaction_date >= ?")
        params.append(date_from)
    if date_to:
        where_clauses.append("t.transaction_date <= ?")
        params.append(date_to)
    if search:
        kw = f"%{search.strip()}%"
        where_clauses.append("(t.transaction_no LIKE ? OR t.description LIKE ? OR ss.name LIKE ? OR ds.name LIKE ?)")
        params.extend([kw, kw, kw, kw])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    rows = db.execute(
        f"""
        SELECT
            t.*,
            ss.name AS source_store_name,
            ss.store_code AS source_store_code,
            ds.name AS destination_store_name,
            ds.store_code AS destination_store_code,
            u.full_name AS created_by_name,
            COALESCE(SUM(st.amount), 0) AS total_settled,
            COUNT(st.id) AS settlement_count
        FROM inter_store_transactions t
        JOIN stores ss ON ss.id = t.source_store_id
        JOIN stores ds ON ds.id = t.destination_store_id
        LEFT JOIN users u ON u.id = t.created_by
        LEFT JOIN inter_store_settlements st ON st.inter_store_transaction_id = t.id
        {where_sql}
        GROUP BY t.id, ss.name, ss.store_code, ds.name, ds.store_code, u.full_name
        ORDER BY t.transaction_date DESC, t.id DESC
        """,
        params,
    ).fetchall()

    ref = today_str()
    results = []
    for row in rows:
        item = dict(row)
        item["internal_type_label"] = INTERNAL_TYPES.get(item["internal_type"], item["internal_type"])
        metrics = compute_receivable_metrics(
            item["amount"], 0, item["total_settled"], item["due_date"], item["is_cancelled"], ref
        )
        item.update(metrics)
        if scoped_store_id is not None:
            if int(item["source_store_id"]) == int(scoped_store_id):
                item["my_side"] = "PIUTANG_INTERNAL"
                item["my_side_label"] = "Piutang Internal (Pemberi)"
            else:
                item["my_side"] = "KEWAJIBAN_INTERNAL"
                item["my_side_label"] = "Kewajiban Internal (Penerima)"
        else:
            item["my_side"] = "KONSOLIDASI"
            item["my_side_label"] = f"{item['source_store_name']} → {item['destination_store_name']}"

        if status_filter:
            if status_filter == "active_unpaid":
                if item["is_cancelled"] or item["remaining_balance"] <= 0:
                    continue
            elif item["status_code"] != status_filter:
                continue
        results.append(item)
    return results


def get_inter_store_detail(tx_id: int, actor_user: dict) -> dict | None:
    """Mengambil detail transaksi antar toko (cek hak akses sisi toko untuk Manajemen)."""
    db = get_db()
    row = db.execute(
        """
        SELECT
            t.*,
            ss.name AS source_store_name,
            ss.store_code AS source_store_code,
            ds.name AS destination_store_name,
            ds.store_code AS destination_store_code,
            u.full_name AS created_by_name,
            uc.full_name AS cancelled_by_name,
            COALESCE(SUM(st.amount), 0) AS total_settled
        FROM inter_store_transactions t
        JOIN stores ss ON ss.id = t.source_store_id
        JOIN stores ds ON ds.id = t.destination_store_id
        LEFT JOIN users u ON u.id = t.created_by
        LEFT JOIN users uc ON uc.id = t.cancelled_by
        LEFT JOIN inter_store_settlements st ON st.inter_store_transaction_id = t.id
        WHERE t.id = ?
        GROUP BY t.id, ss.name, ss.store_code, ds.name, ds.store_code, u.full_name, uc.full_name
        """,
        (tx_id,),
    ).fetchone()
    if not row:
        return None

    item = dict(row)
    if actor_user["role"] == "manajemen":
        my_sid = int(actor_user["store_id"])
        if int(item["source_store_id"]) != my_sid and int(item["destination_store_id"]) != my_sid:
            abort(403)
        item["my_side_label"] = (
            "Piutang Internal (Pemberi)" if int(item["source_store_id"]) == my_sid else "Kewajiban Internal (Penerima)"
        )
    else:
        item["my_side_label"] = "Pemantauan Owner (2 Sisi Terhubung)"

    item["internal_type_label"] = INTERNAL_TYPES.get(item["internal_type"], item["internal_type"])
    item.update(
        compute_receivable_metrics(
            item["amount"], 0, item["total_settled"], item["due_date"], item["is_cancelled"], today_str()
        )
    )

    settlements = [
        dict(s)
        for s in db.execute(
            """
            SELECT st.*, u.full_name AS admin_name
            FROM inter_store_settlements st
            LEFT JOIN users u ON u.id = st.created_by
            WHERE st.inter_store_transaction_id = ?
            ORDER BY st.settlement_date ASC, st.id ASC
            """,
            (tx_id,),
        ).fetchall()
    ]
    for s in settlements:
        s["method_label"] = PAYMENT_METHODS.get(s["payment_method"], s["payment_method"])

    corrections = [
        dict(c)
        for c in db.execute(
            """
            SELECT cr.*, u.full_name AS requested_by_name
            FROM correction_requests cr
            LEFT JOIN users u ON u.id = cr.requested_by
            WHERE cr.target_table = 'inter_store_transactions' AND cr.target_id = ?
            ORDER BY cr.id DESC
            """,
            (tx_id,),
        ).fetchall()
    ]
    return {"tx": item, "settlements": settlements, "corrections": corrections}


def create_inter_store_transaction(data: dict, actor_user: dict) -> int:
    """Mencatat satu transaksi antar toko yang otomatis merepresentasikan sisi pemberi & penerima."""
    db = get_db()
    internal_type = (data.get("internal_type") or "").strip()
    if internal_type not in INTERNAL_TYPES:
        raise ValueError("Pilih jenis transaksi internal antar toko yang valid.")

    if actor_user["role"] == "manajemen":
        source_store_id = int(actor_user["store_id"])
    else:
        src_raw = str(data.get("source_store_id") or "").strip()
        if not src_raw.isdigit():
            raise ValueError("Silakan pilih toko pemberi.")
        source_store_id = int(src_raw)

    dst_raw = str(data.get("destination_store_id") or "").strip()
    if not dst_raw.isdigit():
        raise ValueError("Silakan pilih toko penerima.")
    destination_store_id = int(dst_raw)

    if source_store_id == destination_store_id:
        raise ValueError("Toko pemberi dan toko penerima harus berbeda.")

    src = db.execute("SELECT id, name, is_active FROM stores WHERE id = ?", (source_store_id,)).fetchone()
    dst = db.execute("SELECT id, name, is_active FROM stores WHERE id = ?", (destination_store_id,)).fetchone()
    if not src or src["is_active"] != 1 or not dst or dst["is_active"] != 1:
        raise ValueError("Toko pemberi dan toko penerima harus berstatus aktif.")

    transaction_date = validate_date_str(data.get("transaction_date") or today_str(), "Tanggal transaksi")
    due_date = validate_date_str(data.get("due_date") or "", "Tanggal jatuh tempo")
    if due_date < transaction_date:
        raise ValueError("Tanggal jatuh tempo tidak boleh lebih awal dari tanggal transaksi.")

    amount = parse_rupiah_int(data.get("amount"), "Nominal transaksi antar toko", allow_zero=False)
    description = (data.get("description") or "").strip()
    if len(description) < 3:
        raise ValueError("Keterangan tujuan transaksi wajib diisi minimal 3 karakter.")
    notes = (data.get("notes") or "").strip()

    ts = now_str()
    ym = transaction_date[:7].replace("-", "")

    db.begin_immediate()
    try:
        tx_no = generate_next_code(db, "inter_store_transactions", "transaction_no", "INT-", pad=4)
        tx_id = db.insert_returning_id(
            """
            INSERT INTO inter_store_transactions (
                transaction_no, source_store_id, destination_store_id, internal_type,
                transaction_date, due_date, amount, description, notes, is_cancelled,
                created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (
                tx_no, source_store_id, destination_store_id, internal_type,
                transaction_date, due_date, amount, description, notes,
                actor_user["id"], ts, ts,
            ),
        )
        log_activity(
            action="CREATE_INTER_STORE",
            entity_type="inter_store_transaction",
            entity_id=tx_id,
            store_id=source_store_id,
            description=(
                f"Mencatat {INTERNAL_TYPES[internal_type]} {tx_no}: "
                f"{src['name']} → {dst['name']} sebesar {format_rupiah(amount)}"
            ),
            details={
                "transaction_no": tx_no,
                "source_store_id": source_store_id,
                "destination_store_id": destination_store_id,
                "internal_type": internal_type,
                "amount": amount,
            },
            db=db,
        )
        for target_sid in (source_store_id, destination_store_id):
            create_notification(
                db=db,
                notif_type="inter_store",
                title=f"Transaksi Antarperusahaan Baru: {tx_no}",
                message=f"{src['name']} → {dst['name']} ({INTERNAL_TYPES[internal_type]}) sebesar {format_rupiah(amount)}.",
                store_id=target_sid,
                for_owner=0,
                severity="info",
                entity_type="inter_store_transaction",
                entity_id=tx_id,
                link_url=f"/inter-store/{tx_id}",
            )
        create_notification(
            db=db,
            notif_type="inter_store",
            title=f"Transaksi Antarperusahaan Baru: {tx_no}",
            message=f"{src['name']} → {dst['name']} ({INTERNAL_TYPES[internal_type]}) sebesar {format_rupiah(amount)}.",
            store_id=None,
            for_owner=1,
            severity="info",
            entity_type="inter_store_transaction",
            entity_id=tx_id,
            link_url=f"/inter-store/{tx_id}",
        )
        db.commit()
        return tx_id
    except Exception:
        db.rollback()
        raise


def record_inter_store_settlement(tx_id: int, data: dict, attachment_file, actor_user: dict) -> tuple[int, str, dict]:
    """Mencatat penyelesaian/pembayaran transaksi antar toko dan memperbarui kedua sisi secara konsisten."""
    db = get_db()
    settlement_date = validate_date_str(data.get("settlement_date") or today_str(), "Tanggal penyelesaian")
    amount = parse_rupiah_int(data.get("amount"), "Nominal penyelesaian", allow_zero=False)
    method = (data.get("payment_method") or "transfer").strip()
    if method not in PAYMENT_METHODS:
        raise ValueError("Metode pembayaran tidak valid.")
    notes = (data.get("notes") or "").strip()
    att_meta = save_attachment_with_meta(attachment_file, "inter_store")
    attachment_path = att_meta["file_path"] if att_meta else ""

    ts = now_str()
    ym = settlement_date[:7].replace("-", "")

    db.begin_immediate()
    try:
        tx = db.execute("SELECT * FROM inter_store_transactions WHERE id = ?", (tx_id,)).fetchone()
        if not tx:
            raise ValueError("Transaksi antar toko tidak ditemukan.")
        if actor_user["role"] == "manajemen":
            my_sid = int(actor_user["store_id"])
            if int(tx["source_store_id"]) != my_sid and int(tx["destination_store_id"]) != my_sid:
                db.rollback()
                abort(403)
        if tx["is_cancelled"] == 1:
            raise ValueError("Transaksi antar toko sudah dibatalkan.")
        if settlement_date < tx["transaction_date"]:
            raise ValueError("Tanggal penyelesaian tidak boleh lebih awal dari tanggal transaksi.")

        settled_row = db.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total_settled FROM inter_store_settlements WHERE inter_store_transaction_id = ?",
            (tx_id,),
        ).fetchone()
        total_settled = int(settled_row["total_settled"] or 0)
        remaining_before = max(0, int(tx["amount"]) - total_settled)
        if remaining_before <= 0:
            raise ValueError("Transaksi antar toko ini sudah berstatus LUNAS.")
        if amount > remaining_before:
            raise ValueError(
                f"Nominal penyelesaian ({format_rupiah(amount)}) melebihi sisa kewajiban ({format_rupiah(remaining_before)})."
            )

        stl_no = generate_next_code(db, "inter_store_settlements", "settlement_no", "STL-", pad=4)
        stl_id = db.insert_returning_id(
            """
            INSERT INTO inter_store_settlements (
                settlement_no, inter_store_transaction_id, settlement_date, amount,
                payment_method, notes, attachment_path, created_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (stl_no, tx_id, settlement_date, amount, method, notes, attachment_path, actor_user["id"], ts),
        )
        record_attachment(db, "inter_store_settlement", stl_id, actor_user.get("store_id") or tx["source_store_id"], att_meta, actor_user["id"])
        after_metrics = compute_receivable_metrics(
            tx["amount"], 0, total_settled + amount, tx["due_date"], tx["is_cancelled"], today_str()
        )
        for target_sid in (tx["source_store_id"], tx["destination_store_id"]):
            create_notification(
                db=db,
                notif_type="payment",
                title=f"Penyelesaian Antarperusahaan {stl_no}",
                message=f"Pembayaran {format_rupiah(amount)} untuk {tx['transaction_no']}. Sisa: {format_rupiah(after_metrics['remaining_balance'])} ({after_metrics['status']}).",
                store_id=target_sid,
                for_owner=0,
                severity="success" if after_metrics["remaining_balance"] == 0 else "info",
                entity_type="inter_store_transaction",
                entity_id=tx_id,
                link_url=f"/inter-store/{tx_id}",
            )
        create_notification(
            db=db,
            notif_type="payment",
            title=f"Penyelesaian Antarperusahaan {stl_no}",
            message=f"Pembayaran {format_rupiah(amount)} untuk {tx['transaction_no']}. Sisa: {format_rupiah(after_metrics['remaining_balance'])} ({after_metrics['status']}).",
            store_id=None,
            for_owner=1,
            severity="success" if after_metrics["remaining_balance"] == 0 else "info",
            entity_type="inter_store_transaction",
            entity_id=tx_id,
            link_url=f"/inter-store/{tx_id}",
        )
        log_activity(
            action="INTER_STORE_SETTLEMENT",
            entity_type="inter_store_settlement",
            entity_id=stl_id,
            store_id=actor_user.get("store_id") or tx["source_store_id"],
            description=f"Penyelesaian {stl_no} untuk {tx['transaction_no']} sebesar {format_rupiah(amount)} ({after_metrics['status']})",
            details={
                "settlement_no": stl_no,
                "inter_store_transaction_id": tx_id,
                "amount": amount,
                "remaining_after": after_metrics["remaining_balance"],
                "new_status": after_metrics["status"],
            },
            db=db,
        )
        db.commit()
        return stl_id, stl_no, after_metrics
    except Exception:
        db.rollback()
        raise
