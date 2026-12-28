import json
import os
import re
import uuid
from datetime import datetime
from urllib.parse import quote
from urllib import error as urllib_error
from urllib import request as urllib_request
from flask import current_app, g, request, session
from app.database.connection import get_db, now_str, today_str


MONTH_NAMES_ID = {
    1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "Mei", 6: "Jun",
    7: "Jul", 8: "Agu", 9: "Sep", 10: "Okt", 11: "Nov", 12: "Des",
}

DEBTOR_CATEGORIES = {
    "perorangan": "Perorangan",
    "kantor_instansi": "Kantor / Instansi",
    "toko_rekanan": "Toko Rekanan Eksternal",
}

ENTRY_TYPES = {
    "piutang": "Piutang",
    "hutang": "Hutang",
}

RECEIVABLE_TYPES = {
    "pinjaman_uang": "Pinjaman Uang",
    "penjualan_barang": "Penjualan Barang",
}

SOURCE_TYPES = {
    "pinjaman_uang": "Pinjaman Uang",
    "penjualan_barang": "Penjualan Barang Kredit",
    "pembelian_barang": "Pembelian Barang Kredit",
    "transaksi_eksternal": "Transaksi Individu / Eksternal",
    "transaksi_antarperusahaan": "Transaksi Antarperusahaan",
}

INTERNAL_TYPES = {
    "pinjaman_dana": "Pinjaman Dana Antarperusahaan",
    "pemindahan_wajib_kembali": "Pemindahan Dana (Wajib Pengembalian)",
    "barang_belum_lunas": "Transaksi Barang Antarperusahaan Belum Lunas",
}

BORROW_STATUS_META = {
    "menunggu_persetujuan": ("Menunggu Persetujuan", "badge-warning"),
    "disetujui": ("Disetujui", "badge-info"),
    "sedang_dipinjam": ("Sedang Dipinjam", "badge-info"),
    "pengembalian_sebagian": ("Pengembalian Sebagian", "badge-warning"),
    "terlambat": ("Terlambat", "badge-danger"),
    "selesai": ("Selesai", "badge-success"),
    "ditolak": ("Ditolak", "badge-neutral"),
    "bermasalah": ("Bermasalah (Rusak/Hilang)", "badge-danger"),
}

ITEM_CONDITIONS = {
    "baik": "Baik",
    "rusak": "Rusak",
    "hilang": "Hilang",
}

CORRECTION_STATUS_META = {
    "pending": ("Menunggu Persetujuan", "badge-warning"),
    "approved": ("Disetujui", "badge-info"),
    "applied": ("Diterapkan", "badge-success"),
    "rejected": ("Ditolak", "badge-danger"),
}

PAYMENT_METHODS = {
    "tunai": "Tunai",
    "transfer": "Transfer Bank",
    "qris": "QRIS",
    "lainnya": "Lainnya",
}

ALLOWED_UPLOAD_EXTENSIONS = {"png", "jpg", "jpeg", "pdf"}
MAX_UPLOAD_BYTES = 5 * 1024 * 1024

_EXT_MIME_MAP = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "pdf": "application/pdf",
}


def format_rupiah(amount) -> str:
    """Memformat integer Rupiah dengan pemisah ribuan titik."""
    try:
        val = int(amount or 0)
    except (TypeError, ValueError):
        val = 0
    sign = "-" if val < 0 else ""
    formatted = f"{abs(val):,}".replace(",", ".")
    return f"{sign}Rp {formatted}"


def format_date_id(value: str) -> str:
    """Memformat string YYYY-MM-DD (atau datetime) ke format tanggal Indonesia."""
    if not value:
        return "-"
    raw = str(value).strip()
    date_part = raw[:10]
    time_part = raw[11:19] if len(raw) >= 19 else ""
    try:
        dt = datetime.strptime(date_part, "%Y-%m-%d")
        month = MONTH_NAMES_ID.get(dt.month, str(dt.month))
        res = f"{dt.day:02d} {month} {dt.year}"
        if time_part:
            res = f"{res} {time_part}"
        return res
    except ValueError:
        return raw


