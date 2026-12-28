import re
from werkzeug.security import check_password_hash, generate_password_hash
from app.database.connection import get_db, now_str
from app.utils import log_activity


def authenticate_user(username: str, password: str) -> dict:
    """Memverifikasi kredensial login dan status aktif akun serta toko terkait."""
    uname = (username or "").strip()
    if not uname or not password:
        raise ValueError("Username dan password wajib diisi.")

    db = get_db()
    user = db.execute(
        """
        SELECT u.*, s.name AS store_name, s.store_code, s.is_active AS store_is_active
        FROM users u
        LEFT JOIN stores s ON s.id = u.store_id
        WHERE u.username = ?
        """,
        (uname,),
    ).fetchone()
    if not user or not check_password_hash(user["password_hash"], password):
        raise ValueError("Username atau password salah.")
    if user["is_active"] != 1:
        raise ValueError("Akun Anda sedang dinonaktifkan. Hubungi Owner.")
    if user["role"] == "manajemen" and (user["store_id"] is None or user["store_is_active"] != 1):
        raise ValueError("Toko yang terikat pada akun Anda tidak aktif. Hubungi Owner.")
    return dict(user)


def get_user_by_id(user_id: int) -> dict | None:
    db = get_db()
    row = db.execute(
        """
        SELECT u.id, u.username, u.full_name, u.role, u.store_id, u.is_active, u.created_at, u.updated_at,
               s.name AS store_name, s.store_code, s.is_active AS store_is_active
        FROM users u
        LEFT JOIN stores s ON s.id = u.store_id
        WHERE u.id = ?
        """,
        (user_id,),
    ).fetchone()
    return dict(row) if row else None


