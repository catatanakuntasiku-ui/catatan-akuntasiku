import time
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from app.database.connection import is_demo_mode
from app.database.demo import ensure_demo_db, reset_demo_db
from app.decorators import role_required
from app.services.user_service import authenticate_user
from app.utils import log_activity

bp = Blueprint("auth", __name__)

_LOGIN_FAILURES: dict[tuple[str, str], list[float]] = {}
_MAX_FAILURES = 5
_LOCKOUT_SECONDS = 300  # 5 menit


def _rate_limit_check(ip: str, username: str) -> int:
    """Mengembalikan sisa detik blokir jika melebihi batas gagal login, selain itu 0."""
    key = (ip or "local", (username or "").lower())
    now = time.time()
    attempts = [t for t in _LOGIN_FAILURES.get(key, []) if now - t < _LOCKOUT_SECONDS]
    _LOGIN_FAILURES[key] = attempts
    if len(attempts) >= _MAX_FAILURES:
        return int(_LOCKOUT_SECONDS - (now - attempts[0])) + 1
    return 0


def _record_login_failure(ip: str, username: str) -> None:
    key = (ip or "local", (username or "").lower())
    now = time.time()
    attempts = [t for t in _LOGIN_FAILURES.get(key, []) if now - t < _LOCKOUT_SECONDS]
    attempts.append(now)
    _LOGIN_FAILURES[key] = attempts


def _clear_login_failures(ip: str, username: str) -> None:
    key = (ip or "local", (username or "").lower())
    _LOGIN_FAILURES.pop(key, None)


def _safe_next_url(next_url: str | None) -> str:
    if next_url and next_url.startswith("/") and not next_url.startswith("//"):
        return next_url
    return url_for("dashboard.index")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("dashboard.index"))

    demo_only = bool(current_app.config.get("FORCE_DEMO_MODE"))
    selected_mode = "demo" if demo_only else (request.form.get("app_mode") or request.args.get("mode") or "ops")
    if selected_mode not in ("ops", "demo"):
        selected_mode = "ops"

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        next_url = request.form.get("next") or request.args.get("next")
        ip_addr = request.remote_addr or "local"
        show_demo_switch = bool(current_app.config.get("SHOW_DEMO_SWITCH", True))

        wait_sec = _rate_limit_check(ip_addr, username)
        if wait_sec > 0:
            flash(f"Terlalu banyak percobaan login gagal. Coba lagi dalam {wait_sec} detik.", "danger")
            return render_template(
                "auth/login.html",
                username=username,
                next_url=next_url,
                mode=selected_mode,
                demo_only=demo_only,
                show_demo_switch=show_demo_switch,
            ), 429

        # Atur mode database sebelum memverifikasi akun
        session.clear()
        session["app_mode"] = selected_mode
        if selected_mode == "demo":
            ensure_demo_db()

        try:
            user = authenticate_user(username, password)
            _clear_login_failures(ip_addr, username)
            session.permanent = True
            session["app_mode"] = selected_mode
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            session["store_id"] = user["store_id"]
            log_activity(
                action="LOGIN",
                entity_type="auth",
                entity_id=user["id"],
                store_id=user["store_id"],
                description=f"Pengguna '{user['username']}' ({user['role']}) masuk ke mode {selected_mode.upper()}.",
                user_id=user["id"],
                username=user["username"],
                role=user["role"],
            )
            flash(f"Selamat datang, {user['full_name']}!", "success")
            return redirect(_safe_next_url(next_url))
        except ValueError as err:
            _record_login_failure(ip_addr, username)
            log_activity(
                action="LOGIN_FAILED",
                entity_type="auth",
                store_id=None,
                description=f"Percobaan login gagal untuk username '{username or '-'}' ({selected_mode})",
                details={"reason": str(err)},
                user_id=None,
                username=username or "anonymous",
                role="anonymous",
            )
            session.pop("app_mode", None)
            flash(str(err), "danger")
            return render_template(
                "auth/login.html",
                username=username,
                next_url=next_url,
                mode=selected_mode,
                demo_only=demo_only,
                show_demo_switch=show_demo_switch,
            ), 401

    return render_template(
        "auth/login.html",
        username="",
        next_url=request.args.get("next", ""),
        mode=selected_mode,
        demo_only=demo_only,
        show_demo_switch=bool(current_app.config.get("SHOW_DEMO_SWITCH", True)),
    )


@bp.route("/logout", methods=["GET", "POST"])
def logout():
    if g.user is not None:
        log_activity(
            action="LOGOUT",
            entity_type="auth",
            entity_id=g.user["id"],
            store_id=g.user.get("store_id"),
            description=f"Pengguna '{g.user['username']}' keluar dari sistem.",
            user_id=g.user["id"],
            username=g.user["username"],
            role=g.user["role"],
        )
    session.clear()
    flash("Anda telah keluar dari sistem.", "info")
    return redirect(url_for("auth.login"))


@bp.route("/demo/reset", methods=["POST"])
@role_required("owner")
def reset_demo():
    if not is_demo_mode():
        flash("Reset data demo hanya dapat dilakukan saat berada di Mode Demo.", "danger")
        return redirect(url_for("dashboard.index"))

    reset_demo_db()
    # Pastikan session tetap terhubung ke owner_demo ID 1 pada database demo yang baru direset
    session["app_mode"] = "demo"
    session["user_id"] = 1
    session["username"] = current_app.config["DEMO_OWNER_USERNAME"]
    session["role"] = "owner"
    session["store_id"] = None
    flash("Data demo 4 toko berhasil direset ke kondisi contoh awal tanpa menyentuh database operasional.", "success")
    return redirect(url_for("dashboard.index"))
