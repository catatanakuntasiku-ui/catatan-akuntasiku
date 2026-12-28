import json
from flask import abort
from app.database.connection import get_db, now_str
from app.utils import (
    CORRECTION_STATUS_META,
    create_notification,
    format_rupiah,
    generate_next_code,
    log_activity,
    parse_rupiah_int,
    validate_date_str,
)


def _assert_correction_access(req: dict, actor_user: dict) -> None:
    if actor_user["role"] == "owner":
        return
    my_sid = int(actor_user["store_id"])
    if int(req["primary_store_id"]) != my_sid and req.get("secondary_store_id") != my_sid:
        abort(403)


def _snapshot_target(db, target_table: str, target_id: int) -> dict:
    row = db.execute(f"SELECT * FROM {target_table} WHERE id = ?", (target_id,)).fetchone()
    if not row:
        raise ValueError("Transaksi target tidak ditemukan.")
    d = dict(row)
    return {k: v for k, v in d.items() if k not in ("attachment_path",)}


def list_correction_requests(
    scoped_store_id: int | None = None,
    status_filter: str = "",
    scope_filter: str = "",
    search: str = "",
) -> list[dict]:
    db = get_db()
    clauses = []
    params = []
    if scoped_store_id is not None:
        clauses.append("(cr.primary_store_id = ? OR cr.secondary_store_id = ?)")
        params.extend([scoped_store_id, scoped_store_id])
    if status_filter in CORRECTION_STATUS_META:
        clauses.append("cr.status = ?")
        params.append(status_filter)
    if scope_filter in ("internal", "inter_store"):
        clauses.append("cr.scope = ?")
        params.append(scope_filter)
    if search:
        kw = f"%{search.strip()}%"
        clauses.append("(cr.request_no LIKE ? OR cr.reason LIKE ? OR ps.name LIKE ?)")
        params.extend([kw, kw, kw])

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db.execute(
        f"""
        SELECT cr.*,
               ps.name AS primary_store_name,
               ss.name AS secondary_store_name,
               ur.full_name AS requested_by_name,
               urj.full_name AS rejected_by_name
        FROM correction_requests cr
        JOIN stores ps ON ps.id = cr.primary_store_id
        LEFT JOIN stores ss ON ss.id = cr.secondary_store_id
        LEFT JOIN users ur ON ur.id = cr.requested_by
        LEFT JOIN users urj ON urj.id = cr.rejected_by
        {where}
        ORDER BY cr.id DESC
        """,
        params,
    ).fetchall()

    results = []
    for r in rows:
        item = dict(r)
        lbl, badge = CORRECTION_STATUS_META.get(item["status"], (item["status"], "badge-neutral"))
        item["status_label"] = lbl
        item["badge_class"] = badge
        item["before_data"] = json.loads(item["before_json"] or "{}")
        item["after_data"] = json.loads(item["after_json"] or "{}")
        approvals = [
            dict(a)
            for a in db.execute(
                """
                SELECT ca.*, u.full_name AS decided_by_name, s.name AS store_name
                FROM correction_approvals ca
                LEFT JOIN users u ON u.id = ca.decided_by
                LEFT JOIN stores s ON s.id = ca.store_id
                WHERE ca.correction_request_id = ?
                ORDER BY ca.id ASC
                """,
                (item["id"],),
            ).fetchall()
        ]
        item["approvals"] = approvals
        item["ref_no"] = (
            item["before_data"].get("transaction_no")
            or item["before_data"].get("payment_no")
            or f"#{item['target_id']}"
        )
        results.append(item)
    return results


