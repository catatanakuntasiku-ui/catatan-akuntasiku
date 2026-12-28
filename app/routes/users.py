from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from app.decorators import role_required
from app.services.store_service import list_stores
from app.services.user_service import create_user, list_users, toggle_user_status, update_user

bp = Blueprint("users", __name__, url_prefix="/users")


@bp.route("")
@role_required("owner")
def index():
    users = list_users()
    stores = list_stores(active_only=False)
    return render_template("users/index.html", users=users, stores=stores)


@bp.route("/create", methods=["POST"])
@role_required("owner")
def create():
    try:
        create_user(request.form)
        flash("Akun pengguna baru berhasil dibuat.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("users.index"))


@bp.route("/<int:user_id>/edit", methods=["POST"])
@role_required("owner")
def edit(user_id: int):
    try:
        update_user(user_id, request.form, g.user["id"])
        flash("Data akun pengguna berhasil diperbarui.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("users.index"))


@bp.route("/<int:user_id>/toggle", methods=["POST"])
@role_required("owner")
def toggle(user_id: int):
    try:
        active = toggle_user_status(user_id, g.user["id"])
        flash("Akun pengguna diaktifkan." if active else "Akun pengguna dinonaktifkan.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("users.index"))
