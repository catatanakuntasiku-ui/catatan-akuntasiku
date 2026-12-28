import os
import sqlite3
from datetime import datetime
from flask import current_app
from app.utils import log_activity


def _backup_dir() -> str:
    db_path = current_app.config["DATABASE_PATH"]
    bdir = os.path.join(os.path.dirname(db_path), "backups")
    os.makedirs(bdir, exist_ok=True)
    return bdir


def create_sqlite_backup(tag: str = "manual", actor_log: bool = False) -> str | None:
    """Membuat backup hot-safe SQLite menggunakan API sqlite3.backup()."""
    if (current_app.config.get("DATABASE_URL") or "").startswith(("postgresql://", "postgres://")):
        return None
    src_path = current_app.config["DATABASE_PATH"]
    if not os.path.exists(src_path):
        return None

    bdir = _backup_dir()
    if tag == "auto":
        day_str = datetime.now().strftime("%Y%m%d")
        filename = f"piutang_auto_{day_str}.db"
        dest_path = os.path.join(bdir, filename)
        if os.path.exists(dest_path):
            return filename
    else:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"piutang_manual_{ts}.db"
        dest_path = os.path.join(bdir, filename)

    src = sqlite3.connect(src_path, timeout=15.0)
    dst = sqlite3.connect(dest_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    # Simpan maksimal 14 backup otomatis terbaru
    if tag == "auto":
        autos = sorted(
            f for f in os.listdir(bdir) if f.startswith("piutang_auto_") and f.endswith(".db")
        )
        for old in autos[:-14]:
            try:
                os.remove(os.path.join(bdir, old))
            except OSError:
                pass

    if actor_log:
        try:
            log_activity(
                action="BACKUP_DATABASE",
                entity_type="system",
                store_id=None,
                description=f"Membuat backup database: {filename}",
            )
        except Exception:
            pass
    return filename


def list_backups() -> list[dict]:
    if (current_app.config.get("DATABASE_URL") or "").startswith(("postgresql://", "postgres://")):
        return []
    bdir = _backup_dir()
    items = []
    for fn in sorted(os.listdir(bdir), reverse=True):
        if not fn.endswith(".db"):
            continue
        fp = os.path.join(bdir, fn)
        st = os.stat(fp)
        items.append({
            "filename": fn,
            "size_kb": max(1, st.st_size // 1024),
            "modified_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        })
    return items[:20]


# Urutan tabel bisnis & nama sheet Excel (maks 31 karakter).
# Kolom password_hash sengaja dikecualikan demi keamanan.
EXCEL_EXPORT_TABLES = [
    ("stores", "Perusahaan", None),
    ("users", "Pengguna", {"password_hash"}),
    ("debtor_identities", "Identitas_Grup", None),
    ("debtors", "Pihak_Terkait", None),
    ("receivables", "Hutang_Piutang", None),
    ("receivable_details", "Detail_Barang", None),
    ("payments", "Pembayaran", None),
    ("inter_store_transactions", "Antarperusahaan", None),
    ("inter_store_settlements", "Pelunasan_Antar", None),
    ("company_items", "Master_Barang", None),
    ("borrow_requests", "Peminjaman_Barang", None),
    ("borrow_items", "Item_Peminjaman", None),
    ("item_returns", "Pengembalian_Barang", None),
    ("item_return_details", "Detail_Pengembalian", None),
    ("correction_requests", "Pengajuan_Koreksi", None),
    ("correction_approvals", "Persetujuan_Koreksi", None),
    ("notifications", "Notifikasi", None),
    ("transaction_attachments", "Lampiran", None),
    ("activity_logs", "Audit_Log", None),
    ("schema_migrations", "Migrasi_DB", None),
]


def export_database_excel(db, mode_label: str = "OPERASIONAL"):
    """Mengonversi seluruh tabel database aktif ke satu file Excel (.xlsx) multi-sheet."""
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws_sum = wb.active
    ws_sum.title = "Ringkasan"

    navy_fill = PatternFill(start_color="0F294A", end_color="0F294A", fill_type="solid")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws_sum["A1"] = f"Export Database — {mode_label}"
    ws_sum["A1"].font = Font(name="Calibri", size=14, bold=True, color="0F294A")
    ws_sum["A2"] = f"Waktu Export: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} (kolom password_hash dikecualikan)"
    ws_sum["A2"].font = Font(name="Calibri", size=10, italic=True, color="475569")

    sum_headers = ["No", "Nama Sheet", "Nama Tabel", "Jumlah Baris"]
    for c_idx, h in enumerate(sum_headers, start=1):
        cell = ws_sum.cell(row=4, column=c_idx, value=h)
        cell.fill = navy_fill
        cell.font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border

    sum_row = 5
    for idx, (table_name, sheet_name, excluded) in enumerate(EXCEL_EXPORT_TABLES, start=1):
        # Cek apakah tabel ada di database saat ini
        if db.backend == "postgres":
            exists = db.execute(
                "SELECT 1 FROM information_schema.tables WHERE table_name = ?",
                (table_name,),
            ).fetchone()
        else:
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table_name,),
            ).fetchone()
        if not exists:
            continue

        # Ambil nama kolom
        if db.backend == "postgres":
            col_rows = db.execute(
                "SELECT column_name AS name FROM information_schema.columns WHERE table_name = ? ORDER BY ordinal_position",
                (table_name,),
            ).fetchall()
            all_cols = [r["name"] for r in col_rows]
        else:
            col_rows = db.execute(f"PRAGMA table_info({table_name})").fetchall()
            all_cols = [r["name"] for r in col_rows]

        cols = [c for c in all_cols if not excluded or c not in excluded]
        if not cols:
            continue

        order_sql = "ORDER BY id ASC" if "id" in cols else ("ORDER BY version ASC" if "version" in cols else "")
        select_cols = ", ".join(cols)
        rows = db.execute(f"SELECT {select_cols} FROM {table_name} {order_sql}").fetchall()

        # Tulis baris ringkasan
        for c_idx, val in enumerate((idx, sheet_name, table_name, len(rows)), start=1):
            c = ws_sum.cell(row=sum_row, column=c_idx, value=val)
            c.border = border
            if idx % 2 == 0:
                c.fill = zebra_fill
        sum_row += 1

        # Buat sheet tabel
        ws = wb.create_sheet(title=sheet_name[:31])
        for c_idx, col_name in enumerate(cols, start=1):
            cell = ws.cell(row=1, column=c_idx, value=col_name)
            cell.fill = navy_fill
            cell.font = Font(name="Calibri", size=10.5, bold=True, color="FFFFFF")
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = border

        col_widths = [len(c) for c in cols]
        for r_idx, row in enumerate(rows, start=2):
            for c_idx, col_name in enumerate(cols, start=1):
                val = row[col_name]
                if isinstance(val, (dict, list)):
                    val = str(val)
                cell = ws.cell(row=r_idx, column=c_idx, value=val)
                cell.border = border
                if r_idx % 2 == 1:
                    cell.fill = zebra_fill
                if val is not None:
                    vlen = len(str(val))
                    if vlen > col_widths[c_idx - 1]:
                        col_widths[c_idx - 1] = min(48, vlen)

        for c_idx, w in enumerate(col_widths, start=1):
            ws.column_dimensions[get_column_letter(c_idx)].width = max(12, min(48, w + 4))

        ws.freeze_panes = "A2"
        last_col = get_column_letter(len(cols))
        last_row = max(1, len(rows) + 1)
        ws.auto_filter.ref = f"A1:{last_col}{last_row}"

    ws_sum.column_dimensions["A"].width = 6
    ws_sum.column_dimensions["B"].width = 24
    ws_sum.column_dimensions["C"].width = 28
    ws_sum.column_dimensions["D"].width = 16
    ws_sum.freeze_panes = "A5"

    out = BytesIO()
    wb.save(out)
    out.seek(0)
    return out
