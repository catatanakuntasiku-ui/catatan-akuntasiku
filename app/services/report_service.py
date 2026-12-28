from datetime import datetime, timedelta
from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.database.connection import get_db, today_str
from app.services.borrow_service import list_borrow_requests, list_item_returns_report
from app.services.correction_service import list_correction_requests
from app.services.debtor_service import list_debtors
from app.services.inter_store_service import list_inter_store_transactions
from app.services.payment_service import list_payments
from app.services.receivable_service import list_receivables
from app.services.store_service import list_stores
from app.services.user_service import list_activity_logs
from app.utils import ENTRY_TYPES, MONTH_NAMES_ID, format_date_id, format_rupiah


def _recent_months(count: int = 6) -> list[tuple[str, str]]:
    today = datetime.strptime(today_str(), "%Y-%m-%d").date()
    y, m = today.year, today.month
    months = []
    for _ in range(count):
        ym = f"{y:04d}-{m:02d}"
        months.append((ym, f"{MONTH_NAMES_ID[m]} {y}"))
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    months.reverse()
    return months


def get_dashboard_data(scoped_store_id: int | None = None, is_owner: bool = False, days_ahead: int = 30) -> dict:
    """Menghitung metrik dashboard hutang, piutang, antarperusahaan, peminjaman barang, koreksi, dan aktivitas."""
    all_active = list_receivables(scoped_store_id=scoped_store_id, include_cancelled=False)
    today = today_str()
    limit_date = (datetime.strptime(today, "%Y-%m-%d").date() + timedelta(days=days_ahead)).strftime("%Y-%m-%d")

    total_initial = 0
    total_received = 0
    total_remaining = 0
    unpaid_count = 0
    paid_count = 0
    overdue_count = 0
    debtor_ids = set()
    upcoming_or_overdue = []

    piutang_total = 0
    piutang_paid = 0
    piutang_remaining = 0
    piutang_overdue = 0
    hutang_total = 0
    hutang_paid = 0
    hutang_remaining = 0
    hutang_overdue = 0

    for rec in all_active:
        amt = int(rec["total_amount"])
        recv = int(rec["total_received"])
        rem = int(rec["remaining_balance"])
        etype = rec.get("entry_type") or "piutang"

        if etype == "hutang":
            hutang_total += amt
            hutang_paid += recv
            hutang_remaining += rem
            if rem > 0 and rec["status_code"] == "overdue":
                hutang_overdue += 1
        else:
            piutang_total += amt
            piutang_paid += recv
            piutang_remaining += rem
            total_initial += amt
            total_received += recv
            total_remaining += rem
            if rem > 0 and rec["status_code"] == "overdue":
                piutang_overdue += 1

        if rem > 0:
            unpaid_count += 1
            debtor_ids.add(rec["debtor_id"])
            if rec["status_code"] == "overdue":
                overdue_count += 1
            if rec["due_date"] <= limit_date:
                upcoming_or_overdue.append(rec)
        else:
            paid_count += 1

    upcoming_or_overdue.sort(key=lambda x: (x["due_date"], x["id"]))

    db = get_db()
    months = _recent_months(6)
    ym_keys = [m[0] for m in months]
    payment_map = {ym: 0 for ym in ym_keys}
    receivable_map = {ym: 0 for ym in ym_keys}

    store_clause = "AND r.store_id = ?" if scoped_store_id is not None else ""
    store_params = (scoped_store_id,) if scoped_store_id is not None else ()

    for row in db.execute(
        f"""
        SELECT substr(r.transaction_date, 1, 7) AS ym,
               SUM(r.total_amount) AS sum_rec,
               SUM(r.down_payment) AS sum_dp
        FROM receivables r
        WHERE r.is_cancelled = 0 {store_clause}
        GROUP BY ym
        """,
        store_params,
    ).fetchall():
        ym = row["ym"]
        if ym in payment_map:
            payment_map[ym] += int(row["sum_dp"] or 0)
            receivable_map[ym] += int(row["sum_rec"] or 0)

    for row in db.execute(
        f"""
        SELECT substr(p.payment_date, 1, 7) AS ym,
               SUM(p.amount) AS sum_pay
        FROM payments p
        JOIN receivables r ON r.id = p.receivable_id
        WHERE r.is_cancelled = 0 AND p.is_voided = 0 {store_clause}
        GROUP BY ym
        """,
        store_params,
    ).fetchall():
        ym = row["ym"]
        if ym in payment_map:
            payment_map[ym] += int(row["sum_pay"] or 0)

    recent_transactions = list_receivables(scoped_store_id=scoped_store_id, include_cancelled=True)[:5]

    # Peminjaman barang antarperusahaan
    all_borrows = list_borrow_requests(scoped_store_id=scoped_store_id)
    unreturned_borrows = [
        b for b in all_borrows
        if b["effective_status"] in ("sedang_dipinjam", "pengembalian_sebagian", "terlambat", "bermasalah")
    ]
    pending_borrows = [b for b in all_borrows if b["effective_status"] == "menunggu_persetujuan"]
    overdue_borrows = [b for b in all_borrows if b["is_overdue"]]
    problem_borrows = [b for b in all_borrows if b["effective_status"] == "bermasalah"]

    # Pengajuan koreksi pending
    pending_corrections = list_correction_requests(scoped_store_id=scoped_store_id, status_filter="pending")

    # Aktivitas bisnis terbaru di dashboard (sembunyikan noise LOGIN/LOGOUT/LOGIN_FAILED; tetap ada di Audit Log)
    recent_logs, _ = list_activity_logs(
        store_id=scoped_store_id,
        limit=8,
        exclude_actions=("LOGIN", "LOGOUT", "LOGIN_FAILED"),
    )

    # Ringkasan perbandingan 4 perusahaan (Owner) + transaksi antarperusahaan
    store_comparison = []
    inter_store_summary = {"total_amount": 0, "total_settled": 0, "remaining_balance": 0, "active_count": 0, "items": []}
    if is_owner:
        stores = list_stores(active_only=False)
        for st in stores:
            st_recs = list_receivables(scoped_store_id=st["id"], include_cancelled=False)
            st_piutang_rem = sum(int(r["remaining_balance"]) for r in st_recs if (r.get("entry_type") or "piutang") == "piutang")
            st_hutang_rem = sum(int(r["remaining_balance"]) for r in st_recs if r.get("entry_type") == "hutang")
            st_piutang_tot = sum(int(r["total_amount"]) for r in st_recs if (r.get("entry_type") or "piutang") == "piutang")
            st_hutang_tot = sum(int(r["total_amount"]) for r in st_recs if r.get("entry_type") == "hutang")
            st_overdue = sum(1 for r in st_recs if r["status_code"] == "overdue")
            st_unret = len(list_borrow_requests(scoped_store_id=st["id"], unreturned_only=True))
            st["piutang_total"] = st_piutang_tot
            st["piutang_remaining"] = st_piutang_rem
            st["hutang_total"] = st_hutang_tot
            st["hutang_remaining"] = st_hutang_rem
            st["unreturned_borrows"] = st_unret
            st["overdue_count"] = st_overdue
            store_comparison.append(st)

        inter_list = list_inter_store_transactions(scoped_store_id=None, include_cancelled=False)
    else:
        inter_list = list_inter_store_transactions(scoped_store_id=scoped_store_id, include_cancelled=False)

    for it in inter_list:
        inter_store_summary["total_amount"] += int(it["amount"])
        inter_store_summary["total_settled"] += int(it["total_settled"])
        inter_store_summary["remaining_balance"] += int(it["remaining_balance"])
        if it["remaining_balance"] > 0:
            inter_store_summary["active_count"] += 1
    inter_store_summary["items"] = inter_list[:5]

    active_debtors_total = len(list_debtors(scoped_store_id=scoped_store_id, active_only=True))

    return {
        "kpis": {
            "total_initial": total_initial,
            "total_received": total_received,
            "total_remaining": total_remaining,
            "piutang_total": piutang_total,
            "piutang_paid": piutang_paid,
            "piutang_remaining": piutang_remaining,
            "piutang_overdue": piutang_overdue,
            "hutang_total": hutang_total,
            "hutang_paid": hutang_paid,
            "hutang_remaining": hutang_remaining,
            "hutang_overdue": hutang_overdue,
            "customers_with_debt": len(debtor_ids),
            "active_debtors": active_debtors_total,
            "unpaid_count": unpaid_count,
            "paid_count": paid_count,
            "overdue_count": overdue_count,
            "pending_borrows_count": len(pending_borrows),
            "unreturned_borrows_count": len(unreturned_borrows),
            "overdue_borrows_count": len(overdue_borrows),
            "problem_borrows_count": len(problem_borrows),
            "pending_corrections_count": len(pending_corrections),
        },
        "chart": {
            "labels": [m[1] for m in months],
            "payments": [payment_map[ym] for ym in ym_keys],
            "receivables": [receivable_map[ym] for ym in ym_keys],
        },
        "recent_transactions": recent_transactions,
        "upcoming_due": upcoming_or_overdue[:6],
        "store_comparison": store_comparison,
        "inter_store_summary": inter_store_summary,
        "unreturned_borrows": unreturned_borrows[:5],
        "pending_borrows": pending_borrows[:5],
        "pending_corrections": pending_corrections[:5],
        "recent_logs": recent_logs,
    }


