from io import BytesIO
from app.database.connection import today_str
from app.routes import auth as auth_routes
from tests.conftest import login_as


def test_quick_create_money_dots_pagination_backup_and_rate_limit(app, client):
    today = today_str()
    auth_routes._LOGIN_FAILURES.clear()

    # 1. Login Admin Citra Persada -> quick-create pihak terkait lewat endpoint JSON
    login_as(client, "toko1", "Toko1#2026!")
    qc = client.post(
        "/debtors/quick-create",
        data={
            "name": "CV Cepat Tanggap",
            "category": "toko_rekanan",
            "phone": "081299988877",
            "address": "Jl. Merdeka 10",
            "store_id": "2",  # Coba tamper -> backend tetap paksa store_id=1!
        },
    )
    assert qc.status_code == 201
    payload = qc.get_json()
    assert payload["ok"] is True
    assert payload["debtor"]["store_id"] == 1
    deb_id = str(payload["debtor"]["id"])

    # 2. Nominal berformat titik Rupiah (1.500.000) diterima dengan akurat
    rec = client.post(
        "/receivables/new",
        data={
            "entry_type": "piutang",
            "source_type": "pinjaman_uang",
            "debtor_id": deb_id,
            "transaction_date": today,
            "due_date": today,
            "description": "Pinjaman uji format titik",
            "subtotal_amount": "1.500.000",
            "down_payment": "250.000",
        },
        follow_redirects=True,
    )
    assert rec.status_code == 200
    assert b"Rp 1.250.000" in rec.data

    # 3. Pagination halaman daftar berjalan lancar
    for url in ("/receivables?page=1", "/payments/history?page=1", "/notifications?page=1", "/activity-logs/my-company?page=1"):
        r = client.get(url)
        assert r.status_code == 200

    # Admin tidak boleh memicu backup database atau export seluruh DB Excel (403)
    assert client.post("/stores/backup").status_code == 403
    assert client.get("/stores/export-excel").status_code == 403
    client.post("/logout")

    # 4. Owner dapat membuat backup SQLite & export seluruh database ke Excel (.xlsx)
    login_as(client, "owner", "Owner#2026!")
    bk_resp = client.post("/stores/backup", follow_redirects=True)
    assert bk_resp.status_code == 200
    assert b"Backup database berhasil disimpan" in bk_resp.data

    from openpyxl import load_workbook
    xlsx_resp = client.get("/stores/export-excel")
    assert xlsx_resp.status_code == 200
    wb = load_workbook(BytesIO(xlsx_resp.data))
    for sname in ("Ringkasan", "Perusahaan", "Pengguna", "Hutang_Piutang", "Pembayaran", "Peminjaman_Barang"):
        assert sname in wb.sheetnames
    user_headers = [c.value for c in wb["Pengguna"][1]]
    assert "password_hash" not in user_headers
    assert "username" in user_headers
    assert wb["Hutang_Piutang"].max_row == 2

    # PDF dengan lebar kolom proporsional tetap valid
    pdf = client.get("/reports/export/pdf?type=all")
    assert pdf.status_code == 200
    assert pdf.data.startswith(b"%PDF")
    client.post("/logout")

    # 5. Rate limit login: 5x gagal berturut-turut -> ke-6 ditolak 429
    auth_routes._LOGIN_FAILURES.clear()
    for _ in range(5):
        bad = client.post("/login", data={"username": "toko2", "password": "SalahPassword", "app_mode": "ops"})
        assert bad.status_code == 401
    blocked = client.post("/login", data={"username": "toko2", "password": "Toko2#2026!", "app_mode": "ops"})
    assert blocked.status_code == 429
    assert b"Terlalu banyak percobaan login gagal" in blocked.data
    auth_routes._LOGIN_FAILURES.clear()


