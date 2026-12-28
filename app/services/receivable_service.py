from flask import abort
from app.database.connection import get_db, now_str, today_str
from app.utils import (
    DEBTOR_CATEGORIES,
    ENTRY_TYPES,
    PAYMENT_METHODS,
    RECEIVABLE_TYPES,
    SOURCE_TYPES,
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


def list_receivables(
    scoped_store_id: int | None = None,
    search: str = "",
    receivable_type: str = "",
    status_filter: str = "",
    debtor_id: int | None = None,
    category: str = "",
    date_from: str = "",
    date_to: str = "",
    include_cancelled: bool = True,
    entry_type: str = "",
    source_type: str = "",
) -> list[dict]:
    """Mengambil daftar transaksi hutang/piutang sesuai batasan perusahaan."""
    db = get_db()
    where_clauses = []
    params = []

    if scoped_store_id is not None:
        where_clauses.append("r.store_id = ?")
        params.append(scoped_store_id)
    if entry_type in ENTRY_TYPES:
        where_clauses.append("r.entry_type = ?")
        params.append(entry_type)
    if source_type in SOURCE_TYPES:
        where_clauses.append("COALESCE(NULLIF(r.source_type, ''), r.receivable_type) = ?")
        params.append(source_type)
    if not include_cancelled:
        where_clauses.append("r.is_cancelled = 0")
    if receivable_type in RECEIVABLE_TYPES:
        where_clauses.append("r.receivable_type = ?")
        params.append(receivable_type)
    if debtor_id:
        where_clauses.append("r.debtor_id = ?")
        params.append(debtor_id)
    if category in DEBTOR_CATEGORIES:
        where_clauses.append("d.category = ?")
        params.append(category)
    if date_from:
        where_clauses.append("r.transaction_date >= ?")
        params.append(date_from)
    if date_to:
        where_clauses.append("r.transaction_date <= ?")
        params.append(date_to)
    if search:
        kw = f"%{search.strip()}%"
        where_clauses.append(
            "(r.transaction_no LIKE ? OR d.name LIKE ? OR d.debtor_code LIKE ? OR r.description LIKE ?)"
        )
        params.extend([kw, kw, kw, kw])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    rows = db.execute(
        f"""
        SELECT
            r.*,
            s.name AS store_name,
            s.store_code,
            cs.name AS counterparty_store_name,
            d.debtor_code,
            d.name AS debtor_name,
            d.category AS debtor_category,
            d.phone AS debtor_phone,
            u.full_name AS created_by_name,
            COALESCE(SUM(CASE WHEN p.is_voided = 0 THEN p.amount ELSE 0 END), 0) AS total_paid,
            COUNT(CASE WHEN p.is_voided = 0 THEN p.id END) AS payment_count
        FROM receivables r
        JOIN stores s ON s.id = r.store_id
        LEFT JOIN stores cs ON cs.id = r.counterparty_store_id
        JOIN debtors d ON d.id = r.debtor_id
        LEFT JOIN users u ON u.id = r.created_by
        LEFT JOIN payments p ON p.receivable_id = r.id
        {where_sql}
        GROUP BY r.id, s.name, s.store_code, cs.name, d.debtor_code, d.name, d.category, d.phone, u.full_name
        ORDER BY r.transaction_date DESC, r.id DESC
        """,
        params,
    ).fetchall()

    ref = today_str()
    results = []
    for row in rows:
        item = dict(row)
        item["entry_type"] = item.get("entry_type") or "piutang"
        item["entry_label"] = ENTRY_TYPES.get(item["entry_type"], "Piutang")
        eff_source = item.get("source_type") or item["receivable_type"]
        item["source_type"] = eff_source
        item["source_label"] = SOURCE_TYPES.get(eff_source, RECEIVABLE_TYPES.get(item["receivable_type"], eff_source))
        item["type_label"] = SOURCE_TYPES.get(eff_source, RECEIVABLE_TYPES.get(item["receivable_type"], item["receivable_type"]))
        item["category_label"] = DEBTOR_CATEGORIES.get(item["debtor_category"], item["debtor_category"])
        item.update(
            compute_receivable_metrics(
                item["total_amount"],
                item["down_payment"],
                item["total_paid"],
                item["due_date"],
                item["is_cancelled"],
                ref,
            )
        )
        if status_filter:
            if status_filter == "active_unpaid":
                if item["is_cancelled"] or item["remaining_balance"] <= 0:
                    continue
            elif item["status_code"] != status_filter:
                continue
        results.append(item)
    return results


def get_receivable_detail(receivable_id: int, actor_user: dict) -> dict | None:
    """Mengambil detail transaksi piutang dengan verifikasi akses toko di backend."""
    db = get_db()
    row = db.execute(
        """
        SELECT
            r.*,
            s.name AS store_name,
            s.store_code,
            d.debtor_code,
            d.name AS debtor_name,
            d.category AS debtor_category,
            d.phone AS debtor_phone,
            d.address AS debtor_address,
            d.pic_name AS debtor_pic,
            u_create.full_name AS created_by_name,
            u_update.full_name AS updated_by_name,
            u_cancel.full_name AS cancelled_by_name,
            COALESCE(SUM(CASE WHEN p.is_voided = 0 THEN p.amount ELSE 0 END), 0) AS total_paid
        FROM receivables r
        JOIN stores s ON s.id = r.store_id
        JOIN debtors d ON d.id = r.debtor_id
        LEFT JOIN users u_create ON u_create.id = r.created_by
        LEFT JOIN users u_update ON u_update.id = r.updated_by
        LEFT JOIN users u_cancel ON u_cancel.id = r.cancelled_by
        LEFT JOIN payments p ON p.receivable_id = r.id
        WHERE r.id = ?
        GROUP BY r.id, s.name, s.store_code, d.debtor_code, d.name, d.category, d.phone, d.address, d.pic_name,
                 u_create.full_name, u_update.full_name, u_cancel.full_name
        """,
        (receivable_id,),
    ).fetchone()
    if not row:
        return None

    item = dict(row)
    if actor_user["role"] == "manajemen" and int(item["store_id"]) != int(actor_user["store_id"]):
        abort(403)

    item["entry_type"] = item.get("entry_type") or "piutang"
    item["entry_label"] = ENTRY_TYPES.get(item["entry_type"], "Piutang")
    eff_source = item.get("source_type") or item["receivable_type"]
    item["source_type"] = eff_source
    item["source_label"] = SOURCE_TYPES.get(eff_source, RECEIVABLE_TYPES.get(item["receivable_type"], eff_source))
    item["type_label"] = SOURCE_TYPES.get(eff_source, RECEIVABLE_TYPES.get(item["receivable_type"], item["receivable_type"]))
    item["category_label"] = DEBTOR_CATEGORIES.get(item["debtor_category"], item["debtor_category"])
    item.update(
        compute_receivable_metrics(
            item["total_amount"],
            item["down_payment"],
            item["total_paid"],
            item["due_date"],
            item["is_cancelled"],
            today_str(),
        )
    )

    details = [
        dict(d)
        for d in db.execute(
            "SELECT * FROM receivable_details WHERE receivable_id = ? ORDER BY id ASC",
            (receivable_id,),
        ).fetchall()
    ]
    payments = [
        dict(p)
        for p in db.execute(
            """
            SELECT p.*, u.full_name AS admin_name
            FROM payments p
            LEFT JOIN users u ON u.id = p.created_by
            WHERE p.receivable_id = ?
            ORDER BY p.payment_date ASC, p.id ASC
            """,
            (receivable_id,),
        ).fetchall()
    ]
    corrections = [
        dict(c)
        for c in db.execute(
            """
            SELECT cr.*, u.full_name AS requested_by_name
            FROM correction_requests cr
            LEFT JOIN users u ON u.id = cr.requested_by
            WHERE cr.target_table = 'receivables' AND cr.target_id = ?
            ORDER BY cr.id DESC
            """,
            (receivable_id,),
        ).fetchall()
    ]
    return {"receivable": item, "details": details, "payments": payments, "corrections": corrections}


def _parse_line_items(items_raw: list[dict]) -> list[dict]:
    parsed = []
    for idx, raw in enumerate(items_raw or [], start=1):
        item_name = (raw.get("item_name") or "").strip()
        qty_raw = str(raw.get("quantity") or "").strip()
        price_raw = str(raw.get("unit_price") or "").strip()
        if not item_name and not qty_raw and not price_raw:
            continue
        if not item_name:
            raise ValueError(f"Nama barang baris ke-{idx} wajib diisi.")
        qty = parse_rupiah_int(qty_raw, f"Kuantitas baris ke-{idx}", allow_zero=False)
        unit_price = parse_rupiah_int(price_raw, f"Harga satuan baris ke-{idx}", allow_zero=True)
        parsed.append(
            {
                "item_name": item_name,
                "quantity": qty,
                "unit_price": unit_price,
                "subtotal": qty * unit_price,
            }
        )
    return parsed


def create_receivable(data: dict, items_raw: list[dict], attachment_file, actor_user: dict) -> int:
    """Mencatat transaksi Hutang atau Piutang dengan isolasi perusahaan yang ketat."""
    db = get_db()
    entry_type = (data.get("entry_type") or "piutang").strip().lower()
    if entry_type not in ENTRY_TYPES:
        entry_type = "piutang"

    raw_source = (data.get("source_type") or data.get("receivable_type") or "").strip()
    if not raw_source:
        raw_source = "pembelian_barang" if entry_type == "hutang" else "penjualan_barang"
    if raw_source not in SOURCE_TYPES:
        raise ValueError("Sumber / jenis transaksi tidak valid.")

    source_type = raw_source
    # Mapping ke kolom legacy receivable_type agar kompatibel dengan CHECK constraint lama
    receivable_type = "penjualan_barang" if source_type in ("penjualan_barang", "pembelian_barang") else "pinjaman_uang"

    # Tentukan store_id secara aman: manajemen wajib pakai store_id akunnya!
    if actor_user["role"] == "manajemen":
        store_id = int(actor_user["store_id"])
    else:
        raw_sid = str(data.get("store_id") or "").strip()
        if not raw_sid.isdigit():
            raise ValueError("Pilih perusahaan untuk transaksi ini.")
        store_id = int(raw_sid)

    store = db.execute("SELECT id, name, is_active FROM stores WHERE id = ?", (store_id,)).fetchone()
    if not store or store["is_active"] != 1:
        raise ValueError("Perusahaan tidak ditemukan atau nonaktif.")

    counterparty_store_id = None
    raw_csid = str(data.get("counterparty_store_id") or "").strip()
    if raw_csid.isdigit():
        csid = int(raw_csid)
        if csid == store_id:
            raise ValueError("Perusahaan lawan transaksi tidak boleh sama dengan perusahaan pemilik transaksi.")
        cstore = db.execute("SELECT id FROM stores WHERE id = ? AND is_active = 1", (csid,)).fetchone()
        if not cstore:
            raise ValueError("Perusahaan lawan transaksi tidak ditemukan atau nonaktif.")
        counterparty_store_id = csid

    debtor_raw = str(data.get("debtor_id") or "").strip()
    if not debtor_raw.isdigit():
        raise ValueError("Silakan pilih pihak terkait terlebih dahulu.")
    debtor_id = int(debtor_raw)

    debtor = db.execute("SELECT * FROM debtors WHERE id = ?", (debtor_id,)).fetchone()
    if not debtor:
        raise ValueError("Data pihak terkait tidak ditemukan.")
    if int(debtor["store_id"]) != store_id:
        if actor_user["role"] == "manajemen":
            abort(403)
        raise ValueError("Pihak terkait yang dipilih bukan milik perusahaan tersebut.")
    if debtor["is_active"] != 1:
        raise ValueError("Data pihak terkait berstatus nonaktif.")

    transaction_date = validate_date_str(data.get("transaction_date") or today_str(), "Tanggal transaksi")
    due_date = validate_date_str(data.get("due_date") or "", "Tanggal jatuh tempo")
    if due_date < transaction_date:
        raise ValueError("Tanggal jatuh tempo tidak boleh lebih awal dari tanggal transaksi.")

    description = (data.get("description") or "").strip()
    if len(description) < 3:
        raise ValueError("Keterangan / deskripsi transaksi wajib diisi minimal 3 karakter.")
    notes = (data.get("notes") or "").strip()

    items = _parse_line_items(items_raw) if receivable_type == "penjualan_barang" else []
    if receivable_type == "penjualan_barang":
        if items:
            subtotal_amount = sum(i["subtotal"] for i in items)
            if subtotal_amount <= 0:
                raise ValueError("Subtotal rincian barang harus lebih dari Rp 0.")
        else:
            raw_sub = data.get("subtotal_amount") or data.get("total_amount")
            subtotal_amount = parse_rupiah_int(raw_sub, "Subtotal transaksi", allow_zero=False)
        discount_amount = parse_rupiah_int(data.get("discount_amount"), "Diskon", allow_zero=True)
        if discount_amount >= subtotal_amount:
            raise ValueError("Diskon harus lebih kecil dari subtotal transaksi.")
        total_amount = subtotal_amount - discount_amount
    else:
        raw_loan = data.get("total_amount") or data.get("subtotal_amount")
        subtotal_amount = parse_rupiah_int(raw_loan, "Nominal transaksi", allow_zero=False)
        discount_amount = 0
        total_amount = subtotal_amount

    down_payment = parse_rupiah_int(data.get("down_payment"), "Pembayaran awal / DP", allow_zero=True)
    if down_payment > total_amount:
        raise ValueError("Pembayaran awal tidak boleh melebihi total transaksi.")

    pay_full_now = str(data.get("pay_full_now") or "").lower() in ("1", "true", "on", "yes")
    payment_method = (data.get("payment_method") or "tunai").strip()
    if pay_full_now and payment_method not in PAYMENT_METHODS:
        raise ValueError("Metode pembayaran tidak valid.")

    att_meta = save_attachment_with_meta(attachment_file, "receivables")
    attachment_path = att_meta["file_path"] if att_meta else ""
    ts = now_str()
    ym = transaction_date[:7].replace("-", "")
    prefix = "HTG-" if entry_type == "hutang" else "PIU-"

    db.begin_immediate()
    try:
        tx_no = generate_next_code(db, "receivables", "transaction_no", prefix, pad=4)
        rec_id = db.insert_returning_id(
            """
            INSERT INTO receivables (
                transaction_no, store_id, debtor_id, entry_type, receivable_type, source_type, counterparty_store_id,
                transaction_date, due_date, description, subtotal_amount, discount_amount, total_amount, down_payment,
                attachment_path, notes, is_cancelled, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (
                tx_no, store_id, debtor_id, entry_type, receivable_type, source_type, counterparty_store_id,
                transaction_date, due_date, description, subtotal_amount, discount_amount, total_amount, down_payment,
                attachment_path, notes, actor_user["id"], ts, ts,
            ),
        )
        record_attachment(db, "receivable", rec_id, store_id, att_meta, actor_user["id"])

        for it in items:
            db.execute(
                """
                INSERT INTO receivable_details (receivable_id, item_name, quantity, unit_price, subtotal, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (rec_id, it["item_name"], it["quantity"], it["unit_price"], it["subtotal"], ts),
            )

        label_entry = ENTRY_TYPES[entry_type]
        label_source = SOURCE_TYPES[source_type]
        log_activity(
            action="CREATE_PAYABLE" if entry_type == "hutang" else "CREATE_RECEIVABLE",
            entity_type="receivable",
            entity_id=rec_id,
            store_id=store_id,
            description=f"Mencatat {label_entry} ({label_source}) {tx_no} terkait {debtor['name']} sebesar {format_rupiah(total_amount)}",
            details={
                "transaction_no": tx_no,
                "entry_type": entry_type,
                "source_type": source_type,
                "store_id": store_id,
                "debtor_id": debtor_id,
                "receivable_type": receivable_type,
                "subtotal_amount": subtotal_amount,
                "discount_amount": discount_amount,
                "total_amount": total_amount,
                "down_payment": down_payment,
            },
            db=db,
        )

        create_notification(
            db=db,
            notif_type="new_transaction",
            title=f"{label_entry} Baru: {tx_no}",
            message=f"{store['name']} mencatat {label_entry} ({label_source}) terkait {debtor['name']} sebesar {format_rupiah(total_amount)}.",
            store_id=store_id,
            for_owner=1,
            severity="info",
            entity_type="receivable",
            entity_id=rec_id,
            link_url=f"/receivables/{rec_id}",
        )

        remaining_after_dp = total_amount - down_payment
        if pay_full_now and remaining_after_dp > 0:
            pay_no = generate_next_code(db, "payments", "payment_no", "PAY-", pad=4)
            pay_id = db.insert_returning_id(
                """
                INSERT INTO payments (
                    payment_no, receivable_id, store_id, payment_date, amount, payment_method, notes, created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pay_no, rec_id, store_id, transaction_date, remaining_after_dp,
                    payment_method, "Pelunasan langsung saat transaksi dibuat", actor_user["id"], ts,
                ),
            )
            log_activity(
                action="CREATE_PAYMENT",
                entity_type="payment",
                entity_id=pay_id,
                store_id=store_id,
                description=f"Mencatat pelunasan langsung {pay_no} untuk {tx_no} sebesar {remaining_after_dp}",
                details={"payment_no": pay_no, "receivable_id": rec_id, "amount": remaining_after_dp},
                db=db,
            )

        db.commit()
        return rec_id
    except Exception:
        db.rollback()
        raise


def update_receivable(receivable_id: int, data: dict, items_raw: list[dict], attachment_file, actor_user: dict) -> None:
    """Mengubah transaksi hutang/piutang (Admin wajib melalui pengajuan koreksi yang disetujui Owner)."""
    if actor_user["role"] == "manajemen":
        abort(403)
    db = get_db()
    existing = db.execute("SELECT * FROM receivables WHERE id = ?", (receivable_id,)).fetchone()
    if not existing:
        raise ValueError("Transaksi tidak ditemukan.")
    if existing["is_cancelled"] == 1:
        raise ValueError("Transaksi yang sudah dibatalkan tidak dapat diubah.")

    store_id = int(existing["store_id"])
    debtor_raw = str(data.get("debtor_id") or "").strip()
    if not debtor_raw.isdigit():
        raise ValueError("Silakan pilih debitur.")
    debtor_id = int(debtor_raw)
    debtor = db.execute("SELECT * FROM debtors WHERE id = ?", (debtor_id,)).fetchone()
    if not debtor or int(debtor["store_id"]) != store_id:
        raise ValueError("Debitur tidak valid untuk toko ini.")

    transaction_date = validate_date_str(data.get("transaction_date") or "", "Tanggal transaksi")
    due_date = validate_date_str(data.get("due_date") or "", "Tanggal jatuh tempo")
    if due_date < transaction_date:
        raise ValueError("Tanggal jatuh tempo tidak boleh lebih awal dari tanggal transaksi.")

    description = (data.get("description") or "").strip()
    if len(description) < 3:
        raise ValueError("Keterangan wajib diisi minimal 3 karakter.")
    notes = (data.get("notes") or "").strip()

    rec_type = existing["receivable_type"]
    items = _parse_line_items(items_raw) if rec_type == "penjualan_barang" else []
    if rec_type == "penjualan_barang":
        if items:
            subtotal_amount = sum(i["subtotal"] for i in items)
        else:
            raw_sub = data.get("subtotal_amount") or data.get("total_amount")
            subtotal_amount = parse_rupiah_int(raw_sub, "Subtotal transaksi", allow_zero=False)
        discount_amount = parse_rupiah_int(data.get("discount_amount"), "Diskon", allow_zero=True)
        if discount_amount >= subtotal_amount:
            raise ValueError("Diskon harus lebih kecil dari subtotal transaksi.")
        total_amount = subtotal_amount - discount_amount
    else:
        raw_loan = data.get("total_amount") or data.get("subtotal_amount")
        subtotal_amount = parse_rupiah_int(raw_loan, "Jumlah pinjaman", allow_zero=False)
        discount_amount = 0
        total_amount = subtotal_amount

    down_payment = parse_rupiah_int(data.get("down_payment"), "Pembayaran awal / DP", allow_zero=True)
    if down_payment > total_amount:
        raise ValueError("Pembayaran awal tidak boleh melebihi total transaksi.")

    att_meta = save_attachment_with_meta(attachment_file, "receivables")
    attachment_path = att_meta["file_path"] if att_meta else existing["attachment_path"]
    ts = now_str()

    db.begin_immediate()
    try:
        paid_row = db.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total_paid FROM payments WHERE receivable_id = ? AND is_voided = 0",
            (receivable_id,),
        ).fetchone()
        total_paid = int(paid_row["total_paid"] or 0)
        if down_payment + total_paid > total_amount:
            raise ValueError(
                f"Total transaksi tidak boleh lebih kecil dari pembayaran yang sudah masuk ({down_payment + total_paid})."
            )

        db.execute(
            """
            UPDATE receivables
            SET debtor_id = ?, transaction_date = ?, due_date = ?, description = ?,
                subtotal_amount = ?, discount_amount = ?, total_amount = ?, down_payment = ?,
                attachment_path = ?, notes = ?, updated_by = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                debtor_id, transaction_date, due_date, description,
                subtotal_amount, discount_amount, total_amount, down_payment,
                attachment_path, notes, actor_user["id"], ts, receivable_id,
            ),
        )
        db.execute("DELETE FROM receivable_details WHERE receivable_id = ?", (receivable_id,))
        for it in items:
            db.execute(
                """
                INSERT INTO receivable_details (receivable_id, item_name, quantity, unit_price, subtotal, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (receivable_id, it["item_name"], it["quantity"], it["unit_price"], it["subtotal"], ts),
            )

        log_activity(
            action="UPDATE_RECEIVABLE",
            entity_type="receivable",
            entity_id=receivable_id,
            store_id=store_id,
            description=f"Mengubah transaksi piutang {existing['transaction_no']}",
            details={
                "before": {
                    "debtor_id": existing["debtor_id"],
                    "total_amount": existing["total_amount"],
                    "down_payment": existing["down_payment"],
                    "due_date": existing["due_date"],
                },
                "after": {
                    "debtor_id": debtor_id,
                    "total_amount": total_amount,
                    "down_payment": down_payment,
                    "due_date": due_date,
                },
            },
            db=db,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def cancel_receivable(receivable_id: int, reason: str, actor_user: dict) -> None:
    """Membatalkan transaksi hutang/piutang secara lunak (Admin wajib melalui pengajuan koreksi)."""
    if actor_user["role"] == "manajemen":
        abort(403)
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 5:
        raise ValueError("Alasan pembatalan wajib diisi minimal 5 karakter.")

    db = get_db()
    existing = db.execute("SELECT * FROM receivables WHERE id = ?", (receivable_id,)).fetchone()
    if not existing:
        raise ValueError("Transaksi tidak ditemukan.")
    if existing["is_cancelled"] == 1:
        raise ValueError("Transaksi ini sudah dibatalkan.")

    ts = now_str()
    db.begin_immediate()
    try:
        paid_row = db.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(amount), 0) AS total_paid FROM payments WHERE receivable_id = ? AND is_voided = 0",
            (receivable_id,),
        ).fetchone()
        db.execute(
            """
            UPDATE receivables
            SET is_cancelled = 1, cancelled_reason = ?, cancelled_by = ?, cancelled_at = ?, updated_by = ?, updated_at = ?
            WHERE id = ?
            """,
            (clean_reason, actor_user["id"], ts, actor_user["id"], ts, receivable_id),
        )
        log_activity(
            action="CANCEL_RECEIVABLE",
            entity_type="receivable",
            entity_id=receivable_id,
            store_id=existing["store_id"],
            description=f"Membatalkan transaksi {existing['transaction_no']}. Alasan: {clean_reason}",
            details={
                "transaction_no": existing["transaction_no"],
                "reason": clean_reason,
                "preserved_payments": int(paid_row["cnt"]),
                "preserved_amount": int(paid_row["total_paid"]),
            },
            db=db,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
