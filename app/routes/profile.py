from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from app.decorators import login_required
from app.services.user_service import change_own_password, update_own_profile

bp = Blueprint("profile", __name__, url_prefix="/profile")


@bp.route("")
@login_required
def index():
    return render_template("profile/index.html")


@bp.route("/update", methods=["POST"])
@login_required
def update():
    full_name = request.form.get("full_name", "")
    try:
        update_own_profile(g.user["id"], full_name)
        flash("Profil berhasil diperbarui.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("profile.index"))


@bp.route("/password", methods=["POST"])
@login_required
def password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")
    try:
        change_own_password(g.user["id"], current_password, new_password, confirm_password)
        flash("Password berhasil diubah.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("profile.index"))