def list_users() -> list[dict]:
    """Mengambil daftar akun pengguna beserta informasi toko."""
    db = get_db()
    rows = db.execute(
        """
        SELECT u.id, u.username, u.full_name, u.role, u.store_id, u.is_active, u.created_at, u.updated_at,
               s.name AS store_name, s.store_code
        FROM users u
        LEFT JOIN stores s ON s.id = u.store_id
        ORDER BY CASE WHEN u.role = 'owner' THEN 0 ELSE 1 END, u.store_id ASC, u.id ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def create_user(data: dict) -> int:
    """Membuat akun Owner atau Manajemen Toko (khusus Owner)."""
    username = (data.get("username") or "").strip().lower()
    full_name = (data.get("full_name") or "").strip()
    role = (data.get("role") or "manajemen").strip()
    store_id_raw = (data.get("store_id") or "").strip()
    password = data.get("password") or ""

    if not re.fullmatch(r"[a-z0-9._-]{3,30}", username):
        raise ValueError("Username harus 3-30 karakter (huruf kecil, angka, titik, garis bawah, atau strip).")
    if len(full_name) < 2:
        raise ValueError("Nama lengkap minimal 2 karakter.")
    if role not in ("owner", "manajemen"):
        raise ValueError("Role harus berupa 'owner' atau 'manajemen'.")
    if len(password) < 6:
        raise ValueError("Password minimal 6 karakter.")

    db = get_db()
    store_id = None
    if role == "manajemen":
        if not store_id_raw.isdigit():
            raise ValueError("Akun Manajemen wajib terikat ke salah satu toko.")
        store_id = int(store_id_raw)
        store = db.execute("SELECT id, name FROM stores WHERE id = ?", (store_id,)).fetchone()
        if not store:
            raise ValueError("Perusahaan yang dipilih tidak ditemukan.")
        existing_admin = db.execute(
            "SELECT id, username FROM users WHERE role = 'manajemen' AND store_id = ? AND is_active = 1",
            (store_id,),
        ).fetchone()
        if existing_admin:
            raise ValueError(
                f"Perusahaan '{store['name']}' sudah memiliki satu akun Admin aktif ('{existing_admin['username']}'). "
                "Nonaktifkan akun tersebut terlebih dahulu sebelum menambah Admin baru."
            )

    if db.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
        raise ValueError(f"Username '{username}' sudah digunakan.")

    ts = now_str()
    db.begin_immediate()
    try:
        new_id = db.insert_returning_id(
            """
            INSERT INTO users (username, full_name, password_hash, role, store_id, is_active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (username, full_name, generate_password_hash(password), role, store_id, ts, ts),
        )
        log_activity(
            action="CREATE_USER",
            entity_type="user",
            entity_id=new_id,
            store_id=store_id,
            description=f"Membuat akun '{username}' (role: {role})",
            details={"username": username, "full_name": full_name, "role": role, "store_id": store_id},
            db=db,
        )
        db.commit()
        return new_id
    except Exception:
        db.rollback()
        raise


def update_user(user_id: int, data: dict, actor_id: int) -> None:
    """Memperbarui akun manajemen/owner (khusus Owner)."""
    full_name = (data.get("full_name") or "").strip()
    role = (data.get("role") or "").strip()
    store_id_raw = (data.get("store_id") or "").strip()
    new_password = data.get("new_password") or ""

    if len(full_name) < 2:
        raise ValueError("Nama lengkap minimal 2 karakter.")
    if role not in ("owner", "manajemen"):
        raise ValueError("Role harus berupa 'owner' atau 'manajemen'.")
    if new_password and len(new_password) < 6:
        raise ValueError("Password baru minimal 6 karakter.")

    db = get_db()
    existing = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not existing:
        raise ValueError("Pengguna tidak ditemukan.")

    store_id = None
    if role == "manajemen":
        if not store_id_raw.isdigit():
            raise ValueError("Akun Manajemen wajib terikat ke salah satu toko.")
        store_id = int(store_id_raw)
        store = db.execute("SELECT id, name FROM stores WHERE id = ?", (store_id,)).fetchone()
        if not store:
            raise ValueError("Perusahaan tidak ditemukan.")
        if existing["is_active"] == 1:
            conflict_admin = db.execute(
                "SELECT id, username FROM users WHERE role = 'manajemen' AND store_id = ? AND is_active = 1 AND id != ?",
                (store_id, user_id),
            ).fetchone()
            if conflict_admin:
                raise ValueError(
                    f"Perusahaan '{store['name']}' sudah memiliki satu akun Admin aktif ('{conflict_admin['username']}')."
                )

    if existing["role"] == "owner" and role != "owner":
        other_owners = db.execute(
            "SELECT COUNT(*) AS cnt FROM users WHERE role = 'owner' AND is_active = 1 AND id != ?",
            (user_id,),
        ).fetchone()["cnt"]
        if other_owners == 0:
            raise ValueError("Harus ada minimal satu akun Owner aktif.")

    ts = now_str()
    db.begin_immediate()
    try:
        if new_password:
            db.execute(
                """
                UPDATE users
                SET full_name = ?, role = ?, store_id = ?, password_hash = ?, updated_at = ?
                WHERE id = ?
                """,
                (full_name, role, store_id, generate_password_hash(new_password), ts, user_id),
            )
        else:
            db.execute(
                """
                UPDATE users
                SET full_name = ?, role = ?, store_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (full_name, role, store_id, ts, user_id),
            )
        log_activity(
            action="UPDATE_USER",
            entity_type="user",
            entity_id=user_id,
            store_id=store_id,
            description=f"Memperbarui akun '{existing['username']}'",
            details={"role": role, "store_id": store_id, "password_reset": bool(new_password), "actor_id": actor_id},
            db=db,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def toggle_user_status(user_id: int, actor_id: int) -> bool:
    """Mengaktifkan atau menonaktifkan akun pengguna (khusus Owner)."""
    if user_id == actor_id:
        raise ValueError("Anda tidak dapat menonaktifkan akun yang sedang dipakai.")
    db = get_db()
    existing = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not existing:
        raise ValueError("Pengguna tidak ditemukan.")

    new_state = 0 if existing["is_active"] == 1 else 1
    if new_state == 1 and existing["role"] == "manajemen" and existing["store_id"] is not None:
        conflict_admin = db.execute(
            "SELECT id, username FROM users WHERE role = 'manajemen' AND store_id = ? AND is_active = 1 AND id != ?",
            (existing["store_id"], user_id),
        ).fetchone()
        if conflict_admin:
            raise ValueError(
                f"Perusahaan ini sudah memiliki satu akun Admin aktif ('{conflict_admin['username']}'). "
                "Nonaktifkan akun tersebut terlebih dahulu."
            )
    if new_state == 0 and existing["role"] == "owner":
        other_owners = db.execute(
            "SELECT COUNT(*) AS cnt FROM users WHERE role = 'owner' AND is_active = 1 AND id != ?",
            (user_id,),
        ).fetchone()["cnt"]
        if other_owners == 0:
            raise ValueError("Tidak dapat menonaktifkan satu-satunya akun Owner aktif.")

    ts = now_str()
    db.begin_immediate()
    try:
        db.execute("UPDATE users SET is_active = ?, updated_at = ? WHERE id = ?", (new_state, ts, user_id))
        label = "Mengaktifkan" if new_state == 1 else "Menonaktifkan"
        log_activity(
            action="TOGGLE_USER",
            entity_type="user",
            entity_id=user_id,
            store_id=existing["store_id"],
            description=f"{label} akun '{existing['username']}'",
            details={"is_active": new_state},
            db=db,
        )
        db.commit()
        return bool(new_state)
    except Exception:
        db.rollback()
        raise


def update_own_profile(user_id: int, full_name: str) -> None:
    clean_name = (full_name or "").strip()
    if len(clean_name) < 2:
        raise ValueError("Nama lengkap minimal 2 karakter.")
    db = get_db()
    ts = now_str()
    db.begin_immediate()
    try:
        db.execute("UPDATE users SET full_name = ?, updated_at = ? WHERE id = ?", (clean_name, ts, user_id))
        log_activity(
            action="UPDATE_PROFILE",
            entity_type="profile",
            entity_id=user_id,
            description=f"Memperbarui nama profil menjadi '{clean_name}'",
            db=db,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def change_own_password(user_id: int, current_password: str, new_password: str, confirm_password: str) -> None:
    if not current_password or not new_password:
        raise ValueError("Password lama dan password baru wajib diisi.")
    if len(new_password) < 6:
        raise ValueError("Password baru minimal 6 karakter.")
    if new_password != confirm_password:
        raise ValueError("Konfirmasi password baru tidak cocok.")

    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not user:
        raise ValueError("Pengguna tidak ditemukan.")
    if not check_password_hash(user["password_hash"], current_password):
        raise ValueError("Password saat ini tidak sesuai.")

    ts = now_str()
    db.begin_immediate()
    try:
        db.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (generate_password_hash(new_password), ts, user_id),
        )
        log_activity(
            action="CHANGE_PASSWORD",
            entity_type="profile",
            entity_id=user_id,
            description="Mengubah password akun sendiri",
            db=db,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def list_activity_logs(
    store_id: int | None = None,
    search: str = "",
    action: str = "",
    user_id: int | None = None,
    date_from: str = "",
    date_to: str = "",
    limit: int = 300,
    exclude_actions: tuple[str, ...] = (),
) -> tuple[list[dict], list[str]]:
    """Mengambil catatan audit log beserta toko terkait."""
    db = get_db()
    where_clauses = []
    params = []

    if store_id is not None:
        where_clauses.append("l.store_id = ?")
        params.append(store_id)
    if action:
        where_clauses.append("l.action = ?")
        params.append(action)
    if exclude_actions:
        placeholders = ", ".join(["?"] * len(exclude_actions))
        where_clauses.append(f"l.action NOT IN ({placeholders})")
        params.extend(exclude_actions)
    if user_id:
        where_clauses.append("l.user_id = ?")
        params.append(user_id)
    if date_from:
        where_clauses.append("substr(l.created_at, 1, 10) >= ?")
        params.append(date_from)
    if date_to:
        where_clauses.append("substr(l.created_at, 1, 10) <= ?")
        params.append(date_to)
    if search:
        kw = f"%{search.strip()}%"
        where_clauses.append("(l.username LIKE ? OR l.description LIKE ? OR l.action LIKE ?)")
        params.extend([kw, kw, kw])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    rows = db.execute(
        f"""
        SELECT l.*, s.name AS store_name, s.store_code
        FROM activity_logs l
        LEFT JOIN stores s ON s.id = l.store_id
        {where_sql}
        ORDER BY l.id DESC
        LIMIT ?
        """,
        (*params, limit),
    ).fetchall()

    actions = [
        r["action"]
        for r in db.execute("SELECT DISTINCT action FROM activity_logs ORDER BY action ASC").fetchall()
    ]
    return [dict(r) for r in rows], actions
