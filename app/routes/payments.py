import os
from io import BytesIO
from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file, send_from_directory, session, url_for
from app.database.connection import get_db, today_str
from app.decorators import login_required, resolve_scoped_store_id
from app.services.debtor_service import list_debtors
from app.services.payment_service import (
    create_payment,
    get_payment_receipt,
    list_open_receivables,
    list_payments,
    void_payment_correction,
)
from app.services.store_service import list_stores
from app.utils import (
    PAYMENT_METHODS,
    download_bytes_from_supabase,
    paginate_list,
    supabase_storage_enabled,
)

bp = Blueprint("payments", __name__, url_prefix="/payments")


@bp.route("")
@login_required
def index():
    return redirect(url_for("payments.create"))


@bp.route("/new", methods=["GET", "POST"])
@login_required
def create():
    scoped_store_id = resolve_scoped_store_id(request.args.get("store_id"))
    open_receivables = list_open_receivables(scoped_store_id=scoped_store_id)
    today = today_str()

    if request.method == "POST":
        receivable_id = request.form.get("receivable_id")
        method = request.form.get("payment_method", "tunai")
        payment_date = request.form.get("payment_date", today)
        amount = request.form.get("amount", "")
        notes = request.form.get("notes", "")
        redirect_to = request.form.get("redirect_to", "")
        attachment = request.files.get("attachment")

        try:
            payment_id, payment_no, after_metrics = create_payment(
                receivable_id, method, payment_date, amount, notes, attachment, g.user
            )
            session["play_sound"] = "payment"
            flash(
                f"Pembayaran {payment_no} berhasil dicatat! Status piutang: {after_metrics['status']}.",
                "success",
            )
            if redirect_to == "receivable" and receivable_id and receivable_id.isdigit():
                return redirect(url_for("receivables.detail", receivable_id=int(receivable_id)))
            return redirect(url_for("payments.receipt", payment_id=payment_id))
        except ValueError as err:
            flash(str(err), "danger")
            if redirect_to == "receivable" and receivable_id and receivable_id.isdigit():
                return redirect(url_for("receivables.detail", receivable_id=int(receivable_id)))
            return render_template(
                "payments/create.html",
                open_receivables=open_receivables,
                payment_methods=PAYMENT_METHODS,
                selected_receivable_id=int(receivable_id) if receivable_id and receivable_id.isdigit() else None,
                form_data=request.form,
                today=today,
            ), 400

    preselect_raw = request.args.get("receivable_id", "")
    selected_id = int(preselect_raw) if preselect_raw.isdigit() else None
    return render_template(
        "payments/create.html",
        open_receivables=open_receivables,
        payment_methods=PAYMENT_METHODS,
        selected_receivable_id=selected_id,
        form_data={"payment_date": today},
        today=today,
    )


@bp.route("/history")
@login_required
def history():
    scoped_store_id = resolve_scoped_store_id(request.args.get("store_id"))
    search = request.args.get("search", "").strip()
    payment_method = request.args.get("method", "").strip()
    debtor_id_raw = request.args.get("debtor_id", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()
    debtor_id = int(debtor_id_raw) if debtor_id_raw.isdigit() else None

    payments = list_payments(
        scoped_store_id=scoped_store_id,
        search=search,
        payment_method=payment_method,
        debtor_id=debtor_id,
        date_from=date_from,
        date_to=date_to,
    )
    total_nominal = sum(int(p["amount"]) for p in payments if p["is_voided"] == 0)
    payments, pagination = paginate_list(payments, request.args.get("page"), per_page=20)
    return render_template(
        "payments/history.html",
        payments=payments,
        pagination=pagination,
        total_nominal=total_nominal,
        payment_methods=PAYMENT_METHODS,
        debtors=list_debtors(scoped_store_id=scoped_store_id),
        stores=list_stores() if g.user["role"] == "owner" else [],
        selected_store_id=scoped_store_id,
        search=search,
        payment_method=payment_method,
        debtor_id=debtor_id,
        date_from=date_from,
        date_to=date_to,
    )


@bp.route("/<int:payment_id>/void", methods=["POST"])
@login_required
def void_payment(payment_id: int):
    reason = request.form.get("void_reason", "")
    try:
        rec_id = void_payment_correction(payment_id, reason, g.user)
        flash("Koreksi pembayaran berhasil dicatat dan saldo piutang diperbarui otomatis.", "warning")
        return redirect(url_for("receivables.detail", receivable_id=rec_id))
    except ValueError as err:
        flash(str(err), "danger")
        return redirect(url_for("payments.history"))


@bp.route("/<int:payment_id>/receipt")
@login_required
def receipt(payment_id: int):
    item = get_payment_receipt(payment_id, g.user)
    if not item:
        abort(404)
    return render_template("payments/receipt.html", payment=item)


@bp.route("/attachments/<path:subpath>")
@login_required
def download_attachment(subpath: str):
    """Mengunduh file bukti secara aman dengan pengecekan kepemilikan toko."""
    clean = subpath.replace("\\", "/").lstrip("/")
    if ".." in clean or "/" not in clean:
        abort(404)
    folder, filename = clean.split("/", 1)
    if folder not in ("receivables", "payments", "inter_store", "borrows", "returns"):
        abort(404)

    db = get_db()
    if g.user["role"] == "manajemen":
        my_sid = int(g.user["store_id"])
        if folder == "receivables":
            row = db.execute("SELECT store_id FROM receivables WHERE attachment_path = ?", (clean,)).fetchone()
            if not row or int(row["store_id"]) != my_sid:
                abort(403)
        elif folder == "payments":
            row = db.execute("SELECT store_id FROM payments WHERE attachment_path = ?", (clean,)).fetchone()
            if not row or int(row["store_id"]) != my_sid:
                abort(403)
        elif folder == "inter_store":
            row = db.execute(
                """
                SELECT t.source_store_id, t.destination_store_id
                FROM inter_store_settlements s
                JOIN inter_store_transactions t ON t.id = s.inter_store_transaction_id
                WHERE s.attachment_path = ?
                """,
                (clean,),
            ).fetchone()
            if not row or (int(row["source_store_id"]) != my_sid and int(row["destination_store_id"]) != my_sid):
                abort(403)
        elif folder == "borrows":
            row = db.execute(
                "SELECT owner_store_id, borrower_store_id FROM borrow_requests WHERE handover_attachment_path = ?",
                (clean,),
            ).fetchone()
            if not row or (int(row["owner_store_id"]) != my_sid and int(row["borrower_store_id"]) != my_sid):
                abort(403)
        elif folder == "returns":
            row = db.execute(
                """
                SELECT b.owner_store_id, b.borrower_store_id
                FROM item_returns ir
                JOIN borrow_requests b ON b.id = ir.borrow_request_id
                WHERE ir.attachment_path = ?
                """,
                (clean,),
            ).fetchone()
            if not row or (int(row["owner_store_id"]) != my_sid and int(row["borrower_store_id"]) != my_sid):
                abort(403)

    if supabase_storage_enabled():
        fetched = download_bytes_from_supabase(clean)
        if fetched is None:
            abort(404)
        blob, ctype = fetched
        return send_file(BytesIO(blob), mimetype=ctype, download_name=filename)

    target_dir = os.path.join(current_app.config["UPLOAD_FOLDER"], folder)
    return send_from_directory(target_dir, filename)
