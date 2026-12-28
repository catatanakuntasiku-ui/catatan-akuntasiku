from app.database.connection import open_connection
from tests.conftest import login_as


def test_1_to_5_owner_4_stores_and_strict_store_isolation(app, client):
    # Scenario 1: Owner dapat melihat empat toko & mengubah nama toko
    login_as(client, "owner", "Owner#2026!")
    stores_resp = client.get("/stores")
    assert stores_resp.status_code == 200
    for n in (b"Citra Persada", b"Toko Dua", b"Bmart", b"Welcome Mart"):
        assert n in stores_resp.data

    rename = client.post(
        "/stores/1/edit",
        data={"name": "Toko Utama Pusat", "address": "Jl. Utama 1", "phone": "021111"},
        follow_redirects=True,
    )
    assert rename.status_code == 200
    assert b"Toko Utama Pusat" in rename.data

    # Buat debitur & transaksi di Toko 1 dan Toko 2 sebagai Owner
    client.post(
        "/debtors",
        data={
            "store_id": "1",
            "name": "Debitur Toko Satu",
            "category": "perorangan",
            "phone": "0811111111",
            "registered_date": "2026-12-01",
        },
    )
    client.post(
        "/debtors",
        data={
            "store_id": "2",
            "name": "Debitur Toko Dua",
            "category": "kantor_instansi",
            "phone": "0822222222",
            "registered_date": "2026-12-01",
        },
    )
    client.post(
        "/receivables/new",
        data={
            "store_id": "1",
            "debtor_id": "1",
            "receivable_type": "pinjaman_uang",
            "transaction_date": "2026-12-01",
            "due_date": "2026-12-30",
            "description": "Pinjaman Rahasia Toko 1",
            "total_amount": "2000000",
            "down_payment": "0",
        },
    )
    client.post(
        "/receivables/new",
        data={
            "store_id": "2",
            "debtor_id": "2",
            "receivable_type": "penjualan_barang",
            "transaction_date": "2026-12-01",
            "due_date": "2026-12-30",
            "description": "Penjualan Rahasia Toko 2",
            "subtotal_amount": "3000000",
            "discount_amount": "0",
            "down_payment": "0",
        },
    )
    client.post("/logout")

    # Scenario 2: Manajemen Toko 1 hanya dapat melihat Toko 1
    dash1 = login_as(client, "toko1", "Toko1#2026!")
    assert dash1.status_code == 200
    assert b"Toko Utama Pusat" in dash1.data
    rec_list1 = client.get("/receivables")
    assert b"Pinjaman Rahasia Toko 1" in rec_list1.data
    assert b"Penjualan Rahasia Toko 2" not in rec_list1.data

    # Scenario 4: Manajemen tidak dapat mengganti store_id melalui request (URL maupun POST)
    tampered_list = client.get("/receivables?store_id=2")
    assert b"Pinjaman Rahasia Toko 1" in tampered_list.data
    assert b"Penjualan Rahasia Toko 2" not in tampered_list.data

    # Coba POST debitur dengan store_id=2 oleh Manajemen Toko 1 -> harus tetap masuk ke store_id=1!
    client.post(
        "/debtors",
        data={
            "store_id": "2",
            "name": "Debitur Uji Tamper",
            "category": "perorangan",
            "phone": "0833333333",
            "registered_date": "2026-12-02",
        },
    )
    with app.app_context():
        conn = open_connection()
        row = conn.execute("SELECT store_id FROM debtors WHERE name = 'Debitur Uji Tamper'").fetchone()
        assert row["store_id"] == 1
        conn.close()

    # Scenario 5: Manajemen tidak dapat mengakses dashboard Owner / toko / manajemen akun / audit log
    assert client.get("/owner/dashboard").status_code == 403
    assert client.get("/stores").status_code == 403
    assert client.get("/users").status_code == 403
    assert client.get("/activity-logs").status_code == 403
    client.post("/logout")

    # Scenario 3 & 15: Manajemen Toko 2 tidak dapat membuka transaksi Toko 1 atau membayar transaksi Toko 1
    login_as(client, "toko2", "Toko2#2026!")
    assert client.get("/receivables/1").status_code == 403
    assert client.get("/receivables/1/edit").status_code == 403
    assert client.post("/receivables/1/cancel", data={"cancelled_reason": "Paksa batal"}).status_code == 403
    assert client.get("/debtors/1").status_code == 403
    assert client.post(
        "/payments/new",
        data={
            "receivable_id": "1",
            "payment_method": "tunai",
            "payment_date": "2026-12-05",
            "amount": "100000",
        },
    ).status_code == 403
