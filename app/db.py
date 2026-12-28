# Compatibility facade forwarding to modular app.database package
from app.database.connection import close_db, get_db, is_demo_mode, now_str, open_connection, today_str
from app.database.migrations import init_db

__all__ = ["get_db", "close_db", "init_db", "now_str", "today_str", "is_demo_mode", "open_connection"]
