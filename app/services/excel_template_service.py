from datetime import date, datetime
from io import BytesIO
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.drawing.line import LineProperties
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.database.connection import today_str
from app.services.borrow_service import list_borrow_requests
from app.services.inter_store_service import list_inter_store_transactions
from app.services.payment_service import list_payments
from app.services.receivable_service import list_receivables
from app.services.store_service import list_stores
from app.utils import ENTRY_TYPES, format_date_id

# ==============================================================================
# Palet warna & gaya template Excel (tema eksekutif Citra Persada Group)
# ==============================================================================
FONT_NAME = "Calibri"

NAVY = "0F294A"
NAVY_MID = "1D4E89"
BLUE_ACCENT = "2563EB"
WHITE = "FFFFFF"
SLATE_900 = "0F172A"
SLATE_700 = "334155"
SLATE_500 = "64748B"
BORDER_COLOR = "CBD5E1"
BORDER_SOFT = "E2E8F0"
ZEBRA_BG = "F8FAFC"
TOTAL_BG = "E8F1FC"
META_BG = "F1F5F9"

MONEY_FMT = '"Rp "#,##0;-"Rp "#,##0;"Rp "0'
INT_FMT = '#,##0'
DATE_FMT = 'dd mmm yyyy'

# Fill objects
FILL_NAVY = PatternFill("solid", fgColor=NAVY)
FILL_ACCENT = PatternFill("solid", fgColor=BLUE_ACCENT)
FILL_WHITE = PatternFill("solid", fgColor=WHITE)
FILL_ZEBRA = PatternFill("solid", fgColor=ZEBRA_BG)
FILL_TOTAL = PatternFill("solid", fgColor=TOTAL_BG)
FILL_META = PatternFill("solid", fgColor=META_BG)

# Borders
_thin_soft = Side(style="thin", color=BORDER_SOFT)
_thin_med = Side(style="thin", color=BORDER_COLOR)
_med_navy = Side(style="medium", color=NAVY)
_double_navy = Side(style="double", color=NAVY)

BORDER_DATA = Border(left=_thin_soft, right=_thin_soft, top=_thin_soft, bottom=_thin_soft)
BORDER_HEADER = Border(left=_thin_soft, right=_thin_soft, top=_med_navy, bottom=_med_navy)
BORDER_TOTAL = Border(left=_thin_soft, right=_thin_soft, top=_med_navy, bottom=_double_navy)
BORDER_CARD = Border(left=_thin_med, right=_thin_med, top=_thin_med, bottom=_thin_med)

# Status color palette (fill_hex, text_hex)
STATUS_COLORS = {
    "LUNAS": ("DCFCE7", "166534"),
    "SELESAI": ("DCFCE7", "166534"),
    "SAH": ("DCFCE7", "166534"),
    "AMAN": ("DCFCE7", "166534"),
    "BELUM LUNAS": ("FEF3C7", "92400E"),
    "MENUNGGU PERSETUJUAN": ("FEF3C7", "92400E"),
    "MENUNGGU": ("FEF3C7", "92400E"),
    "CICILAN": ("DBEAFE", "1E40AF"),
    "SEBAGIAN": ("DBEAFE", "1E40AF"),
    "DISETUJUI": ("DBEAFE", "1E40AF"),
    "SEDANG DIPINJAM": ("DBEAFE", "1E40AF"),
    "PENGEMBALIAN SEBAGIAN": ("DBEAFE", "1E40AF"),
    "JATUH TEMPO": ("FEE2E2", "991B1B"),
    "TERLAMBAT": ("FEE2E2", "991B1B"),
    "BERMASALAH": ("FEE2E2", "991B1B"),
    "DITOLAK": ("FEE2E2", "991B1B"),
    "DIBATALKAN": ("FEE2E2", "991B1B"),
    "DIBATALKAN/VOID": ("FEE2E2", "991B1B"),
}

KPI_THEMES = {
    "blue": ("EFF6FF", "93C5FD", "1E40AF"),
    "green": ("ECFDF5", "6EE7B7", "065F46"),
    "amber": ("FFFBEB", "FCD34D", "92400E"),
    "red": ("FEF2F2", "FCA5A5", "991B1B"),
    "slate": ("F1F5F9", "CBD5E1", "1E293B"),
}