def test_rekap_excel_business_template_and_isolation(app, client):
    from openpyxl import load_workbook

    today = today_str()
    # Toko 1 mencatat piutang Rp 2.000.000 (DP 500.000 -> sisa 1.500.000) & hutang Rp 800.000
    login_as(client, "toko1", "Toko1#2026!")
    d1 = client.post(
        "/debtors/quick-create",
        data={"name": "PT Pembeli Utama", "category": "kantor_instansi", "phone": "0811111111"},
    ).get_json()["debtor"]["id"]
    client.post(
        "/receivables/new",
        data={
            "entry_type": "piutang",
            "source_type": "pinjaman_uang",
            "debtor_id": str(d1),
            "transaction_date": today,
            "due_date": today,
            "description": "Tagihan modal kerja",
            "subtotal_amount": "2.000.000",
            "down_payment": "500.000",
        },
    )
    client.post(
        "/receivables/new",
        data={
            "entry_type": "hutang",
            "source_type": "pinjaman_uang",
            "debtor_id": str(d1),
            "transaction_date": today,
            "due_date": today,
            "description": "Hutang supplier bahan",
            "subtotal_amount": "800.000",
            "down_payment": "0",
        },
    )
    client.post("/logout")

    # Toko 2 mencatat piutang Rp 5.000.000
    login_as(client, "toko2", "Toko2#2026!")
    d2 = client.post(
        "/debtors/quick-create",
        data={"name": "Toko Cabang Rahasia", "category": "toko_rekanan", "phone": "0822222222"},
    ).get_json()["debtor"]["id"]
    client.post(
        "/receivables/new",
        data={
            "entry_type": "piutang",
            "source_type": "pinjaman_uang",
            "debtor_id": str(d2),
            "transaction_date": today,
            "due_date": today,
            "description": "Piutang khusus Toko Dua",
            "subtotal_amount": "5.000.000",
            "down_payment": "0",
        },
    )
    client.post("/logout")

    # Admin Toko 1 mengunduh rekap Excel sambil mencoba tamper store_id=2 -> tetap hanya data Toko 1!
    login_as(client, "toko1", "Toko1#2026!")
    r_adm = client.get("/reports/export/rekap-excel?store_id=2")
    assert r_adm.status_code == 200
    wb_adm = load_workbook(BytesIO(r_adm.data), data_only=False)
    expected_sheets = [
        "Ringkasan",
        "Daftar Piutang",
        "Rekap Per Debitur",
        "Daftar Hutang",
        "Riwayat Pembayaran",
        "Antarperusahaan",
        "Peminjaman Barang",
    ]
    assert wb_adm.sheetnames == expected_sheets
    ws_piu = wb_adm["Daftar Piutang"]
    # Pastikan data Toko 2 tidak bocor ke rekap Admin Toko 1
    names_adm = [ws_piu.cell(row=r, column=4).value for r in range(10, ws_piu.max_row + 1)]
    assert "PT Pembeli Utama" in names_adm
    assert "Toko Cabang Rahasia" not in names_adm
    # Pastikan nominal disimpan sebagai angka murni & rumus sisa/total ada
    assert ws_piu.cell(row=10, column=10).value == 2000000
    assert str(ws_piu.cell(row=10, column=12).value).startswith("=MAX(0,J10-K10)")
    assert str(ws_piu.cell(row=11, column=10).value).startswith("=SUM(")
    # Pastikan hutang tidak tercampur ke Rekap Per Debitur piutang
    ws_deb = wb_adm["Rekap Per Debitur"]
    assert ws_deb.cell(row=10, column=7).value == 2000000
    client.post("/logout")

    # Owner mengunduh rekap gabungan -> memuat kedua perusahaan + grafik
    login_as(client, "owner", "Owner#2026!")
    r_own = client.get("/reports/export/rekap-excel")
    assert r_own.status_code == 200
    wb_own = load_workbook(BytesIO(r_own.data), data_only=False)
    ws_piu_own = wb_own["Daftar Piutang"]
    names_own = [ws_piu_own.cell(row=r, column=4).value for r in range(10, ws_piu_own.max_row + 1)]
    assert "PT Pembeli Utama" in names_own
    assert "Toko Cabang Rahasia" in names_own
    assert len(wb_own["Ringkasan"]._charts) == 1
    # Pastikan export per-tab /reports/export/excel juga memakai angka murni & rumus SUM
    r_tab = client.get("/reports/export/excel?type=all")
    assert r_tab.status_code == 200
    wb_tab = load_workbook(BytesIO(r_tab.data), data_only=False)
    ws_tab = wb_tab.active
    assert any(
        isinstance(ws_tab.cell(row=r, column=c).value, str) and ws_tab.cell(row=r, column=c).value.startswith("=SUM(")
        for r in range(1, ws_tab.max_row + 1)
        for c in range(1, ws_tab.max_column + 1)
    )


