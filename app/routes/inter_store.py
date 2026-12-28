from datetime import datetime, timedelta
from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from app.database.connection import today_str
from app.decorators import login_required, resolve_scoped_store_id
from app.services.inter_store_service import (
    create_inter_store_transaction,
    get_inter_store_detail,
    list_inter_store_transactions,
    record_inter_store_settlement,
)
from app.services.store_service import list_stores
from app.utils import INTERNAL_TYPES, PAYMENT_METHODS

bp = Blueprint("inter_store", __name__, url_prefix="/inter-store")


@bp.route("")
@login_required
def index():
    scoped_store_id = resolve_scoped_store_id(request.args.get("store_id"))
    internal_type = request.args.get("type", "").strip()
    status_filter = request.args.get("status", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()
    search = request.args.get("search", "").strip()

    items = list_inter_store_transactions(
        scoped_store_id=scoped_store_id,
        internal_type=internal_type,
        status_filter=status_filter,
        date_from=date_from,
        date_to=date_to,
        search=search,
    )
    stores = list_stores(active_only=True) if g.user["role"] == "owner" else []
    return render_template(
        "inter_store/index.html",
        items=items,
        stores=stores,
        selected_store_id=scoped_store_id,
        internal_types=INTERNAL_TYPES,
        internal_type=internal_type,
        status_filter=status_filter,
        date_from=date_from,
        date_to=date_to,
        search=search,
    )


@bp.route("/new", methods=["GET", "POST"])
@login_required
def create():
    stores = list_stores(active_only=True)
    today = today_str()
    default_due = (datetime.strptime(today, "%Y-%m-%d").date() + timedelta(days=30)).strftime("%Y-%m-%d")

    if request.method == "POST":
        try:
            tx_id = create_inter_store_transaction(request.form, g.user)
            session["play_sound"] = "receivable"
            flash("Transaksi piutang antar toko berhasil dicatat pada kedua sisi toko secara konsisten.", "success")
            return redirect(url_for("inter_store.detail", tx_id=tx_id))
        except ValueError as err:
            flash(str(err), "danger")
            return render_template(
                "inter_store/form.html",
                stores=stores,
                internal_types=INTERNAL_TYPES,
                form_data=request.form,
                today=today,
                default_due=default_due,
            ), 400

    return render_template(
        "inter_store/form.html",
        stores=stores,
        internal_types=INTERNAL_TYPES,
        form_data={"transaction_date": today, "due_date": default_due, "source_store_id": g.user.get("store_id") or ""},
        today=today,
        default_due=default_due,
    )


@bp.route("/<int:tx_id>")
@login_required
def detail(tx_id: int):
    data = get_inter_store_detail(tx_id, g.user)
    if not data:
        abort(404)
    return render_template(
        "inter_store/detail.html",
        data=data,
        payment_methods=PAYMENT_METHODS,
        today=today_str(),
    )


@bp.route("/<int:tx_id>/settle", methods=["POST"])
@login_required
def settle(tx_id: int):
    attachment = request.files.get("attachment")
    try:
        _, stl_no, metrics = record_inter_store_settlement(tx_id, request.form, attachment, g.user)
        session["play_sound"] = "payment"
        flash(f"Penyelesaian {stl_no} dicatat! Kedua sisi toko diperbarui. Status: {metrics['status']}.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("inter_store.detail", tx_id=tx_id))