def parse_rupiah_int(raw, field_name: str, allow_zero: bool = False) -> int:
    """Memvalidasi dan mengubah input nominal menjadi integer Rupiah."""
    if raw is None:
        if allow_zero:
            return 0
        raise ValueError(f"{field_name} wajib diisi.")
    text = str(raw).strip()
    if text == "":
        if allow_zero:
            return 0
        raise ValueError(f"{field_name} wajib diisi.")
    cleaned = re.sub(r"(?i)rp|\s", "", text)
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+", cleaned):
        cleaned = cleaned.replace(".", "")
    elif re.fullmatch(r"-?\d{1,3}(,\d{3})+", cleaned):
        cleaned = cleaned.replace(",", "")

    if not re.fullmatch(r"-?\d+", cleaned):
        raise ValueError(f"{field_name} harus berupa bilangan bulat dalam satuan Rupiah.")

    val = int(cleaned)
    if allow_zero:
        if val < 0:
            raise ValueError(f"{field_name} tidak boleh negatif.")
    else:
        if val <= 0:
            raise ValueError(f"{field_name} harus lebih dari Rp 0.")
    return val


def validate_date_str(raw: str, field_name: str) -> str:
    """Memvalidasi format tanggal YYYY-MM-DD."""
    text = (raw or "").strip()
    if not text:
        raise ValueError(f"{field_name} wajib diisi.")
    try:
        datetime.strptime(text, "%Y-%m-%d")
        return text
    except ValueError:
        raise ValueError(f"Format {field_name} tidak valid (gunakan YYYY-MM-DD).")


def compute_receivable_metrics(
    total_amount: int,
    down_payment: int,
    total_paid: int,
    due_date: str,
    is_cancelled: int = 0,
    ref_date: str | None = None,
) -> dict:
    """
    Menghitung saldo dan status otomatis sesuai prioritas resmi:
    1. Saldo 0 -> LUNAS
    2. Saldo > 0 & due_date < hari ini -> JATUH TEMPO
    3. Sudah ada pembayaran (DP > 0 atau total_paid > 0) & saldo > 0 -> CICILAN
    4. Selain itu -> BELUM LUNAS
    """
    total_amount = int(total_amount or 0)
    down_payment = int(down_payment or 0)
    total_paid = int(total_paid or 0)
    total_received = down_payment + total_paid
    remaining_balance = max(0, total_amount - total_received)

    ref = ref_date or today_str()
    try:
        d_due = datetime.strptime(due_date[:10], "%Y-%m-%d").date()
        d_ref = datetime.strptime(ref[:10], "%Y-%m-%d").date()
        days_to_due = (d_due - d_ref).days
    except (ValueError, TypeError):
        days_to_due = 0

    if int(is_cancelled or 0) == 1:
        status = "DIBATALKAN"
        status_code = "cancelled"
        badge_class = "badge-neutral"
    elif remaining_balance <= 0:
        status = "LUNAS"
        status_code = "paid"
        badge_class = "badge-success"
    elif due_date < ref:
        status = "JATUH TEMPO"
        status_code = "overdue"
        badge_class = "badge-danger"
    elif down_payment > 0 or total_paid > 0:
        status = "CICILAN"
        status_code = "installment"
        badge_class = "badge-warning"
    else:
        status = "BELUM LUNAS"
        status_code = "unpaid"
        badge_class = "badge-info"

    progress_pct = min(100, round((total_received / total_amount) * 100)) if total_amount > 0 else 0

    return {
        "total_received": total_received,
        "remaining_balance": remaining_balance,
        "status": status,
        "status_code": status_code,
        "badge_class": badge_class,
        "days_to_due": days_to_due,
        "progress_pct": progress_pct,
    }


def _validate_file_signature(header: bytes, ext: str) -> bool:
    if ext == "png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in ("jpg", "jpeg"):
        return header.startswith(b"\xff\xd8\xff")
    if ext == "pdf":
        return header.startswith(b"%PDF-")
    return False


