from flask import abort
from app.database.connection import get_db, now_str, today_str
from app.utils import (
    DEBTOR_CATEGORIES,
    compute_receivable_metrics,
    generate_next_code,
    log_activity,
    validate_date_str,
)


def list_debtors(
    scoped_store_id: int | None = None,
    search: str = "",
    category: str = "",
    debt_filter: str = "",
    active_only: bool = False,
) -> list[dict]:
    """Mengambil daftar debitur sesuai batasan toko akun yang login."""
    db = get_db()
    where_clauses = []
    params = []

    if scoped_store_id is not None:
        where_clauses.append("d.store_id = ?")
        params.append(scoped_store_id)
    if active_only:
        where_clauses.append("d.is_active = 1")
    if category in DEBTOR_CATEGORIES:
        where_clauses.append("d.category = ?")
        params.append(category)
    if search:
        kw = f"%{search.strip()}%"
        where_clauses.append(
            "(d.debtor_code LIKE ? OR d.name LIKE ? OR d.phone LIKE ? OR d.pic_name LIKE ? OR d.address LIKE ?)"
        )
        params.extend([kw, kw, kw, kw, kw])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    rows = db.execute(
        f"""
        SELECT
            d.*,
            s.name AS store_name,
            s.store_code,
            di.identity_code,
            di.canonical_name AS identity_name,
            COALESCE(COUNT(CASE WHEN r.is_cancelled = 0 THEN r.id END), 0) AS tx_count,
            COALESCE(SUM(CASE WHEN r.is_cancelled = 0 THEN r.total_amount ELSE 0 END), 0) AS sum_total,
            COALESCE(SUM(CASE WHEN r.is_cancelled = 0 THEN r.down_payment ELSE 0 END), 0) AS sum_dp,
            COALESCE((
                SELECT SUM(p.amount)
                FROM payments p
                JOIN receivables r2 ON r2.id = p.receivable_id
                WHERE r2.debtor_id = d.id AND r2.is_cancelled = 0 AND p.is_voided = 0
            ), 0) AS sum_paid
        FROM debtors d
        JOIN stores s ON s.id = d.store_id
        LEFT JOIN debtor_identities di ON di.id = d.identity_id
        LEFT JOIN receivables r ON r.debtor_id = d.id
        {where_sql}
        GROUP BY d.id, s.name, s.store_code, di.identity_code, di.canonical_name
        ORDER BY d.id DESC
        """,
        params,
    ).fetchall()

    results = []
    for row in rows:
        item = dict(row)
        item["category_label"] = DEBTOR_CATEGORIES.get(item["category"], item["category"])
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


def get_debtor_detail(debtor_id: int, actor_user: dict) -> dict | None:
    """Mengambil detail debitur dengan pemeriksaan kepemilikan toko di backend."""
    db = get_db()
    row = db.execute(
        """
        SELECT d.*, s.name AS store_name, s.store_code, di.identity_code, di.canonical_name AS identity_name
        FROM debtors d
        JOIN stores s ON s.id = d.store_id
        LEFT JOIN debtor_identities di ON di.id = d.identity_id
        WHERE d.id = ?
        """,
        (debtor_id,),
    ).fetchone()
    if not row:
        return None

    debtor = dict(row)
    if actor_user["role"] == "manajemen" and int(debtor["store_id"]) != int(actor_user["store_id"]):
        abort(403)

    debtor["category_label"] = DEBTOR_CATEGORIES.get(debtor["category"], debtor["category"])

    rec_rows = db.execute(
        """
        SELECT r.*, u.full_name AS created_by_name,
               COALESCE(SUM(CASE WHEN p.is_voided = 0 THEN p.amount ELSE 0 END), 0) AS total_paid
        FROM receivables r
        LEFT JOIN users u ON u.id = r.created_by
        LEFT JOIN payments p ON p.receivable_id = r.id
        WHERE r.debtor_id = ?
        GROUP BY r.id, u.full_name
        ORDER BY r.transaction_date DESC, r.id DESC
        """,
        (debtor_id,),
    ).fetchall()

    ref = today_str()
    receivables = []
    sum_total = 0
    sum_received = 0
    sum_remaining = 0
    overdue_count = 0

    for rr in rec_rows:
        item = dict(rr)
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
        receivables.append(item)
        if not item["is_cancelled"]:
            sum_total += int(item["total_amount"])
            sum_received += int(item["total_received"])
            sum_remaining += int(item["remaining_balance"])
            if item["status_code"] == "overdue":
                overdue_count += 1

    payments = [
        dict(p)
        for p in db.execute(
            """
            SELECT p.*, r.transaction_no, u.full_name AS admin_name
            FROM payments p
            JOIN receivables r ON r.id = p.receivable_id
            LEFT JOIN users u ON u.id = p.created_by
            WHERE r.debtor_id = ?
            ORDER BY p.payment_date DESC, p.id DESC
            """,
            (debtor_id,),
        ).fetchall()
    ]

    # Hanya Owner yang dapat melihat ringkasan lintas toko jika debitur ditautkan ke identity_id
    linked_siblings = []
    cross_store_remaining = sum_remaining
    if actor_user["role"] == "owner" and debtor.get("identity_id"):
        sib_rows = db.execute(
            """
            SELECT d.id, d.debtor_code, d.name, d.store_id, s.name AS store_name,
                   COALESCE(SUM(CASE WHEN r.is_cancelled = 0 THEN r.total_amount ELSE 0 END), 0) AS sum_total,
                   COALESCE(SUM(CASE WHEN r.is_cancelled = 0 THEN r.down_payment ELSE 0 END), 0) AS sum_dp,
                   COALESCE((
                       SELECT SUM(p.amount) FROM payments p
                       JOIN receivables r2 ON r2.id = p.receivable_id
                       WHERE r2.debtor_id = d.id AND r2.is_cancelled = 0 AND p.is_voided = 0
                   ), 0) AS sum_paid
            FROM debtors d
            JOIN stores s ON s.id = d.store_id
            LEFT JOIN receivables r ON r.debtor_id = d.id
            WHERE d.identity_id = ? AND d.id != ?
            GROUP BY d.id, s.name
            """,
            (debtor["identity_id"], debtor_id),
        ).fetchall()
        for sr in sib_rows:
            sd = dict(sr)
            rem = max(0, int(sd["sum_total"]) - (int(sd["sum_dp"]) + int(sd["sum_paid"])))
            sd["remaining_balance"] = rem
            cross_store_remaining += rem
            linked_siblings.append(sd)

    return {
        "debtor": debtor,
        "receivables": receivables,
        "payments": payments,
        "linked_siblings": linked_siblings,
        "cross_store_remaining": cross_store_remaining,
        "summary": {
            "total_amount": sum_total,
            "total_received": sum_received,
            "remaining_balance": sum_remaining,
            "overdue_count": overdue_count,
        },
    }