def get_correction_detail(correction_id: int, actor_user: dict) -> dict | None:
    db = get_db()
    row = db.execute(
        """
        SELECT cr.*,
               ps.name AS primary_store_name,
               ss.name AS secondary_store_name,
               ur.full_name AS requested_by_name,
               urj.full_name AS rejected_by_name
        FROM correction_requests cr
        JOIN stores ps ON ps.id = cr.primary_store_id
        LEFT JOIN stores ss ON ss.id = cr.secondary_store_id
        LEFT JOIN users ur ON ur.id = cr.requested_by
        LEFT JOIN users urj ON urj.id = cr.rejected_by
        WHERE cr.id = ?
        """,
        (correction_id,),
    ).fetchone()
    if not row:
        return None
    item = dict(row)
    _assert_correction_access(item, actor_user)
    lbl, badge = CORRECTION_STATUS_META.get(item["status"], (item["status"], "badge-neutral"))
    item["status_label"] = lbl
    item["badge_class"] = badge
    item["before_data"] = json.loads(item["before_json"] or "{}")
    item["after_data"] = json.loads(item["after_json"] or "{}")
    item["ref_no"] = (
        item["before_data"].get("transaction_no")
        or item["before_data"].get("payment_no")
        or f"#{item['target_id']}"
    )

    approvals = [
        dict(a)
        for a in db.execute(
            """
            SELECT ca.*, u.full_name AS decided_by_name, s.name AS store_name
            FROM correction_approvals ca
            LEFT JOIN users u ON u.id = ca.decided_by
            LEFT JOIN stores s ON s.id = ca.store_id
            WHERE ca.correction_request_id = ?
            ORDER BY ca.id ASC
            """,
            (correction_id,),
        ).fetchall()
    ]

    # Tentukan apakah user aktif berhak memberikan keputusan sekarang
    can_decide = False
    if item["status"] == "pending":
        if item["scope"] == "internal" and actor_user["role"] == "owner":
            already = any(a["approver_role"] == "owner" for a in approvals)
            can_decide = not already
        elif item["scope"] == "inter_store" and actor_user["role"] == "manajemen":
            my_sid = int(actor_user["store_id"])
            if my_sid in (int(item["primary_store_id"]), int(item["secondary_store_id"])):
                already = any(a["approver_role"] == "store_admin" and int(a["store_id"] or 0) == my_sid for a in approvals)
                can_decide = not already

    # Siapkan diff field-by-field untuk tampilan Sebelum vs Sesudah
    diff_rows = []
    keys = sorted(set(item["after_data"].keys()))
    for k in keys:
        before_val = item["before_data"].get(k, "-")
        after_val = item["after_data"].get(k, "-")
        if str(before_val) != str(after_val):
            diff_rows.append({"field": k, "before": before_val, "after": after_val})

    return {"req": item, "approvals": approvals, "can_decide": can_decide, "diff_rows": diff_rows}


