from app.db import get_db, now_str, today_str
from app.utils import compute_receivable_metrics, generate_next_code, log_activity, validate_date_str


def list_customers(search: str = "", active_only: bool = False, debt_filter: str = "") -> list[dict]:
    """Mengambil daftar pelanggan beserta ringkasan piutang aktif yang dihitung dinamis."""
    db = get_db()
    params = []
    where_clauses = []

    if active_only:
        where_clauses.append("c.is_active = 1")

    if search:
        kw = f"%{search.strip()}%"
        where_clauses.append("(c.customer_code LIKE ? OR c.name LIKE ? OR c.phone LIKE ? OR c.address LIKE ?)")
        params.extend([kw, kw, kw, kw])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    rows = db.execute(
        f"""
        SELECT
            c.*,
            COALESCE(COUNT(CASE WHEN r.is_cancelled = 0 THEN r.id END), 0) AS tx_count,
            COALESCE(SUM(CASE WHEN r.is_cancelled = 0 THEN r.total_amount ELSE 0 END), 0) AS sum_total,
            COALESCE(SUM(CASE WHEN r.is_cancelled = 0 THEN r.down_payment ELSE 0 END), 0) AS sum_dp,
            COALESCE((
                SELECT SUM(p.amount)
                FROM payments p
                JOIN receivables r2 ON r2.id = p.receivable_id
                WHERE r2.customer_id = c.id AND r2.is_cancelled = 0
            ), 0) AS sum_paid
        FROM customers c
        LEFT JOIN receivables r ON r.customer_id = c.id
        {where_sql}
        GROUP BY c.id
        ORDER BY c.id DESC
        """,
        params,
    ).fetchall()

    results = []
    for row in rows:
        item = dict(row)
        total_received = int(item["sum_dp"] or 0) + int(item["sum_paid"] or 0)
        remaining = max(0, int(item["sum_total"] or 0) - total_received)
        item["total_received"] = total_received
        item["remaining_balance"] = remaining
        if debt_filter == "has_debt" and remaining <= 0:
            continue
        if debt_filter == "settled" and remaining > 0:
            continue
        results.append(item)
    return results


def get_customer_detail(customer_id: int) -> dict | None:
    """Mengambil detail pelanggan beserta seluruh transaksi piutang dan riwayat pembayarannya."""
    db = get_db()
    cust = db.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
    if not cust:
        return None

    receivables_rows = db.execute(
        """
        SELECT
            r.*,
            u.full_name AS created_by_name,
            COALESCE(SUM(p.amount), 0) AS total_paid
        FROM receivables r
        LEFT JOIN users u ON u.id = r.created_by
        LEFT JOIN payments p ON p.receivable_id = r.id
        WHERE r.customer_id = ?
        GROUP BY r.id
        ORDER BY r.transaction_date DESC, r.id DESC
        """,
        (customer_id,),
    ).fetchall()

    ref = today_str()
    receivables = []
    sum_total = 0
    sum_received = 0
    sum_remaining = 0
    unpaid_count = 0
    overdue_count = 0

    for row in receivables_rows:
        item = dict(row)
        metrics = compute_receivable_metrics(
            item["total_amount"],
            item["down_payment"],
            item["total_paid"],
            item["due_date"],
            item["is_cancelled"],
            ref,
        )
        item.update(metrics)
        receivables.append(item)
        if not item["is_cancelled"]:
            sum_total += int(item["total_amount"])
            sum_received += int(item["total_received"])
            sum_remaining += int(item["remaining_balance"])
            if item["remaining_balance"] > 0:
                unpaid_count += 1
            if item["status_code"] == "overdue":
                overdue_count += 1

    payments_rows = db.execute(
        """
        SELECT
            p.*,
            r.transaction_no,
            pm.name AS method_name,
            pm.code AS method_code,
            u.full_name AS admin_name
        FROM payments p
        JOIN receivables r ON r.id = p.receivable_id
        JOIN payment_methods pm ON pm.id = p.payment_method_id
        LEFT JOIN users u ON u.id = p.created_by
        WHERE r.customer_id = ?
        ORDER BY p.payment_date DESC, p.id DESC
        """,
        (customer_id,),
    ).fetchall()

    return {
        "customer": dict(cust),
        "receivables": receivables,
        "payments": [dict(p) for p in payments_rows],
        "summary": {
            "total_amount": sum_total,
            "total_received": sum_received,
            "remaining_balance": sum_remaining,
            "total_transactions": len([r for r in receivables if not r["is_cancelled"]]),
            "unpaid_count": unpaid_count,
            "overdue_count": overdue_count,
        },
    }


