import re


def _extract_csrf(html: bytes) -> str:
    m = re.search(rb'name="csrf_token"\s+value="([^"]+)"', html)
    assert m is not None
    return m.group(1).decode("utf-8")


def test_csrf_protection_and_all_pages_render_cleanly(csrf_app):
    c = csrf_app.test_client()

    # Without CSRF -> 403
    assert c.post("/login", data={"username": "owner", "password": "Owner#2026!"}).status_code == 403

    # Login as Owner with valid CSRF
    login_page = c.get("/login")
    assert login_page.status_code == 200
    token = _extract_csrf(login_page.data)

    resp = c.post(
        "/login",
        data={"csrf_token": token, "app_mode": "ops", "username": "owner", "password": "Owner#2026!"},
        follow_redirects=True,
    )
    assert resp.status_code == 200

    for path in ("/", "/stores", "/debtors", "/receivables", "/receivables/new", "/receivables/loans/new", "/receivables/sales/new", "/payments/new", "/payments/history", "/inter-store", "/inter-store/new", "/reminders", "/reports", "/users", "/activity-logs", "/profile"):
        r = c.get(path)
        assert r.status_code == 200, f"Expected 200 on {path}, got {r.status_code}"

    loan_html = c.get("/receivables/loans/new").data
    assert b"Catat Piutang Pinjaman Uang" in loan_html
    sale_html = c.get("/receivables/sales/new").data
    assert b"Catat Penjualan Barang Tempo" in sale_html
