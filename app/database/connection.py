import os
import re
import sqlite3
from datetime import datetime
from flask import current_app, g, has_request_context, session


def now_str() -> str:
    """Mengembalikan timestamp lokal saat ini dalam format YYYY-MM-DD HH:MM:SS."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str() -> str:
    """Mengembalikan tanggal lokal saat ini dalam format YYYY-MM-DD."""
    return datetime.now().strftime("%Y-%m-%d")


class DBResult:
    """Wrapper hasil query yang konsisten untuk SQLite dan PostgreSQL."""

    def __init__(self, cursor, is_postgres: bool = False, inserted_id: int | None = None):
        self._cursor = cursor
        self._is_postgres = is_postgres
        self._inserted_id = inserted_id

    @property
    def lastrowid(self) -> int | None:
        if self._inserted_id is not None:
            return self._inserted_id
        return getattr(self._cursor, "lastrowid", None)

    @property
    def rowcount(self) -> int:
        return getattr(self._cursor, "rowcount", 0)

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()


class DBAdapter:
    """Abstraksi koneksi database terpadu untuk SQLite (dev) dan PostgreSQL (prod)."""

    def __init__(self, raw_conn, backend: str = "sqlite"):
        self._conn = raw_conn
        self.backend = backend  # "sqlite" atau "postgres"

    def _convert_sql(self, sql: str) -> str:
        if self.backend == "postgres":
            # Ubah placeholder ? menjadi %s untuk psycopg3
            return sql.replace("?", "%s")
        return sql

    def execute(self, sql: str, params=()) -> DBResult:
        converted = self._convert_sql(sql)
        if self.backend == "postgres":
            cur = self._conn.cursor()
            cur.execute(converted, tuple(params) if params is not None else ())
            return DBResult(cur, is_postgres=True)
        cur = self._conn.execute(converted, tuple(params) if params is not None else ())
        return DBResult(cur, is_postgres=False)

    def insert_returning_id(self, sql: str, params=()) -> int:
        """Menjalankan INSERT dan mengembalikan ID baris baru secara aman di SQLite maupun PostgreSQL."""
        if self.backend == "postgres":
            clean = sql.rstrip().rstrip(";")
            if "returning" not in clean.lower():
                clean = f"{clean} RETURNING id"
            cur = self._conn.cursor()
            cur.execute(self._convert_sql(clean), tuple(params))
            row = cur.fetchone()
            return int(row["id"])
        cur = self._conn.execute(sql, tuple(params))
        return int(cur.lastrowid)

    def executemany(self, sql: str, seq_of_params) -> None:
        converted = self._convert_sql(sql)
        if self.backend == "postgres":
            with self._conn.cursor() as cur:
                cur.executemany(converted, seq_of_params)
        else:
            self._conn.executemany(converted, seq_of_params)

    def executescript(self, script: str) -> None:
        if self.backend == "postgres":
            with self._conn.cursor() as cur:
                cur.execute(script)
        else:
            self._conn.executescript(script)

    def begin_immediate(self) -> None:
        if self.backend == "postgres":
            self._conn.execute("BEGIN")
        else:
            self._conn.execute("BEGIN IMMEDIATE")

    def commit(self) -> None:
        if self.backend == "postgres":
            self._conn.commit()
        else:
            self._conn.execute("COMMIT")

    def rollback(self) -> None:
        if self.backend == "postgres":
            self._conn.rollback()
        else:
            try:
                self._conn.execute("ROLLBACK")
            except sqlite3.OperationalError:
                pass

    def close(self) -> None:
        self._conn.close()


def is_demo_mode() -> bool:
    """Menentukan apakah request aktif sedang menggunakan database demo terpisah."""
    if current_app.config.get("FORCE_DEMO_MODE"):
        return True
    if has_request_context():
        return session.get("app_mode") == "demo"
    return False


def open_connection(force_demo: bool = False) -> DBAdapter:
    """Membuka koneksi database baru sesuai mode (Operasional vs Demo) dan backend."""
    use_demo = force_demo or is_demo_mode()
    db_url = (current_app.config.get("DATABASE_URL") or "").strip()

    if not use_demo and db_url.startswith(("postgresql://", "postgres://")):
        import psycopg
        from psycopg.rows import dict_row

        conn = psycopg.connect(
            db_url,
            row_factory=dict_row,
            autocommit=False,
            prepare_threshold=None,
        )
        return DBAdapter(conn, backend="postgres")

    db_path = (
        current_app.config["DEMO_DATABASE_PATH"]
        if use_demo
        else current_app.config["DATABASE_PATH"]
    )
    db_dir = os.path.dirname(db_path)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return DBAdapter(conn, backend="sqlite")


def get_db() -> DBAdapter:
    """Mengambil koneksi database untuk request aktif (tersimpan di flask.g)."""
    mode_key = "demo" if is_demo_mode() else "ops"
    if "db" not in g or g.get("db_mode") != mode_key:
        old = g.pop("db", None)
        if old is not None:
            old.close()
        g.db = open_connection(force_demo=(mode_key == "demo"))
        g.db_mode = mode_key
    return g.db


def close_db(e=None) -> None:
    """Menutup koneksi database di akhir request."""
    db = g.pop("db", None)
    g.pop("db_mode", None)
    if db is not None:
        db.close()