def submit_correction_request(data: dict, actor_user: dict) -> int:
    """Mengajukan permintaan koreksi atau pembatalan transaksi (internal maupun antarperusahaan)."""
    db = get_db()
    target_table = (data.get("target_table") or "").strip()
    if target_table not in ("receivables", "payments", "inter_store_transactions"):
        raise ValueError("Jenis target transaksi tidak valid.")

    target_raw = str(data.get("target_id") or "").strip()
    if not target_raw.isdigit():
        raise ValueError("ID transaksi target tidak valid.")
    target_id = int(target_raw)

    request_type = (data.get("request_type") or "edit").strip()
    if target_table == "payments":
        request_type = "void_payment"
    elif request_type not in ("edit", "cancel"):
        raise ValueError("Jenis pengajuan koreksi tidak valid.")

    reason = (data.get("reason") or "").strip()
    if len(reason) < 5:
        raise ValueError("Alasan koreksi wajib diisi minimal 5 karakter.")

    before_snap = _snapshot_target(db, target_table, target_id)

    if target_table == "receivables":
        primary_store_id = int(before_snap["store_id"])
        secondary_store_id = None
        scope = "internal"
        if actor_user["role"] == "manajemen" and primary_store_id != int(actor_user["store_id"]):
            abort(403)
        if before_snap.get("is_cancelled") == 1:
            raise ValueError("Transaksi yang sudah dibatalkan tidak dapat diajukan koreksi.")
        if request_type == "cancel":
            after_snap = {"is_cancelled": 1, "cancelled_reason": reason}
        else:
            new_total = (
                parse_rupiah_int(data.get("new_total_amount"), "Nominal baru", allow_zero=False)
                if str(data.get("new_total_amount") or "").strip() != ""
                else int(before_snap["total_amount"])
            )
            new_due = (
                validate_date_str(data.get("new_due_date"), "Jatuh tempo baru")
                if str(data.get("new_due_date") or "").strip() != ""
                else before_snap["due_date"]
            )
            new_desc = (data.get("new_description") or before_snap["description"]).strip()
            new_notes = (data.get("new_notes") if data.get("new_notes") is not None else before_snap.get("notes", "")).strip()
            paid_sum = int(
                db.execute(
                    "SELECT COALESCE(SUM(amount), 0) AS s FROM payments WHERE receivable_id = ? AND is_voided = 0",
                    (target_id,),
                ).fetchone()["s"]
            )
            if new_total < int(before_snap["down_payment"]) + paid_sum:
                raise ValueError(
                    f"Nominal baru ({format_rupiah(new_total)}) tidak boleh kurang dari total pembayaran masuk ({format_rupiah(int(before_snap['down_payment']) + paid_sum)})."
                )
            after_snap = {
                "total_amount": new_total,
                "subtotal_amount": new_total + int(before_snap.get("discount_amount") or 0),
                "due_date": new_due,
                "description": new_desc,
                "notes": new_notes,
            }
        link_back = f"/receivables/{target_id}"
        ref_no = before_snap.get("transaction_no", f"#{target_id}")

    elif target_table == "payments":
        primary_store_id = int(before_snap["store_id"])
        secondary_store_id = None
        scope = "internal"
        if actor_user["role"] == "manajemen" and primary_store_id != int(actor_user["store_id"]):
            abort(403)
        if before_snap.get("is_voided") == 1:
            raise ValueError("Pembayaran ini sudah berstatus void/dikoreksi.")
        after_snap = {"is_voided": 1, "void_reason": reason}
        link_back = f"/receivables/{before_snap['receivable_id']}"
        ref_no = before_snap.get("payment_no", f"#{target_id}")

    else:  # inter_store_transactions
        primary_store_id = int(before_snap["source_store_id"])
        secondary_store_id = int(before_snap["destination_store_id"])
        scope = "inter_store"
        if actor_user["role"] == "manajemen":
            my_sid = int(actor_user["store_id"])
            if my_sid not in (primary_store_id, secondary_store_id):
                abort(403)
        if before_snap.get("is_cancelled") == 1:
            raise ValueError("Transaksi antarperusahaan yang sudah dibatalkan tidak dapat dikoreksi.")
        if request_type == "cancel":
            after_snap = {"is_cancelled": 1, "cancelled_reason": reason}
        else:
            new_amt = (
                parse_rupiah_int(data.get("new_amount"), "Nominal baru", allow_zero=False)
                if str(data.get("new_amount") or "").strip() != ""
                else int(before_snap["amount"])
            )
            new_due = (
                validate_date_str(data.get("new_due_date"), "Jatuh tempo baru")
                if str(data.get("new_due_date") or "").strip() != ""
                else before_snap["due_date"]
            )
            new_desc = (data.get("new_description") or before_snap["description"]).strip()
            new_notes = (data.get("new_notes") if data.get("new_notes") is not None else before_snap.get("notes", "")).strip()
            settled = int(
                db.execute(
                    "SELECT COALESCE(SUM(amount), 0) AS s FROM inter_store_settlements WHERE inter_store_transaction_id = ?",
                    (target_id,),
                ).fetchone()["s"]
            )
            if new_amt < settled:
                raise ValueError(
                    f"Nominal baru ({format_rupiah(new_amt)}) tidak boleh lebih kecil dari total penyelesaian ({format_rupiah(settled)})."
                )
            after_snap = {
                "amount": new_amt,
                "due_date": new_due,
                "description": new_desc,
                "notes": new_notes,
            }
        link_back = f"/inter-store/{target_id}"
        ref_no = before_snap.get("transaction_no", f"#{target_id}")

    ts = now_str()
    ym = ts[:7].replace("-", "")
    db.begin_immediate()
    try:
        dup_pending = db.execute(
            """
            SELECT request_no FROM correction_requests
            WHERE target_table = ? AND target_id = ? AND status = 'pending'
            LIMIT 1
            """,
            (target_table, target_id),
        ).fetchone()
        if dup_pending:
            raise ValueError(
                f"Transaksi ini sudah memiliki pengajuan koreksi yang menunggu persetujuan ({dup_pending['request_no']}). "
                "Tunggu keputusan sebelum mengajukan koreksi baru."
            )

        req_no = generate_next_code(db, "correction_requests", "request_no", "KOR-", pad=4)
        corr_id = db.insert_returning_id(
            """
            INSERT INTO correction_requests (
                request_no, scope, target_table, target_id, request_type,
                primary_store_id, secondary_store_id, reason, before_json, after_json,
                status, requested_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
            """,
            (
                req_no,
                scope,
                target_table,
                target_id,
                request_type,
                primary_store_id,
                secondary_store_id,
                reason,
                json.dumps(before_snap, ensure_ascii=False),
                json.dumps(after_snap, ensure_ascii=False),
                actor_user["id"],
                ts,
                ts,
            ),
        )
        log_activity(
            action="REQUEST_CORRECTION",
            entity_type="correction_request",
            entity_id=corr_id,
            store_id=actor_user.get("store_id") or primary_store_id,
            description=f"Mengajukan koreksi {req_no} ({request_type}) untuk {ref_no}. Alasan: {reason}",
            details={"scope": scope, "target_table": target_table, "target_id": target_id, "before": before_snap, "after": after_snap},
            db=db,
        )

        if scope == "internal":
            create_notification(
                db=db,
                notif_type="correction_request",
                title=f"Pengajuan Koreksi {req_no} ({ref_no})",
                message=f"{actor_user['full_name']} mengajukan {request_type} pada {ref_no}. Alasan: {reason}",
                store_id=None,
                for_owner=1,
                severity="warning",
                entity_type="correction_request",
                entity_id=corr_id,
                link_url=f"/corrections/{corr_id}",
            )
        else:
            for sid in (primary_store_id, secondary_store_id):
                create_notification(
                    db=db,
                    notif_type="correction_request",
                    title=f"Persetujuan Koreksi Antarperusahaan: {req_no}",
                    message=f"Pengajuan koreksi {ref_no} memerlukan persetujuan kedua Admin perusahaan terkait. Alasan: {reason}",
                    store_id=sid,
                    for_owner=0,
                    severity="warning",
                    entity_type="correction_request",
                    entity_id=corr_id,
                    link_url=f"/corrections/{corr_id}",
                )
            create_notification(
                db=db,
                notif_type="correction_request",
                title=f"Pengajuan Koreksi Antarperusahaan: {req_no}",
                message=f"Pengajuan koreksi {ref_no} menunggu persetujuan kedua Admin perusahaan.",
                store_id=None,
                for_owner=1,
                severity="info",
                entity_type="correction_request",
                entity_id=corr_id,
                link_url=f"/corrections/{corr_id}",
            )

        db.commit()
        return corr_id
    except Exception:
        db.rollback()
        raise


