import os
import secrets


BASE_DIR = os.path.abspath(os.path.dirname(os.path.dirname(__file__)))
IS_VERCEL = bool(os.environ.get("VERCEL"))
INSTANCE_DIR = "/tmp/instance" if IS_VERCEL else os.path.join(BASE_DIR, "instance")
UPLOAD_DIR = os.path.join(INSTANCE_DIR, "uploads")


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    if IS_VERCEL:
        # Di Vercel wajib set SECRET_KEY lewat Environment Variables agar session stabil antar cold start.
        return secrets.token_hex(32)
    try:
        os.makedirs(INSTANCE_DIR, exist_ok=True)
        key_file = os.path.join(INSTANCE_DIR, ".secret_key")
        if os.path.exists(key_file):
            with open(key_file, "r", encoding="utf-8") as fh:
                key = fh.read().strip()
                if key:
                    return key
        key = secrets.token_hex(32)
        with open(key_file, "w", encoding="utf-8") as fh:
            fh.write(key)
        return key
    except OSError:
        return secrets.token_hex(32)


class Config:
    """Konfigurasi dasar aplikasi catatan_akuntasiku."""

    APP_NAME = "catatan_akuntasiku"
    COMPANY_NAME = os.environ.get("COMPANY_NAME", "catatan_akuntasiku")
    SECRET_KEY = _load_or_create_secret_key()

    # Pengembangan awal memakai SQLite; produksi (Supabase) mengisi DATABASE_URL (postgresql://...)
    DATABASE_URL = os.environ.get("DATABASE_URL", "")
    DATABASE_PATH = os.environ.get(
        "DATABASE_PATH", os.path.join(INSTANCE_DIR, "piutang.db")
    )
    DEMO_DATABASE_PATH = os.environ.get(
        "DEMO_DATABASE_PATH", os.path.join(INSTANCE_DIR, "piutang_demo.db")
    )
    UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER", UPLOAD_DIR)
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # Maks 5 MB per upload bukti

    # Supabase Storage (opsional untuk penyimpanan bukti permanen di Vercel serverless)
    SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    SUPABASE_STORAGE_BUCKET = os.environ.get("SUPABASE_STORAGE_BUCKET", "attachments").strip()

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = IS_VERCEL
    SEND_FILE_MAX_AGE_DEFAULT = 0
    TEMPLATES_AUTO_RELOAD = not IS_VERCEL
    PERMANENT_SESSION_LIFETIME_HOURS = 12
    FORCE_DEMO_MODE = os.environ.get("DEMO_ONLY", "0") == "1"
    SHOW_DEMO_SWITCH = os.environ.get("SHOW_DEMO_SWITCH", "0" if IS_VERCEL else "1") == "1"
    REMINDER_DAYS_AHEAD = 30
    REMINDER_STAGES = (30, 14, 7, 0)

    # Kredensial awal operasional (bersih tanpa data transaksi)
    INITIAL_OWNER_USERNAME = "owner"
    INITIAL_OWNER_PASSWORD = os.environ.get("INITIAL_OWNER_PASSWORD", "Owner#2026!")
    INITIAL_STORE_PASSWORDS = {
        1: os.environ.get("INITIAL_TOKO1_PASSWORD", "Toko1#2026!"),
        2: os.environ.get("INITIAL_TOKO2_PASSWORD", "Toko2#2026!"),
        3: os.environ.get("INITIAL_TOKO3_PASSWORD", "Toko3#2026!"),
        4: os.environ.get("INITIAL_TOKO4_PASSWORD", "Toko4#2026!"),
    }

    # Kredensial mode demo terpisah
    DEMO_OWNER_USERNAME = "owner_demo"
    DEMO_OWNER_PASSWORD = "DemoOwner#2026!"
    DEMO_STORE_PASSWORD = "DemoToko#2026!"
