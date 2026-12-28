from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from app.decorators import login_required, resolve_scoped_store_id
from app.services.correction_service import (
    decide_correction_request,
    get_correction_detail,
    list_correction_requests,
    submit_correction_request,
)
from app.services.store_service import list_stores
from app.utils import CORRECTION_STATUS_META

bp = Blueprint("corrections", __name__, url_prefix="/corrections")


@bp.route("")
@login_required
def index():
    scoped_store_id = resolve_scoped_store_id(request.args.get("store_id"))
    status_filter = request.args.get("status", "").strip()
    scope_filter = request.args.get("scope", "").strip()
    search = request.args.get("search", "").strip()

    requests_list = list_correction_requests(
        scoped_store_id=scoped_store_id,
        status_filter=status_filter,
        scope_filter=scope_filter,
        search=search,
    )
    stores = list_stores(active_only=False) if g.user["role"] == "owner" else []
    return render_template(
        "corrections/index.html",
        requests_list=requests_list,
        stores=stores,
        status_meta=CORRECTION_STATUS_META,
        selected_store_id=scoped_store_id,
        status_filter=status_filter,
        scope_filter=scope_filter,
        search=search,
    )


@bp.route("/submit", methods=["POST"])
@login_required
def submit():
    redirect_fallback = request.form.get("redirect_url") or url_for("corrections.index")
    if not redirect_fallback.startswith("/") or redirect_fallback.startswith("//"):
        redirect_fallback = url_for("corrections.index")
    try:
        corr_id = submit_correction_request(request.form, g.user)
        flash("Pengajuan koreksi berhasil dikirim dan menunggu persetujuan pihak berwenang.", "success")
        return redirect(url_for("corrections.detail", correction_id=corr_id))
    except ValueError as err:
        flash(str(err), "danger")
        return redirect(redirect_fallback)


@bp.route("/<int:correction_id>")
@login_required
def detail(correction_id: int):
    data = get_correction_detail(correction_id, g.user)
    if not data:
        abort(404)
    return render_template("corrections/detail.html", data=data)


@bp.route("/<int:correction_id>/decide", methods=["POST"])
@login_required
def decide(correction_id: int):
    decision = request.form.get("decision", "")
    notes = request.form.get("notes", "")
    try:
        new_status = decide_correction_request(correction_id, decision, notes, g.user)
        if new_status == "applied":
            flash("Persetujuan lengkap. Perubahan koreksi telah diterapkan secara aman.", "success")
        elif new_status == "rejected":
            flash("Pengajuan koreksi ditolak. Data transaksi asli tidak diubah.", "warning")
        else:
            flash("Persetujuan Anda tercatat. Menunggu persetujuan Admin perusahaan lainnya.", "info")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("corrections.detail", correction_id=correction_id))
