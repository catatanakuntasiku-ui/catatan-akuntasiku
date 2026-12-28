from flask import Blueprint, g, render_template, request
from app.decorators import login_required, role_required
from app.services.store_service import list_stores
from app.services.user_service import list_activity_logs, list_users
from app.utils import paginate_list

bp = Blueprint("activity_logs", __name__, url_prefix="/activity-logs")


@bp.route("")
@role_required("owner")
def index():
    search = request.args.get("search", "").strip()
    action = request.args.get("action", "").strip()
    store_id_raw = request.args.get("store_id", "").strip()
    user_id_raw = request.args.get("user_id", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()

    store_id = int(store_id_raw) if store_id_raw.isdigit() else None
    user_id = int(user_id_raw) if user_id_raw.isdigit() else None

    logs, actions = list_activity_logs(
        store_id=store_id,
        search=search,
        action=action,
        user_id=user_id,
        date_from=date_from,
        date_to=date_to,
        limit=500,
    )
    logs, pagination = paginate_list(logs, request.args.get("page"), per_page=30)
    return render_template(
        "activity_logs/index.html",
        logs=logs,
        pagination=pagination,
        actions=actions,
        users=list_users(),
        stores=list_stores(),
        search=search,
        action=action,
        selected_store_id=store_id,
        user_id=user_id,
        date_from=date_from,
        date_to=date_to,
        is_scoped_admin=False,
    )


@bp.route("/my-company")
@login_required
def my_company():
    """Riwayat aktivitas khusus perusahaan milik Admin yang sedang login (atau seluruhnya untuk Owner)."""
    search = request.args.get("search", "").strip()
    action = request.args.get("action", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()
    scoped_store_id = int(g.user["store_id"]) if g.user["role"] == "manajemen" else None

    logs, actions = list_activity_logs(
        store_id=scoped_store_id,
        search=search,
        action=action,
        date_from=date_from,
        date_to=date_to,
        limit=500,
    )
    logs, pagination = paginate_list(logs, request.args.get("page"), per_page=30)
    return render_template(
        "activity_logs/index.html",
        logs=logs,
        pagination=pagination,
        actions=actions,
        users=[],
        stores=[],
        search=search,
        action=action,
        selected_store_id=scoped_store_id,
        user_id=None,
        date_from=date_from,
        date_to=date_to,
        is_scoped_admin=True,
    )
