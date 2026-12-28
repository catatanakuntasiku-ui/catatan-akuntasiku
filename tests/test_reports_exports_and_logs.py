from io import BytesIO
from openpyxl import load_workbook
from app.database.connection import open_connection, today_str
from tests.conftest import login_as


def test_6_12_13_14_17_inter_store_consolidation_exports_audit_and_demo_reset(app, client):
    today = today_str()

    # 1. Buat piutang eksternal di Toko 1 (Rp 5.000.000) & Toko 2 (Rp 3.000.000)
    login_as(client, "toko1", "Toko1#2026!")
    client.post("/debtors", data={"name": "Debitur Eks 1", "category": "perorangan", "phone": "08110001", "registered_date": today})
    client.post(
        "/receivables/loans/new",
        data={
            "debtor_id": "1",
            "receivable_type": "pinjaman_uang",
            "transaction_date": today,
            "due_date": today,
            "description": "Pinjaman Eksternal Toko 1",
            "total_amount": "5000000",
            "down_payment": "0",
        },
    )
    client.post("/logout")

    login_as(client, "toko2", "Toko2#2026!")
    client.post("/debtors", data={"name": "Debitur Eks 2", "category": "kantor_instansi", "phone": "08110002", "registered_date": today})
    client.post(
        "/receivables/loans/new",
        data={
            "debtor_id": "2",
            "receivable_type": "pinjaman_uang",
            "transaction_date": today,
            "due_date": today,
            "description": "Pinjaman Eksternal Toko 2",
            "total_amount": "3000000",
            "down_payment": "0",
        },
    )
    client.post("/logout")

    # 2. Scenario 12: Transaksi antar toko mencatat kedua sisi secara konsisten (Toko 1 -> Toko 2 Rp 10.000.000)
    login_as(client, "owner", "Owner#2026!")
    inter_resp = client.post(
        "/inter-store/new",
        data={
            "internal_type": "pinjaman_dana",
            "source_store_id": "1",
            "destination_store_id": "2",
            "transaction_date": today,
            "due_date": today,
            "amount": "10000000",
            "description": "Pinjaman modal Toko 1 ke Toko 2",
        },
        follow_redirects=True,
    )
    assert inter_resp.status_code == 200
    assert b"Rp 10.000.000" in inter_resp.data

    # Scenario 13: Pembayaran antar toko memperbarui saldo kedua sisi (Toko 2 bayar Rp 4.000.000 -> sisa Rp 6.000.000)
    client.post("/logout")
    login_as(client, "toko2", "Toko2#2026!")
    # Toko 2 dapat melihat sisi kewajibannya
    t2_inter = client.get("/inter-store/1")
    assert t2_inter.status_code == 200
    assert b"Kewajiban Internal" in t2_inter.data

    stl_resp = client.post(
        "/inter-store/1/settle",
        data={"settlement_date": today, "payment_method": "transfer", "amount": "4000000", "notes": "Cicilan internal"},
        follow_redirects=True,
    )
    assert stl_resp.status_code == 200
    assert b"Rp 6.000.000" in stl_resp.data
    assert b"CICILAN" in stl_resp.data
    client.post("/logout")

    # Toko 3 TIDAK terlibat di transaksi Toko 1 <-> Toko 2 sehingga HARUS ditolak (403)
    login_as(client, "toko3", "Toko3#2026!")
    assert client.get("/inter-store/1").status_code == 403
    client.post("/logout")

    # Toko 1 melihat sisa piutang internalnya juga Rp 6.000.000
    login_as(client, "toko1", "Toko1#2026!")
    t1_inter = client.get("/inter-store/1")
    assert t1_inter.status_code == 200
    assert b"Piutang Internal" in t1_inter.data
    assert b"Rp 6.000.000" in t1_inter.data
    client.post("/logout")

    # Scenario 6 & 14: Owner melihat laporan gabungan; transaksi antar toko Rp 10jt TIDAK menggandakan piutang eksternal (tetap Rp 8.000.000)
    login_as(client, "owner", "Owner#2026!")
    ext_report = client.get("/reports?type=external_consolidated")
    assert ext_report.status_code == 200
    assert b"Rp 8.000.000" in ext_report.data
    assert b"Rp 10.000.000" not in ext_report.data

    # Laporan internal terpisah menampilkan Rp 10.000.000 & sisa Rp 6.000.000
    int_report = client.get("/reports?type=inter_store")
    assert int_report.status_code == 200
    assert b"Rp 10.000.000" in int_report.data
    assert b"Rp 6.000.000" in int_report.data

    # Export Excel & PDF
    xlsx_resp = client.get("/reports/export/excel?type=external_consolidated")
    assert xlsx_resp.status_code == 200
    wb = load_workbook(BytesIO(xlsx_resp.data))
    assert wb.active["A1"].value is not None

    pdf_resp = client.get("/reports/export/pdf?type=by_store")
    assert pdf_resp.status_code == 200
    assert pdf_resp.data.startswith(b"%PDF")

    # Scenario 17: Audit log mencatat aktivitas penting
    logs = client.get("/activity-logs")
    assert logs.status_code == 200
    for act in (b"CREATE_DEBTOR", b"CREATE_RECEIVABLE", b"CREATE_INTER_STORE", b"INTER_STORE_SETTLEMENT", b"LOGIN"):
        assert act in logs.data
    client.post("/logout")

    # Uji Mode Demo & Reset Data Demo TIDAK menghapus data operasional (tetap ada 2 debitur & 2 piutang di ops DB)
    demo_login = login_as(client, "owner_demo", "DemoOwner#2026!", mode="demo")
    assert demo_login.status_code == 200
    assert b"MODE DEMO TERPISAH" in demo_login.data
    reset_resp = client.post("/demo/reset", follow_redirects=True)
    assert reset_resp.status_code == 200
    assert b"berhasil direset" in reset_resp.data

    with app.app_context():
        ops_conn = open_connection(force_demo=False)
        assert ops_conn.execute("SELECT COUNT(*) AS cnt FROM receivables").fetchone()["cnt"] == 2
        ops_conn.close()