def get_reminders_data(scoped_store_id: int | None = None, days_ahead: int = 30) -> dict:
    """Mengelompokkan pengingat jatuh tempo H-30, H-14, H-7, H, dan H+1+ sesuai batasan perusahaan."""
    all_active = list_receivables(scoped_store_id=scoped_store_id, include_cancelled=False)
    today = today_str()
    d_today = datetime.strptime(today, "%Y-%m-%d").date()

    overdue, h_today, h7, h14, h30, upcoming, no_payment_yet = [], [], [], [], [], [], []
    for rec in all_active:
        if rec["remaining_balance"] <= 0:
            continue
        days_left = rec["days_to_due"]
        if days_left < 0:
            overdue.append(rec)
        elif days_left == 0:
            h_today.append(rec)
            upcoming.append(rec)
        elif days_left <= 7:
            h7.append(rec)
            upcoming.append(rec)
        elif days_left <= 14:
            h14.append(rec)
            upcoming.append(rec)
        elif days_left <= days_ahead:
            h30.append(rec)
            upcoming.append(rec)

        if int(rec["down_payment"]) == 0 and int(rec["total_paid"]) == 0:
            no_payment_yet.append(rec)

    borrows_unret = list_borrow_requests(scoped_store_id=scoped_store_id, unreturned_only=True)
    borrow_overdue = [b for b in borrows_unret if b["is_overdue"] or b["effective_status"] == "bermasalah"]

    for lst in (overdue, h_today, h7, h14, h30, upcoming, no_payment_yet):
        lst.sort(key=lambda x: x["due_date"])
    borrow_overdue.sort(key=lambda x: x["target_return_date"])

    return {
        "days_ahead": days_ahead,
        "overdue": overdue,
        "h_today": h_today,
        "h7": h7,
        "h14": h14,
        "h30": h30,
        "upcoming": upcoming,
        "no_payment_yet": no_payment_yet,
        "borrow_overdue": borrow_overdue,
    }


