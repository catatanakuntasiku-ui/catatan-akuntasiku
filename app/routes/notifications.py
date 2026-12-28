from flask import Blueprint, flash, g, jsonify, redirect, render_template, request, url_for
from app.database.connection import get_db
from app.decorators import login_required
from app.services.notification_service import (
    generate_due_notifications,
    list_notifications,
    mark_all_notifications_read,
    mark_notification_read,
)

from app.utils import paginate_list

bp = Blueprint("notifications", __name__, url_prefix="/notifications")


@bp.route("")
@login_required
def index():
    generate_due_notifications()
    unread_only = request.args.get("unread", "") == "1"
    notif_type = request.args.get("type", "").strip()
    items = list_notifications(g.user, unread_only=unread_only, notif_type=notif_type)
    items, pagination = paginate_list(items, request.args.get("page"), per_page=25)
    return render_template(
        "notifications/index.html",
        items=items,
        pagination=pagination,
        unread_only=unread_only,
        notif_type=notif_type,
    )


@bp.route("/generate", methods=["POST"])
@login_required
def generate():
    cnt = generate_due_notifications()
    flash(f"Sinkronisasi pengingat selesai ({cnt} notifikasi baru dibuat tanpa duplikasi).", "success")
    return redirect(url_for("notifications.index"))


@bp.route("/<int:notif_id>/read", methods=["POST"])
@login_required
def mark_read(notif_id: int):
    try:
        mark_notification_read(notif_id, g.user)
    except ValueError as err:
        flash(str(err), "danger")
    next_url = request.form.get("next") or url_for("notifications.index")
    if not next_url.startswith("/") or next_url.startswith("//"):
        next_url = url_for("notifications.index")
    return redirect(next_url)


@bp.route("/read-all", methods=["POST"])
@login_required
def read_all():
    mark_all_notifications_read(g.user)
    flash("Seluruh notifikasi telah ditandai dibaca.", "success")
    return redirect(url_for("notifications.index"))


@bp.route("/live-events")
@login_required
def live_events():
    """
    Endpoint polling ringan untuk efek suara real-time lintas perangkat (PC, Laptop, Tablet, HP).
    Tetap terisolasi ketat berdasarkan perusahaan (store_id) akun yang sedang login.
    """
    db = get_db()
    is_owner = g.user["role"] == "owner"
    my_sid = int(g.user["store_id"]) if not is_owner else None

    if is_owner:
        max_rec = int(db.execute("SELECT COALESCE(MAX(id), 0) AS m FROM receivables").fetchone()["m"] or 0)
        max_pay = int(db.execute("SELECT COALESCE(MAX(id), 0) AS m FROM payments").fetchone()["m"] or 0)
        max_stl = int(db.execute("SELECT COALESCE(MAX(id), 0) AS m FROM inter_store_settlements").fetchone()["m"] or 0)
    else:
        max_rec = int(
            db.execute("SELECT COALESCE(MAX(id), 0) AS m FROM receivables WHERE store_id = ?", (my_sid,)).fetchone()["m"] or 0
        )
        max_pay = int(
            db.execute("SELECT COALESCE(MAX(id), 0) AS m FROM payments WHERE store_id = ?", (my_sid,)).fetchone()["m"] or 0
        )
        max_stl = int(
            db.execute(
                """
                SELECT COALESCE(MAX(st.id), 0) AS m
                FROM inter_store_settlements st
                JOIN inter_store_transactions t ON t.id = st.inter_store_transaction_id
                WHERE t.source_store_id = ? OR t.destination_store_id = ?
                """,
                (my_sid, my_sid),
            ).fetchone()["m"]
            or 0
        )

    if request.args.get("init") == "1":
        return jsonify({"max_rec": max_rec, "max_pay": max_pay, "max_stl": max_stl, "events": []})

    try:
        after_rec = max(0, int(request.args.get("after_rec") or 0))
        after_pay = max(0, int(request.args.get("after_pay") or 0))
        after_stl = max(0, int(request.args.get("after_stl") or 0))
    except ValueError:
        after_rec, after_pay, after_stl = max_rec, max_pay, max_stl

    events = []
    if max_rec > after_rec:
        sql = """
            SELECT r.id, r.transaction_no, r.entry_type, r.total_amount, s.name AS store_name
            FROM receivables r JOIN stores s ON s.id = r.store_id
            WHERE r.id > ? {scope}
            ORDER BY r.id DESC LIMIT 3
        """
        params = [after_rec]
        if not is_owner:
            sql = sql.format(scope="AND r.store_id = ?")
            params.append(my_sid)
        else:
            sql = sql.format(scope="")
        for row in db.execute(sql, params).fetchall():
            lbl = "Hutang" if row["entry_type"] == "hutang" else "Piutang"
            events.append({
                "kind": "receivable",
                "title": f"{lbl} baru: {row['transaction_no']} ({row['store_name']})",
                "url": url_for("receivables.detail", receivable_id=row["id"]),
            })

    if max_pay > after_pay:
        sql = """
            SELECT p.id, p.payment_no, p.amount, s.name AS store_name
            FROM payments p JOIN stores s ON s.id = p.store_id
            WHERE p.id > ? {scope}
            ORDER BY p.id DESC LIMIT 3
        """
        params = [after_pay]
        if not is_owner:
            sql = sql.format(scope="AND p.store_id = ?")
            params.append(my_sid)
        else:
            sql = sql.format(scope="")
        for row in db.execute(sql, params).fetchall():
            events.append({
                "kind": "payment",
                "title": f"Pembayaran masuk: {row['payment_no']} ({row['store_name']})",
                "url": url_for("payments.receipt", payment_id=row["id"]),
            })

    if max_stl > after_stl:
        sql = """
            SELECT st.id, st.settlement_no, st.inter_store_transaction_id
            FROM inter_store_settlements st
            JOIN inter_store_transactions t ON t.id = st.inter_store_transaction_id
            WHERE st.id > ? {scope}
            ORDER BY st.id DESC LIMIT 2
        """
        params = [after_stl]
        if not is_owner:
            sql = sql.format(scope="AND (t.source_store_id = ? OR t.destination_store_id = ?)")
            params.extend([my_sid, my_sid])
        else:
            sql = sql.format(scope="")
        for row in db.execute(sql, params).fetchall():
            events.append({
                "kind": "payment",
                "title": f"Penyelesaian antarperusahaan: {row['settlement_no']}",
                "url": url_for("inter_store.detail", tx_id=row["inter_store_transaction_id"]),
            })

    return jsonify({"max_rec": max_rec, "max_pay": max_pay, "max_stl": max_stl, "events": events})
