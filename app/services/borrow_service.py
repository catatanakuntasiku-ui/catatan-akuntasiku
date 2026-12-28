from flask import abort
from app.database.connection import get_db, now_str, today_str
from app.utils import (
    BORROW_STATUS_META,
    ITEM_CONDITIONS,
    create_notification,
    generate_next_code,
    log_activity,
    parse_rupiah_int,
    record_attachment,
    save_attachment_with_meta,
    validate_date_str,
)


def _compute_borrow_state(req: dict, items: list[dict], ref_date: str | None = None) -> dict:
    """Menghitung status efektif dan ringkasan kuantitas barang peminjaman secara akurat."""
    ref = ref_date or today_str()
    total_borrowed = 0
    total_good = 0
    total_damaged = 0
    total_lost = 0
    total_unreturned = 0

    for it in items:
        b = int(it["quantity_borrowed"] or 0)
        g = int(it["quantity_returned_good"] or 0)
        d = int(it["quantity_damaged"] or 0)
        l = int(it["quantity_lost"] or 0)
        unret = max(0, b - g - d - l)
        it["quantity_unreturned"] = unret
        it["quantity_accounted"] = g + d + l
        total_borrowed += b
        total_good += g
        total_damaged += d
        total_lost += l
        total_unreturned += unret

    stored_status = req["status"]
    effective_status = stored_status

    has_issue = (total_damaged + total_lost) > 0
    both_resolved = bool(req.get("owner_resolution_approved_by")) and bool(req.get("borrower_resolution_approved_by"))

    if stored_status not in ("menunggu_persetujuan", "disetujui", "ditolak", "selesai"):
        if total_borrowed > 0 and total_good == total_borrowed and not has_issue:
            effective_status = "selesai"
        elif has_issue and not both_resolved:
            effective_status = "bermasalah"
        elif total_unreturned == 0 and has_issue and both_resolved:
            effective_status = "selesai"
        elif req["target_return_date"] < ref and total_unreturned > 0:
            effective_status = "terlambat"
        elif (total_good + total_damaged + total_lost) > 0 and total_unreturned > 0:
            effective_status = "pengembalian_sebagian"
        else:
            effective_status = "sedang_dipinjam"

    label, badge = BORROW_STATUS_META.get(effective_status, (effective_status, "badge-neutral"))
    return {
        "effective_status": effective_status,
        "status_label": label,
        "badge_class": badge,
        "total_borrowed": total_borrowed,
        "total_good": total_good,
        "total_damaged": total_damaged,
        "total_lost": total_lost,
        "total_unreturned": total_unreturned,
        "has_issue": has_issue,
        "both_resolved": both_resolved,
        "is_overdue": effective_status == "terlambat"
        or (
            stored_status in ("sedang_dipinjam", "pengembalian_sebagian", "bermasalah", "terlambat")
            and req["target_return_date"] < ref
            and total_unreturned > 0
        ),
    }


def _assert_borrow_participant(req: dict, actor_user: dict) -> None:
    if actor_user["role"] == "owner":
        return
    my_sid = int(actor_user["store_id"])
    if int(req["owner_store_id"]) != my_sid and int(req["borrower_store_id"]) != my_sid:
        abort(403)


