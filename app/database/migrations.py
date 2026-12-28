from flask import current_app
from werkzeug.security import generate_password_hash
from app.database.connection import get_db, now_str, open_connection
from app.database.schema import SCHEMA_POSTGRES, SCHEMA_SQLITE


DEFAULT_COMPANIES = [
    ("TK-01", "Citra Persada", "Perusahaan utama", 1),
    ("TK-02", "Toko Dua", "Unit perusahaan Toko Dua", 0),
    ("TK-03", "Bmart", "Unit perusahaan Bmart", 0),
    ("TK-04", "Welcome Mart", "Unit perusahaan Welcome Mart", 0),
]

LEGACY_STORE_NAME_MAP = {
    "Toko 1": ("Citra Persada", "Perusahaan utama", 1),
    "Toko 2": ("Toko Dua", "Unit perusahaan Toko Dua", 0),
    "Toko 3": ("Bmart", "Unit perusahaan Bmart", 0),
    "Toko 4": ("Welcome Mart", "Unit perusahaan Welcome Mart", 0),
}

LEGACY_ADMIN_NAME_MAP = {
    "Manajemen Toko 1": "Admin Citra Persada",
    "Manajemen Toko 2": "Admin Toko Dua",
    "Manajemen Toko 3": "Admin Bmart",
    "Manajemen Toko 4": "Admin Welcome Mart",
}


def _column_exists(conn, table: str, column: str) -> bool:
    if conn.backend == "postgres":
        row = conn.execute(
            """
            SELECT 1 FROM information_schema.columns
            WHERE table_name = ? AND column_name = ?
            """,
            (table, column),
        ).fetchone()
        return row is not None
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r["name"] == column for r in rows)


