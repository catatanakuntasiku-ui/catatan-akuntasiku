from flask import Blueprint, current_app, g, render_template, request, send_file
from app.database.connection import get_db, is_demo_mode, today_str
from app.decorators import login_required, resolve_scoped_store_id
from app.services.excel_template_service import export_rekap_excel
from app.services.report_service import REPORT_TITLES, build_report, export_report_excel, export_report_pdf
from app.services.store_service import list_stores
from app.utils import DEBTOR_CATEGORIES, RECEIVABLE_TYPES, log_activity

bp = Blueprint("reports", __name__, url_prefix="/reports")


def _extract_filters():
    is_owner = g.user["role"] == "owner"
    report_type = request.args.get("type", "all").strip()
    scoped_store_id = resolve_scoped_store_id(request.args.get("store_id"))
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()
    category = request.args.get("category", "").strip()
    receivable_type = request.args.get("receivable_type", "").strip()
    status_filter = request.args.get("status", "").strip()
    search = request.args.get("search", "").strip()

    parts = []
    if scoped_store_id:
        parts.append(f"Toko ID #{scoped_store_id}")
    elif is_owner:
        parts.append("Gabungan 4 Toko")
    if date_from or date_to:
        parts.append(f"Periode {date_from or '...'} s/d {date_to or '...'}")
    if category:
        parts.append(f"Kategori: {DEBTOR_CATEGORIES.get(category, category)}")
    if status_filter:
        parts.append(f"Status: {status_filter}")
    filter_desc = ", ".join(parts)
    return is_owner, report_type, scoped_store_id, date_from, date_to, category, receivable_type, status_filter, search, filter_desc


@bp.route("")
@login_required
def index():
    is_owner, report_type, scoped_store_id, date_from, date_to, category, receivable_type, status_filter, search, _ = _extract_filters()
    report_data = build_report(
        report_type=report_type,
        scoped_store_id=scoped_store_id,
        date_from=date_from,
        date_to=date_to,
        category=category,
        receivable_type=receivable_type,
        status_filter=status_filter,
        search=search,
        is_owner=is_owner,
    )
    stores = list_stores(active_only=False) if is_owner else []
    return render_template(
        "reports/index.html",
        report=report_data,
        report_titles=REPORT_TITLES,
        stores=stores,
        categories=DEBTOR_CATEGORIES,
        receivable_types=RECEIVABLE_TYPES,
        report_type=report_type,
        selected_store_id=scoped_store_id,
        date_from=date_from,
        date_to=date_to,
        category=category,
        receivable_type=receivable_type,
        status_filter=status_filter,
        search=search,
        today=today_str(),
    )


def _export_brand_name(scoped_store_id: int | None) -> str:
    if scoped_store_id:
        for st in list_stores(active_only=False):
            if int(st["id"]) == int(scoped_store_id):
                return st["name"]
    return current_app.config["COMPANY_NAME"]


@bp.route("/export/rekap-excel")
@login_required
def export_workbook():
    is_owner = g.user["role"] == "owner"
    scoped_store_id = resolve_scoped_store_id(request.args.get("store_id"))
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()

    scope_label = "Gabungan 4 Perusahaan" if (is_owner and not scoped_store_id) else "Perusahaan Terpilih"
    if scoped_store_id:
        for st in list_stores(active_only=False):
            if int(st["id"]) == int(scoped_store_id):
                scope_label = f"{st['store_code']} — {st['name']}"
                break

    mode_label = "DEMO" if is_demo_mode() else "OPERASIONAL"
    stream = export_rekap_excel(
        company_name=_export_brand_name(scoped_store_id),
        scoped_store_id=scoped_store_id,
        mode_label=mode_label,
        scope_label=scope_label,
        date_from=date_from,
        date_to=date_to,
    )
    fname = f"rekap_hutang_piutang_{today_str()}.xlsx"
    db = get_db()
    db.begin_immediate()
    try:
        log_activity(
            action="EXPORT_REKAP_EXCEL",
            entity_type="report",
            store_id=scoped_store_id,
            description=f"Mengunduh rekap Excel bisnis: {fname} ({scope_label})",
            db=db,
        )
        db.commit()
    except Exception:
        db.rollback()

    return send_file(
        stream,
        as_attachment=True,
        download_name=fname,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@bp.route("/export/excel")
@login_required
def export_excel():
    is_owner, report_type, scoped_store_id, date_from, date_to, category, receivable_type, status_filter, search, filter_desc = _extract_filters()
    report_data = build_report(
        report_type=report_type,
        scoped_store_id=scoped_store_id,
        date_from=date_from,
        date_to=date_to,
        category=category,
        receivable_type=receivable_type,
        status_filter=status_filter,
        search=search,
        is_owner=is_owner,
    )
    stream = export_report_excel(report_data, _export_brand_name(scoped_store_id), filter_desc)
    return send_file(
        stream,
        as_attachment=True,
        download_name=f"laporan_{report_type}_{today_str()}.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@bp.route("/export/pdf")
@login_required
def export_pdf():
    is_owner, report_type, scoped_store_id, date_from, date_to, category, receivable_type, status_filter, search, filter_desc = _extract_filters()
    report_data = build_report(
        report_type=report_type,
        scoped_store_id=scoped_store_id,
        date_from=date_from,
        date_to=date_to,
        category=category,
        receivable_type=receivable_type,
        status_filter=status_filter,
        search=search,
        is_owner=is_owner,
    )
    stream = export_report_pdf(report_data, _export_brand_name(scoped_store_id), filter_desc)
    return send_file(
        stream,
        as_attachment=True,
        download_name=f"laporan_{report_type}_{today_str()}.pdf",
        mimetype="application/pdf",
    )