REPORT_TITLES = {
    "all": "Laporan Piutang",
    "payables": "Laporan Hutang",
    "by_store": "Laporan Perbandingan Per Perusahaan",
    "pinjaman_uang": "Laporan Piutang Pinjaman Uang",
    "penjualan_barang": "Laporan Piutang Penjualan Kredit",
    "external_consolidated": "Laporan Gabungan Piutang Eksternal (Konsolidasi)",
    "inter_store": "Laporan Transaksi Antarperusahaan (Internal)",
    "payments": "Laporan Pembayaran Hutang & Piutang",
    "borrows": "Laporan Peminjaman Barang Antarperusahaan",
    "item_returns": "Laporan Pengembalian Barang",
    "unreturned_items": "Laporan Barang Belum Dikembalikan",
    "overdue_all": "Laporan Keterlambatan (Hutang, Piutang & Barang)",
    "admin_activity": "Laporan Aktivitas Admin",
    "debtors": "Laporan Pihak Terkait (Debitur / Kreditur)",
    "unpaid": "Laporan Piutang Belum Lunas",
    "overdue": "Laporan Piutang Jatuh Tempo",
    "settled": "Laporan Pelunasan Piutang",
    "period": "Laporan Berdasarkan Rentang Tanggal",
}


def build_report(
    report_type: str = "all",
    scoped_store_id: int | None = None,
    date_from: str = "",
    date_to: str = "",
    category: str = "",
    receivable_type: str = "",
    status_filter: str = "",
    search: str = "",
    is_owner: bool = False,
) -> dict:
    """Menyusun dataset laporan lengkap dengan pemisahan ketat piutang eksternal vs internal."""
    if report_type not in REPORT_TITLES:
        report_type = "all"
    if report_type in ("by_store", "external_consolidated") and not is_owner:
        report_type = "all"

    title = REPORT_TITLES[report_type]

    # 1. Laporan Perbandingan Toko (Owner Only, mengeliminasi transaksi antar toko)
    if report_type == "by_store":
        stores = list_stores(active_only=False)
        columns = ["Kode Toko", "Nama Toko", "Status", "Debitur Aktif", "Jml Transaksi", "Piutang Eksternal", "Total Dibayar", "Sisa Piutang"]
        rows = []
        g_tot, g_pay, g_rem = 0, 0, 0
        for st in stores:
            if scoped_store_id is not None and st["id"] != scoped_store_id:
                continue
            g_tot += int(st["sum_total"])
            g_pay += int(st["total_received"])
            g_rem += int(st["remaining_balance"])
            rows.append({
                "cells": [
                    st["store_code"],
                    st["name"],
                    "Aktif" if st["is_active"] == 1 else "Nonaktif",
                    str(st["debtor_count"]),
                    str(st["tx_count"]),
                    format_rupiah(st["sum_total"]),
                    format_rupiah(st["total_received"]),
                    format_rupiah(st["remaining_balance"]),
                ],
                "raw": st,
            })
        summary = [
            ("Jumlah Toko", str(len(rows))),
            ("Total Piutang Eksternal (Non-Internal)", format_rupiah(g_tot)),
            ("Total Pembayaran Diterima", format_rupiah(g_pay)),
            ("Total Sisa Piutang Eksternal", format_rupiah(g_rem)),
        ]
        return {"report_type": report_type, "title": title, "columns": columns, "rows": rows, "summary": summary}

    # 2. Laporan Transaksi Internal Antar Toko (Terpisah dari Piutang Eksternal)
    if report_type == "inter_store":
        items = list_inter_store_transactions(
            scoped_store_id=scoped_store_id,
            status_filter=status_filter,
            date_from=date_from,
            date_to=date_to,
            search=search,
            include_cancelled=False,
        )
        columns = ["No. Transaksi", "Tanggal", "Jatuh Tempo", "Toko Pemberi", "Toko Penerima", "Jenis Internal", "Nominal", "Diselesaikan", "Sisa", "Status"]
        rows = []
        s_amt, s_set, s_rem = 0, 0, 0
        for it in items:
            s_amt += int(it["amount"])
            s_set += int(it["total_settled"])
            s_rem += int(it["remaining_balance"])
            rows.append({
                "cells": [
                    it["transaction_no"],
                    format_date_id(it["transaction_date"]),
                    format_date_id(it["due_date"]),
                    it["source_store_name"],
                    it["destination_store_name"],
                    it["internal_type_label"],
                    format_rupiah(it["amount"]),
                    format_rupiah(it["total_settled"]),
                    format_rupiah(it["remaining_balance"]),
                    it["status"],
                ],
                "raw": it,
            })
        summary = [
            ("Jumlah Transaksi Internal", str(len(items))),
            ("Total Nilai Antar Toko (Dieliminasi di Konsolidasi Eksternal)", format_rupiah(s_amt)),
            ("Total Diselesaikan", format_rupiah(s_set)),
            ("Sisa Kewajiban Internal", format_rupiah(s_rem)),
        ]
        return {"report_type": report_type, "title": title, "columns": columns, "rows": rows, "summary": summary}

    # 3. Laporan Debitur
    if report_type == "debtors":
        debtors = list_debtors(scoped_store_id=scoped_store_id, search=search, category=category)
        columns = ["Kode Debitur", "Toko", "Nama Debitur", "Kategori", "Telepon", "Jml Transaksi", "Total Piutang", "Dibayar", "Sisa Piutang"]
        rows = []
        s_tot, s_rec, s_rem = 0, 0, 0
        for d in debtors:
            s_tot += int(d["sum_total"])
            s_rec += int(d["total_received"])
            s_rem += int(d["remaining_balance"])
            rows.append({
                "cells": [
                    d["debtor_code"],
                    d["store_name"],
                    d["name"],
                    d["category_label"],
                    d["phone"],
                    str(d["tx_count"]),
                    format_rupiah(d["sum_total"]),
                    format_rupiah(d["total_received"]),
                    format_rupiah(d["remaining_balance"]),
                ],
                "raw": d,
            })
        summary = [
            ("Jumlah Debitur", str(len(debtors))),
            ("Total Nilai Piutang", format_rupiah(s_tot)),
            ("Total Dibayar", format_rupiah(s_rec)),
            ("Total Sisa Piutang", format_rupiah(s_rem)),
        ]
        return {"report_type": report_type, "title": title, "columns": columns, "rows": rows, "summary": summary}

    # 4. Laporan Pembayaran
    if report_type == "payments":
        payments = list_payments(
            scoped_store_id=scoped_store_id,
            search=search,
            date_from=date_from,
            date_to=date_to,
        )
        columns = ["No. Pembayaran", "Toko", "Tgl Bayar", "No. Transaksi", "Debitur", "Metode", "Nominal", "Status", "Petugas"]
        rows = []
        valid_total = 0
        for p in payments:
            if p["is_voided"] == 0:
                valid_total += int(p["amount"])
            rows.append({
                "cells": [
                    p["payment_no"],
                    p["store_name"],
                    format_date_id(p["payment_date"]),
                    p["transaction_no"],
                    p["debtor_name"],
                    p["method_label"],
                    format_rupiah(p["amount"]),
                    "Dibatalkan/Void" if p["is_voided"] == 1 else "Sah",
                    p["admin_name"] or "-",
                ],
                "raw": p,
            })
        summary = [
            ("Total Record Pembayaran", str(len(payments))),
            ("Total Pembayaran Sah Diterima", format_rupiah(valid_total)),
        ]
        return {"report_type": report_type, "title": title, "columns": columns, "rows": rows, "summary": summary}

    # 5. Laporan Hutang (Payables)
    if report_type == "payables":
        recs = list_receivables(
            scoped_store_id=scoped_store_id,
            search=search,
            receivable_type=receivable_type,
            status_filter=status_filter,
            category=category,
            date_from=date_from,
            date_to=date_to,
            include_cancelled=False,
            entry_type="hutang",
        )
        columns = ["No. Transaksi", "Perusahaan", "Sumber", "Pihak Terkait", "Kategori", "Tanggal", "Jatuh Tempo", "Total", "Dibayar", "Sisa", "Status"]
        rows = []
        s_tot, s_rec, s_rem = 0, 0, 0
        for r in recs:
            s_tot += int(r["total_amount"])
            s_rec += int(r["total_received"])
            s_rem += int(r["remaining_balance"])
            rows.append({
                "cells": [
                    r["transaction_no"],
                    r["store_name"],
                    r["source_label"],
                    r["debtor_name"],
                    r["category_label"],
                    format_date_id(r["transaction_date"]),
                    format_date_id(r["due_date"]),
                    format_rupiah(r["total_amount"]),
                    format_rupiah(r["total_received"]),
                    format_rupiah(r["remaining_balance"]),
                    r["status"],
                ],
                "raw": r,
            })
        summary = [
            ("Jumlah Transaksi Hutang", str(len(recs))),
            ("Total Nilai Hutang", format_rupiah(s_tot)),
            ("Total Sudah Dibayar", format_rupiah(s_rec)),
            ("Total Sisa Hutang", format_rupiah(s_rem)),
        ]
        return {"report_type": report_type, "title": title, "columns": columns, "rows": rows, "summary": summary}

    # 6. Laporan Peminjaman Barang & Barang Belum Dikembalikan
    if report_type in ("borrows", "unreturned_items"):
        borrows = list_borrow_requests(
            scoped_store_id=scoped_store_id,
            status_filter=status_filter,
            date_from=date_from,
            date_to=date_to,
            search=search,
            unreturned_only=(report_type == "unreturned_items"),
        )
        columns = ["No. Peminjaman", "Pemilik Barang", "Peminjam", "Daftar Barang", "Tgl Pinjam", "Target Kembali", "Dipinjam", "Baik", "Rusak", "Hilang", "Belum Kembali", "Status"]
        rows = []
        tot_b, tot_unret, tot_issue = 0, 0, 0
        for b in borrows:
            tot_b += int(b["total_borrowed"])
            tot_unret += int(b["total_unreturned"])
            tot_issue += int(b["total_damaged"]) + int(b["total_lost"])
            rows.append({
                "cells": [
                    b["request_no"],
                    b["owner_store_name"],
                    b["borrower_store_name"],
                    b["items_summary"],
                    format_date_id(b["borrow_date"]),
                    format_date_id(b["target_return_date"]),
                    str(b["total_borrowed"]),
                    str(b["total_good"]),
                    str(b["total_damaged"]),
                    str(b["total_lost"]),
                    str(b["total_unreturned"]),
                    b["status_label"],
                ],
                "raw": b,
            })
        summary = [
            ("Jumlah Peminjaman", str(len(borrows))),
            ("Total Unit Dipinjam", str(tot_b)),
            ("Total Unit Belum Dikembalikan", str(tot_unret)),
            ("Total Unit Rusak / Hilang", str(tot_issue)),
        ]
        return {"report_type": report_type, "title": title, "columns": columns, "rows": rows, "summary": summary}

    # 7. Laporan Pengembalian Barang
    if report_type == "item_returns":
        rets = list_item_returns_report(
            scoped_store_id=scoped_store_id,
            date_from=date_from,
            date_to=date_to,
            search=search,
        )
        columns = ["No. Kembali", "No. Pinjam", "Tgl Kembali", "Pemilik", "Peminjam", "Barang", "Jml", "Kondisi", "Keterangan", "Dicatat Oleh"]
        rows = []
        tot_qty = 0
        for rt in rets:
            tot_qty += int(rt["quantity_returned"])
            rows.append({
                "cells": [
                    rt["return_no"],
                    rt["request_no"],
                    format_date_id(rt["return_date"]),
                    rt["owner_store_name"],
                    rt["borrower_store_name"],
                    f"{rt['item_name']} ({rt['unit']})",
                    str(rt["quantity_returned"]),
                    rt["condition_label"],
                    rt["detail_notes"] or rt["return_notes"] or "-",
                    rt["recorded_by_name"] or "-",
                ],
                "raw": rt,
            })
        summary = [
            ("Jumlah Baris Pengembalian", str(len(rets))),
            ("Total Unit Tercatat Kembali / Rusak / Hilang", str(tot_qty)),
        ]
        return {"report_type": report_type, "title": title, "columns": columns, "rows": rows, "summary": summary}

    # 8. Laporan Keterlambatan Gabungan (Hutang, Piutang, Antarperusahaan, Barang)
    if report_type == "overdue_all":
        columns = ["Kategori", "No. Referensi", "Perusahaan", "Pihak / Lawan", "Target / Jatuh Tempo", "Terlambat", "Nilai / Sisa", "Status"]
        rows = []
        over_recs = list_receivables(scoped_store_id=scoped_store_id, status_filter="overdue", search=search, include_cancelled=False)
        for r in over_recs:
            rows.append({
                "cells": [
                    r["entry_label"],
                    r["transaction_no"],
                    r["store_name"],
                    r["debtor_name"],
                    format_date_id(r["due_date"]),
                    f"{abs(r['days_to_due'])} hari",
                    format_rupiah(r["remaining_balance"]),
                    r["status"],
                ],
                "raw": r,
            })
        over_inter = list_inter_store_transactions(scoped_store_id=scoped_store_id, status_filter="overdue", search=search, include_cancelled=False)
        for it in over_inter:
            rows.append({
                "cells": [
                    "Antarperusahaan",
                    it["transaction_no"],
                    it["source_store_name"],
                    it["destination_store_name"],
                    format_date_id(it["due_date"]),
                    f"{abs(it['days_to_due'])} hari",
                    format_rupiah(it["remaining_balance"]),
                    it["status"],
                ],
                "raw": it,
            })
        over_borrows = [b for b in list_borrow_requests(scoped_store_id=scoped_store_id, search=search, unreturned_only=True) if b["is_overdue"]]
        for b in over_borrows:
            rows.append({
                "cells": [
                    "Peminjaman Barang",
                    b["request_no"],
                    b["owner_store_name"],
                    b["borrower_store_name"],
                    format_date_id(b["target_return_date"]),
                    "Melewati target",
                    f"{b['total_unreturned']} item belum kembali",
                    b["status_label"],
                ],
                "raw": b,
            })
        summary = [
            ("Hutang/Piutang Terlambat", str(len(over_recs))),
            ("Antarperusahaan Terlambat", str(len(over_inter))),
            ("Peminjaman Barang Terlambat", str(len(over_borrows))),
            ("Total Keterlambatan", str(len(rows))),
        ]
        return {"report_type": report_type, "title": title, "columns": columns, "rows": rows, "summary": summary}

    # 9. Laporan Aktivitas Admin
    if report_type == "admin_activity":
        logs, _ = list_activity_logs(
            store_id=scoped_store_id,
            search=search,
            date_from=date_from,
            date_to=date_to,
            limit=500,
        )
        columns = ["Waktu", "Username", "Role", "Perusahaan", "Aksi", "Entitas", "Deskripsi"]
        rows = []
        for lg in logs:
            rows.append({
                "cells": [
                    format_date_id(lg["created_at"]),
                    lg["username"],
                    lg["role"].upper(),
                    lg["store_name"] or "Semua Perusahaan",
                    lg["action"],
                    lg["entity_type"],
                    lg["description"],
                ],
                "raw": lg,
            })
        summary = [
            ("Total Aktivitas Tercatat", str(len(logs))),
        ]
        return {"report_type": report_type, "title": title, "columns": columns, "rows": rows, "summary": summary}

    # 10. Laporan Berbasis Piutang Eksternal (all, pinjaman_uang, penjualan_barang, external_consolidated, unpaid, overdue, settled, period)
    eff_type = receivable_type
    eff_status = status_filter
    if report_type == "pinjaman_uang":
        eff_type = "pinjaman_uang"
    elif report_type == "penjualan_barang":
        eff_type = "penjualan_barang"
    elif report_type == "unpaid":
        eff_status = "active_unpaid"
    elif report_type == "overdue":
        eff_status = "overdue"
    elif report_type == "settled":
        eff_status = "paid"

    recs = list_receivables(
        scoped_store_id=scoped_store_id,
        search=search,
        receivable_type=eff_type,
        status_filter=eff_status,
        category=category,
        date_from=date_from,
        date_to=date_to,
        include_cancelled=False,
        entry_type="piutang",
    )
    columns = ["No. Transaksi", "Toko", "Jenis", "Debitur", "Kategori", "Tanggal", "Jatuh Tempo", "Total", "Dibayar", "Sisa", "Status"]
    rows = []
    s_tot, s_rec, s_rem = 0, 0, 0
    for r in recs:
        s_tot += int(r["total_amount"])
        s_rec += int(r["total_received"])
        s_rem += int(r["remaining_balance"])
        rows.append({
            "cells": [
                r["transaction_no"],
                r["store_name"],
                r["type_label"],
                r["debtor_name"],
                r["category_label"],
                format_date_id(r["transaction_date"]),
                format_date_id(r["due_date"]),
                format_rupiah(r["total_amount"]),
                format_rupiah(r["total_received"]),
                format_rupiah(r["remaining_balance"]),
                r["status"],
            ],
            "raw": r,
        })
    summary = [
        ("Jumlah Transaksi Eksternal", str(len(recs))),
        ("Total Piutang Eksternal (Eliminasi Antar Toko)", format_rupiah(s_tot)),
        ("Total Pembayaran Diterima", format_rupiah(s_rec)),
        ("Total Sisa Piutang Eksternal", format_rupiah(s_rem)),
    ]
    return {"report_type": report_type, "title": title, "columns": columns, "rows": rows, "summary": summary}


