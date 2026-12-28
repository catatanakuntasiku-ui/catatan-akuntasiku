import secrets
import time
from datetime import timedelta
from flask import Flask, abort, g, render_template, request, session
from app.config import Config
from app.database.connection import close_db, is_demo_mode, today_str
from app.database.migrations import init_operational_db_standalone
from app.services.notification_service import count_actionable_notifications, count_unread_notifications
from app.services.report_service import get_reminders_data
from app.services.user_service import get_user_by_id
from app.utils import build_wa_reminder_url, format_date_id, format_rupiah


def _generate_csrf_token() -> str:
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_hex(24)
    return session["_csrf_token"]


def create_app(test_config: dict | None = None) -> Flask:
    """Factory aplikasi Flask untuk Sistem Informasi Pencatatan Piutang Multi-Toko."""
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    hours = int(app.config.get("PERMANENT_SESSION_LIFETIME_HOURS", 12))
    app.permanent_session_lifetime = timedelta(hours=hours)
    app.config["ASSET_VERSION"] = str(int(time.time()))

    app.teardown_appcontext(close_db)

    # Inisialisasi database operasional bersih (atau test db)
    init_operational_db_standalone(app)

    @app.before_request
    def load_logged_in_user_and_check_csrf():
        user_id = session.get("user_id")
        if user_id is None:
            g.user = None
        else:
            user = get_user_by_id(user_id)
            if user is None or user["is_active"] != 1:
                session.clear()
                g.user = None
            elif user["role"] == "manajemen" and (user["store_id"] is None or user["store_is_active"] != 1):
                session.clear()
                g.user = None
            else:
                g.user = user

        if request.method in ("POST", "PUT", "PATCH", "DELETE") and app.config.get("CSRF_ENABLED", True):
            session_token = session.get("_csrf_token")
            submitted = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
            if not session_token or not submitted or not secrets.compare_digest(str(session_token), str(submitted)):
                abort(403)

    @app.context_processor
    def inject_global_context():
        reminder_count = 0
        urgent_reminder_count = 0
        unread_notif_count = 0
        actionable_notif_count = 0
        pending_correction_count = 0
        pending_borrow_count = 0
        if g.get("user") is not None:
            try:
                scoped_sid = int(g.user["store_id"]) if g.user["role"] == "manajemen" else None
                rem = get_reminders_data(
                    scoped_store_id=scoped_sid,
                    days_ahead=app.config.get("REMINDER_DAYS_AHEAD", 30),
                )
                urgent_reminder_count = len(rem["overdue"]) + len(rem["h_today"]) + len(rem["h7"])
                reminder_count = urgent_reminder_count + len(rem["h14"]) + len(rem["h30"])
                unread_notif_count = count_unread_notifications(g.user)
                actionable_notif_count = count_actionable_notifications(g.user)
                from app.database.connection import get_db
                db = get_db()
                if g.user["role"] == "owner":
                    pending_correction_count = int(
                        db.execute("SELECT COUNT(*) AS c FROM correction_requests WHERE status = 'pending'").fetchone()["c"] or 0
                    )
                    pending_borrow_count = int(
                        db.execute("SELECT COUNT(*) AS c FROM borrow_requests WHERE status = 'menunggu_persetujuan'").fetchone()["c"] or 0
                    )
                else:
                    pending_correction_count = int(
                        db.execute(
                            "SELECT COUNT(*) AS c FROM correction_requests WHERE status = 'pending' AND (primary_store_id = ? OR secondary_store_id = ?)",
                            (scoped_sid, scoped_sid),
                        ).fetchone()["c"] or 0
                    )
                    pending_borrow_count = int(
                        db.execute(
                            "SELECT COUNT(*) AS c FROM borrow_requests WHERE status = 'menunggu_persetujuan' AND owner_store_id = ?",
                            (scoped_sid,),
                        ).fetchone()["c"] or 0
                    )
            except Exception:
                reminder_count = 0

        app_brand = app.config.get("APP_NAME", "catatan_akuntasiku")
        active_store_label = "Semua Perusahaan (Owner)"
        sidebar_brand_title = app_brand
        sidebar_brand_subtitle = active_store_label
        brand_initials = "CA"
        if g.get("user") is not None and g.user["role"] == "manajemen":
            raw_store_name = (g.user.get("store_name") or "").strip()
            active_store_label = f"{g.user.get('store_code', '')} — {raw_store_name}".strip(" —")
            sidebar_brand_title = raw_store_name or app_brand
            sidebar_brand_subtitle = app_brand
            clean_words = [w for w in raw_store_name.replace("(Demo)", "").split() if w]
            if len(clean_words) >= 2:
                brand_initials = (clean_words[0][0] + clean_words[1][0]).upper()
            elif len(clean_words) == 1:
                brand_initials = clean_words[0][:2].upper()

        return {
            "current_user": g.get("user"),
            "company_name": app.config.get("COMPANY_NAME", app_brand),
            "store_name": active_store_label,
            "sidebar_brand_title": sidebar_brand_title,
            "sidebar_brand_subtitle": sidebar_brand_subtitle,
            "brand_initials": brand_initials,
            "app_name": app_brand,
            "reminder_badge_count": reminder_count,
            "urgent_reminder_count": urgent_reminder_count,
            "unread_notif_count": unread_notif_count,
            "actionable_notif_count": actionable_notif_count,
            "info_notif_count": max(0, unread_notif_count - actionable_notif_count),
            "pending_correction_count": pending_correction_count,
            "pending_borrow_count": pending_borrow_count,
            "wa_reminder_url": build_wa_reminder_url,
            "pending_sound": session.pop("play_sound", "") if request.method == "GET" else "",
            "csrf_token": _generate_csrf_token,
            "today_iso": today_str(),
            "asset_v": app.config.get("ASSET_VERSION", "1"),
            "demo_mode": is_demo_mode(),
        }

    app.jinja_env.filters["rupiah"] = format_rupiah
    app.jinja_env.filters["date_id"] = format_date_id

    from app.routes.auth import bp as auth_bp
    from app.routes.dashboard import bp as dashboard_bp
    from app.routes.stores import bp as stores_bp
    from app.routes.debtors import bp as debtors_bp
    from app.routes.receivables import bp as receivables_bp
    from app.routes.payments import bp as payments_bp
    from app.routes.inter_store import bp as inter_store_bp
    from app.routes.reports import bp as reports_bp
    from app.routes.reminders import bp as reminders_bp
    from app.routes.users import bp as users_bp
    from app.routes.activity_logs import bp as activity_logs_bp
    from app.routes.profile import bp as profile_bp
    from app.routes.borrows import bp as borrows_bp
    from app.routes.corrections import bp as corrections_bp
    from app.routes.notifications import bp as notifications_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(stores_bp)
    app.register_blueprint(debtors_bp)
    app.register_blueprint(receivables_bp)
    app.register_blueprint(payments_bp)
    app.register_blueprint(inter_store_bp)
    app.register_blueprint(borrows_bp)
    app.register_blueprint(corrections_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(reminders_bp)
    app.register_blueprint(users_bp)
    app.register_blueprint(activity_logs_bp)
    app.register_blueprint(profile_bp)

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("errors/404.html"), 404

    return app
