from flask import Blueprint, current_app, g, render_template, request
from app.decorators import login_required, resolve_scoped_store_id
from app.services.notification_service import generate_due_notifications
from app.services.report_service import get_reminders_data
from app.services.store_service import list_stores

bp = Blueprint("reminders", __name__, url_prefix="/reminders")


@bp.route("")
@login_required
def index():
    generate_due_notifications()
    days_ahead = current_app.config.get("REMINDER_DAYS_AHEAD", 30)
    scoped_store_id = resolve_scoped_store_id(request.args.get("store_id"))
    data = get_reminders_data(scoped_store_id=scoped_store_id, days_ahead=days_ahead)
    stores = list_stores() if g.user["role"] == "owner" else []
    return render_template("reminders/index.html", data=data, stores=stores, selected_store_id=scoped_store_id)