def export_report_excel(report_data: dict, company_name: str, filter_desc: str) -> BytesIO:
    from app.services.excel_template_service import export_styled_report_excel
    return export_styled_report_excel(report_data, company_name, filter_desc)


def export_report_pdf(report_data: dict, company_name: str, filter_desc: str) -> BytesIO:
    out = BytesIO()
    doc = SimpleDocTemplate(
        out, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm, topMargin=12 * mm, bottomMargin=12 * mm
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("Title", parent=styles["Heading1"], fontSize=14, textColor=colors.HexColor("#0F294A"), spaceAfter=4)
    meta_style = ParagraphStyle("Meta", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#475569"), spaceAfter=8)
    cell_style = ParagraphStyle("Cell", parent=styles["Normal"], fontSize=7.5, leading=9.5, textColor=colors.HexColor("#0F172A"))
    head_style = ParagraphStyle("Head", parent=styles["Normal"], fontSize=8, leading=9.5, textColor=colors.white, fontName="Helvetica-Bold")

    elements = [
        Paragraph(f"{company_name} — {report_data['title']}", title_style),
        Paragraph(f"Filter: {filter_desc} | Tanggal Cetak: {format_date_id(today_str())}", meta_style),
    ]

    summary_rows = [[Paragraph(f"<b>{k}</b>", cell_style), Paragraph(v, cell_style)] for k, v in report_data["summary"]]
    sum_tbl = Table(summary_rows, colWidths=[95 * mm, 65 * mm], hAlign="LEFT")
    sum_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EFF6FF")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#BFDBFE")),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#DBEAFE")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.extend([sum_tbl, Spacer(1, 8)])

    table_data = [[Paragraph(c, head_style) for c in report_data["columns"]]]
    if report_data["rows"]:
        for r in report_data["rows"]:
            table_data.append([Paragraph(str(v), cell_style) for v in r["cells"]])
    else:
        empty = [Paragraph("Tidak ada data.", cell_style)] + [Paragraph("", cell_style) for _ in range(len(report_data["columns"]) - 1)]
        table_data.append(empty)

    usable = landscape(A4)[0] - 20 * mm
    col_count = max(1, len(report_data["columns"]))
    # Hitung bobot lebar kolom proporsional berdasarkan isi aktual agar kolom kecil ramping & deskripsi lega
    weights = []
    for idx, col_title in enumerate(report_data["columns"]):
        max_len = len(str(col_title))
        for r in report_data["rows"][:200]:
            cell_len = len(str(r["cells"][idx])) if idx < len(r["cells"]) else 0
            if cell_len > max_len:
                max_len = cell_len
        weights.append(max(6, min(38, max_len)))
    total_w = sum(weights) or 1
    col_widths = [usable * (w / total_w) for w in weights]
    tbl = Table(table_data, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F294A")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#E2E8F0")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(tbl)
    doc.build(elements)
    out.seek(0)
    return out
