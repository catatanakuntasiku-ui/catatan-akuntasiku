from datetime import datetime, timedelta
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from app.database.connection import today_str
from app.decorators import login_required, resolve_scoped_store_id
from app.services.borrow_service import (
    approve_borrow_request,
    approve_special_resolution,
    create_borrow_request,
    create_company_item,
    get_borrow_detail,
    handover_borrow_items,
    list_borrow_requests,
    list_company_items,
    record_item_return,
    reject_borrow_request,
)
from app.services.store_service import list_stores
from app.utils import BORROW_STATUS_META, ITEM_CONDITIONS

bp = Blueprint("borrows", __name__, url_prefix="/borrows")


def _extract_borrow_items(form) -> list[dict]:
    names = form.getlist("item_name[]")
    qtys = form.getlist("quantity[]")
    units = form.getlist("unit[]")
    conds = form.getlist("initial_condition[]")
    ci_ids = form.getlist("company_item_id[]")
    notes = form.getlist("item_notes[]")
    max_len = max(len(names), len(qtys), 0) if (names or qtys) else 0
    return [
        {
            "item_name": names[i] if i < len(names) else "",
            "quantity": qtys[i] if i < len(qtys) else "",
            "unit": units[i] if i < len(units) else "unit",
            "initial_condition": conds[i] if i < len(conds) else "baik",
            "company_item_id": ci_ids[i] if i < len(ci_ids) else "",
            "notes": notes[i] if i < len(notes) else "",
        }
        for i in range(max_len)
    ]


@bp.route("")
@login_required
def index():
    scoped_store_id = resolve_scoped_store_id(request.args.get("store_id"))
    status_filter = request.args.get("status", "").strip()
    role_side = request.args.get("side", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()
    search = request.args.get("search", "").strip()
    unreturned_only = request.args.get("unreturned", "") == "1"

    borrows = list_borrow_requests(
        scoped_store_id=scoped_store_id,
        status_filter=status_filter,
        role_side=role_side,
        date_from=date_from,
        date_to=date_to,
        search=search,
        unreturned_only=unreturned_only,
    )
    stores = list_stores(active_only=False) if g.user["role"] == "owner" else []
    company_items = list_company_items(scoped_store_id=scoped_store_id)
    return render_template(
        "borrows/index.html",
        borrows=borrows,
        stores=stores,
        company_items=company_items,
        status_meta=BORROW_STATUS_META,
        item_conditions=ITEM_CONDITIONS,
        selected_store_id=scoped_store_id,
        status_filter=status_filter,
        role_side=role_side,
        date_from=date_from,
        date_to=date_to,
        search=search,
        unreturned_only=unreturned_only,
    )


@bp.route("/items/create", methods=["POST"])
@login_required
def create_item():
    try:
        create_company_item(request.form, g.user)
        flash("Referensi barang perusahaan berhasil ditambahkan.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("borrows.index"))


@bp.route("/new", methods=["GET", "POST"])
@login_required
def create():
    stores = list_stores(active_only=True)
    company_items = list_company_items(active_only=True)
    today = today_str()
    default_target = (datetime.strptime(today, "%Y-%m-%d").date() + timedelta(days=7)).strftime("%Y-%m-%d")

    if request.method == "POST":
        items = _extract_borrow_items(request.form)
        try:
            borrow_id = create_borrow_request(request.form, items, g.user)
            flash("Permintaan peminjaman barang berhasil diajukan dan notifikasi dikirim ke perusahaan pemilik.", "success")
            return redirect(url_for("borrows.detail", borrow_id=borrow_id))
        except ValueError as err:
            flash(str(err), "danger")
            return render_template(
                "borrows/form.html",
                stores=stores,
                company_items=company_items,
                item_conditions=ITEM_CONDITIONS,
                form_data=request.form,
                items=items,
                today=today,
                default_target=default_target,
            ), 400

    return render_template(
        "borrows/form.html",
        stores=stores,
        company_items=company_items,
        item_conditions=ITEM_CONDITIONS,
        form_data={
            "borrow_date": today,
            "target_return_date": default_target,
            "borrower_store_id": g.user.get("store_id") or "",
        },
        items=[],
        today=today,
        default_target=default_target,
    )


@bp.route("/<int:borrow_id>")
@login_required
def detail(borrow_id: int):
    data = get_borrow_detail(borrow_id, g.user)
    if not data:
        abort(404)
    return render_template(
        "borrows/detail.html",
        data=data,
        item_conditions=ITEM_CONDITIONS,
        today=today_str(),
    )


@bp.route("/<int:borrow_id>/approve", methods=["POST"])
@login_required
def approve(borrow_id: int):
    try:
        approve_borrow_request(borrow_id, g.user)
        flash("Permintaan peminjaman barang berhasil disetujui.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("borrows.detail", borrow_id=borrow_id))


@bp.route("/<int:borrow_id>/reject", methods=["POST"])
@login_required
def reject(borrow_id: int):
    try:
        reject_borrow_request(borrow_id, request.form.get("rejected_reason", ""), g.user)
        flash("Permintaan peminjaman barang telah ditolak.", "warning")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("borrows.detail", borrow_id=borrow_id))


@bp.route("/<int:borrow_id>/handover", methods=["POST"])
@login_required
def handover(borrow_id: int):
    att = request.files.get("attachment")
    try:
        handover_borrow_items(borrow_id, request.form.get("handover_notes", ""), att, g.user)
        flash("Serah terima barang dicatat. Status berubah menjadi Sedang Dipinjam.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("borrows.detail", borrow_id=borrow_id))


@bp.route("/<int:borrow_id>/return", methods=["POST"])
@login_required
def return_items(borrow_id: int):
    bi_ids = request.form.getlist("borrow_item_id[]")
    qtys = request.form.getlist("quantity_returned[]")
    conds = request.form.getlist("condition_status[]")
    notes_list = request.form.getlist("line_notes[]")
    lines = [
        {
            "borrow_item_id": bi_ids[i] if i < len(bi_ids) else "",
            "quantity_returned": qtys[i] if i < len(qtys) else "",
            "condition_status": conds[i] if i < len(conds) else "baik",
            "notes": notes_list[i] if i < len(notes_list) else "",
        }
        for i in range(max(len(bi_ids), len(qtys), 0) if (bi_ids or qtys) else 0)
    ]
    att = request.files.get("attachment")
    try:
        _, ret_no, new_label = record_item_return(
            borrow_id,
            request.form.get("return_date", today_str()),
            request.form.get("notes", ""),
            lines,
            att,
            g.user,
        )
        flash(f"Pengembalian {ret_no} berhasil dicatat. Status peminjaman: {new_label}.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("borrows.detail", borrow_id=borrow_id))


@bp.route("/<int:borrow_id>/resolve", methods=["POST"])
@login_required
def resolve(borrow_id: int):
    try:
        new_status = approve_special_resolution(
            borrow_id,
            request.form.get("resolution_type", "ganti_rugi"),
            request.form.get("resolution_notes", ""),
            g.user,
        )
        if new_status == "selesai":
            flash("Kedua pihak telah menyetujui penyelesaian khusus. Status peminjaman: Selesai.", "success")
        else:
            flash("Persetujuan penyelesaian khusus dicatat. Menunggu persetujuan pihak lain.", "info")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("borrows.detail", borrow_id=borrow_id))
