from app.database.connection import get_db, now_str
from app.utils import generate_next_code, log_activity


def list_stores(active_only: bool = False) -> list[dict]:
    """Mengambil daftar toko beserta ringkasan piutang eksternal dan jumlah debitur."""
    db = get_db()
    where = "WHERE s.is_active = 1" if active_only else ""
    rows = db.execute(
        f"""
        SELECT
            s.*,
            (SELECT COUNT(*) FROM debtors d WHERE d.store_id = s.id AND d.is_active = 1) AS debtor_count,
            COALESCE((SELECT COUNT(*) FROM receivables r WHERE r.store_id = s.id AND r.is_cancelled = 0), 0) AS tx_count,
            COALESCE((SELECT SUM(r.total_amount) FROM receivables r WHERE r.store_id = s.id AND r.is_cancelled = 0), 0) AS sum_total,
            COALESCE((SELECT SUM(r.down_payment) FROM receivables r WHERE r.store_id = s.id AND r.is_cancelled = 0), 0) AS sum_dp,
            COALESCE((
                SELECT SUM(p.amount)
                FROM payments p
                JOIN receivables r2 ON r2.id = p.receivable_id
                WHERE r2.store_id = s.id AND r2.is_cancelled = 0 AND p.is_voided = 0
            ), 0) AS sum_paid
        FROM stores s
        {where}
        ORDER BY s.id ASC
        """
    ).fetchall()

    results = []
    for row in rows:
        item = dict(row)
        received = int(item["sum_dp"] or 0) + int(item["sum_paid"] or 0)
        item["total_received"] = received
        item["remaining_balance"] = max(0, int(item["sum_total"] or 0) - received)
        results.append(item)
    return results


def get_store_by_id(store_id: int) -> dict | None:
    db = get_db()
    row = db.execute("SELECT * FROM stores WHERE id = ?", (store_id,)).fetchone()
    return dict(row) if row else None


def create_store(data: dict) -> int:
    """Menambahkan toko baru (khusus Owner)."""
    name = (data.get("name") or "").strip()
    address = (data.get("address") or "").strip()
    phone = (data.get("phone") or "").strip()
    if len(name) < 2:
        raise ValueError("Nama toko minimal 2 karakter.")

    db = get_db()
    ts = now_str()
    db.begin_immediate()
    try:
        code = generate_next_code(db, "stores", "store_code", "TK-", pad=2)
        store_id = db.insert_returning_id(
            """
            INSERT INTO stores (store_code, name, address, phone, is_active, created_at, updated_at)
            VALUES (?, ?, ?, ?, 1, ?, ?)
            """,
            (code, name, address, phone, ts, ts),
        )
        log_activity(
            action="CREATE_STORE",
            entity_type="store",
            entity_id=store_id,
            store_id=store_id,
            description=f"Menambahkan toko baru {code} - {name}",
            details={"store_code": code, "name": name, "address": address, "phone": phone},
            db=db,
        )
        db.commit()
        return store_id
    except Exception:
        db.rollback()
        raise


def update_store(store_id: int, data: dict) -> None:
    """Mengubah nama dan informasi toko (khusus Owner)."""
    name = (data.get("name") or "").strip()
    address = (data.get("address") or "").strip()
    phone = (data.get("phone") or "").strip()
    if len(name) < 2:
        raise ValueError("Nama toko minimal 2 karakter.")

    db = get_db()
    existing = db.execute("SELECT * FROM stores WHERE id = ?", (store_id,)).fetchone()
    if not existing:
        raise ValueError("Toko tidak ditemukan.")

    ts = now_str()
    db.begin_immediate()
    try:
        db.execute(
            "UPDATE stores SET name = ?, address = ?, phone = ?, updated_at = ? WHERE id = ?",
            (name, address, phone, ts, store_id),
        )
        log_activity(
            action="UPDATE_STORE",
            entity_type="store",
            entity_id=store_id,
            store_id=store_id,
            description=f"Memperbarui pengaturan toko {existing['store_code']}: '{existing['name']}' -> '{name}'",
            details={
                "before": {"name": existing["name"], "address": existing["address"], "phone": existing["phone"]},
                "after": {"name": name, "address": address, "phone": phone},
            },
            db=db,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def toggle_store_status(store_id: int) -> bool:
    """Mengaktifkan atau menonaktifkan toko tanpa menghapus riwayat transaksi."""
    db = get_db()
    existing = db.execute("SELECT * FROM stores WHERE id = ?", (store_id,)).fetchone()
    if not existing:
        raise ValueError("Toko tidak ditemukan.")

    new_state = 0 if existing["is_active"] == 1 else 1
    ts = now_str()
    db.begin_immediate()
    try:
        db.execute("UPDATE stores SET is_active = ?, updated_at = ? WHERE id = ?", (new_state, ts, store_id))
        label = "Mengaktifkan" if new_state == 1 else "Menonaktifkan"
        log_activity(
            action="UPDATE_STORE",
            entity_type="store",
            entity_id=store_id,
            store_id=store_id,
            description=f"{label} toko {existing['store_code']} - {existing['name']}",
            details={"is_active": new_state},
            db=db,
        )
        db.commit()
        return bool(new_state)
    except Exception:
        db.rollback()
        raise
