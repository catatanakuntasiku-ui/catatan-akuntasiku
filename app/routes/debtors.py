from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for
from app.database.connection import today_str
from app.decorators import login_required, resolve_scoped_store_id, role_required
from app.services.debtor_service import (
    create_debtor,
    get_debtor_detail,
    link_debtors_identity,
    list_debtor_identities,
    list_debtors,
    toggle_debtor_status,
    update_debtor,
)
from app.services.store_service import list_stores
from app.utils import DEBTOR_CATEGORIES

bp = Blueprint("debtors", __name__, url_prefix="/debtors")


@bp.route("", methods=["GET", "POST"])
@login_required
def index():
    if request.method == "POST":
        try:
            did = create_debtor(request.form, g.user)
            flash("Debitur baru berhasil ditambahkan.", "success")
            return redirect(url_for("debtors.detail", debtor_id=did))
        except ValueError as err:
            flash(str(err), "danger")

    scoped_store_id = resolve_scoped_store_id(request.args.get("store_id"))
    search = request.args.get("search", "").strip()
    category = request.args.get("category", "").strip()
    debt_filter = request.args.get("debt_filter", "").strip()

    debtors = list_debtors(
        scoped_store_id=scoped_store_id,
        search=search,
        category=category,
        debt_filter=debt_filter,
    )
    stores = list_stores(active_only=True) if g.user["role"] == "owner" else []
    identities = list_debtor_identities() if g.user["role"] == "owner" else []

    return render_template(
        "debtors/index.html",
        debtors=debtors,
        stores=stores,
        identities=identities,
        categories=DEBTOR_CATEGORIES,
        selected_store_id=scoped_store_id,
        search=search,
        category=category,
        debt_filter=debt_filter,
        today=today_str(),
    )


@bp.route("/<int:debtor_id>")
@login_required
def detail(debtor_id: int):
    data = get_debtor_detail(debtor_id, g.user)
    if not data:
        abort(404)
    return render_template("debtors/detail.html", data=data, categories=DEBTOR_CATEGORIES)


@bp.route("/<int:debtor_id>/edit", methods=["POST"])
@login_required
def edit(debtor_id: int):
    try:
        update_debtor(debtor_id, request.form, g.user)
        flash("Data debitur berhasil diperbarui.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("debtors.detail", debtor_id=debtor_id))


@bp.route("/<int:debtor_id>/toggle", methods=["POST"])
@login_required
def toggle(debtor_id: int):
    try:
        active = toggle_debtor_status(debtor_id, g.user)
        flash("Debitur diaktifkan." if active else "Debitur dinonaktifkan.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("debtors.detail", debtor_id=debtor_id))


@bp.route("/quick-create", methods=["POST"])
@login_required
def quick_create():
    """Menambahkan pihak terkait baru langsung dari form transaksi (AJAX JSON)."""
    try:
        did = create_debtor(request.form, g.user)
        detail = get_debtor_detail(did, g.user)
        deb = detail["debtor"]
        return jsonify({
            "ok": True,
            "debtor": {
                "id": deb["id"],
                "debtor_code": deb["debtor_code"],
                "name": deb["name"],
                "store_id": deb["store_id"],
                "store_name": deb["store_name"],
                "category_label": deb["category_label"],
                "phone": deb["phone"],
            },
        }), 201
    except ValueError as err:
        return jsonify({"ok": False, "error": str(err)}), 400


@bp.route("/link-identity", methods=["POST"])
@role_required("owner")
def link_identity():
    debtor_ids = request.form.getlist("debtor_ids[]")
    canonical_name = request.form.get("canonical_name", "")
    notes = request.form.get("notes", "")
    try:
        link_debtors_identity(debtor_ids, canonical_name, notes, g.user["id"])
        flash("Identitas debitur lintas toko berhasil ditautkan.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("debtors.index"))
