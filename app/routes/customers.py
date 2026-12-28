from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from app.db import today_str
from app.decorators import login_required, role_required
from app.services.customer_service import (
    create_customer,
    get_customer_detail,
    list_customers,
    toggle_customer_status,
    update_customer,
)

bp = Blueprint("customers", __name__, url_prefix="/customers")


@bp.route("", methods=["GET", "POST"])
@login_required
def index():
    if request.method == "POST":
        if g.user["role"] != "admin":
            abort(403)
        try:
            cid = create_customer(request.form, g.user["id"])
            flash("Pelanggan baru berhasil ditambahkan.", "success")
            return redirect(url_for("customers.detail", customer_id=cid))
        except ValueError as err:
            flash(str(err), "danger")

    search = request.args.get("search", "").strip()
    debt_filter = request.args.get("debt_filter", "").strip()
    customers = list_customers(search=search, debt_filter=debt_filter)
    return render_template(
        "customers/index.html",
        customers=customers,
        search=search,
        debt_filter=debt_filter,
        today=today_str(),
    )


@bp.route("/<int:customer_id>")
@login_required
def detail(customer_id: int):
    data = get_customer_detail(customer_id)
    if not data:
        abort(404)
    return render_template("customers/detail.html", data=data)


@bp.route("/<int:customer_id>/edit", methods=["POST"])
@role_required("admin")
def edit(customer_id: int):
    try:
        update_customer(customer_id, request.form)
        flash("Data pelanggan berhasil diperbarui.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    next_page = request.form.get("next") or url_for("customers.detail", customer_id=customer_id)
    return redirect(next_page)


@bp.route("/<int:customer_id>/toggle", methods=["POST"])
@role_required("admin")
def toggle(customer_id: int):
    try:
        new_active = toggle_customer_status(customer_id)
        flash(
            "Pelanggan berhasil diaktifkan kembali." if new_active else "Pelanggan berhasil dinonaktifkan.",
            "success",
        )
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("customers.detail", customer_id=customer_id))