def test_uiux_v2_filters_badges_wa_and_login(app, client):
    from app.services.notification_service import count_actionable_notifications, generate_due_notifications
    from app.services.report_service import get_dashboard_data
    from app.utils import build_wa_reminder_url, normalize_wa_phone

    # 1. Helper URL WhatsApp
    assert normalize_wa_phone("0812-3456-7890") == "6281234567890"
    assert normalize_wa_phone("+62 856 1122 3344") == "6285611223344"
    wa_url = build_wa_reminder_url(
        "081234567890", "CV Berkah", "PIU-0001", "Citra Persada", 3000000, "2026-12-20", "piutang"
    )
    assert wa_url.startswith("https://wa.me/6281234567890?text=")
    assert "PIU-0001" in wa_url

    # 2. Login halaman operasional bersih + tautan halus ke Mode Demo
    r_ops = client.get("/login")
    assert r_ops.status_code == 200
    assert b"Coba Mode Demo" in r_ops.data
    assert b'type="radio"' not in r_ops.data

    r_demo = client.get("/login?mode=demo")
    assert r_demo.status_code == 200
    assert b"Mode Demo Aktif" in r_demo.data

    # 3. Dashboard tidak menampilkan LOGIN/LOGOUT & badge actionable terpisah
    login_as(client, "toko1", "Toko1#2026!")
    today = today_str()
    d_id = client.post(
        "/debtors/quick-create",
        data={"name": "Debitur Uji UI", "category": "perorangan", "phone": "081233344455"},
    ).get_json()["debtor"]["id"]
    client.post(
        "/receivables/new",
        data={
            "entry_type": "piutang",
            "source_type": "pinjaman_uang",
            "debtor_id": str(d_id),
            "transaction_date": today,
            "due_date": today,
            "description": "Uji filter dashboard",
            "subtotal_amount": "500.000",
            "down_payment": "0",
        },
    )
    with app.app_context():
        generate_due_notifications(today)
        dash = get_dashboard_data(scoped_store_id=1, is_owner=False)
        actions = [lg["action"] for lg in dash["recent_logs"]]
        assert "LOGIN" not in actions
        assert "LOGOUT" not in actions
        assert "LOGIN_FAILED" not in actions
        urgent = count_actionable_notifications({"role": "manajemen", "store_id": 1})
        assert urgent >= 1

    # 4. Halaman /reports dikelompokkan jadi 4 kategori & /reminders punya tombol WA
    rep = client.get("/reports?type=borrows")
    assert rep.status_code == 200
    assert b"report-group-tabs" in rep.data
    rem = client.get("/reminders")
    assert rem.status_code == 200
    assert b"https://wa.me/6281233344455" in rem.data


