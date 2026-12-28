from flask import Blueprint, current_app, g, render_template, request
from app.decorators import login_required, resolve_scoped_store_id, role_required
from app.services.notification_service import generate_due_notifications
from app.services.report_service import get_dashboard_data
from app.services.store_service import list_stores

bp = Blueprint("dashboard", __name__)


@bp.route("/")
@login_required
def index():
    generate_due_notifications()
    days_ahead = current_app.config.get("REMINDER_DAYS_AHEAD", 30)
    if g.user["role"] == "owner":
        selected_store_id = resolve_scoped_store_id(request.args.get("store_id"))
        data = get_dashboard_data(scoped_store_id=selected_store_id, is_owner=True, days_ahead=days_ahead)
        stores = list_stores(active_only=False)
        return render_template(
            "dashboard/owner.html",
            data=data,
            stores=stores,
            selected_store_id=selected_store_id,
            days_ahead=days_ahead,
        )

    my_store_id = int(g.user["store_id"])
    data = get_dashboard_data(scoped_store_id=my_store_id, is_owner=False, days_ahead=days_ahead)
    return render_template("dashboard/management.html", data=data, days_ahead=days_ahead)


@bp.route("/owner/dashboard")
@role_required("owner")
def owner_only():
    days_ahead = current_app.config.get("REMINDER_DAYS_AHEAD", 7)
    selected_store_id = resolve_scoped_store_id(request.args.get("store_id"))
    data = get_dashboard_data(scoped_store_id=selected_store_id, is_owner=True, days_ahead=days_ahead)
    stores = list_stores(active_only=False)
    return render_template(
        "dashboard/owner.html",
        data=data,
        stores=stores,
        selected_store_id=selected_store_id,
        days_ahead=days_ahead,
    )