def _parse_date_excel(val) -> date | str:
    if not val:
        return ""
    s = str(val)[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return str(val)


def _setup_print(ws, landscape_mode: bool = True, header_row: int | None = None, footer_left: str = ""):
    ws.views.sheetView[0].showGridLines = False
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE if landscape_mode else ws.ORIENTATION_PORTRAIT
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_margins.left = 0.35
    ws.page_margins.right = 0.35
    ws.page_margins.top = 0.45
    ws.page_margins.bottom = 0.45
    ws.page_margins.header = 0.2
    ws.page_margins.footer = 0.2
    if header_row:
        ws.print_title_rows = f"1:{header_row}"
    ws.oddFooter.left.text = footer_left or "catatan_akuntasiku — Rekap Hutang, Piutang & Peminjaman Barang"
    ws.oddFooter.right.text = "Halaman &P dari &N"


def _draw_banner(ws, total_cols: int, title: str, subtitle: str, meta_text: str):
    """Menggambar banner header eksekutif + garis aksen biru + baris metadata."""
    last_col = get_column_letter(max(1, total_cols))
    # Row 1: Judul Utama Navy
    ws.merge_cells(f"A1:{last_col}1")
    c1 = ws["A1"]
    c1.value = title
    c1.font = Font(name=FONT_NAME, size=15, bold=True, color=WHITE)
    c1.fill = FILL_NAVY
    c1.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 34
    for col in range(1, total_cols + 1):
        ws.cell(row=1, column=col).fill = FILL_NAVY

    # Row 2: Subjudul
    ws.merge_cells(f"A2:{last_col}2")
    c2 = ws["A2"]
    c2.value = subtitle
    c2.font = Font(name=FONT_NAME, size=10, italic=True, color="DBEAFE")
    c2.fill = PatternFill("solid", fgColor=NAVY_MID)
    c2.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[2].height = 20
    for col in range(1, total_cols + 1):
        ws.cell(row=2, column=col).fill = PatternFill("solid", fgColor=NAVY_MID)

    # Row 3: Strip aksen biru tipis
    ws.row_dimensions[3].height = 4
    for col in range(1, total_cols + 1):
        ws.cell(row=3, column=col).fill = FILL_ACCENT

    # Row 4: Info meta (cakupan, tanggal cetak)
    ws.merge_cells(f"A4:{last_col}4")
    c4 = ws["A4"]
    c4.value = meta_text
    c4.font = Font(name=FONT_NAME, size=9, color=SLATE_700)
    c4.fill = FILL_META
    c4.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[4].height = 20
    for col in range(1, total_cols + 1):
        cell = ws.cell(row=4, column=col)
        cell.fill = FILL_META
        cell.border = Border(bottom=_thin_med)

    ws.row_dimensions[5].height = 8


def _style_status_cell(cell, text_val: str):
    key = str(text_val or "").strip().upper()
    colors = STATUS_COLORS.get(key)
    if colors:
        bg, fg = colors
        cell.fill = PatternFill("solid", fgColor=bg)
        cell.font = Font(name=FONT_NAME, size=9.5, bold=True, color=fg)
    else:
        cell.font = Font(name=FONT_NAME, size=9.5, bold=True, color=SLATE_700)
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _draw_kpi_card(ws, start_row: int, start_col: int, end_col: int, label: str, value, num_format: str | None = MONEY_FMT, theme: str = "blue"):
    bg, border_hex, text_hex = KPI_THEMES.get(theme, KPI_THEMES["blue"])
    top_accent = Side(style="medium", color=text_hex)
    side_thin = Side(style="thin", color=border_hex)
    fill = PatternFill("solid", fgColor=bg)

    c_lbl_l = get_column_letter(start_col)
    c_lbl_r = get_column_letter(end_col)
    ws.merge_cells(f"{c_lbl_l}{start_row}:{c_lbl_r}{start_row}")
    ws.merge_cells(f"{c_lbl_l}{start_row + 1}:{c_lbl_r}{start_row + 1}")

    lbl_cell = ws.cell(row=start_row, column=start_col, value=label.upper())
    lbl_cell.font = Font(name=FONT_NAME, size=8.5, bold=True, color=SLATE_500)
    lbl_cell.alignment = Alignment(horizontal="left", vertical="bottom", indent=1)

    val_cell = ws.cell(row=start_row + 1, column=start_col, value=value)
    val_cell.font = Font(name=FONT_NAME, size=13, bold=True, color=text_hex)
    val_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    if num_format:
        val_cell.number_format = num_format

    for c in range(start_col, end_col + 1):
        t_cell = ws.cell(row=start_row, column=c)
        b_cell = ws.cell(row=start_row + 1, column=c)
        t_cell.fill = fill
        b_cell.fill = fill
        t_cell.border = Border(
            top=top_accent,
            left=side_thin if c == start_col else None,
            right=side_thin if c == end_col else None,
        )
        b_cell.border = Border(
            bottom=side_thin,
            left=side_thin if c == start_col else None,
            right=side_thin if c == end_col else None,
        )


def _auto_fit_columns(ws, min_widths: dict[int, int] | None = None, max_width: int = 44):
    min_widths = min_widths or {}
    col_count = ws.max_column
    for c_idx in range(1, col_count + 1):
        letter = get_column_letter(c_idx)
        desired = min_widths.get(c_idx, 10)
        for r_idx in range(1, ws.max_row + 1):
            cell = ws.cell(row=r_idx, column=c_idx)
            # Abaikan cell hasil merge horizontal lebar agar tidak menggelembungkan kolom pertama
            if r_idx <= 4:
                continue
            val = cell.value
            if val is None or (isinstance(val, str) and val.startswith("=")):
                continue
            if isinstance(val, (int, float)):
                length = len(f"Rp {val:,.0f}") if (cell.number_format or "").startswith('"Rp"') else len(str(val))
            elif isinstance(val, date):
                length = 12
            else:
                lines = str(val).split("\n")
                length = max(len(line) for line in lines) if lines else 0
            if length + 3 > desired:
                desired = min(max_width, length + 3)
        ws.column_dimensions[letter].width = max(min_widths.get(c_idx, 8), min(max_width, desired))


def _write_table_sheet(
    ws,
    title: str,
    subtitle: str,
    meta_text: str,
    columns: list[dict],
    rows_data: list[list],
    kpi_cards: list[dict] | None = None,
    empty_message: str = "Belum ada data tercatat.",
    footer_left: str = "",
):
    """Helper umum untuk menulis sheet tabel ber-template profesional dengan total SUM otomatis."""
    total_cols = len(columns)
    _draw_banner(ws, total_cols, title, subtitle, meta_text)

    cur_row = 6
    if kpi_cards:
        ws.row_dimensions[cur_row].height = 17
        ws.row_dimensions[cur_row + 1].height = 25
        ws.row_dimensions[cur_row + 2].height = 10
        span = max(2, total_cols // len(kpi_cards))
        col_ptr = 1
        for idx, card in enumerate(kpi_cards):
            end_c = total_cols if idx == len(kpi_cards) - 1 else min(total_cols, col_ptr + span - 1)
            _draw_kpi_card(
                ws, cur_row, col_ptr, end_c,
                card["label"], card["value"], card.get("fmt", MONEY_FMT), card.get("theme", "blue"),
            )
            col_ptr = end_c + 1
            if col_ptr > total_cols:
                break
        cur_row += 3

    header_row = cur_row
    ws.row_dimensions[header_row].height = 28
    for c_idx, col_def in enumerate(columns, start=1):
        cell = ws.cell(row=header_row, column=c_idx, value=col_def["title"])
        cell.font = Font(name=FONT_NAME, size=10, bold=True, color=WHITE)
        cell.fill = FILL_NAVY
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER_HEADER

    data_start = header_row + 1
    if rows_data:
        for r_offset, row_vals in enumerate(rows_data):
            r_idx = data_start + r_offset
            ws.row_dimensions[r_idx].height = 21
            bg_fill = FILL_ZEBRA if r_offset % 2 == 1 else FILL_WHITE
            for c_idx, col_def in enumerate(columns, start=1):
                val = row_vals[c_idx - 1]
                # Izinkan callable formula builder per baris
                if callable(val):
                    val = val(r_idx)
                cell = ws.cell(row=r_idx, column=c_idx, value=val)
                cell.border = BORDER_DATA
                cell.fill = bg_fill
                ctype = col_def.get("type", "text")
                if ctype == "money":
                    cell.number_format = MONEY_FMT
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                    cell.font = Font(name=FONT_NAME, size=10, color=SLATE_900, bold=col_def.get("bold", False))
                elif ctype == "int":
                    cell.number_format = INT_FMT
                    cell.alignment = Alignment(horizontal=col_def.get("align", "center"), vertical="center")
                    cell.font = Font(name=FONT_NAME, size=10, color=SLATE_900, bold=col_def.get("bold", False))
                elif ctype == "date":
                    if isinstance(val, date):
                        cell.number_format = DATE_FMT
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                    cell.font = Font(name=FONT_NAME, size=9.5, color=SLATE_700)
                elif ctype == "status":
                    _style_status_cell(cell, val)
                else:
                    cell.alignment = Alignment(
                        horizontal=col_def.get("align", "left"),
                        vertical="center",
                        wrap_text=col_def.get("wrap", False),
                    )
                    cell.font = Font(name=FONT_NAME, size=9.5, color=SLATE_900, bold=col_def.get("bold", False))

        data_end = data_start + len(rows_data) - 1
        # Baris Total
        tot_row = data_end + 1
        has_sum = any(c.get("sum") or c.get("sum_formula") for c in columns)
        if has_sum:
            ws.row_dimensions[tot_row].height = 24
            # Merge label kolom awal sebelum kolom angka pertama yang dijumlah
            first_sum_idx = next(
                i for i, c in enumerate(columns, start=1) if c.get("sum") or c.get("sum_formula")
            )
            if first_sum_idx > 1:
                ws.merge_cells(f"A{tot_row}:{get_column_letter(first_sum_idx - 1)}{tot_row}")
            lbl = ws.cell(row=tot_row, column=1, value=f"TOTAL ({len(rows_data)} baris)")
            lbl.font = Font(name=FONT_NAME, size=10, bold=True, color=NAVY)
            lbl.alignment = Alignment(horizontal="right", vertical="center", indent=1)
            for c_idx in range(1, total_cols + 1):
                col_def = columns[c_idx - 1]
                cell = ws.cell(row=tot_row, column=c_idx)
                cell.fill = FILL_TOTAL
                cell.border = BORDER_TOTAL
                col_let = get_column_letter(c_idx)
                if col_def.get("sum_formula"):
                    cell.value = col_def["sum_formula"](data_start, data_end, col_let)
                elif col_def.get("sum"):
                    cell.value = f"=SUM({col_let}{data_start}:{col_let}{data_end})"
                if col_def.get("sum") or col_def.get("sum_formula"):
                    cell.font = Font(name=FONT_NAME, size=10, bold=True, color=NAVY)
                    if col_def.get("type") == "money":
                        cell.number_format = MONEY_FMT
                        cell.alignment = Alignment(horizontal="right", vertical="center")
                    else:
                        cell.number_format = INT_FMT
                        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(total_cols)}{data_end}"
        return data_start, data_end, header_row
    else:
        ws.merge_cells(f"A{data_start}:{get_column_letter(total_cols)}{data_start}")
        ec = ws.cell(row=data_start, column=1, value=empty_message)
        ec.font = Font(name=FONT_NAME, size=10, italic=True, color=SLATE_500)
        ec.fill = FILL_WHITE
        ec.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[data_start].height = 30
        for c_idx in range(1, total_cols + 1):
            ws.cell(row=data_start, column=c_idx).border = BORDER_DATA
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(total_cols)}{header_row}"
        return None, None, header_row


def _build_rekap_per_debitur(piutang_rows: list[dict]) -> list[dict]:
    """Mengelompokkan piutang per pihak yang berhutang ke perusahaan (diurutkan dari sisa terbesar)."""
    grouped = {}
    for r in piutang_rows:
        key = (r["store_id"], r["debtor_id"])
        g = grouped.get(key)
        if not g:
            g = {
                "store_name": r["store_name"],
                "debtor_name": r["debtor_name"],
                "category_label": r["category_label"],
                "phone": r.get("debtor_phone") or "-",
                "tx_count": 0,
                "total_amount": 0,
                "total_received": 0,
                "remaining_balance": 0,
                "earliest_due": None,
                "overdue_count": 0,
                "unpaid_count": 0,
            }
            grouped[key] = g
        g["tx_count"] += 1
        g["total_amount"] += int(r["total_amount"])
        g["total_received"] += int(r["total_received"])
        rem = int(r["remaining_balance"])
        g["remaining_balance"] += rem
        if rem > 0:
            g["unpaid_count"] += 1
            if r["status_code"] == "overdue":
                g["overdue_count"] += 1
            due = r["due_date"]
            if g["earliest_due"] is None or (due and due < g["earliest_due"]):
                g["earliest_due"] = due

    items = list(grouped.values())
    items.sort(key=lambda x: (-x["remaining_balance"], -x["total_amount"], x["debtor_name"]))
    for it in items:
        if it["remaining_balance"] <= 0:
            it["status_tagih"] = "LUNAS"
        elif it["overdue_count"] > 0:
            it["status_tagih"] = "JATUH TEMPO"
        elif it["total_received"] > 0:
            it["status_tagih"] = "CICILAN"
        else:
            it["status_tagih"] = "BELUM LUNAS"
    return items