def _add_column_if_missing(conn, table: str, column: str, definition: str) -> None:
    if not _column_exists(conn, table, column):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _apply_v2_migration(conn, ts: str) -> None:
    """Migrasi non-destruktif v2: hutang/piutang, peminjaman barang, koreksi, notifikasi, dan aturan 4 perusahaan."""
    _add_column_if_missing(conn, "stores", "description", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "stores", "is_primary", "INTEGER NOT NULL DEFAULT 0")

    _add_column_if_missing(conn, "receivables", "entry_type", "TEXT NOT NULL DEFAULT 'piutang'")
    _add_column_if_missing(conn, "receivables", "source_type", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "receivables", "counterparty_store_id", "INTEGER REFERENCES stores(id)")

    # Pastikan data lama memiliki entry_type='piutang' dan source_type terisi sesuai receivable_type
    conn.execute("UPDATE receivables SET entry_type = 'piutang' WHERE entry_type IS NULL OR entry_type = ''")
    conn.execute("UPDATE receivables SET source_type = receivable_type WHERE source_type IS NULL OR source_type = ''")

    # Pastikan indeks baru tersedia untuk kolom yang mungkin baru ditambahkan lewat ALTER TABLE
    conn.execute("CREATE INDEX IF NOT EXISTS idx_receivables_entry_type ON receivables(entry_type)")

    # Perbarui nama perusahaan bawaan HANYA jika masih bernama default lama ('Toko 1'..'Toko 4')
    for old_name, (new_name, desc, is_primary) in LEGACY_STORE_NAME_MAP.items():
        conn.execute(
            """
            UPDATE stores
            SET name = ?, description = ?, is_primary = ?, updated_at = ?
            WHERE name = ?
            """,
            (new_name, desc, is_primary, ts, old_name),
        )

    # Pastikan minimal Citra Persada ditandai sebagai perusahaan utama jika belum ada yang ditandai
    primary_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM stores WHERE is_primary = 1").fetchone()["cnt"]
    if primary_cnt == 0:
        conn.execute("UPDATE stores SET is_primary = 1 WHERE store_code = 'TK-01'")

    # Perbarui label nama lengkap admin bawaan tanpa mengubah username maupun password
    for old_full, new_full in LEGACY_ADMIN_NAME_MAP.items():
        conn.execute(
            "UPDATE users SET full_name = ?, updated_at = ? WHERE full_name = ?",
            (new_full, ts, old_full),
        )

    # Enforcers DB untuk aturan maksimal 1 Admin aktif per perusahaan (hanya jika tidak melanggar data lama)
    dup_admin = conn.execute(
        """
        SELECT store_id, COUNT(*) AS cnt
        FROM users
        WHERE role = 'manajemen' AND is_active = 1 AND store_id IS NOT NULL
        GROUP BY store_id
        HAVING COUNT(*) > 1
        """
    ).fetchone()
    if not dup_admin:
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_admin_per_store
            ON users(store_id)
            WHERE role = 'manajemen' AND is_active = 1
            """
        )

    mig2 = conn.execute("SELECT 1 FROM schema_migrations WHERE version = 2").fetchone()
    if not mig2:
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
            (2, "intercompany_hutang_borrow_corrections_notifications", ts),
        )


def _apply_v3_shorten_codes(conn, ts: str) -> None:
    """Migrasi aman v3: mempersingkat nomor transaksi lama PREFIX-YYYYMM-XXXX menjadi PREFIX-XXXX tanpa menghapus data."""
    import re

    targets = [
        ("receivables", "transaction_no"),
        ("payments", "payment_no"),
        ("inter_store_transactions", "transaction_no"),
        ("inter_store_settlements", "settlement_no"),
        ("borrow_requests", "request_no"),
        ("item_returns", "return_no"),
        ("correction_requests", "request_no"),
    ]
    pattern = re.compile(r"^([A-Z]{2,4})-\d{6}-(\d+)$")
    for table, col in targets:
        rows = conn.execute(f"SELECT id, {col} AS code FROM {table} ORDER BY id ASC").fetchall()
        for r in rows:
            old_code = r["code"] or ""
            m = pattern.match(old_code)
            if not m:
                continue
            prefix, num = m.group(1), m.group(2)
            candidate = f"{prefix}-{num}"
            if not conn.execute(f"SELECT 1 FROM {table} WHERE {col} = ?", (candidate,)).fetchone():
                conn.execute(f"UPDATE {table} SET {col} = ? WHERE id = ?", (candidate, r["id"]))

    mig3 = conn.execute("SELECT 1 FROM schema_migrations WHERE version = 3").fetchone()
    if not mig3:
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
            (3, "shorten_transaction_codes", ts),
        )


def init_db(db=None) -> None:
    """Inisialisasi skema Multi-Perusahaan dan jalankan migrasi aman tanpa menghapus data lama."""
    conn = db if db is not None else get_db()
    schema_sql = SCHEMA_POSTGRES if conn.backend == "postgres" else SCHEMA_SQLITE

    # Pada database lama (sebelum v2), CREATE INDEX pada kolom baru di schema_sql bisa gagal
    # jika tabel receivables sudah ada tanpa kolom entry_type. Tambahkan kolom dulu secara aman.
    if conn.backend == "sqlite":
        tbl = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='receivables'"
        ).fetchone()
        if tbl:
            _add_column_if_missing(conn, "stores", "description", "TEXT NOT NULL DEFAULT ''")
            _add_column_if_missing(conn, "stores", "is_primary", "INTEGER NOT NULL DEFAULT 0")
            _add_column_if_missing(conn, "receivables", "entry_type", "TEXT NOT NULL DEFAULT 'piutang'")
            _add_column_if_missing(conn, "receivables", "source_type", "TEXT NOT NULL DEFAULT ''")
            _add_column_if_missing(conn, "receivables", "counterparty_store_id", "INTEGER REFERENCES stores(id)")

    conn.executescript(schema_sql)

    ts = now_str()
    mig1 = conn.execute("SELECT 1 FROM schema_migrations WHERE version = 1").fetchone()
    if not mig1:
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
            (1, "initial_multi_toko_schema", ts),
        )

    store_count = conn.execute("SELECT COUNT(*) AS cnt FROM stores").fetchone()["cnt"]
    store_ids = {}
    if store_count == 0:
        for idx, (code, name, desc, is_primary) in enumerate(DEFAULT_COMPANIES, start=1):
            sid = conn.insert_returning_id(
                """
                INSERT INTO stores (store_code, name, address, phone, description, is_primary, is_active, created_at, updated_at)
                VALUES (?, ?, '', '', ?, ?, 1, ?, ?)
                """,
                (code, name, desc, is_primary, ts, ts),
            )
            store_ids[idx] = sid
    else:
        rows = conn.execute("SELECT id, store_code FROM stores ORDER BY id ASC").fetchall()
        for idx, r in enumerate(rows, start=1):
            store_ids[idx] = r["id"]

    user_count = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
    if user_count == 0:
        owner_pw = current_app.config["INITIAL_OWNER_PASSWORD"]
        conn.execute(
            """
            INSERT INTO users (username, full_name, password_hash, role, store_id, is_active, created_at, updated_at)
            VALUES (?, ?, ?, 'owner', NULL, 1, ?, ?)
            """,
            (
                current_app.config["INITIAL_OWNER_USERNAME"],
                "Owner Grup Usaha",
                generate_password_hash(owner_pw),
                ts,
                ts,
            ),
        )
        store_passwords = current_app.config.get("INITIAL_STORE_PASSWORDS", {})
        for idx, (_, company_name, _, _) in enumerate(DEFAULT_COMPANIES, start=1):
            sid = store_ids.get(idx)
            if sid is not None:
                pw = store_passwords.get(idx, f"Toko{idx}#2026!")
                conn.execute(
                    """
                    INSERT INTO users (username, full_name, password_hash, role, store_id, is_active, created_at, updated_at)
                    VALUES (?, ?, ?, 'manajemen', ?, 1, ?, ?)
                    """,
                    (
                        f"toko{idx}",
                        f"Admin {company_name}",
                        generate_password_hash(pw),
                        sid,
                        ts,
                        ts,
                    ),
                )

    _apply_v2_migration(conn, ts)
    _apply_v3_shorten_codes(conn, ts)
    if conn.backend == "postgres":
        conn.commit()


def init_operational_db_standalone(app) -> None:
    """Menginisialisasi database operasional (dan migrasi aman demo DB jika sudah ada) tanpa tergantung request context."""
    import os

    with app.app_context():
        conn = open_connection(force_demo=False)
        try:
            init_db(conn)
        except Exception:
            if conn.backend == "postgres":
                conn.rollback()
            raise
        finally:
            conn.close()

        demo_path = app.config.get("DEMO_DATABASE_PATH", "")
        if not os.environ.get("VERCEL") and demo_path and os.path.exists(demo_path):
            demo_conn = open_connection(force_demo=True)
            try:
                init_db(demo_conn)
            finally:
                demo_conn.close()

        # Backup otomatis harian SQLite lokal (dilewati saat TESTING, Vercel, atau PostgreSQL)
        db_url = (app.config.get("DATABASE_URL") or "").strip()
        if not app.config.get("TESTING") and not os.environ.get("VERCEL") and not db_url:
            try:
                from app.services.backup_service import create_sqlite_backup
                create_sqlite_backup(tag="auto", actor_log=False)
            except Exception:
                pass