def test_sound_effect_triggers_once_for_receivable_and_payment(app, client):
    login_as(client, "toko1", "Toko1#2026!")
    today = today_str()
    d_id = client.post(
        "/debtors/quick-create",
        data={"name": "Debitur Suara", "category": "perorangan", "phone": "081200001111"},
    ).get_json()["debtor"]["id"]

    # Pencatatan piutang -> emits data-play-sound="receivable" once
    r_rec = client.post(
        "/receivables/new",
        data={
            "entry_type": "piutang",
            "source_type": "pinjaman_uang",
            "debtor_id": str(d_id),
            "transaction_date": today,
            "due_date": today,
            "description": "Uji suara piutang",
            "subtotal_amount": "400.000",
            "down_payment": "0",
        },
        follow_redirects=True,
    )
    assert r_rec.status_code == 200
    assert b'data-play-sound="receivable"' in r_rec.data

    # Refresh halaman tidak boleh memutar ulang suara
    r_again = client.get("/receivables")
    assert b'data-play-sound="receivable"' not in r_again.data

    # Ambil ID transaksi lalu catat pembayaran -> emits data-play-sound="payment"
    with app.app_context():
        from app.database.connection import get_db
        rec_id = get_db().execute("SELECT id FROM receivables ORDER BY id DESC LIMIT 1").fetchone()["id"]
    r_pay = client.post(
        "/payments/new",
        data={
            "receivable_id": str(rec_id),
            "payment_date": today,
            "amount": "200.000",
            "payment_method": "tunai",
            "notes": "Cicilan uji suara",
        },
        follow_redirects=True,
    )
    assert r_pay.status_code == 200
    assert b'data-play-sound="payment"' in r_pay.data

    # Polling live-events untuk Toko 1 hanya melihat transaksi/pembayaran Toko 1
    ev_t1 = client.get("/notifications/live-events?after_rec=0&after_pay=0&after_stl=0").get_json()
    assert len(ev_t1["events"]) >= 2
    assert all("Toko Dua" not in e["title"] for e in ev_t1["events"])
    client.post("/logout")

    # Toko 2 membuat transaksi baru -> tidak boleh muncul pada polling Toko 1
    login_as(client, "toko2", "Toko2#2026!")
    d2_id = client.post(
        "/debtors/quick-create",
        data={"name": "Debitur T2 Rahasia", "category": "perorangan", "phone": "081299990000"},
    ).get_json()["debtor"]["id"]
    client.post(
        "/receivables/new",
        data={
            "entry_type": "piutang",
            "source_type": "pinjaman_uang",
            "debtor_id": str(d2_id),
            "transaction_date": today,
            "due_date": today,
            "description": "Rahasia T2",
            "subtotal_amount": "300.000",
            "down_payment": "0",
        },
    )
    client.post("/logout")

    login_as(client, "toko1", "Toko1#2026!")
    ev_t1_after = client.get(f"/notifications/live-events?after_rec={ev_t1['max_rec']}&after_pay={ev_t1['max_pay']}&after_stl=0").get_json()
    assert ev_t1_after["events"] == []
    client.post("/logout")

    # Owner melihat transaksi baru dari Toko 2
    login_as(client, "owner", "Owner#2026!")
    ev_own = client.get(f"/notifications/live-events?after_rec={ev_t1['max_rec']}&after_pay={ev_t1['max_pay']}&after_stl=0").get_json()
    assert any(e["kind"] == "receivable" and "Toko Dua" in e["title"] for e in ev_own["events"])


def test_dynamic_company_branding_and_web_name(app, client):
    # Login page shows catatan_akuntasiku (not Citra Persada Group)
    r_login = client.get("/login")
    assert b"catatan_akuntasiku" in r_login.data
    assert b"Citra Persada Group" not in r_login.data

    # Owner sees catatan_akuntasiku + Semua Perusahaan (Owner)
    login_as(client, "owner", "Owner#2026!")
    r_own = client.get("/")
    assert b"<h1>catatan_akuntasiku</h1>" in r_own.data
    assert b"Semua Perusahaan (Owner)" in r_own.data
    assert b"Citra Persada Group" not in r_own.data
    client.post("/logout")

    # Admin Toko 1 sees Citra Persada (CP) + subtitle catatan_akuntasiku
    login_as(client, "toko1", "Toko1#2026!")
    r_t1 = client.get("/")
    assert b"<h1>Citra Persada</h1>" in r_t1.data
    assert b">CP</span>" in r_t1.data
    assert b"<span>catatan_akuntasiku</span>" in r_t1.data
    client.post("/logout")

    # Admin Toko 2 sees Toko Dua (TD) + subtitle catatan_akuntasiku
    login_as(client, "toko2", "Toko2#2026!")
    r_t2 = client.get("/")
    assert b"<h1>Toko Dua</h1>" in r_t2.data
    assert b">TD</span>" in r_t2.data
    assert b"<span>catatan_akuntasiku</span>" in r_t2.data
    client.post("/logout")

    # Admin Toko 3 sees Bmart (BM)
    login_as(client, "toko3", "Toko3#2026!")
    r_t3 = client.get("/")
    assert b"<h1>Bmart</h1>" in r_t3.data
    assert b">BM</span>" in r_t3.data
    client.post("/logout")

    # Admin Toko 4 sees Welcome Mart (WM)
    login_as(client, "toko4", "Toko4#2026!")
    r_t4 = client.get("/")
    assert b"<h1>Welcome Mart</h1>" in r_t4.data
    assert b">WM</span>" in r_t4.data