def supabase_storage_enabled() -> bool:
    """True jika konfigurasi Supabase Storage tersedia di environment server."""
    return bool(
        current_app.config.get("SUPABASE_URL")
        and current_app.config.get("SUPABASE_SERVICE_ROLE_KEY")
    )


def _supabase_auth_headers(key: str) -> dict:
    """Mendukung secret key baru (sb_secret_*) maupun legacy service_role JWT."""
    if key.startswith("sb_secret_"):
        return {"apikey": key}
    return {"Authorization": f"Bearer {key}", "apikey": key}


def upload_bytes_to_supabase(rel_path: str, data: bytes, mime_type: str) -> None:
    """Mengunggah file bukti ke private bucket Supabase Storage (server-side only)."""
    base_url = current_app.config["SUPABASE_URL"].rstrip("/")
    key = current_app.config["SUPABASE_SERVICE_ROLE_KEY"]
    bucket = current_app.config.get("SUPABASE_STORAGE_BUCKET", "attachments")
    object_url = f"{base_url}/storage/v1/object/{quote(bucket)}/{quote(rel_path, safe='/')}"
    headers = {
        **_supabase_auth_headers(key),
        "Content-Type": mime_type or "application/octet-stream",
        "x-upsert": "true",
    }
    req = urllib_request.Request(
        object_url,
        data=data,
        method="POST",
        headers=headers,
    )
    try:
        with urllib_request.urlopen(req, timeout=20) as resp:
            if resp.status not in (200, 201):
                raise ValueError("Gagal mengunggah file bukti ke penyimpanan cloud.")
    except urllib_error.HTTPError as exc:
        raise ValueError(f"Gagal mengunggah file bukti ke Supabase Storage (HTTP {exc.code}).") from exc
    except urllib_error.URLError as exc:
        raise ValueError("Koneksi ke Supabase Storage gagal. Coba beberapa saat lagi.") from exc


def download_bytes_from_supabase(rel_path: str) -> tuple[bytes, str] | None:
    """Mengunduh file bukti dari private bucket Supabase Storage."""
    base_url = current_app.config["SUPABASE_URL"].rstrip("/")
    key = current_app.config["SUPABASE_SERVICE_ROLE_KEY"]
    bucket = current_app.config.get("SUPABASE_STORAGE_BUCKET", "attachments")
    object_url = f"{base_url}/storage/v1/object/authenticated/{quote(bucket)}/{quote(rel_path, safe='/')}"
    req = urllib_request.Request(
        object_url,
        method="GET",
        headers=_supabase_auth_headers(key),
    )
    try:
        with urllib_request.urlopen(req, timeout=20) as resp:
            if resp.status == 200:
                ctype = resp.headers.get("Content-Type", "application/octet-stream")
                return resp.read(), ctype
            return None
    except urllib_error.HTTPError as exc:
        if exc.code == 404:
            return None
        return None
    except urllib_error.URLError:
        return None


def save_attachment_with_meta(file_storage, subfolder: str) -> dict | None:
    """Menyimpan bukti dokumen dengan validasi ekstensi, ukuran, dan magic bytes file."""
    if not file_storage or not getattr(file_storage, "filename", ""):
        return None
    filename = os.path.basename(file_storage.filename.strip())
    if "." not in filename:
        raise ValueError("File bukti harus memiliki ekstensi (.jpg, .jpeg, .png, atau .pdf).")
    ext = filename.rsplit(".", 1)[1].lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise ValueError("Format file bukti hanya mendukung PNG, JPG, JPEG, atau PDF.")

    stream = file_storage.stream
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(0)
    if size <= 0:
        raise ValueError("File bukti tidak boleh kosong.")
    max_bytes = int(current_app.config.get("MAX_CONTENT_LENGTH") or MAX_UPLOAD_BYTES)
    if size > max_bytes:
        raise ValueError(f"Ukuran file bukti melebihi batas maksimal ({max_bytes // (1024 * 1024)} MB).")

    header = stream.read(16)
    stream.seek(0)
    if not _validate_file_signature(header, ext):
        raise ValueError(f"Isi file tidak sesuai dengan format .{ext.upper()}. Pastikan file bukti asli dan tidak rusak.")

    unique_name = f"{uuid.uuid4().hex}.{ext}"
    rel_path = f"{subfolder}/{unique_name}"
    mime_type = _EXT_MIME_MAP.get(ext, "application/octet-stream")

    if supabase_storage_enabled():
        upload_bytes_to_supabase(rel_path, stream.read(), mime_type)
    else:
        base_upload = current_app.config["UPLOAD_FOLDER"]
        target_dir = os.path.join(base_upload, subfolder)
        os.makedirs(target_dir, exist_ok=True)
        full_path = os.path.join(target_dir, unique_name)
        file_storage.save(full_path)

    return {
        "file_path": rel_path,
        "original_name": filename,
        "mime_type": mime_type,
        "file_size": size,
    }