def _validate_debtor_data(data: dict) -> dict:
    name = (data.get("name") or "").strip()
    category = (data.get("category") or "perorangan").strip()
    phone = (data.get("phone") or "").strip()
    address = (data.get("address") or "").strip()
    pic_name = (data.get("pic_name") or "").strip()
    notes = (data.get("notes") or "").strip()
    registered_date = validate_date_str(data.get("registered_date") or today_str(), "Tanggal pendaftaran")

    if len(name) < 2:
        raise ValueError("Nama debitur / instansi minimal 2 karakter.")
    if category not in DEBTOR_CATEGORIES:
        raise ValueError("Kategori debitur tidak valid.")
    if len(phone) < 6:
        raise ValueError("Nomor telepon wajib diisi minimal 6 digit/karakter.")
    return {
        "name": name,
        "category": category,
        "phone": phone,
        "address": address,
        "pic_name": pic_name,
        "notes": notes,
        "registered_date": registered_date,
    }


def create_debtor(data: dict, actor_user: dict) -> int:
    """Membuat debitur baru terikat pada toko akun (manajemen) atau toko pilihan (owner)."""
    cleaned = _validate_debtor_data(data)
    db = get_db()

    if actor_user["role"] == "manajemen":
        store_id = int(actor_user["store_id"])
    else:
        raw_sid = (data.get("store_id") or "").strip()
        if not raw_sid.isdigit():
            raise ValueError("Silakan pilih toko untuk debitur ini.")
        store_id = int(raw_sid)

    store = db.execute("SELECT id, name, is_active FROM stores WHERE id = ?", (store_id,)).fetchone()
    if not store or store["is_active"] != 1:
        raise ValueError("Toko tidak ditemukan atau tidak aktif.")

    ts = now_str()
    db.begin_immediate()
    try:
        code = generate_next_code(db, "debtors", "debtor_code", "DEB-", pad=4)
        debtor_id = db.insert_returning_id(
            """
            INSERT INTO debtors (
                store_id, identity_id, debtor_code, name, category, phone, address, pic_name, notes,
                registered_date, is_active, created_by, created_at, updated_at
            ) VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                store_id, code, cleaned["name"], cleaned["category"], cleaned["phone"],
                cleaned["address"], cleaned["pic_name"], cleaned["notes"],
                cleaned["registered_date"], actor_user["id"], ts, ts,
            ),
        )
        log_activity(
            action="CREATE_DEBTOR",
            entity_type="debtor",
            entity_id=debtor_id,
            store_id=store_id,
            description=f"Menambahkan debitur {code} - {cleaned['name']} ({DEBTOR_CATEGORIES[cleaned['category']]})",
            details={"debtor_code": code, "store_id": store_id, **cleaned},
            db=db,
        )
        db.commit()
        return debtor_id
    except Exception:
        db.rollback()
        raise


def update_debtor(debtor_id: int, data: dict, actor_user: dict) -> None:
    """Mengubah data debitur dengan verifikasi kepemilikan toko."""
    cleaned = _validate_debtor_data(data)
    db = get_db()
    existing = db.execute("SELECT * FROM debtors WHERE id = ?", (debtor_id,)).fetchone()
    if not existing:
        raise ValueError("Debitur tidak ditemukan.")
    if actor_user["role"] == "manajemen" and int(existing["store_id"]) != int(actor_user["store_id"]):
        abort(403)

    ts = now_str()
    db.begin_immediate()
    try:
        db.execute(
            """
            UPDATE debtors
            SET name = ?, category = ?, phone = ?, address = ?, pic_name = ?, notes = ?, registered_date = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                cleaned["name"], cleaned["category"], cleaned["phone"], cleaned["address"],
                cleaned["pic_name"], cleaned["notes"], cleaned["registered_date"], ts, debtor_id,
            ),
        )
        log_activity(
            action="UPDATE_DEBTOR",
            entity_type="debtor",
            entity_id=debtor_id,
            store_id=existing["store_id"],
            description=f"Memperbarui debitur {existing['debtor_code']} - {cleaned['name']}",
            details={"before": {"name": existing["name"], "phone": existing["phone"]}, "after": cleaned},
            db=db,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def toggle_debtor_status(debtor_id: int, actor_user: dict) -> bool:
    detail = get_debtor_detail(debtor_id, actor_user)
    if not detail:
        raise ValueError("Debitur tidak ditemukan.")
    deb = detail["debtor"]
    new_state = 0 if deb["is_active"] == 1 else 1
    if new_state == 0 and detail["summary"]["remaining_balance"] > 0:
        raise ValueError("Debitur masih memiliki sisa piutang aktif sehingga tidak dapat dinonaktifkan.")

    db = get_db()
    ts = now_str()
    db.begin_immediate()
    try:
        db.execute("UPDATE debtors SET is_active = ?, updated_at = ? WHERE id = ?", (new_state, ts, debtor_id))
        label = "Mengaktifkan" if new_state == 1 else "Menonaktifkan"
        log_activity(
            action="UPDATE_DEBTOR",
            entity_type="debtor",
            entity_id=debtor_id,
            store_id=deb["store_id"],
            description=f"{label} debitur {deb['debtor_code']} - {deb['name']}",
            details={"is_active": new_state},
            db=db,
        )
        db.commit()
        return bool(new_state)
    except Exception:
        db.rollback()
        raise


def list_debtor_identities() -> list[dict]:
    """Mengambil daftar grup identitas debitur lintas toko (khusus Owner)."""
    db = get_db()
    rows = db.execute(
        """
        SELECT di.*,
               COUNT(d.id) AS linked_count
        FROM debtor_identities di
        LEFT JOIN debtors d ON d.identity_id = di.id
        GROUP BY di.id
        ORDER BY di.id DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def link_debtors_identity(debtor_ids: list[int], canonical_name: str, notes: str, owner_id: int) -> int:
    """Menautkan 2 atau lebih debitur dari toko berbeda ke satu identitas bersama (khusus Owner)."""
    clean_ids = sorted(set(int(i) for i in debtor_ids if str(i).isdigit()))
    if len(clean_ids) < 2:
        raise ValueError("Pilih minimal 2 data debitur yang ingin ditautkan identitasnya.")
    clean_name = (canonical_name or "").strip()
    if len(clean_name) < 2:
        raise ValueError("Nama identitas gabungan minimal 2 karakter.")

    db = get_db()
    placeholders = ",".join("?" for _ in clean_ids)
    found = db.execute(f"SELECT id, store_id, name FROM debtors WHERE id IN ({placeholders})", clean_ids).fetchall()
    if len(found) != len(clean_ids):
        raise ValueError("Sebagian debitur yang dipilih tidak ditemukan.")

    ts = now_str()
    db.begin_immediate()
    try:
        code = generate_next_code(db, "debtor_identities", "identity_code", "IDN-", pad=4)
        ident_id = db.insert_returning_id(
            """
            INSERT INTO debtor_identities (identity_code, canonical_name, notes, created_by, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (code, clean_name, (notes or "").strip(), owner_id, ts),
        )
        db.execute(
            f"UPDATE debtors SET identity_id = ?, updated_at = ? WHERE id IN ({placeholders})",
            (ident_id, ts, *clean_ids),
        )
        log_activity(
            action="LINK_DEBTOR_IDENTITY",
            entity_type="debtor_identity",
            entity_id=ident_id,
            store_id=None,
            description=f"Menautkan {len(clean_ids)} debitur ke identitas {code} ({clean_name})",
            details={"debtor_ids": clean_ids, "identity_code": code, "canonical_name": clean_name},
            db=db,
        )
        db.commit()
        return ident_id
    except Exception:
        db.rollback()
        raise