def export_rekap_excel(
    company_name: str,
    scoped_store_id: int | None = None,
    mode_label: str = "OPERASIONAL",
    scope_label: str = "Seluruh Perusahaan",
    date_from: str = "",
    date_to: str = "",
) -> BytesIO:
    """
    Membuat workbook Excel (.xlsx) rekap bisnis ber-template rapi:
    1. Ringkasan (KPI Cards + Per Perusahaan + Status + Prioritas Tagih + Grafik)
    2. Daftar Piutang (data pihak yang berhutang ke kita, lengkap dengan rumus sisa & total)
    3. Rekap Per Debitur (ringkasan total utang per orang/toko, diurutkan dari sisa terbesar)
    4. Daftar Hutang (kewajiban kita kepada pihak lain)
    5. Riwayat Pembayaran
    6. Antarperusahaan
    7. Peminjaman Barang
    """
    today = today_str()
    printed_label = format_date_id(today)
    period_part = f" | Periode: {date_from or '...'} s/d {date_to or '...'}" if (date_from or date_to) else ""
    meta_text = f"Cakupan: {scope_label}{period_part}   |   Tanggal Cetak: {printed_label}   |   Mode: {mode_label}"

    # Ambil data bisnis (hanya transaksi aktif / tidak dibatalkan untuk piutang/hutang)
    piutang_rows = list_receivables(
        scoped_store_id=scoped_store_id,
        date_from=date_from,
        date_to=date_to,
        include_cancelled=False,
        entry_type="piutang",
    )
    # Urutkan: belum lunas & jatuh tempo paling atas, kemudian lunas
    piutang_rows.sort(
        key=lambda r: (
            0 if r["remaining_balance"] > 0 else 1,
            0 if r["status_code"] == "overdue" else 1,
            r["due_date"] or "9999-12-31",
            r["id"],
        )
    )

    hutang_rows = list_receivables(
        scoped_store_id=scoped_store_id,
        date_from=date_from,
        date_to=date_to,
        include_cancelled=False,
        entry_type="hutang",
    )
    hutang_rows.sort(
        key=lambda r: (
            0 if r["remaining_balance"] > 0 else 1,
            0 if r["status_code"] == "overdue" else 1,
            r["due_date"] or "9999-12-31",
            r["id"],
        )
    )

    rekap_debitur = _build_rekap_per_debitur(piutang_rows)
    payments = list_payments(scoped_store_id=scoped_store_id, date_from=date_from, date_to=date_to)
    inter_rows = list_inter_store_transactions(
        scoped_store_id=scoped_store_id, date_from=date_from, date_to=date_to, include_cancelled=False
    )
    borrow_rows = list_borrow_requests(scoped_store_id=scoped_store_id, date_from=date_from, date_to=date_to)
    stores = list_stores(active_only=False)
    if scoped_store_id is not None:
        stores = [s for s in stores if int(s["id"]) == int(scoped_store_id)]

    wb = Workbook()
    ws_ring = wb.active
    ws_ring.title = "Ringkasan"
    ws_piu = wb.create_sheet("Daftar Piutang")
    ws_deb = wb.create_sheet("Rekap Per Debitur")
    ws_htg = wb.create_sheet("Daftar Hutang")
    ws_pay = wb.create_sheet("Riwayat Pembayaran")
    ws_int = wb.create_sheet("Antarperusahaan")
    ws_brw = wb.create_sheet("Peminjaman Barang")

    # ------------------------------------------------------------------
    # SHEET 2: DAFTAR PIUTANG (Yang Berhutang ke Kita)
    # ------------------------------------------------------------------
    piu_cols = [
        {"title": "No", "type": "int", "align": "center"},
        {"title": "No. Transaksi", "type": "text", "align": "center", "bold": True},
        {"title": "Perusahaan", "type": "text"},
        {"title": "Nama yang Berhutang", "type": "text", "bold": True},
        {"title": "Kategori", "type": "text", "align": "center"},
        {"title": "No. Telepon", "type": "text", "align": "center"},
        {"title": "Jenis / Sumber", "type": "text"},
        {"title": "Tgl Transaksi", "type": "date"},
        {"title": "Jatuh Tempo", "type": "date"},
        {"title": "Total Piutang", "type": "money", "sum": True},
        {"title": "Sudah Dibayar", "type": "money", "sum": True},
        {"title": "Sisa Piutang", "type": "money", "bold": True, "sum": True},
        {"title": "Sisa Hari", "type": "int", "align": "center"},
        {"title": "Status", "type": "status"},
        {"title": "Keterangan", "type": "text", "wrap": True},
    ]
    piu_data = []
    for idx, r in enumerate(piutang_rows, start=1):
        rem_formula = lambda row_num: f"=MAX(0,J{row_num}-K{row_num})"
        days_val = "" if r["remaining_balance"] <= 0 else int(r["days_to_due"])
        piu_data.append([
            idx,
            r["transaction_no"],
            r["store_name"],
            r["debtor_name"],
            r["category_label"],
            r.get("debtor_phone") or "-",
            r["source_label"],
            _parse_date_excel(r["transaction_date"]),
            _parse_date_excel(r["due_date"]),
            int(r["total_amount"]),
            int(r["total_received"]),
            rem_formula,
            days_val,
            r["status"],
            r.get("description") or "-",
        ])

    piu_tot = sum(int(r["total_amount"]) for r in piutang_rows)
    piu_paid = sum(int(r["total_received"]) for r in piutang_rows)
    piu_rem = sum(int(r["remaining_balance"]) for r in piutang_rows)
    piu_overdue = sum(1 for r in piutang_rows if r["remaining_balance"] > 0 and r["status_code"] == "overdue")

    piu_data_start_est = 10
    piu_data_end_est = 9 + len(piu_data)
    piu_start, piu_end, piu_hdr = _write_table_sheet(
        ws_piu,
        title=f"{company_name} — Daftar Piutang (Yang Berhutang ke Kita)",
        subtitle="Rincian tagihan aktif, cicilan, jatuh tempo, dan sisa piutang tiap transaksi",
        meta_text=meta_text,
        columns=piu_cols,
        rows_data=piu_data,
        kpi_cards=[
            {"label": "Total Piutang", "value": f"=SUM(J{piu_data_start_est}:J{piu_data_end_est})" if piu_data else 0, "theme": "blue"},
            {"label": "Sudah Dibayar", "value": f"=SUM(K{piu_data_start_est}:K{piu_data_end_est})" if piu_data else 0, "theme": "green"},
            {"label": "Sisa Piutang", "value": f"=SUM(L{piu_data_start_est}:L{piu_data_end_est})" if piu_data else 0, "theme": "amber"},
            {"label": "Transaksi Jatuh Tempo", "value": piu_overdue, "fmt": INT_FMT, "theme": "red"},
            {"label": "Jumlah Transaksi", "value": len(piu_data), "fmt": INT_FMT, "theme": "slate"},
        ],
        empty_message="Belum ada data piutang sesuai filter.",
    )
    ws_piu.freeze_panes = f"A{piu_hdr + 1}"
    _auto_fit_columns(ws_piu, {1: 6, 2: 14, 4: 26, 10: 17, 11: 17, 12: 17, 13: 10, 14: 15, 15: 28})
    _setup_print(ws_piu, landscape_mode=True, header_row=piu_hdr)

    # ------------------------------------------------------------------
    # SHEET 3: REKAP PER DEBITUR (Siapa Paling Banyak Berhutang)
    # ------------------------------------------------------------------
    deb_cols = [
        {"title": "No", "type": "int", "align": "center"},
        {"title": "Perusahaan", "type": "text"},
        {"title": "Nama Pihak yang Berhutang", "type": "text", "bold": True},
        {"title": "Kategori", "type": "text", "align": "center"},
        {"title": "No. Telepon", "type": "text", "align": "center"},
        {"title": "Jml Transaksi", "type": "int", "sum": True},
        {"title": "Total Piutang", "type": "money", "sum": True},
        {"title": "Sudah Dibayar", "type": "money", "sum": True},
        {"title": "Sisa Piutang", "type": "money", "bold": True, "sum": True},
        {"title": "Jatuh Tempo Terdekat", "type": "date"},
        {"title": "Status Tagih", "type": "status"},
    ]
    deb_data = []
    for idx, d in enumerate(rekap_debitur, start=1):
        deb_data.append([
            idx,
            d["store_name"],
            d["debtor_name"],
            d["category_label"],
            d["phone"],
            d["tx_count"],
            d["total_amount"],
            d["total_received"],
            lambda row_num: f"=MAX(0,G{row_num}-H{row_num})",
            _parse_date_excel(d["earliest_due"]) if d["earliest_due"] else "-",
            d["status_tagih"],
        ])

    active_debtors_count = sum(1 for d in rekap_debitur if d["remaining_balance"] > 0)
    _, _, deb_hdr = _write_table_sheet(
        ws_deb,
        title=f"{company_name} — Rekap Total Piutang Per Pihak / Debitur",
        subtitle="Diurutkan dari sisa piutang terbesar agar mudah memprioritaskan penagihan",
        meta_text=meta_text,
        columns=deb_cols,
        rows_data=deb_data,
        kpi_cards=[
            {"label": "Pihak Masih Berhutang", "value": active_debtors_count, "fmt": INT_FMT, "theme": "amber"},
            {"label": "Total Debitur Piutang", "value": len(rekap_debitur), "fmt": INT_FMT, "theme": "slate"},
            {"label": "Total Piutang", "value": piu_tot, "theme": "blue"},
            {"label": "Sisa Piutang", "value": piu_rem, "theme": "red" if piu_overdue else "amber"},
        ],
        empty_message="Belum ada pihak yang memiliki catatan piutang.",
    )
    ws_deb.freeze_panes = f"A{deb_hdr + 1}"
    _auto_fit_columns(ws_deb, {1: 6, 3: 28, 7: 17, 8: 17, 9: 17, 10: 17, 11: 15})
    _setup_print(ws_deb, landscape_mode=True, header_row=deb_hdr)

    # ------------------------------------------------------------------
    # SHEET 4: DAFTAR HUTANG (Kewajiban Kita ke Pihak Lain)
    # ------------------------------------------------------------------
    htg_cols = [
        {"title": "No", "type": "int", "align": "center"},
        {"title": "No. Transaksi", "type": "text", "align": "center", "bold": True},
        {"title": "Perusahaan", "type": "text"},
        {"title": "Nama Kreditur / Supplier", "type": "text", "bold": True},
        {"title": "Kategori", "type": "text", "align": "center"},
        {"title": "No. Telepon", "type": "text", "align": "center"},
        {"title": "Jenis / Sumber", "type": "text"},
        {"title": "Tgl Transaksi", "type": "date"},
        {"title": "Jatuh Tempo", "type": "date"},
        {"title": "Total Hutang", "type": "money", "sum": True},
        {"title": "Sudah Dibayar", "type": "money", "sum": True},
        {"title": "Sisa Hutang", "type": "money", "bold": True, "sum": True},
        {"title": "Status", "type": "status"},
        {"title": "Keterangan", "type": "text", "wrap": True},
    ]
    htg_data = []
    for idx, r in enumerate(hutang_rows, start=1):
        htg_data.append([
            idx,
            r["transaction_no"],
            r["store_name"],
            r["debtor_name"],
            r["category_label"],
            r.get("debtor_phone") or "-",
            r["source_label"],
            _parse_date_excel(r["transaction_date"]),
            _parse_date_excel(r["due_date"]),
            int(r["total_amount"]),
            int(r["total_received"]),
            lambda row_num: f"=MAX(0,J{row_num}-K{row_num})",
            r["status"],
            r.get("description") or "-",
        ])

    htg_tot = sum(int(r["total_amount"]) for r in hutang_rows)
    htg_paid = sum(int(r["total_received"]) for r in hutang_rows)
    htg_rem = sum(int(r["remaining_balance"]) for r in hutang_rows)

    htg_data_start_est = 10
    htg_data_end_est = 9 + len(htg_data)
    htg_start, htg_end, htg_hdr = _write_table_sheet(
        ws_htg,
        title=f"{company_name} — Daftar Hutang Perusahaan",
        subtitle="Rincian kewajiban pembayaran perusahaan kepada supplier, bank, atau pihak lain",
        meta_text=meta_text,
        columns=htg_cols,
        rows_data=htg_data,
        kpi_cards=[
            {"label": "Total Hutang", "value": f"=SUM(J{htg_data_start_est}:J{htg_data_end_est})" if htg_data else 0, "theme": "red"},
            {"label": "Sudah Dibayar", "value": f"=SUM(K{htg_data_start_est}:K{htg_data_end_est})" if htg_data else 0, "theme": "green"},
            {"label": "Sisa Hutang", "value": f"=SUM(L{htg_data_start_est}:L{htg_data_end_est})" if htg_data else 0, "theme": "amber"},
            {"label": "Jumlah Transaksi", "value": len(htg_data), "fmt": INT_FMT, "theme": "slate"},
        ],
        empty_message="Belum ada data hutang sesuai filter.",
    )
    ws_htg.freeze_panes = f"A{htg_hdr + 1}"
    _auto_fit_columns(ws_htg, {1: 6, 2: 14, 4: 26, 10: 17, 11: 17, 12: 17, 13: 15, 14: 28})
    _setup_print(ws_htg, landscape_mode=True, header_row=htg_hdr)

    # ------------------------------------------------------------------
    # SHEET 5: RIWAYAT PEMBAYARAN
    # ------------------------------------------------------------------
    pay_cols = [
        {"title": "No", "type": "int", "align": "center"},
        {"title": "No. Pembayaran", "type": "text", "align": "center", "bold": True},
        {"title": "Tgl Bayar", "type": "date"},
        {"title": "Perusahaan", "type": "text"},
        {"title": "No. Transaksi", "type": "text", "align": "center"},
        {"title": "Jenis", "type": "text", "align": "center"},
        {"title": "Pihak Terkait", "type": "text", "bold": True},
        {"title": "Metode", "type": "text", "align": "center"},
        {
            "title": "Nominal",
            "type": "money",
            "bold": True,
            "sum_formula": lambda ds, de, cl: f'=SUMIF(J{ds}:J{de},"Sah",{cl}{ds}:{cl}{de})',
        },
        {"title": "Status", "type": "status"},
        {"title": "Dicatat Oleh", "type": "text"},
        {"title": "Catatan", "type": "text", "wrap": True},
    ]
    pay_data = []
    valid_pay_sum = 0
    for idx, p in enumerate(payments, start=1):
        is_void = int(p.get("is_voided") or 0) == 1
        if not is_void:
            valid_pay_sum += int(p["amount"])
        etype = p.get("entry_type") or "piutang"
        pay_data.append([
            idx,
            p["payment_no"],
            _parse_date_excel(p["payment_date"]),
            p["store_name"],
            p["transaction_no"],
            ENTRY_TYPES.get(etype, "Piutang"),
            p["debtor_name"],
            p["method_label"],
            int(p["amount"]),
            "Dibatalkan/Void" if is_void else "Sah",
            p.get("admin_name") or "-",
            p.get("notes") or "-",
        ])
    _, _, pay_hdr = _write_table_sheet(
        ws_pay,
        title=f"{company_name} — Riwayat Pembayaran Hutang & Piutang",
        subtitle="Seluruh cicilan dan pelunasan yang tercatat (Baris Total hanya menghitung status Sah)",
        meta_text=meta_text,
        columns=pay_cols,
        rows_data=pay_data,
        kpi_cards=[
            {"label": "Total Pembayaran Sah", "value": valid_pay_sum, "theme": "green"},
            {"label": "Jumlah Transaksi Bayar", "value": len(payments), "fmt": INT_FMT, "theme": "blue"},
        ],
        empty_message="Belum ada riwayat pembayaran tercatat.",
    )
    ws_pay.freeze_panes = f"A{pay_hdr + 1}"
    _auto_fit_columns(ws_pay, {1: 6, 2: 14, 7: 25, 9: 17, 10: 15, 12: 26})
    _setup_print(ws_pay, landscape_mode=True, header_row=pay_hdr)

    # ------------------------------------------------------------------
    # SHEET 6: TRANSAKSI ANTARPERUSAHAAN
    # ------------------------------------------------------------------
    int_cols = [
        {"title": "No", "type": "int", "align": "center"},
        {"title": "No. Transaksi", "type": "text", "align": "center", "bold": True},
        {"title": "Tgl Transaksi", "type": "date"},
        {"title": "Jatuh Tempo", "type": "date"},
        {"title": "Perusahaan Pemberi", "type": "text", "bold": True},
        {"title": "Perusahaan Penerima", "type": "text", "bold": True},
        {"title": "Jenis", "type": "text"},
        {"title": "Nominal", "type": "money", "sum": True},
        {"title": "Diselesaikan", "type": "money", "sum": True},
        {"title": "Sisa", "type": "money", "bold": True, "sum": True},
        {"title": "Status", "type": "status"},
        {"title": "Keterangan", "type": "text", "wrap": True},
    ]
    int_data = []
    for idx, it in enumerate(inter_rows, start=1):
        int_data.append([
            idx,
            it["transaction_no"],
            _parse_date_excel(it["transaction_date"]),
            _parse_date_excel(it["due_date"]),
            it["source_store_name"],
            it["destination_store_name"],
            it["internal_type_label"],
            int(it["amount"]),
            int(it["total_settled"]),
            lambda row_num: f"=MAX(0,H{row_num}-I{row_num})",
            it["status"],
            it.get("description") or "-",
        ])
    int_rem = sum(int(it["remaining_balance"]) for it in inter_rows)
    int_tot = sum(int(it["amount"]) for it in inter_rows)
    _, _, int_hdr = _write_table_sheet(
        ws_int,
        title=f"{company_name} — Transaksi Antarperusahaan (Internal)",
        subtitle="Dipisahkan dari piutang/hutang eksternal agar tidak terjadi perhitungan ganda",
        meta_text=meta_text,
        columns=int_cols,
        rows_data=int_data,
        kpi_cards=[
            {"label": "Total Nilai Internal", "value": int_tot, "theme": "blue"},
            {"label": "Sisa Kewajiban Internal", "value": int_rem, "theme": "amber"},
            {"label": "Jumlah Transaksi", "value": len(inter_rows), "fmt": INT_FMT, "theme": "slate"},
        ],
        empty_message="Belum ada transaksi antarperusahaan tercatat.",
    )
    ws_int.freeze_panes = f"A{int_hdr + 1}"
    _auto_fit_columns(ws_int, {1: 6, 2: 14, 5: 20, 6: 20, 8: 17, 9: 17, 10: 17, 11: 15, 12: 26})
    _setup_print(ws_int, landscape_mode=True, header_row=int_hdr)

    # ------------------------------------------------------------------
    # SHEET 7: PEMINJAMAN BARANG ANTARPERUSAHAAN
    # ------------------------------------------------------------------
    brw_cols = [
        {"title": "No", "type": "int", "align": "center"},
        {"title": "No. Pinjam", "type": "text", "align": "center", "bold": True},
        {"title": "Pemilik Barang", "type": "text", "bold": True},
        {"title": "Peminjam", "type": "text", "bold": True},
        {"title": "Daftar Barang", "type": "text", "wrap": True},
        {"title": "Tgl Pinjam", "type": "date"},
        {"title": "Target Kembali", "type": "date"},
        {"title": "Dipinjam", "type": "int", "sum": True},
        {"title": "Kembali Baik", "type": "int", "sum": True},
        {"title": "Rusak", "type": "int", "sum": True},
        {"title": "Hilang", "type": "int", "sum": True},
        {"title": "Belum Kembali", "type": "int", "bold": True, "sum": True},
        {"title": "Status", "type": "status"},
    ]
    brw_data = []
    for idx, b in enumerate(borrow_rows, start=1):
        brw_data.append([
            idx,
            b["request_no"],
            b["owner_store_name"],
            b["borrower_store_name"],
            b["items_summary"],
            _parse_date_excel(b["borrow_date"]),
            _parse_date_excel(b["target_return_date"]),
            int(b["total_borrowed"]),
            int(b["total_good"]),
            int(b["total_damaged"]),
            int(b["total_lost"]),
            int(b["total_unreturned"]),
            b["status_label"],
        ])
    brw_unret = sum(int(b["total_unreturned"]) for b in borrow_rows)
    brw_issue = sum(int(b["total_damaged"]) + int(b["total_lost"]) for b in borrow_rows)
    _, _, brw_hdr = _write_table_sheet(
        ws_brw,
        title=f"{company_name} — Peminjaman Barang Antarperusahaan",
        subtitle="Status peminjaman, pengembalian bertahap, serta barang rusak atau hilang",
        meta_text=meta_text,
        columns=brw_cols,
        rows_data=brw_data,
        kpi_cards=[
            {"label": "Total Peminjaman", "value": len(borrow_rows), "fmt": INT_FMT, "theme": "blue"},
            {"label": "Unit Belum Kembali", "value": brw_unret, "fmt": INT_FMT, "theme": "amber"},
            {"label": "Unit Rusak / Hilang", "value": brw_issue, "fmt": INT_FMT, "theme": "red"},
        ],
        empty_message="Belum ada data peminjaman barang tercatat.",
    )
    ws_brw.freeze_panes = f"A{brw_hdr + 1}"
    _auto_fit_columns(ws_brw, {1: 6, 2: 14, 3: 18, 4: 18, 5: 30, 12: 13, 13: 20})
    _setup_print(ws_brw, landscape_mode=True, header_row=brw_hdr)

    # ------------------------------------------------------------------
    # SHEET 1: RINGKASAN (Dashboard Eksekutif)
    # ------------------------------------------------------------------
    RING_COLS = 10
    _draw_banner(
        ws_ring,
        RING_COLS,
        f"{company_name} — Ringkasan Eksekutif Hutang & Piutang",
        "Laporan siap cetak untuk memantau pihak yang berhutang ke perusahaan, kewajiban hutang, & peminjaman barang",
        meta_text,
    )

    # Baris 6-7: 5 KPI Cards (2 kolom per kartu)
    ws_ring.row_dimensions[6].height = 17
    ws_ring.row_dimensions[7].height = 28
    ws_ring.row_dimensions[8].height = 12
    _draw_kpi_card(ws_ring, 6, 1, 2, "Total Piutang (Hak Kita)", piu_tot, MONEY_FMT, "blue")
    _draw_kpi_card(ws_ring, 6, 3, 4, "Sudah Dibayar Masuk", piu_paid, MONEY_FMT, "green")
    _draw_kpi_card(ws_ring, 6, 5, 6, "Sisa Piutang Belum Lunas", piu_rem, MONEY_FMT, "amber")
    _draw_kpi_card(ws_ring, 6, 7, 8, "Sisa Hutang Kita", htg_rem, MONEY_FMT, "red")
    _draw_kpi_card(ws_ring, 6, 9, 10, "Pihak Masih Berhutang", active_debtors_count, INT_FMT, "slate")

    # Section A: Ringkasan Per Perusahaan
    sec_a_row = 9
    ws_ring.merge_cells(f"A{sec_a_row}:J{sec_a_row}")
    sa = ws_ring.cell(row=sec_a_row, column=1, value="1. Ringkasan Per Perusahaan")
    sa.font = Font(name=FONT_NAME, size=11.5, bold=True, color=NAVY)
    ws_ring.row_dimensions[sec_a_row].height = 22

    st_hdr = sec_a_row + 1
    st_headers = [
        ("A", "B", "Perusahaan"),
        ("C", "C", "Jml Piutang"),
        ("D", "E", "Total Piutang"),
        ("F", "F", "Sudah Dibayar"),
        ("G", "G", "Sisa Piutang"),
        ("H", "H", "Jatuh Tempo"),
        ("I", "I", "Sisa Hutang"),
        ("J", "J", "Barang Pinjam"),
    ]
    ws_ring.row_dimensions[st_hdr].height = 26
    for c_start, c_end, h_lbl in st_headers:
        if c_start != c_end:
            ws_ring.merge_cells(f"{c_start}{st_hdr}:{c_end}{st_hdr}")
        cell = ws_ring[f"{c_start}{st_hdr}"]
        cell.value = h_lbl
        cell.font = Font(name=FONT_NAME, size=9.5, bold=True, color=WHITE)
        cell.fill = FILL_NAVY
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for col_ord in range(ord(c_start), ord(c_end) + 1):
            hc = ws_ring[f"{chr(col_ord)}{st_hdr}"]
            hc.fill = FILL_NAVY
            hc.border = BORDER_HEADER

    st_data_start = st_hdr + 1
    r_ptr = st_data_start
    for s_idx, st in enumerate(stores):
        sname = st["name"]
        st_piu_list = [x for x in piutang_rows if int(x["store_id"]) == int(st["id"])]
        st_htg_list = [x for x in hutang_rows if int(x["store_id"]) == int(st["id"])]
        st_brw_unret = sum(
            int(b["total_unreturned"])
            for b in borrow_rows
            if int(b["owner_store_id"]) == int(st["id"]) or int(b["borrower_store_id"]) == int(st["id"])
        )
        bg = FILL_ZEBRA if s_idx % 2 == 1 else FILL_WHITE
        ws_ring.row_dimensions[r_ptr].height = 21
        ws_ring.merge_cells(f"A{r_ptr}:B{r_ptr}")
        ws_ring.merge_cells(f"D{r_ptr}:E{r_ptr}")

        c_name = ws_ring[f"A{r_ptr}"]
        c_name.value = sname
        c_name.font = Font(name=FONT_NAME, size=10, bold=True, color=SLATE_900)
        c_name.alignment = Alignment(horizontal="left", vertical="center", indent=1)

        if piu_start and piu_end:
            c_cnt = ws_ring[f"C{r_ptr}"]
            c_cnt.value = f"=COUNTIF('Daftar Piutang'!$C${piu_start}:$C${piu_end},A{r_ptr})"
            c_tot = ws_ring[f"D{r_ptr}"]
            c_tot.value = f"=SUMIF('Daftar Piutang'!$C${piu_start}:$C${piu_end},A{r_ptr},'Daftar Piutang'!$J${piu_start}:$J${piu_end})"
            c_pd = ws_ring[f"F{r_ptr}"]
            c_pd.value = f"=SUMIF('Daftar Piutang'!$C${piu_start}:$C${piu_end},A{r_ptr},'Daftar Piutang'!$K${piu_start}:$K${piu_end})"
            c_rm = ws_ring[f"G{r_ptr}"]
            c_rm.value = f"=SUMIF('Daftar Piutang'!$C${piu_start}:$C${piu_end},A{r_ptr},'Daftar Piutang'!$L${piu_start}:$L${piu_end})"
        else:
            ws_ring[f"C{r_ptr}"].value = len(st_piu_list)
            ws_ring[f"D{r_ptr}"].value = 0
            ws_ring[f"F{r_ptr}"].value = 0
            ws_ring[f"G{r_ptr}"].value = 0

        ws_ring[f"H{r_ptr}"].value = sum(
            1 for x in st_piu_list if x["remaining_balance"] > 0 and x["status_code"] == "overdue"
        )
        if htg_start and htg_end:
            ws_ring[f"I{r_ptr}"].value = f"=SUMIF('Daftar Hutang'!$C${htg_start}:$C${htg_end},A{r_ptr},'Daftar Hutang'!$L${htg_start}:$L${htg_end})"
        else:
            ws_ring[f"I{r_ptr}"].value = sum(int(x["remaining_balance"]) for x in st_htg_list)
        ws_ring[f"J{r_ptr}"].value = st_brw_unret

        for col_let in ("C", "H", "J"):
            cc = ws_ring[f"{col_let}{r_ptr}"]
            cc.number_format = INT_FMT
            cc.alignment = Alignment(horizontal="center", vertical="center")
            cc.font = Font(name=FONT_NAME, size=10, color=SLATE_900)
        for col_let in ("D", "F", "G", "I"):
            cc = ws_ring[f"{col_let}{r_ptr}"]
            cc.number_format = MONEY_FMT
            cc.alignment = Alignment(horizontal="right", vertical="center")
            cc.font = Font(name=FONT_NAME, size=10, bold=(col_let == "G"), color=SLATE_900)
        for col_ord in range(1, 11):
            cell = ws_ring.cell(row=r_ptr, column=col_ord)
            cell.fill = bg
            cell.border = BORDER_DATA
        r_ptr += 1

    st_data_end = r_ptr - 1
    if st_data_end >= st_data_start:
        ws_ring.row_dimensions[r_ptr].height = 24
        ws_ring.merge_cells(f"A{r_ptr}:B{r_ptr}")
        ws_ring.merge_cells(f"D{r_ptr}:E{r_ptr}")
        t_lbl = ws_ring[f"A{r_ptr}"]
        t_lbl.value = "TOTAL GABUNGAN"
        t_lbl.font = Font(name=FONT_NAME, size=10, bold=True, color=NAVY)
        t_lbl.alignment = Alignment(horizontal="right", vertical="center", indent=1)
        for col_let, is_money in (("C", False), ("D", True), ("F", True), ("G", True), ("H", False), ("I", True), ("J", False)):
            tc = ws_ring[f"{col_let}{r_ptr}"]
            tc.value = f"=SUM({col_let}{st_data_start}:{col_let}{st_data_end})"
            tc.font = Font(name=FONT_NAME, size=10, bold=True, color=NAVY)
            tc.number_format = MONEY_FMT if is_money else INT_FMT
            tc.alignment = Alignment(horizontal="right" if is_money else "center", vertical="center")
        for col_ord in range(1, 11):
            cell = ws_ring.cell(row=r_ptr, column=col_ord)
            cell.fill = FILL_TOTAL
            cell.border = BORDER_TOTAL
        r_ptr += 1

    # Section B: Ringkasan Status Piutang (lebar penuh A:J agar lega & tidak tertimpa grafik)
    r_ptr += 1
    sec_b_row = r_ptr
    ws_ring.merge_cells(f"A{sec_b_row}:J{sec_b_row}")
    sb = ws_ring.cell(row=sec_b_row, column=1, value="2. Ringkasan Status Piutang")
    sb.font = Font(name=FONT_NAME, size=11.5, bold=True, color=NAVY)
    ws_ring.row_dimensions[sec_b_row].height = 22

    stat_hdr = sec_b_row + 1
    ws_ring.row_dimensions[stat_hdr].height = 25
    stat_cols = [
        ("A", "B", "Status"),
        ("C", "C", "Transaksi"),
        ("D", "E", "Total Piutang"),
        ("F", "G", "Sudah Dibayar"),
        ("H", "I", "Sisa Piutang"),
        ("J", "J", "Porsi Sisa (%)"),
    ]
    for c_start, c_end, txt in stat_cols:
        if c_start != c_end:
            ws_ring.merge_cells(f"{c_start}{stat_hdr}:{c_end}{stat_hdr}")
        hc = ws_ring[f"{c_start}{stat_hdr}"]
        hc.value = txt
        hc.font = Font(name=FONT_NAME, size=9.5, bold=True, color=WHITE)
        hc.alignment = Alignment(horizontal="center", vertical="center")
        for col_ord in range(ord(c_start), ord(c_end) + 1):
            cell = ws_ring[f"{chr(col_ord)}{stat_hdr}"]
            cell.fill = FILL_NAVY
            cell.border = BORDER_HEADER

    status_order = ["JATUH TEMPO", "BELUM LUNAS", "CICILAN", "LUNAS"]
    stat_data_start = stat_hdr + 1
    stat_tot_row = stat_data_start + len(status_order)
    sp = stat_data_start
    for st_name in status_order:
        ws_ring.row_dimensions[sp].height = 21
        ws_ring.merge_cells(f"A{sp}:B{sp}")
        ws_ring.merge_cells(f"D{sp}:E{sp}")
        ws_ring.merge_cells(f"F{sp}:G{sp}")
        ws_ring.merge_cells(f"H{sp}:I{sp}")
        scell = ws_ring[f"A{sp}"]
        scell.value = st_name
        _style_status_cell(scell, st_name)
        if piu_start and piu_end:
            ws_ring[f"C{sp}"].value = f"=COUNTIF('Daftar Piutang'!$N${piu_start}:$N${piu_end},A{sp})"
            ws_ring[f"D{sp}"].value = f"=SUMIF('Daftar Piutang'!$N${piu_start}:$N${piu_end},A{sp},'Daftar Piutang'!$J${piu_start}:$J${piu_end})"
            ws_ring[f"F{sp}"].value = f"=SUMIF('Daftar Piutang'!$N${piu_start}:$N${piu_end},A{sp},'Daftar Piutang'!$K${piu_start}:$K${piu_end})"
            ws_ring[f"H{sp}"].value = f"=SUMIF('Daftar Piutang'!$N${piu_start}:$N${piu_end},A{sp},'Daftar Piutang'!$L${piu_start}:$L${piu_end})"
        else:
            ws_ring[f"C{sp}"].value = 0
            ws_ring[f"D{sp}"].value = 0
            ws_ring[f"F{sp}"].value = 0
            ws_ring[f"H{sp}"].value = 0
        ws_ring[f"J{sp}"].value = f"=IFERROR(H{sp}/$H${stat_tot_row},0)"

        ws_ring[f"C{sp}"].number_format = INT_FMT
        ws_ring[f"C{sp}"].alignment = Alignment(horizontal="center", vertical="center")
        ws_ring[f"C{sp}"].font = Font(name=FONT_NAME, size=10, color=SLATE_900)
        for col_let in ("D", "F", "H"):
            mc = ws_ring[f"{col_let}{sp}"]
            mc.number_format = MONEY_FMT
            mc.alignment = Alignment(horizontal="right", vertical="center")
            mc.font = Font(name=FONT_NAME, size=10, bold=(col_let == "H"), color=SLATE_900)
        ws_ring[f"J{sp}"].number_format = "0.0%"
        ws_ring[f"J{sp}"].alignment = Alignment(horizontal="center", vertical="center")
        ws_ring[f"J{sp}"].font = Font(name=FONT_NAME, size=9.5, color=SLATE_700)

        for col_ord in range(1, 11):
            cell = ws_ring.cell(row=sp, column=col_ord)
            if col_ord >= 3:
                cell.fill = FILL_WHITE
            cell.border = BORDER_DATA
        sp += 1

    # Baris TOTAL pada Ringkasan Status Piutang
    ws_ring.row_dimensions[sp].height = 24
    ws_ring.merge_cells(f"A{sp}:B{sp}")
    ws_ring.merge_cells(f"D{sp}:E{sp}")
    ws_ring.merge_cells(f"F{sp}:G{sp}")
    ws_ring.merge_cells(f"H{sp}:I{sp}")
    st_tot_lbl = ws_ring[f"A{sp}"]
    st_tot_lbl.value = "TOTAL"
    st_tot_lbl.font = Font(name=FONT_NAME, size=9.5, bold=True, color=NAVY)
    st_tot_lbl.alignment = Alignment(horizontal="right", vertical="center", indent=1)
    ws_ring[f"C{sp}"].value = f"=SUM(C{stat_data_start}:C{sp - 1})"
    ws_ring[f"C{sp}"].number_format = INT_FMT
    ws_ring[f"C{sp}"].alignment = Alignment(horizontal="center", vertical="center")
    ws_ring[f"C{sp}"].font = Font(name=FONT_NAME, size=9.5, bold=True, color=NAVY)
    for col_let in ("D", "F", "H"):
        tc = ws_ring[f"{col_let}{sp}"]
        tc.value = f"=SUM({col_let}{stat_data_start}:{col_let}{sp - 1})"
        tc.number_format = MONEY_FMT
        tc.alignment = Alignment(horizontal="right", vertical="center")
        tc.font = Font(name=FONT_NAME, size=9.5, bold=True, color=NAVY)
    ws_ring[f"J{sp}"].value = f"=SUM(J{stat_data_start}:J{sp - 1})"
    ws_ring[f"J{sp}"].number_format = "0.0%"
    ws_ring[f"J{sp}"].alignment = Alignment(horizontal="center", vertical="center")
    ws_ring[f"J{sp}"].font = Font(name=FONT_NAME, size=9.5, bold=True, color=NAVY)
    for col_ord in range(1, 11):
        tc = ws_ring.cell(row=sp, column=col_ord)
        tc.fill = FILL_TOTAL
        tc.border = BORDER_TOTAL
    sp += 1

    # Section C: Grafik Piutang per Perusahaan (di bawah Section 2, lebar penuh A:J, ZERO overlap!)
    chart_title_row = sp + 1
    ws_ring.merge_cells(f"A{chart_title_row}:J{chart_title_row}")
    sc = ws_ring.cell(row=chart_title_row, column=1, value="3. Grafik Perbandingan Piutang per Perusahaan")
    sc.font = Font(name=FONT_NAME, size=11.5, bold=True, color=NAVY)
    ws_ring.row_dimensions[chart_title_row].height = 22
    chart_anchor_row = chart_title_row + 1

    # BarChart perbandingan Total Piutang vs Dibayar vs Sisa per Perusahaan
    if st_data_end >= st_data_start:
        chart = BarChart()
        chart.type = "col"
        chart.style = 2
        chart.grouping = "clustered"
        chart.overlap = -15
        chart.roundedCorners = False
        chart.title = None
        chart.width = 28.0
        chart.height = 9.0

        # Tampilkan label sumbu X (nama perusahaan) di bawah dan sumbu Y (nominal Rp) di kiri
        chart.x_axis.delete = False
        chart.x_axis.axPos = "b"
        chart.x_axis.tickLblPos = "low"
        chart.x_axis.majorTickMark = "none"
        chart.x_axis.spPr = GraphicalProperties(ln=LineProperties(solidFill="CBD5E1"))

        chart.y_axis.delete = False
        chart.y_axis.axPos = "l"
        chart.y_axis.tickLblPos = "nextTo"
        chart.y_axis.majorTickMark = "none"
        chart.y_axis.number_format = '"Rp "#,##0'
        chart.y_axis.spPr = GraphicalProperties(ln=LineProperties(noFill=True))
        if chart.y_axis.majorGridlines is not None:
            chart.y_axis.majorGridlines.spPr = GraphicalProperties(ln=LineProperties(solidFill="E2E8F0", w=9525))

        # Legend di atas tanpa menimpa batang grafik
        chart.legend.position = "t"
        chart.legend.overlay = False

        # Garis border luar tipis agar rapi
        chart.graphical_properties = GraphicalProperties(
            solidFill="FFFFFF",
            ln=LineProperties(solidFill="CBD5E1", w=9525),
        )

        data_tot = Reference(ws_ring, min_col=4, min_row=st_hdr, max_row=st_data_end)
        data_pay = Reference(ws_ring, min_col=6, min_row=st_hdr, max_row=st_data_end)
        data_rem = Reference(ws_ring, min_col=7, min_row=st_hdr, max_row=st_data_end)
        cats = Reference(ws_ring, min_col=1, min_row=st_data_start, max_row=st_data_end)

        chart.add_data(data_tot, titles_from_data=True)
        chart.add_data(data_pay, titles_from_data=True)
        chart.add_data(data_rem, titles_from_data=True)
        chart.set_categories(cats)

        series_colors = ["1D4E89", "10B981", "F59E0B"]
        for ser, col_hex in zip(chart.series, series_colors):
            ser.graphicalProperties.solidFill = col_hex
            ser.graphicalProperties.line.solidFill = col_hex
        ws_ring.add_chart(chart, f"A{chart_anchor_row}")
        # Beri tinggi baris area grafik yang cukup (~9.5 cm -> 18 baris x 15pt = 270pt)
        for rr in range(chart_anchor_row, chart_anchor_row + 18):
            ws_ring.row_dimensions[rr].height = 15
        prio_row = chart_anchor_row + 19
    else:
        prio_row = chart_anchor_row + 1

    # Section D: Daftar Prioritas Tagih (Top 10 yang Masih Berhutang ke Kita)
    ws_ring.merge_cells(f"A{prio_row}:J{prio_row}")
    spr = ws_ring.cell(row=prio_row, column=1, value="4. Prioritas Penagihan — 10 Pihak dengan Sisa Piutang Terbesar")
    spr.font = Font(name=FONT_NAME, size=11.5, bold=True, color=NAVY)
    ws_ring.row_dimensions[prio_row].height = 22

    pr_hdr = prio_row + 1
    ws_ring.row_dimensions[pr_hdr].height = 25
    pr_cols = [
        ("A", "A", "No"),
        ("B", "C", "Nama Pihak yang Berhutang"),
        ("D", "E", "Perusahaan"),
        ("F", "F", "No. Telepon"),
        ("G", "G", "Total Piutang"),
        ("H", "H", "Sisa Piutang"),
        ("I", "I", "Jatuh Tempo"),
        ("J", "J", "Status"),
    ]
    for c_start, c_end, txt in pr_cols:
        if c_start != c_end:
            ws_ring.merge_cells(f"{c_start}{pr_hdr}:{c_end}{pr_hdr}")
        hc = ws_ring[f"{c_start}{pr_hdr}"]
        hc.value = txt
        hc.font = Font(name=FONT_NAME, size=9.5, bold=True, color=WHITE)
        hc.alignment = Alignment(horizontal="center", vertical="center")
        for col_ord in range(ord(c_start), ord(c_end) + 1):
            cell = ws_ring[f"{chr(col_ord)}{pr_hdr}"]
            cell.fill = FILL_NAVY
            cell.border = BORDER_HEADER

    top_unpaid = [d for d in rekap_debitur if d["remaining_balance"] > 0][:10]
    pr_r = pr_hdr + 1
    if top_unpaid:
        for i, d in enumerate(top_unpaid, start=1):
            bg = FILL_ZEBRA if i % 2 == 0 else FILL_WHITE
            ws_ring.row_dimensions[pr_r].height = 21
            ws_ring.merge_cells(f"B{pr_r}:C{pr_r}")
            ws_ring.merge_cells(f"D{pr_r}:E{pr_r}")
            ws_ring[f"A{pr_r}"].value = i
            ws_ring[f"A{pr_r}"].alignment = Alignment(horizontal="center", vertical="center")
            ws_ring[f"B{pr_r}"].value = d["debtor_name"]
            ws_ring[f"B{pr_r}"].font = Font(name=FONT_NAME, size=9.5, bold=True, color=SLATE_900)
            ws_ring[f"B{pr_r}"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
            ws_ring[f"D{pr_r}"].value = d["store_name"]
            ws_ring[f"D{pr_r}"].alignment = Alignment(horizontal="left", vertical="center")
            ws_ring[f"F{pr_r}"].value = d["phone"]
            ws_ring[f"F{pr_r}"].alignment = Alignment(horizontal="center", vertical="center")
            ws_ring[f"G{pr_r}"].value = d["total_amount"]
            ws_ring[f"G{pr_r}"].number_format = MONEY_FMT
            ws_ring[f"G{pr_r}"].alignment = Alignment(horizontal="right", vertical="center")
            ws_ring[f"H{pr_r}"].value = d["remaining_balance"]
            ws_ring[f"H{pr_r}"].number_format = MONEY_FMT
            ws_ring[f"H{pr_r}"].alignment = Alignment(horizontal="right", vertical="center")
            ws_ring[f"H{pr_r}"].font = Font(name=FONT_NAME, size=9.5, bold=True, color=SLATE_900)
            ws_ring[f"I{pr_r}"].value = _parse_date_excel(d["earliest_due"]) if d["earliest_due"] else "-"
            if isinstance(ws_ring[f"I{pr_r}"].value, date):
                ws_ring[f"I{pr_r}"].number_format = DATE_FMT
            ws_ring[f"I{pr_r}"].alignment = Alignment(horizontal="center", vertical="center")
            ws_ring[f"J{pr_r}"].value = d["status_tagih"]
            _style_status_cell(ws_ring[f"J{pr_r}"], d["status_tagih"])
            for col_ord in range(1, 10):
                cell = ws_ring.cell(row=pr_r, column=col_ord)
                cell.fill = bg
                cell.border = BORDER_DATA
            ws_ring.cell(row=pr_r, column=10).border = BORDER_DATA
            pr_r += 1
    else:
        ws_ring.merge_cells(f"A{pr_r}:J{pr_r}")
        em = ws_ring[f"A{pr_r}"]
        em.value = "Saat ini tidak ada tagihan piutang yang belum lunas."
        em.font = Font(name=FONT_NAME, size=10, italic=True, color=SLATE_500)
        em.alignment = Alignment(horizontal="center", vertical="center")
        ws_ring.row_dimensions[pr_r].height = 26
        for col_ord in range(1, 11):
            ws_ring.cell(row=pr_r, column=col_ord).border = BORDER_DATA

    # Atur lebar kolom Ringkasan agar pas 1 halaman landscape
    ring_widths = {1: 6, 2: 20, 3: 13, 4: 11, 5: 11, 6: 16, 7: 17, 8: 17, 9: 17, 10: 16}
    for c_idx, w in ring_widths.items():
        ws_ring.column_dimensions[get_column_letter(c_idx)].width = w
    _setup_print(ws_ring, landscape_mode=True)

    # Beri warna tab agar mudah dibedakan saat dibuka di Excel
    ws_ring.sheet_properties.tabColor = "0F294A"
    ws_piu.sheet_properties.tabColor = "1D4E89"
    ws_deb.sheet_properties.tabColor = "2563EB"
    ws_htg.sheet_properties.tabColor = "DC2626"
    ws_pay.sheet_properties.tabColor = "059669"
    ws_int.sheet_properties.tabColor = "7C3AED"
    ws_brw.sheet_properties.tabColor = "D97706"

    out = BytesIO()
    wb.save(out)
    out.seek(0)
    return out


def _parse_rupiah_str_to_num(val):
    """Mengubah string 'Rp 1.500.000' menjadi integer 1500000 untuk Excel; selain itu biarkan apa adanya."""
    if not isinstance(val, str):
        return val
    s = val.strip()
    if s.startswith(("Rp ", "-Rp ")):
        neg = s.startswith("-")
        digits = s.replace("-Rp ", "").replace("Rp ", "").replace(".", "").replace(",", "").strip()
        if digits.isdigit():
            return -int(digits) if neg else int(digits)
    return val


def export_styled_report_excel(report_data: dict, company_name: str, filter_desc: str) -> BytesIO:
    """Export Excel rapi untuk satu jenis laporan aktif di halaman /reports."""
    wb = Workbook()
    ws = wb.active
    safe_title = (report_data.get("title") or "Laporan")[:31].replace("/", "-").replace(":", "")
    ws.title = safe_title or "Laporan"
    ws.sheet_properties.tabColor = "0F294A"

    raw_cols = report_data.get("columns") or []
    raw_rows = report_data.get("rows") or []

    # Deteksi kolom Rupiah, Status, dan Angka otomatis dari isi baris
    col_defs = []
    for c_idx, title in enumerate(raw_cols):
        t_low = title.lower()
        is_money = False
        if raw_rows:
            sample_vals = [str(r["cells"][c_idx]) for r in raw_rows[:20]]
            is_money = any(v.startswith(("Rp ", "-Rp ")) for v in sample_vals)
        elif any(k in t_low for k in ("total", "nominal", "sisa", "dibayar", "piutang", "hutang", "nilai", "diselesaikan")):
            is_money = True
        is_status = "status" in t_low
        is_int = not is_money and any(k in t_low for k in ("jml", "jumlah", "dipinjam", "baik", "rusak", "hilang", "belum kembali"))
        col_defs.append({
            "title": title,
            "type": "money" if is_money else ("status" if is_status else ("int" if is_int else "text")),
            "sum": is_money or is_int,
            "wrap": any(k in t_low for k in ("deskripsi", "keterangan", "barang", "daftar")),
            "align": "center" if any(k in t_low for k in ("no.", "kode", "tgl", "tanggal", "jatuh tempo", "terlambat")) else "left",
        })

    # Konversi baris nilai ke angka murni untuk kolom uang/int
    parsed_rows = []
    for r in raw_rows:
        prow = []
        for c_idx, val in enumerate(r["cells"]):
            ctype = col_defs[c_idx]["type"]
            if ctype == "money":
                prow.append(_parse_rupiah_str_to_num(val))
            elif ctype == "int":
                try:
                    prow.append(int(str(val).replace(".", "").strip()))
                except ValueError:
                    prow.append(val)
            else:
                prow.append(val)
        parsed_rows.append(prow)

    # Susun KPI cards dari report summary (maks 4)
    kpi_themes = ["blue", "green", "amber", "red"]
    kpi_cards = []
    for idx, (lbl, val) in enumerate((report_data.get("summary") or [])[:4]):
        num_val = _parse_rupiah_str_to_num(val)
        if isinstance(val, str) and val.startswith(("Rp ", "-Rp ")):
            fmt = MONEY_FMT
        elif isinstance(num_val, str) and num_val.isdigit():
            num_val = int(num_val)
            fmt = INT_FMT
        else:
            fmt = None
        kpi_cards.append({
            "label": lbl,
            "value": num_val,
            "fmt": fmt,
            "theme": kpi_themes[idx % len(kpi_themes)],
        })

    meta_text = f"Filter: {filter_desc or 'Semua Data'}   |   Tanggal Cetak: {format_date_id(today_str())}"
    _, _, hdr_row = _write_table_sheet(
        ws,
        title=f"{company_name} — {report_data.get('title', 'Laporan')}",
        subtitle="Laporan siap cetak dengan format angka Rupiah dan rumus TOTAL otomatis",
        meta_text=meta_text,
        columns=col_defs,
        rows_data=parsed_rows,
        kpi_cards=kpi_cards if kpi_cards else None,
        empty_message="Tidak ada data sesuai filter yang dipilih.",
    )
    ws.freeze_panes = f"A{hdr_row + 1}"
    _auto_fit_columns(ws)
    _setup_print(ws, landscape_mode=True, header_row=hdr_row)

    out = BytesIO()
    wb.save(out)
    out.seek(0)
    return out