def list_company_items(scoped_store_id: int | None = None, active_only: bool = True) -> list[dict]:
    db = get_db()
    clauses = []
    params = []
    if scoped_store_id is not None:
        clauses.append("ci.store_id = ?")
        params.append(scoped_store_id)
    if active_only:
        clauses.append("ci.is_active = 1")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db.execute(
        f"""
        SELECT ci.*, s.name AS store_name, s.store_code
        FROM company_items ci
        JOIN stores s ON s.id = ci.store_id
        {where}
        ORDER BY ci.store_id ASC, ci.name ASC
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def create_company_item(data: dict, actor_user: dict) -> int:
    name = (data.get("name") or "").strip()
    unit = (data.get("unit") or "unit").strip()
    default_condition = (data.get("default_condition") or "baik").strip().lower()
    notes = (data.get("notes") or "").strip()
    if len(name) < 2:
        raise ValueError("Nama barang minimal 2 karakter.")
    if not unit:
        unit = "unit"
    if default_condition not in ITEM_CONDITIONS:
        default_condition = "baik"

    if actor_user["role"] == "manajemen":
        store_id = int(actor_user["store_id"])
    else:
        raw_sid = str(data.get("store_id") or "").strip()
        if not raw_sid.isdigit():
            raise ValueError("Pilih perusahaan pemilik barang.")
        store_id = int(raw_sid)

    db = get_db()
    ts = now_str()
    db.begin_immediate()
    try:
        code = generate_next_code(db, "company_items", "item_code", "BRG-", pad=4)
        item_id = db.insert_returning_id(
            """
            INSERT INTO company_items (store_id, item_code, name, unit, default_condition, notes, is_active, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (store_id, code, name, unit, default_condition, notes, actor_user["id"], ts, ts),
        )
        log_activity(
            action="CREATE_COMPANY_ITEM",
            entity_type="company_item",
            entity_id=item_id,
            store_id=store_id,
            description=f"Menambahkan referensi barang {code} - {name} ({unit})",
            db=db,
        )
        db.commit()
        return item_id
    except Exception:
        db.rollback()
        raise


def list_borrow_requests(
    scoped_store_id: int | None = None,
    status_filter: str = "",
    role_side: str = "",
    date_from: str = "",
    date_to: str = "",
    search: str = "",
    unreturned_only: bool = False,
) -> list[dict]:
    """Mengambil daftar peminjaman barang antarperusahaan dengan filter dan isolasi."""
    db = get_db()
    where_clauses = []
    params = []

    if scoped_store_id is not None:
        if role_side == "owner":
            where_clauses.append("b.owner_store_id = ?")
            params.append(scoped_store_id)
        elif role_side == "borrower":
            where_clauses.append("b.borrower_store_id = ?")
            params.append(scoped_store_id)
        else:
            where_clauses.append("(b.owner_store_id = ? OR b.borrower_store_id = ?)")
            params.extend([scoped_store_id, scoped_store_id])
    if date_from:
        where_clauses.append("b.borrow_date >= ?")
        params.append(date_from)
    if date_to:
        where_clauses.append("b.borrow_date <= ?")
        params.append(date_to)
    if search:
        kw = f"%{search.strip()}%"
        where_clauses.append(
            """(b.request_no LIKE ? OR b.description LIKE ? OR os.name LIKE ? OR bs.name LIKE ?
                OR EXISTS (SELECT 1 FROM borrow_items bi WHERE bi.borrow_request_id = b.id AND bi.item_name LIKE ?))"""
        )
        params.extend([kw, kw, kw, kw, kw])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    rows = db.execute(
        f"""
        SELECT
            b.*,
            os.name AS owner_store_name,
            os.store_code AS owner_store_code,
            bs.name AS borrower_store_name,
            bs.store_code AS borrower_store_code,
            ur.full_name AS requested_by_name,
            ua.full_name AS approved_by_name
        FROM borrow_requests b
        JOIN stores os ON os.id = b.owner_store_id
        JOIN stores bs ON bs.id = b.borrower_store_id
        LEFT JOIN users ur ON ur.id = b.requested_by
        LEFT JOIN users ua ON ua.id = b.approved_by
        {where_sql}
        ORDER BY b.borrow_date DESC, b.id DESC
        """,
        params,
    ).fetchall()

    results = []
    ref = today_str()
    for row in rows:
        item = dict(row)
        b_items = [
            dict(bi)
            for bi in db.execute(
                "SELECT * FROM borrow_items WHERE borrow_request_id = ? ORDER BY id ASC",
                (item["id"],),
            ).fetchall()
        ]
        metrics = _compute_borrow_state(item, b_items, ref)
        item.update(metrics)
        item["items"] = b_items
        item["items_summary"] = ", ".join(
            f"{bi['item_name']} ({bi['quantity_borrowed']} {bi['unit']})" for bi in b_items
        )

        if scoped_store_id is not None:
            item["my_side"] = "owner" if int(item["owner_store_id"]) == int(scoped_store_id) else "borrower"
            item["my_side_label"] = "Pemilik Barang" if item["my_side"] == "owner" else "Peminjam"
        else:
            item["my_side"] = "observer"
            item["my_side_label"] = f"{item['borrower_store_name']} meminjam dari {item['owner_store_name']}"

        if unreturned_only:
            if item["effective_status"] in ("ditolak", "selesai", "menunggu_persetujuan", "disetujui"):
                continue
            if item["total_unreturned"] <= 0 and not (item["has_issue"] and not item["both_resolved"]):
                continue
        if status_filter and item["effective_status"] != status_filter:
            continue
        results.append(item)
    return results


def get_borrow_detail(borrow_id: int, actor_user: dict) -> dict | None:
    db = get_db()
    row = db.execute(
        """
        SELECT
            b.*,
            os.name AS owner_store_name,
            os.store_code AS owner_store_code,
            bs.name AS borrower_store_name,
            bs.store_code AS borrower_store_code,
            ur.full_name AS requested_by_name,
            ua.full_name AS approved_by_name,
            uh.full_name AS handed_over_by_name,
            uor.full_name AS owner_resolution_approved_by_name,
            ubr.full_name AS borrower_resolution_approved_by_name
        FROM borrow_requests b
        JOIN stores os ON os.id = b.owner_store_id
        JOIN stores bs ON bs.id = b.borrower_store_id
        LEFT JOIN users ur ON ur.id = b.requested_by
        LEFT JOIN users ua ON ua.id = b.approved_by
        LEFT JOIN users uh ON uh.id = b.handed_over_by
        LEFT JOIN users uor ON uor.id = b.owner_resolution_approved_by
        LEFT JOIN users ubr ON ubr.id = b.borrower_resolution_approved_by
        WHERE b.id = ?
        """,
        (borrow_id,),
    ).fetchone()
    if not row:
        return None

    req = dict(row)
    _assert_borrow_participant(req, actor_user)

    items = [
        dict(bi)
        for bi in db.execute(
            "SELECT * FROM borrow_items WHERE borrow_request_id = ? ORDER BY id ASC",
            (borrow_id,),
        ).fetchall()
    ]
    req.update(_compute_borrow_state(req, items, today_str()))

    returns_rows = db.execute(
        """
        SELECT ir.*, u.full_name AS recorded_by_name
        FROM item_returns ir
        LEFT JOIN users u ON u.id = ir.recorded_by
        WHERE ir.borrow_request_id = ?
        ORDER BY ir.return_date DESC, ir.id DESC
        """,
        (borrow_id,),
    ).fetchall()
    returns = []
    for rr in returns_rows:
        rdict = dict(rr)
        details = [
            dict(d)
            for d in db.execute(
                """
                SELECT ird.*, bi.item_name, bi.unit
                FROM item_return_details ird
                JOIN borrow_items bi ON bi.id = ird.borrow_item_id
                WHERE ird.item_return_id = ?
                ORDER BY ird.id ASC
                """,
                (rdict["id"],),
            ).fetchall()
        ]
        for d in details:
            d["condition_label"] = ITEM_CONDITIONS.get(d["condition_status"], d["condition_status"])
        rdict["details"] = details
        returns.append(rdict)

    return {"borrow": req, "items": items, "returns": returns}


def _parse_borrow_items(items_raw: list[dict]) -> list[dict]:
    parsed = []
    for idx, raw in enumerate(items_raw or [], start=1):
        name = (raw.get("item_name") or "").strip()
        qty_raw = str(raw.get("quantity") or "").strip()
        unit = (raw.get("unit") or "unit").strip() or "unit"
        cond = (raw.get("initial_condition") or "baik").strip().lower()
        notes = (raw.get("notes") or "").strip()
        ci_raw = str(raw.get("company_item_id") or "").strip()
        ci_id = int(ci_raw) if ci_raw.isdigit() else None
        if not name and not qty_raw:
            continue
        if not name:
            raise ValueError(f"Nama barang baris ke-{idx} wajib diisi.")
        qty = parse_rupiah_int(qty_raw, f"Jumlah barang baris ke-{idx}", allow_zero=False)
        if cond not in ITEM_CONDITIONS:
            cond = "baik"
        parsed.append({
            "company_item_id": ci_id,
            "item_name": name,
            "unit": unit,
            "quantity_borrowed": qty,
            "initial_condition": cond,
            "notes": notes,
        })
    if not parsed:
        raise ValueError("Minimal satu barang yang dipinjam wajib diisi.")
    return parsed


def create_borrow_request(data: dict, items_raw: list[dict], actor_user: dict) -> int:
    """Admin peminjam mengajukan permintaan peminjaman barang ke perusahaan pemilik barang."""
    db = get_db()
    if actor_user["role"] == "manajemen":
        borrower_store_id = int(actor_user["store_id"])
    else:
        b_raw = str(data.get("borrower_store_id") or "").strip()
        if not b_raw.isdigit():
            raise ValueError("Pilih perusahaan peminjam.")
        borrower_store_id = int(b_raw)

    o_raw = str(data.get("owner_store_id") or "").strip()
    if not o_raw.isdigit():
        raise ValueError("Pilih perusahaan pemilik barang.")
    owner_store_id = int(o_raw)

    if owner_store_id == borrower_store_id:
        raise ValueError("Perusahaan pemilik barang dan peminjam harus berbeda.")

    owner_store = db.execute("SELECT id, name, is_active FROM stores WHERE id = ?", (owner_store_id,)).fetchone()
    borrower_store = db.execute("SELECT id, name, is_active FROM stores WHERE id = ?", (borrower_store_id,)).fetchone()
    if not owner_store or owner_store["is_active"] != 1 or not borrower_store or borrower_store["is_active"] != 1:
        raise ValueError("Perusahaan pemilik dan peminjam harus berstatus aktif.")

    borrow_date = validate_date_str(data.get("borrow_date") or today_str(), "Tanggal peminjaman")
    target_return_date = validate_date_str(data.get("target_return_date") or "", "Target pengembalian")
    if target_return_date < borrow_date:
        raise ValueError("Target pengembalian tidak boleh lebih awal dari tanggal peminjaman.")

    description = (data.get("description") or "").strip()
    if len(description) < 3:
        raise ValueError("Keterangan tujuan peminjaman wajib diisi minimal 3 karakter.")
    notes = (data.get("notes") or "").strip()
    items = _parse_borrow_items(items_raw)

    ts = now_str()
    ym = borrow_date[:7].replace("-", "")
    db.begin_immediate()
    try:
        req_no = generate_next_code(db, "borrow_requests", "request_no", "PJM-", pad=4)
        borrow_id = db.insert_returning_id(
            """
            INSERT INTO borrow_requests (
                request_no, owner_store_id, borrower_store_id, borrow_date, target_return_date,
                description, notes, status, requested_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'menunggu_persetujuan', ?, ?, ?)
            """,
            (req_no, owner_store_id, borrower_store_id, borrow_date, target_return_date, description, notes, actor_user["id"], ts, ts),
        )
        for it in items:
            db.execute(
                """
                INSERT INTO borrow_items (
                    borrow_request_id, company_item_id, item_name, unit, quantity_borrowed,
                    quantity_returned_good, quantity_damaged, quantity_lost, initial_condition, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, 0, 0, 0, ?, ?, ?)
                """,
                (borrow_id, it["company_item_id"], it["item_name"], it["unit"], it["quantity_borrowed"], it["initial_condition"], it["notes"], ts),
            )
        summary_str = ", ".join(f"{it['item_name']} ({it['quantity_borrowed']} {it['unit']})" for it in items)
        log_activity(
            action="CREATE_BORROW_REQUEST",
            entity_type="borrow_request",
            entity_id=borrow_id,
            store_id=borrower_store_id,
            description=f"Mengajukan peminjaman {req_no}: {borrower_store['name']} → {owner_store['name']} ({summary_str})",
            details={"request_no": req_no, "owner_store_id": owner_store_id, "borrower_store_id": borrower_store_id, "items": items},
            db=db,
        )
        create_notification(
            db=db,
            notif_type="borrow_request",
            title=f"Permintaan Peminjaman Barang: {req_no}",
            message=f"{borrower_store['name']} mengajukan peminjaman: {summary_str}. Mohon ditinjau dan disetujui/ditolak.",
            store_id=owner_store_id,
            for_owner=0,
            severity="warning",
            entity_type="borrow_request",
            entity_id=borrow_id,
            link_url=f"/borrows/{borrow_id}",
        )
        create_notification(
            db=db,
            notif_type="borrow_request",
            title=f"Permintaan Peminjaman Baru: {req_no}",
            message=f"{borrower_store['name']} → {owner_store['name']}: {summary_str}.",
            store_id=None,
            for_owner=1,
            severity="info",
            entity_type="borrow_request",
            entity_id=borrow_id,
            link_url=f"/borrows/{borrow_id}",
        )
        db.commit()
        return borrow_id
    except Exception:
        db.rollback()
        raise


def approve_borrow_request(borrow_id: int, actor_user: dict) -> None:
    """Admin perusahaan pemilik barang (atau Owner) menyetujui permintaan peminjaman."""
    db = get_db()
    req = db.execute("SELECT * FROM borrow_requests WHERE id = ?", (borrow_id,)).fetchone()
    if not req:
        raise ValueError("Data peminjaman tidak ditemukan.")
    if actor_user["role"] == "manajemen" and int(req["owner_store_id"]) != int(actor_user["store_id"]):
        abort(403)
    if req["status"] != "menunggu_persetujuan":
        raise ValueError("Hanya permintaan berstatus 'Menunggu Persetujuan' yang dapat disetujui.")

    ts = now_str()
    db.begin_immediate()
    try:
        db.execute(
            "UPDATE borrow_requests SET status = 'disetujui', approved_by = ?, approved_at = ?, updated_at = ? WHERE id = ?",
            (actor_user["id"], ts, ts, borrow_id),
        )
        log_activity(
            action="APPROVE_BORROW",
            entity_type="borrow_request",
            entity_id=borrow_id,
            store_id=req["owner_store_id"],
            description=f"Menyetujui permintaan peminjaman barang {req['request_no']}",
            db=db,
        )
        create_notification(
            db=db,
            notif_type="borrow_approved",
            title=f"Peminjaman Disetujui: {req['request_no']}",
            message="Permintaan peminjaman barang Anda telah disetujui dan siap diserahterimakan.",
            store_id=req["borrower_store_id"],
            for_owner=1,
            severity="success",
            entity_type="borrow_request",
            entity_id=borrow_id,
            link_url=f"/borrows/{borrow_id}",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def reject_borrow_request(borrow_id: int, reason: str, actor_user: dict) -> None:
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 3:
        raise ValueError("Alasan penolakan wajib diisi minimal 3 karakter.")
    db = get_db()
    req = db.execute("SELECT * FROM borrow_requests WHERE id = ?", (borrow_id,)).fetchone()
    if not req:
        raise ValueError("Data peminjaman tidak ditemukan.")
    if actor_user["role"] == "manajemen" and int(req["owner_store_id"]) != int(actor_user["store_id"]):
        abort(403)
    if req["status"] != "menunggu_persetujuan":
        raise ValueError("Hanya permintaan berstatus 'Menunggu Persetujuan' yang dapat ditolak.")

    ts = now_str()
    db.begin_immediate()
    try:
        db.execute(
            "UPDATE borrow_requests SET status = 'ditolak', approved_by = ?, approved_at = ?, rejected_reason = ?, updated_at = ? WHERE id = ?",
            (actor_user["id"], ts, clean_reason, ts, borrow_id),
        )
        log_activity(
            action="REJECT_BORROW",
            entity_type="borrow_request",
            entity_id=borrow_id,
            store_id=req["owner_store_id"],
            description=f"Menolak permintaan peminjaman {req['request_no']}. Alasan: {clean_reason}",
            db=db,
        )
        create_notification(
            db=db,
            notif_type="borrow_rejected",
            title=f"Peminjaman Ditolak: {req['request_no']}",
            message=f"Permintaan peminjaman ditolak. Alasan: {clean_reason}",
            store_id=req["borrower_store_id"],
            for_owner=1,
            severity="danger",
            entity_type="borrow_request",
            entity_id=borrow_id,
            link_url=f"/borrows/{borrow_id}",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def handover_borrow_items(borrow_id: int, handover_notes: str, attachment_file, actor_user: dict) -> None:
    """Mencatat serah terima barang setelah disetujui sehingga status menjadi 'Sedang Dipinjam'."""
    db = get_db()
    req = db.execute("SELECT * FROM borrow_requests WHERE id = ?", (borrow_id,)).fetchone()
    if not req:
        raise ValueError("Data peminjaman tidak ditemukan.")
    if actor_user["role"] == "manajemen" and int(req["owner_store_id"]) != int(actor_user["store_id"]):
        abort(403)
    if req["status"] != "disetujui":
        raise ValueError("Barang hanya dapat diserahterimakan setelah status 'Disetujui'.")

    att_meta = save_attachment_with_meta(attachment_file, "borrows")
    att_path = att_meta["file_path"] if att_meta else ""
    ts = now_str()
    db.begin_immediate()
    try:
        db.execute(
            """
            UPDATE borrow_requests
            SET status = 'sedang_dipinjam', handover_notes = ?, handover_attachment_path = ?,
                handed_over_by = ?, handed_over_at = ?, updated_at = ?
            WHERE id = ?
            """,
            ((handover_notes or "").strip(), att_path, actor_user["id"], ts, ts, borrow_id),
        )
        record_attachment(db, "borrow", borrow_id, req["owner_store_id"], att_meta, actor_user["id"])
        log_activity(
            action="HANDOVER_BORROW",
            entity_type="borrow_request",
            entity_id=borrow_id,
            store_id=req["owner_store_id"],
            description=f"Menyerahkan barang untuk peminjaman {req['request_no']}",
            db=db,
        )
        create_notification(
            db=db,
            notif_type="borrow_handover",
            title=f"Barang Diserahkan: {req['request_no']}",
            message=f"Barang peminjaman {req['request_no']} telah diserahkan. Target pengembalian: {req['target_return_date']}.",
            store_id=req["borrower_store_id"],
            for_owner=1,
            severity="info",
            entity_type="borrow_request",
            entity_id=borrow_id,
            link_url=f"/borrows/{borrow_id}",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def record_item_return(
    borrow_id: int,
    return_date_raw: str,
    notes: str,
    return_lines_raw: list[dict],
    attachment_file,
    actor_user: dict,
) -> tuple[int, str, str]:
    """Mencatat pengembalian barang bertahap lengkap dengan kondisi baik/rusak/hilang."""
    db = get_db()
    req = db.execute("SELECT * FROM borrow_requests WHERE id = ?", (borrow_id,)).fetchone()
    if not req:
        raise ValueError("Data peminjaman tidak ditemukan.")
    _assert_borrow_participant(dict(req), actor_user)
    if req["status"] in ("menunggu_persetujuan", "disetujui", "ditolak", "selesai"):
        raise ValueError(f"Tidak dapat mencatat pengembalian untuk status '{req['status']}'.")

    return_date = validate_date_str(return_date_raw or today_str(), "Tanggal pengembalian")
    if return_date < req["borrow_date"]:
        raise ValueError("Tanggal pengembalian tidak boleh lebih awal dari tanggal peminjaman.")

    att_meta = save_attachment_with_meta(attachment_file, "returns")
    att_path = att_meta["file_path"] if att_meta else ""
    ts = now_str()
    ym = return_date[:7].replace("-", "")

    db.begin_immediate()
    try:
        items_map = {
            int(r["id"]): dict(r)
            for r in db.execute("SELECT * FROM borrow_items WHERE borrow_request_id = ?", (borrow_id,)).fetchall()
        }
        parsed_lines = []
        for idx, raw in enumerate(return_lines_raw or [], start=1):
            qty_raw = str(raw.get("quantity_returned") or "").strip()
            if not qty_raw or qty_raw == "0":
                continue
            bi_raw = str(raw.get("borrow_item_id") or "").strip()
            if not bi_raw.isdigit() or int(bi_raw) not in items_map:
                raise ValueError(f"Referensi barang pengembalian baris ke-{idx} tidak valid.")
            bi_id = int(bi_raw)
            qty = parse_rupiah_int(qty_raw, f"Jumlah pengembalian baris ke-{idx}", allow_zero=False)
            cond = (raw.get("condition_status") or "baik").strip().lower()
            if cond not in ITEM_CONDITIONS:
                raise ValueError(f"Kondisi barang baris ke-{idx} tidak valid.")
            line_notes = (raw.get("notes") or "").strip()
            parsed_lines.append({
                "borrow_item_id": bi_id,
                "quantity_returned": qty,
                "condition_status": cond,
                "notes": line_notes,
            })

        if not parsed_lines:
            raise ValueError("Isi minimal satu jumlah barang yang dikembalikan.")

        # Cek tidak melebihi jumlah yang belum dikembalikan per barang
        pending_add = {}
        for pl in parsed_lines:
            bi = items_map[pl["borrow_item_id"]]
            pending_add[pl["borrow_item_id"]] = pending_add.get(pl["borrow_item_id"], 0) + pl["quantity_returned"]
            unreturned = int(bi["quantity_borrowed"]) - (
                int(bi["quantity_returned_good"]) + int(bi["quantity_damaged"]) + int(bi["quantity_lost"])
            )
            if pending_add[pl["borrow_item_id"]] > unreturned:
                raise ValueError(
                    f"Jumlah pengembalian '{bi['item_name']}' melebihi sisa belum dikembalikan ({unreturned} {bi['unit']})."
                )

        ret_no = generate_next_code(db, "item_returns", "return_no", "KMB-", pad=4)
        ret_id = db.insert_returning_id(
            """
            INSERT INTO item_returns (return_no, borrow_request_id, return_date, notes, attachment_path, recorded_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (ret_no, borrow_id, return_date, (notes or "").strip(), att_path, actor_user["id"], ts),
        )
        record_attachment(db, "item_return", ret_id, actor_user.get("store_id") or req["owner_store_id"], att_meta, actor_user["id"])

        for pl in parsed_lines:
            db.execute(
                """
                INSERT INTO item_return_details (item_return_id, borrow_item_id, quantity_returned, condition_status, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (ret_id, pl["borrow_item_id"], pl["quantity_returned"], pl["condition_status"], pl["notes"], ts),
            )
            if pl["condition_status"] == "baik":
                db.execute(
                    "UPDATE borrow_items SET quantity_returned_good = quantity_returned_good + ? WHERE id = ?",
                    (pl["quantity_returned"], pl["borrow_item_id"]),
                )
            elif pl["condition_status"] == "rusak":
                db.execute(
                    "UPDATE borrow_items SET quantity_damaged = quantity_damaged + ? WHERE id = ?",
                    (pl["quantity_returned"], pl["borrow_item_id"]),
                )
            else:
                db.execute(
                    "UPDATE borrow_items SET quantity_lost = quantity_lost + ? WHERE id = ?",
                    (pl["quantity_returned"], pl["borrow_item_id"]),
                )

        updated_items = [
            dict(bi)
            for bi in db.execute("SELECT * FROM borrow_items WHERE borrow_request_id = ?", (borrow_id,)).fetchall()
        ]
        metrics = _compute_borrow_state(dict(req), updated_items, today_str())
        new_status = metrics["effective_status"]
        completed_at = ts if new_status == "selesai" else None

        db.execute(
            "UPDATE borrow_requests SET status = ?, completed_at = COALESCE(?, completed_at), updated_at = ? WHERE id = ?",
            (new_status, completed_at, ts, borrow_id),
        )

        log_activity(
            action="RECORD_ITEM_RETURN",
            entity_type="item_return",
            entity_id=ret_id,
            store_id=actor_user.get("store_id") or req["owner_store_id"],
            description=f"Mencatat pengembalian {ret_no} untuk peminjaman {req['request_no']} (status: {metrics['status_label']})",
            details={"return_no": ret_no, "borrow_request_id": borrow_id, "lines": parsed_lines, "new_status": new_status},
            db=db,
        )
        other_store_id = (
            req["borrower_store_id"]
            if actor_user.get("store_id") == req["owner_store_id"]
            else req["owner_store_id"]
        )
        sev = "danger" if new_status == "bermasalah" else ("success" if new_status == "selesai" else "info")
        create_notification(
            db=db,
            notif_type="item_return",
            title=f"Pengembalian Barang {ret_no}: {req['request_no']}",
            message=f"Pengembalian barang telah dicatat. Status terbaru: {metrics['status_label']}. Sisa belum kembali: {metrics['total_unreturned']}.",
            store_id=other_store_id,
            for_owner=1,
            severity=sev,
            entity_type="borrow_request",
            entity_id=borrow_id,
            link_url=f"/borrows/{borrow_id}",
        )
        db.commit()
        return ret_id, ret_no, metrics["status_label"]
    except Exception:
        db.rollback()
        raise


def approve_special_resolution(borrow_id: int, resolution_type: str, resolution_notes: str, actor_user: dict) -> str:
    """Persetujuan penyelesaian khusus barang rusak/hilang oleh KEDUA pihak (pemilik & peminjam)."""
    db = get_db()
    req = db.execute("SELECT * FROM borrow_requests WHERE id = ?", (borrow_id,)).fetchone()
    if not req:
        raise ValueError("Data peminjaman tidak ditemukan.")
    _assert_borrow_participant(dict(req), actor_user)

    items = [
        dict(bi)
        for bi in db.execute("SELECT * FROM borrow_items WHERE borrow_request_id = ?", (borrow_id,)).fetchall()
    ]
    metrics = _compute_borrow_state(dict(req), items, today_str())
    if not metrics["has_issue"]:
        raise ValueError("Penyelesaian khusus hanya untuk peminjaman yang memiliki barang rusak atau hilang.")
    if metrics["total_unreturned"] > 0:
        raise ValueError("Seluruh barang harus tercatat statusnya (baik/rusak/hilang) terlebih dahulu sebelum penyelesaian khusus.")

    clean_type = (resolution_type or req["resolution_type"] or "ganti_rugi").strip()
    clean_notes = (resolution_notes or req["resolution_notes"] or "").strip()
    if len(clean_notes) < 5:
        raise ValueError("Keterangan kesepakatan penyelesaian khusus wajib diisi minimal 5 karakter.")

    ts = now_str()
    db.begin_immediate()
    try:
        if actor_user["role"] == "owner":
            raise ValueError("Penyelesaian khusus wajib disetujui langsung oleh Admin perusahaan pemilik barang dan Admin peminjam.")
        my_sid = int(actor_user["store_id"])
        if my_sid == int(req["owner_store_id"]):
            db.execute(
                """
                UPDATE borrow_requests
                SET resolution_type = ?, resolution_notes = ?,
                    owner_resolution_approved_by = ?, owner_resolution_approved_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (clean_type, clean_notes, actor_user["id"], ts, ts, borrow_id),
            )
            other_sid = req["borrower_store_id"]
        else:
            db.execute(
                """
                UPDATE borrow_requests
                SET resolution_type = ?, resolution_notes = ?,
                    borrower_resolution_approved_by = ?, borrower_resolution_approved_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (clean_type, clean_notes, actor_user["id"], ts, ts, borrow_id),
            )
            other_sid = req["owner_store_id"]

        updated = db.execute("SELECT * FROM borrow_requests WHERE id = ?", (borrow_id,)).fetchone()
        both = bool(updated["owner_resolution_approved_by"]) and bool(updated["borrower_resolution_approved_by"])
        if both:
            db.execute(
                "UPDATE borrow_requests SET status = 'selesai', completed_at = ?, updated_at = ? WHERE id = ?",
                (ts, ts, borrow_id),
            )
            msg = f"Kedua pihak telah menyetujui penyelesaian khusus ({clean_type}) untuk {req['request_no']}. Status SELESAI."
            sev = "success"
        else:
            msg = f"Satu pihak menyetujui penyelesaian khusus ({clean_type}) untuk {req['request_no']}. Menunggu persetujuan pihak lain."
            sev = "warning"

        log_activity(
            action="APPROVE_BORROW_RESOLUTION",
            entity_type="borrow_request",
            entity_id=borrow_id,
            store_id=my_sid,
            description=msg,
            details={"resolution_type": clean_type, "resolution_notes": clean_notes, "both_approved": both},
            db=db,
        )
        create_notification(
            db=db,
            notif_type="borrow_resolution",
            title=f"Penyelesaian Khusus: {req['request_no']}",
            message=msg,
            store_id=other_sid,
            for_owner=1,
            severity=sev,
            entity_type="borrow_request",
            entity_id=borrow_id,
            link_url=f"/borrows/{borrow_id}",
        )
        db.commit()
        return "selesai" if both else "bermasalah"
    except Exception:
        db.rollback()
        raise


def list_item_returns_report(
    scoped_store_id: int | None = None,
    date_from: str = "",
    date_to: str = "",
    search: str = "",
) -> list[dict]:
    """Mengambil riwayat pengembalian barang lengkap untuk modul laporan."""
    db = get_db()
    clauses = []
    params = []
    if scoped_store_id is not None:
        clauses.append("(b.owner_store_id = ? OR b.borrower_store_id = ?)")
        params.extend([scoped_store_id, scoped_store_id])
    if date_from:
        clauses.append("ir.return_date >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("ir.return_date <= ?")
        params.append(date_to)
    if search:
        kw = f"%{search.strip()}%"
        clauses.append("(ir.return_no LIKE ? OR b.request_no LIKE ? OR bi.item_name LIKE ? OR os.name LIKE ? OR bs.name LIKE ?)")
        params.extend([kw, kw, kw, kw, kw])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db.execute(
        f"""
        SELECT
            ir.return_no, ir.return_date, ir.notes AS return_notes, ir.attachment_path,
            b.id AS borrow_request_id, b.request_no,
            os.name AS owner_store_name, bs.name AS borrower_store_name,
            bi.item_name, bi.unit,
            ird.quantity_returned, ird.condition_status, ird.notes AS detail_notes,
            u.full_name AS recorded_by_name
        FROM item_return_details ird
        JOIN item_returns ir ON ir.id = ird.item_return_id
        JOIN borrow_items bi ON bi.id = ird.borrow_item_id
        JOIN borrow_requests b ON b.id = ir.borrow_request_id
        JOIN stores os ON os.id = b.owner_store_id
        JOIN stores bs ON bs.id = b.borrower_store_id
        LEFT JOIN users u ON u.id = ir.recorded_by
        {where}
        ORDER BY ir.return_date DESC, ir.id DESC
        """,
        params,
    ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["condition_label"] = ITEM_CONDITIONS.get(d["condition_status"], d["condition_status"])
        result.append(d)
    return result