def _apply_approved_correction(db, req: dict, actor_id: int, ts: str) -> None:
    """Menerapkan perubahan yang sudah disetujui penuh secara atomik ke tabel target."""
    after = json.loads(req["after_json"] or "{}")
    target_table = req["target_table"]
    target_id = int(req["target_id"])
    req_type = req["request_type"]

    if target_table == "receivables":
        if req_type == "cancel":
            db.execute(
                """
                UPDATE receivables
                SET is_cancelled = 1, cancelled_reason = ?, cancelled_by = ?, cancelled_at = ?, updated_by = ?, updated_at = ?
                WHERE id = ?
                """,
                (after.get("cancelled_reason", req["reason"]), actor_id, ts, actor_id, ts, target_id),
            )
        else:
            db.execute(
                """
                UPDATE receivables
                SET subtotal_amount = ?, total_amount = ?, due_date = ?, description = ?, notes = ?, updated_by = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    int(after["subtotal_amount"]),
                    int(after["total_amount"]),
                    after["due_date"],
                    after["description"],
                    after.get("notes", ""),
                    actor_id,
                    ts,
                    target_id,
                ),
            )
    elif target_table == "payments":
        db.execute(
            """
            UPDATE payments
            SET is_voided = 1, void_reason = ?, voided_by = ?, voided_at = ?
            WHERE id = ?
            """,
            (after.get("void_reason", req["reason"]), actor_id, ts, target_id),
        )
    elif target_table == "inter_store_transactions":
        if req_type == "cancel":
            db.execute(
                """
                UPDATE inter_store_transactions
                SET is_cancelled = 1, cancelled_reason = ?, cancelled_by = ?, cancelled_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (after.get("cancelled_reason", req["reason"]), actor_id, ts, ts, target_id),
            )
        else:
            db.execute(
                """
                UPDATE inter_store_transactions
                SET amount = ?, due_date = ?, description = ?, notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (int(after["amount"]), after["due_date"], after["description"], after.get("notes", ""), ts, target_id),
            )


def decide_correction_request(correction_id: int, decision: str, notes: str, actor_user: dict) -> str:
    """Memproses keputusan setuju/tolak koreksi sesuai aturan internal vs antarperusahaan."""
    if decision not in ("approved", "rejected"):
        raise ValueError("Keputusan harus 'approved' atau 'rejected'.")

    db = get_db()
    req = db.execute("SELECT * FROM correction_requests WHERE id = ?", (correction_id,)).fetchone()
    if not req:
        raise ValueError("Pengajuan koreksi tidak ditemukan.")
    req = dict(req)
    _assert_correction_access(req, actor_user)
    if req["status"] != "pending":
        raise ValueError("Pengajuan koreksi ini sudah selesai diproses.")

    clean_notes = (notes or "").strip()
    if decision == "rejected" and len(clean_notes) < 3:
        raise ValueError("Alasan penolakan koreksi wajib diisi minimal 3 karakter.")

    if req["scope"] == "internal":
        if actor_user["role"] != "owner":
            raise ValueError("Koreksi transaksi internal satu perusahaan wajib disetujui atau ditolak oleh Owner.")
        approver_role = "owner"
        approver_store_id = None
    else:
        if actor_user["role"] != "manajemen":
            raise ValueError("Koreksi transaksi antarperusahaan wajib disetujui atau ditolak oleh kedua Admin perusahaan yang terlibat.")
        my_sid = int(actor_user["store_id"])
        if my_sid not in (int(req["primary_store_id"]), int(req["secondary_store_id"])):
            abort(403)
        approver_role = "store_admin"
        approver_store_id = my_sid

    existing_dec = db.execute(
        """
        SELECT 1 FROM correction_approvals
        WHERE correction_request_id = ? AND approver_role = ? AND COALESCE(store_id, 0) = COALESCE(?, 0)
        """,
        (correction_id, approver_role, approver_store_id),
    ).fetchone()
    if existing_dec:
        raise ValueError("Anda sudah memberikan keputusan untuk pengajuan koreksi ini.")

    ts = now_str()
    db.begin_immediate()
    try:
        db.execute(
            """
            INSERT INTO correction_approvals (
                correction_request_id, approver_role, store_id, decision, decided_by, notes, decided_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (correction_id, approver_role, approver_store_id, decision, actor_user["id"], clean_notes, ts),
        )

        if decision == "rejected":
            db.execute(
                """
                UPDATE correction_requests
                SET status = 'rejected', rejected_by = ?, rejected_reason = ?, rejected_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (actor_user["id"], clean_notes, ts, ts, correction_id),
            )
            new_status = "rejected"
            desc = f"Menolak koreksi {req['request_no']}. Perubahan tidak diterapkan. Alasan: {clean_notes}"
            sev = "danger"
        else:
            # Cek apakah seluruh persetujuan yang diperlukan sudah lengkap
            if req["scope"] == "internal":
                ready_to_apply = True
            else:
                approved_stores = {
                    int(r["store_id"])
                    for r in db.execute(
                        """
                        SELECT store_id FROM correction_approvals
                        WHERE correction_request_id = ? AND approver_role = 'store_admin' AND decision = 'approved'
                        """,
                        (correction_id,),
                    ).fetchall()
                    if r["store_id"] is not None
                }
                ready_to_apply = (
                    int(req["primary_store_id"]) in approved_stores
                    and int(req["secondary_store_id"]) in approved_stores
                )

            if ready_to_apply:
                _apply_approved_correction(db, req, actor_user["id"], ts)
                db.execute(
                    "UPDATE correction_requests SET status = 'applied', applied_at = ?, updated_at = ? WHERE id = ?",
                    (ts, ts, correction_id),
                )
                new_status = "applied"
                desc = f"Menyetujui koreksi {req['request_no']}. Seluruh persetujuan lengkap dan perubahan telah diterapkan."
                sev = "success"
            else:
                new_status = "pending"
                desc = f"Menyetujui koreksi {req['request_no']} (1/2). Menunggu persetujuan Admin perusahaan lainnya."
                sev = "info"

        log_activity(
            action="APPROVE_CORRECTION" if decision == "approved" else "REJECT_CORRECTION",
            entity_type="correction_request",
            entity_id=correction_id,
            store_id=actor_user.get("store_id") or req["primary_store_id"],
            description=desc,
            details={"decision": decision, "notes": clean_notes, "new_status": new_status},
            db=db,
        )

        # Kirim notifikasi ke pihak terlibat & Owner
        target_stores = {req["primary_store_id"]}
        if req.get("secondary_store_id"):
            target_stores.add(req["secondary_store_id"])
        for sid in target_stores:
            create_notification(
                db=db,
                notif_type="correction_decision",
                title=f"Koreksi {req['request_no']}: {new_status.upper()}",
                message=desc,
                store_id=sid,
                for_owner=0,
                severity=sev,
                entity_type="correction_request",
                entity_id=correction_id,
                link_url=f"/corrections/{correction_id}",
            )
        create_notification(
            db=db,
            notif_type="correction_decision",
            title=f"Koreksi {req['request_no']}: {new_status.upper()}",
            message=desc,
            store_id=None,
            for_owner=1,
            severity=sev,
            entity_type="correction_request",
            entity_id=correction_id,
            link_url=f"/corrections/{correction_id}",
        )

        db.commit()
        return new_status
    except Exception:
        db.rollback()
        raise
