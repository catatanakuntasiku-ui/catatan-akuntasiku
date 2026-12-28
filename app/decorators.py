from functools import wraps
from flask import abort, flash, g, redirect, request, url_for


def login_required(view):
    """Memastikan pengguna sudah login dan akunnya aktif."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Silakan login terlebih dahulu untuk mengakses halaman ini.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def role_required(*roles):
    """Membatasi akses route hanya untuk role tertentu (owner / manajemen)."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Silakan login terlebih dahulu untuk mengakses halaman ini.", "warning")
                return redirect(url_for("auth.login", next=request.path))
            if g.user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def resolve_scoped_store_id(requested_store_id=None) -> int | None:
    """
    Menentukan store_id secara aman dari akun yang sedang login.
    - Akun 'manajemen': SELALU menggunakan g.user['store_id'] dan mengabaikan input user.
    - Akun 'owner': dapat memilih store_id tertentu, atau None untuk semua toko.
    """
    if g.user is None:
        abort(401)
    if g.user["role"] == "manajemen":
        return int(g.user["store_id"])
    if requested_store_id is not None and str(requested_store_id).strip().isdigit():
        return int(str(requested_store_id).strip())
    return None


def assert_store_access(record_store_id: int) -> None:
    """Memblokir akses lintas toko apabila akun manajemen mencoba membuka data toko lain."""
    if g.user is None:
        abort(401)
    if g.user["role"] == "manajemen" and int(record_store_id) != int(g.user["store_id"]):
        abort(403)
