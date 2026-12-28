import os
from datetime import datetime
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, send_from_directory, url_for
from app.database.connection import get_db, is_demo_mode
from app.decorators import role_required
from app.services.backup_service import create_sqlite_backup, export_database_excel, list_backups
from app.services.store_service import create_store, list_stores, toggle_store_status, update_store
from app.utils import log_activity

bp = Blueprint("stores", __name__, url_prefix="/stores")


@bp.route("")
@role_required("owner")
def index():
    stores = list_stores(active_only=False)
    backups = list_backups()
    return render_template("stores/index.html", stores=stores, backups=backups)


@bp.route("/backup", methods=["POST"])
@role_required("owner")
def backup_now():
    fn = create_sqlite_backup(tag="manual", actor_log=True)
    if fn:
        flash(f"Backup database berhasil disimpan: {fn}", "success")
    else:
        flash("Backup file SQLite hanya tersedia saat menggunakan database SQLite.", "warning")
    return redirect(url_for("stores.index"))


@bp.route("/backup/<path:filename>")
@role_required("owner")
def download_backup(filename: str):
    if ".." in filename or "/" in filename or "\\" in filename or not filename.endswith(".db"):
        abort(404)
    bdir = os.path.join(os.path.dirname(current_app.config["DATABASE_PATH"]), "backups")
    return send_from_directory(bdir, filename, as_attachment=True)


@bp.route("/export-excel")
@role_required("owner")
def export_db_excel():
    db = get_db()
    demo = is_demo_mode()
    mode_label = "DEMO" if demo else "OPERASIONAL"
    stream = export_database_excel(db, mode_label=mode_label)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"database_{mode_label.lower()}_{ts}.xlsx"
    db.begin_immediate()
    try:
        log_activity(
            action="EXPORT_DATABASE_EXCEL",
            entity_type="system",
            store_id=None,
            description=f"Mengunduh export seluruh database ke Excel: {fname}",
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


@bp.route("/create", methods=["POST"])
@role_required("owner")
def create():
    try:
        create_store(request.form)
        flash("Toko baru berhasil ditambahkan.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("stores.index"))


@bp.route("/<int:store_id>/edit", methods=["POST"])
@role_required("owner")
def edit(store_id: int):
    try:
        update_store(store_id, request.form)
        flash("Informasi & nama toko berhasil diperbarui.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("stores.index"))


@bp.route("/<int:store_id>/toggle", methods=["POST"])
@role_required("owner")
def toggle(store_id: int):
    try:
        active = toggle_store_status(store_id)
        flash("Toko berhasil diaktifkan." if active else "Toko berhasil dinonaktifkan.", "success")
    except ValueError as err:
        flash(str(err), "danger")
    return redirect(url_for("stores.index"))