def _validate_customer_data(data: dict) -> dict:
    name = (data.get("name") or "").strip()
    phone = (data.get("phone") or "").strip()
    address = (data.get("address") or "").strip()
    notes = (data.get("notes") or "").strip()
    registered_date = validate_date_str(data.get("registered_date") or today_str(), "Tanggal terdaftar")

    if len(name) < 2:
        raise ValueError("Nama pelanggan minimal 2 karakter.")
    if len(phone) < 6:
        raise ValueError("Nomor telepon wajib diisi minimal 6 digit/karakter.")
    return {
        "name": name,
        "phone": phone,
        "address": address,
        "registered_date": registered_date,
        "notes": notes,
    }


def create_customer(data: dict, user_id: int) -> int:
    """Membuat pelanggan baru dengan kode otomatis dan mencatat log aktivitas."""
    cleaned = _validate_customer_data(data)
    db = get_db()
    ts = now_str()
    db.execute("BEGIN IMMEDIATE")
    try:
        code = generate_next_code(db, "customers", "customer_code", "PLG-", pad=4)
        cur = db.execute(
            """
            INSERT INTO customers
                (customer_code, name, phone, address, registered_date, notes, is_active, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                code,
                cleaned["name"],
                cleaned["phone"],
                cleaned["address"],
                cleaned["registered_date"],
                cleaned["notes"],
                user_id,
                ts,
                ts,
            ),
        )
        customer_id = cur.lastrowid
        log_activity(
            action="CREATE_CUSTOMER",
            entity_type="customer",
            entity_id=customer_id,
            description=f"Menambahkan pelanggan baru {code} - {cleaned['name']}",
            details={"customer_code": code, **cleaned},
            db=db,
        )
        db.execute("COMMIT")
        return customer_id
    except Exception:
        db.execute("ROLLBACK")
        raise


def update_customer(customer_id: int, data: dict) -> None:
    """Mengubah data pelanggan dan mencatat log perubahan."""
    cleaned = _validate_customer_data(data)
    db = get_db()
    existing = db.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
    if not existing:
        raise ValueError("Pelanggan tidak ditemukan.")

    ts = now_str()
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute(
            """
            UPDATE customers
            SET name = ?, phone = ?, address = ?, registered_date = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                cleaned["name"],
                cleaned["phone"],
                cleaned["address"],
                cleaned["registered_date"],
                cleaned["notes"],
                ts,
                customer_id,
            ),
        )
        log_activity(
            action="UPDATE_CUSTOMER",
            entity_type="customer",
            entity_id=customer_id,
            description=f"Memperbarui data pelanggan {existing['customer_code']} - {cleaned['name']}",
            details={
                "before": {"name": existing["name"], "phone": existing["phone"], "address": existing["address"]},
                "after": cleaned,
            },
            db=db,
        )
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise


def toggle_customer_status(customer_id: int) -> bool:
    """Mengaktifkan atau menonaktifkan pelanggan (ditolak jika masih ada sisa piutang aktif)."""
    db = get_db()
    detail = get_customer_detail(customer_id)
    if not detail:
        raise ValueError("Pelanggan tidak ditemukan.")
    cust = detail["customer"]
    new_state = 0 if cust["is_active"] == 1 else 1
    if new_state == 0 and detail["summary"]["remaining_balance"] > 0:
        raise ValueError("Pelanggan masih memiliki sisa piutang aktif sehingga tidak dapat dinonaktifkan.")

    ts = now_str()
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("UPDATE customers SET is_active = ?, updated_at = ? WHERE id = ?", (new_state, ts, customer_id))
        status_label = "mengaktifkan" if new_state == 1 else "menonaktifkan"
        log_activity(
            action="UPDATE_CUSTOMER",
            entity_type="customer",
            entity_id=customer_id,
            description=f"{status_label.capitalize()} pelanggan {cust['customer_code']} - {cust['name']}",
            details={"is_active": new_state},
            db=db,
        )
        db.execute("COMMIT")
        return bool(new_state)
    except Exception:
        db.execute("ROLLBACK")
        raise
