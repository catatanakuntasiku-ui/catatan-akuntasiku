from datetime import datetime, timedelta
from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from app.database.connection import today_str
from app.decorators import login_required, resolve_scoped_store_id
from app.services.debtor_service import list_debtors
from app.services.receivable_service import (
    cancel_receivable,
    create_receivable,
    get_receivable_detail,
    list_receivables,
    update_receivable,
)
from app.services.store_service import list_stores
from app.utils import DEBTOR_CATEGORIES, ENTRY_TYPES, PAYMENT_METHODS, RECEIVABLE_TYPES, SOURCE_TYPES, paginate_list

bp = Blueprint("receivables", __name__, url_prefix="/receivables")


def _extract_items_from_form(form) -> list[dict]:
    names = form.getlist("item_name[]")
    qtys = form.getlist("quantity[]")
    prices = form.getlist("unit_price[]")
    items = []
    max_len = max(len(names), len(qtys), len(prices)) if (names or qtys or prices) else 0
    for idx in range(max_len):
        items.append(
            {
                "item_name": names[idx] if idx < len(names) else "",
                "quantity": qtys[idx] if idx < len(qtys) else "",
                "unit_price": prices[idx] if idx < len(prices) else "",
            }
        )
    return items


@bp.route("")
@login_required
def index():
    scoped_store_id = resolve_scoped_store_id(request.args.get("store_id"))
    search = request.args.get("search", "").strip()
    receivable_type = request.args.get("type", "").strip()
    entry_type = request.args.get("entry_type", "").strip()
    source_type = request.args.get("source_type", "").strip()
    status_filter = request.args.get("status", "").strip()
    category = request.args.get("category", "").strip()
    debtor_id_raw = request.args.get("debtor_id", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()
    debtor_id = int(debtor_id_raw) if debtor_id_raw.isdigit() else None

    receivables = list_receivables(
        scoped_store_id=scoped_store_id,
        search=search,
        receivable_type=receivable_type,
        status_filter=status_filter,
        debtor_id=debtor_id,
        category=category,
        date_from=date_from,
        date_to=date_to,
        include_cancelled=True,
        entry_type=entry_type,
        source_type=source_type,
    )
    receivables, pagination = paginate_list(receivables, request.args.get("page"), per_page=20)
    debtors = list_debtors(scoped_store_id=scoped_store_id)
    stores = list_stores() if g.user["role"] == "owner" else []
    return render_template(
        "receivables/index.html",
        receivables=receivables,
        pagination=pagination,
        debtors=debtors,
        stores=stores,
        selected_store_id=scoped_store_id,
        receivable_types=RECEIVABLE_TYPES,
        entry_types=ENTRY_TYPES,
        source_types=SOURCE_TYPES,
        categories=DEBTOR_CATEGORIES,
        search=search,
        receivable_type=receivable_type,
        entry_type=entry_type,
        source_type=source_type,
        status_filter=status_filter,
        category=category,
        debtor_id=debtor_id,
        date_from=date_from,
        date_to=date_to,
    )


def _handle_create(fixed_type=None, fixed_entry_type=None):
    scoped_store_id = resolve_scoped_store_id(request.args.get("store_id"))
    debtors = list_debtors(scoped_store_id=scoped_store_id, active_only=True)
    stores = list_stores(active_only=True) if g.user["role"] == "owner" else []
    all_stores = list_stores(active_only=True)
    today = today_str()
    default_due = (datetime.strptime(today, "%Y-%m-%d").date() + timedelta(days=30)).strftime("%Y-%m-%d")

    entry_type = request.form.get("entry_type") or request.args.get("entry_type") or fixed_entry_type or "piutang"
    if entry_type not in ENTRY_TYPES:
        entry_type = "piutang"

    raw_source = request.form.get("source_type") or request.args.get("source_type") or request.form.get("receivable_type") or request.args.get("type") or fixed_type or ("pembelian_barang" if entry_type == "hutang" else "penjualan_barang")
    if raw_source not in SOURCE_TYPES:
        raw_source = "pembelian_barang" if entry_type == "hutang" else "penjualan_barang"
    rec_type = "penjualan_barang" if raw_source in ("penjualan_barang", "pembelian_barang") else "pinjaman_uang"

    if request.method == "POST":
        items = _extract_items_from_form(request.form)
        attachment = request.files.get("attachment")
        try:
            rec_id = create_receivable(request.form, items, attachment, g.user)
            label = "Hutang" if entry_type == "hutang" else "Piutang"
            session["play_sound"] = "receivable"
            flash(f"Transaksi {label} berhasil dicatat.", "success")
            return redirect(url_for("receivables.detail", receivable_id=rec_id))
        except ValueError as err:
            flash(str(err), "danger")
            return render_template(
                "receivables/form.html",
                mode="create",
                rec_type=rec_type,
                entry_type=entry_type,
                source_type=raw_source,
                entry_types=ENTRY_TYPES,
                source_types=SOURCE_TYPES,
                debtors=debtors,
                stores=stores,
                all_stores=all_stores,
                payment_methods=PAYMENT_METHODS,
                form_data=request.form,
                items=items,
                today=today,
                default_due=default_due,
                receivable=None,
            ), 400

    preselected_debtor = request.args.get("debtor_id", "")
    return render_template(
        "receivables/form.html",
        mode="create",
        rec_type=rec_type,
        entry_type=entry_type,
        source_type=raw_source,
        entry_types=ENTRY_TYPES,
        source_types=SOURCE_TYPES,
        debtors=debtors,
        stores=stores,
        all_stores=all_stores,
        payment_methods=PAYMENT_METHODS,
        form_data={
            "debtor_id": preselected_debtor,
            "store_id": g.user.get("store_id") or "",
            "entry_type": entry_type,
            "source_type": raw_source,
            "receivable_type": rec_type,
            "transaction_date": today,
            "due_date": default_due,
            "discount_amount": "0",
            "down_payment": "0",
        },
        items=[],
        today=today,
        default_due=default_due,
        receivable=None,
    )


@bp.route("/new", methods=["GET", "POST"])
@login_required
def create():
    return _handle_create()


@bp.route("/payables/new", methods=["GET", "POST"])
@login_required
def create_payable():
    return _handle_create(fixed_type="pembelian_barang", fixed_entry_type="hutang")


@bp.route("/loans/new", methods=["GET", "POST"])
@login_required
def create_loan():
    return _handle_create("pinjaman_uang", fixed_entry_type="piutang")


@bp.route("/sales/new", methods=["GET", "POST"])
@login_required
def create_sale():
    return _handle_create("penjualan_barang", fixed_entry_type="piutang")


@bp.route("/<int:receivable_id>")
@login_required
def detail(receivable_id: int):
    data = get_receivable_detail(receivable_id, g.user)
    if not data:
        abort(404)
    return render_template(
        "receivables/detail.html",
        data=data,
        payment_methods=PAYMENT_METHODS,
        today=today_str(),
    )


@bp.route("/<int:receivable_id>/edit", methods=["GET", "POST"])
@login_required
def edit(receivable_id: int):
    data = get_receivable_detail(receivable_id, g.user)
    if not data:
        abort(404)
    if g.user["role"] == "manajemen":
        abort(403)
    receivable = data["receivable"]
    if receivable["is_cancelled"] == 1:
        flash("Transaksi yang dibatalkan tidak dapat diubah.", "warning")
        return redirect(url_for("receivables.detail", receivable_id=receivable_id))

    debtors = list_debtors(scoped_store_id=receivable["store_id"], active_only=False)
    stores = list_stores(active_only=False) if g.user["role"] == "owner" else []
    all_stores = list_stores(active_only=False)

    if request.method == "POST":
        items = _extract_items_from_form(request.form)
        attachment = request.files.get("attachment")
        try:
            update_receivable(receivable_id, request.form, items, attachment, g.user)
            flash("Transaksi berhasil diperbarui dan dicatat di log aktivitas.", "success")
            return redirect(url_for("receivables.detail", receivable_id=receivable_id))
        except ValueError as err:
            flash(str(err), "danger")
            return render_template(
                "receivables/form.html",
                mode="edit",
                rec_type=receivable["receivable_type"],
                entry_type=receivable.get("entry_type", "piutang"),
                source_type=receivable.get("source_type", receivable["receivable_type"]),
                entry_types=ENTRY_TYPES,
                source_types=SOURCE_TYPES,
                debtors=debtors,
                stores=stores,
                all_stores=all_stores,
                payment_methods=PAYMENT_METHODS,
                form_data=request.form,
                items=items,
                today=today_str(),
                default_due=receivable["due_date"],
                receivable=receivable,
            ), 400

    return render_template(
        "receivables/form.html",
        mode="edit",
        rec_type=receivable["receivable_type"],
        entry_type=receivable.get("entry_type", "piutang"),
        source_type=receivable.get("source_type", receivable["receivable_type"]),
        entry_types=ENTRY_TYPES,
        source_types=SOURCE_TYPES,
        debtors=debtors,
        stores=stores,
        all_stores=all_stores,
        payment_methods=PAYMENT_METHODS,
        form_data=receivable,
        items=data["details"],
        today=today_str(),
        default_due=receivable["due_date"],
        receivable=receivable,
    )


@bp.route("/<int:receivable_id>/cancel", methods=["POST"])
@login_required
def cancel(receivable_id: int):
    reason = request.form.get("cancelled_reason", "")
    try:
        cancel_receivable(receivable_id, reason, g.user)
        flash("Transaksi piutang berhasil dibatalkan. Riwayat pembayaran tetap dipertahankan untuk audit.", "warning")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("receivables.detail", receivable_id=receivable_id))


@bp.route("/<int:receivable_id>/print")
@login_required
def print_view(receivable_id: int):
    data = get_receivable_detail(receivable_id, g.user)
    if not data:
        abort(404)
    return render_template("receivables/print.html", data=data, today=today_str())