def save_attachment(file_storage, subfolder: str) -> str:
    """Menyimpan bukti dokumen/pembayaran secara aman di luar folder static publik."""
    meta = save_attachment_with_meta(file_storage, subfolder)
    return meta["file_path"] if meta else ""


def record_attachment(db, entity_type: str, entity_id: int, store_id: int | None, meta: dict | None, user_id: int | None) -> None:
    """Menyimpan metadata lampiran ke tabel transaction_attachments."""
    if not meta:
        return
    db.execute(
        """
        INSERT INTO transaction_attachments
            (entity_type, entity_id, store_id, original_name, file_path, mime_type, file_size, uploaded_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            entity_type,
            entity_id,
            store_id,
            meta.get("original_name", ""),
            meta["file_path"],
            meta.get("mime_type", ""),
            int(meta.get("file_size", 0)),
            user_id,
            now_str(),
        ),
    )


def create_notification(
    db,
    notif_type: str,
    title: str,
    message: str,
    store_id: int | None = None,
    for_owner: int = 0,
    severity: str = "info",
    entity_type: str = "",
    entity_id: int | None = None,
    link_url: str = "",
    reminder_stage: str = "",
    reminder_date: str | None = None,
    dedup_key: str | None = None,
) -> bool:
    """Membuat notifikasi ter-dedup sehingga pengingat pada tanggal yang sama tidak pernah ganda."""
    if sev := severity:
        if sev not in ("info", "warning", "danger", "success"):
            severity = "info"
    if dedup_key:
        exists = db.execute("SELECT 1 FROM notifications WHERE dedup_key = ?", (dedup_key,)).fetchone()
        if exists:
            return False
    sql = """
        INSERT INTO notifications (
            store_id, for_owner, notif_type, severity, title, message,
            entity_type, entity_id, link_url, reminder_stage, reminder_date, dedup_key, is_read, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
    """
    params = (
        store_id,
        int(bool(for_owner)),
        notif_type,
        severity,
        title,
        message,
        entity_type,
        entity_id,
        link_url,
        reminder_stage,
        reminder_date,
        dedup_key,
        now_str(),
    )
    if db.backend == "postgres":
        db.execute(sql + " ON CONFLICT (dedup_key) DO NOTHING", params)
    else:
        db.execute(sql.replace("INSERT INTO", "INSERT OR IGNORE INTO", 1), params)
    return True


def log_activity(
    action: str,
    entity_type: str,
    description: str,
    entity_id: int | None = None,
    details: dict | None = None,
    store_id: int | None = None,
    user_id: int | None = None,
    username: str | None = None,
    role: str | None = None,
    db=None,
) -> None:
    """Mencatat aktivitas penting lengkap dengan pengguna, toko terkait, waktu, dan detail perubahan."""
    conn = db if db is not None else get_db()
    uid = user_id if user_id is not None else session.get("user_id")
    uname = username or session.get("username") or "system"
    urole = role or session.get("role") or "system"
    sid = store_id
    if sid is None and g.get("user") is not None:
        sid = g.user.get("store_id")
    ip_addr = ""
    try:
        ip_addr = request.remote_addr or ""
    except RuntimeError:
        ip_addr = ""
    details_str = json.dumps(details or {}, ensure_ascii=False)
    conn.execute(
        """
        INSERT INTO activity_logs
            (user_id, username, role, store_id, action, entity_type, entity_id, description, details_json, ip_address, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (uid, uname, urole, sid, action, entity_type, entity_id, description, details_str, ip_addr, now_str()),
    )


def generate_next_code(db, table: str, column: str, prefix: str, pad: int = 4) -> str:
    """Menghasilkan nomor/kode unik berurutan berdasarkan prefix."""
    pattern = f"{prefix}%"
    row = db.execute(
        f"SELECT {column} AS code FROM {table} WHERE {column} LIKE ? ORDER BY id DESC LIMIT 1",
        (pattern,),
    ).fetchone()
    next_num = 1
    if row and row["code"]:
        suffix = row["code"][len(prefix):]
        if suffix.isdigit():
            next_num = int(suffix) + 1
    candidate = f"{prefix}{next_num:0{pad}d}"
    while db.execute(f"SELECT 1 FROM {table} WHERE {column} = ?", (candidate,)).fetchone():
        next_num += 1
        candidate = f"{prefix}{next_num:0{pad}d}"
    return candidate


def normalize_wa_phone(phone: str) -> str:
    """Mengubah nomor telepon Indonesia (08xx / +628xx) ke format wa.me (628xx)."""
    digits = re.sub(r"\D", "", str(phone or ""))
    if not digits:
        return ""
    if digits.startswith("0"):
        digits = "62" + digits[1:]
    elif digits.startswith("8"):
        digits = "62" + digits
    if len(digits) < 9:
        return ""
    return digits


def build_wa_reminder_url(
    phone: str,
    debtor_name: str,
    tx_no: str,
    store_name: str,
    remaining_balance,
    due_date: str,
    entry_type: str = "piutang",
) -> str:
    """Membuat tautan WhatsApp pengingat tagihan/jatuh tempo ter-encode."""
    wa_phone = normalize_wa_phone(phone)
    if not wa_phone:
        return ""
    nominal_txt = format_rupiah(remaining_balance)
    due_txt = format_date_id(due_date)
    if entry_type == "hutang":
        msg = (
            f"Halo {debtor_name}, kami dari {store_name} ingin mengonfirmasi terkait transaksi "
            f"{tx_no} sebesar {nominal_txt} dengan jatuh tempo {due_txt}. Terima kasih."
        )
    else:
        msg = (
            f"Halo {debtor_name}, kami dari {store_name} mengingatkan dengan hormat terkait tagihan "
            f"{tx_no} sebesar {nominal_txt} yang jatuh tempo pada {due_txt}. Terima kasih."
        )
    return f"https://wa.me/{wa_phone}?text={quote(msg)}"


def paginate_list(items: list, page_raw, per_page: int = 20) -> tuple[list, dict]:
    """Memecah list hasil query menjadi halaman ringan dengan metadata navigasi."""
    total = len(items)
    per_page = max(1, int(per_page))
    total_pages = max(1, (total + per_page - 1) // per_page)
    try:
        page = int(page_raw or 1)
    except (TypeError, ValueError):
        page = 1
    page = max(1, min(page, total_pages))

    start = (page - 1) * per_page
    end = min(total, start + per_page)
    sliced = items[start:end]

    if total_pages <= 7:
        pages = list(range(1, total_pages + 1))
    else:
        pages = [1]
        if page > 3:
            pages.append("...")
        for p in range(max(2, page - 1), min(total_pages - 1, page + 1) + 1):
            pages.append(p)
        if page < total_pages - 2:
            pages.append("...")
        pages.append(total_pages)

    return sliced, {
        "page": page,
        "per_page": per_page,
        "total": total,
        "total_pages": total_pages,
        "start_idx": start + 1 if total > 0 else 0,
        "end_idx": end,
        "has_prev": page > 1,
        "has_next": page < total_pages,
        "pages": pages,
    }
