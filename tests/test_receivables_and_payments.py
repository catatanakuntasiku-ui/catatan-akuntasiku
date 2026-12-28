from datetime import datetime, timedelta
from app.database.connection import today_str
from tests.conftest import login_as


def test_7_to_11_and_16_loans_sales_payments_status_void_and_history(client):
    login_as(client, "toko1", "Toko1#2026!")
    today = today_str()
    d_today = datetime.strptime(today, "%Y-%m-%d").date()
    future_due = (d_today + timedelta(days=15)).strftime("%Y-%m-%d")
    past_tx = (d_today - timedelta(days=20)).strftime("%Y-%m-%d")
    past_due = (d_today - timedelta(days=4)).strftime("%Y-%m-%d")

    client.post(
        "/debtors",
        data={
            "name": "Bpk. Rahmat",
            "category": "perorangan",
            "phone": "081234500001",
            "registered_date": past_tx,
        },
    )

    # Scenario 7: Piutang pinjaman uang dapat dicatat (tanpa uang muka)
    loan_resp = client.post(
        "/receivables/loans/new",
        data={
            "debtor_id": "1",
            "receivable_type": "pinjaman_uang",
            "transaction_date": past_tx,
            "due_date": past_due,
            "description": "Pinjaman Modal Usaha",
            "total_amount": "2000000",
            "down_payment": "0",
        },
        follow_redirects=True,
    )
    assert loan_resp.status_code == 200
    assert b"Pinjaman Uang" in loan_resp.data
    # Scenario 11: Transaksi jatuh tempo memiliki status JATUH TEMPO
    assert b"JATUH TEMPO" in loan_resp.data

    # Scenario 8: Penjualan kredit dapat dicatat (dengan daftar barang, diskon, tanpa DP)
    sale_resp = client.post(
        "/receivables/sales/new",
        data={
            "debtor_id": "1",
            "receivable_type": "penjualan_barang",
            "transaction_date": today,
            "due_date": future_due,
            "description": "Penjualan Sembako Kredit",
            "item_name[]": ["Beras 25kg", "Gula 10kg"],
            "quantity[]": ["2", "5"],
            "unit_price[]": ["350000", "160000"],
            "discount_amount": "100000",
            "down_payment": "0",
        },
        follow_redirects=True,
    )
    assert sale_resp.status_code == 200
    # Subtotal 1.500.000 - Diskon 100.000 = 1.400.000, status BELUM LUNAS
    assert b"Rp 1.400.000" in sale_resp.data
    assert b"BELUM LUNAS" in sale_resp.data

    # Validasi pembayaran melebihi sisa ditolak (400)
    over = client.post(
        "/payments/new",
        data={
            "receivable_id": "2",
            "payment_method": "tunai",
            "payment_date": today,
            "amount": "1500000",
        },
    )
    assert over.status_code == 400
    assert b"melebihi sisa piutang" in over.data

    # Scenario 9: Pembayaran sebagian memperbarui saldo dengan benar -> CICILAN
    p1 = client.post(
        "/payments/new",
        data={
            "receivable_id": "2",
            "payment_method": "transfer",
            "payment_date": today,
            "amount": "500000",
            "notes": "Cicilan ke-1",
        },
        follow_redirects=True,
    )
    assert p1.status_code == 200
    assert b"Rp 900.000" in p1.data
    assert b"CICILAN" in p1.data

    # Scenario 10: Pelunasan mengubah status menjadi LUNAS
    p2 = client.post(
        "/payments/new",
        data={
            "receivable_id": "2",
            "payment_method": "qris",
            "payment_date": today,
            "amount": "900000",
            "notes": "Pelunasan",
        },
        follow_redirects=True,
    )
    assert p2.status_code == 200
    assert b"LUNAS" in p2.data

    # Scenario 16: Riwayat transaksi tetap tersedia setelah pelunasan
    hist = client.get("/receivables")
    assert b"Penjualan Sembako Kredit" in hist.data
    assert b"LUNAS" in hist.data

    # Admin TIDAK boleh langsung melakukan void/edit/cancel tanpa persetujuan Owner (harus 403)
    direct_void = client.post(
        "/payments/2/void",
        data={"void_reason": "Coba void langsung oleh Admin"},
    )
    assert direct_void.status_code == 403

    # Admin mengajukan koreksi pembayaran -> Owner menyetujui -> saldo kembali Rp 900.000 & status CICILAN
    req_resp = client.post(
        "/corrections/submit",
        data={
            "target_table": "payments",
            "target_id": "2",
            "request_type": "void_payment",
            "reason": "Salah verifikasi QRIS belum masuk",
        },
        follow_redirects=True,
    )
    assert req_resp.status_code == 200
    assert b"Menunggu Persetujuan" in req_resp.data
    client.post("/logout")

    login_as(client, "owner", "Owner#2026!")
    approve_resp = client.post(
        "/corrections/1/decide",
        data={"decision": "approved", "notes": "Disetujui setelah cek mutasi"},
        follow_redirects=True,
    )
    assert approve_resp.status_code == 200
    assert b"Diterapkan" in approve_resp.data

    detail_after = client.get("/receivables/2")
    assert b"CICILAN" in detail_after.data
    assert b"Rp 900.000" in detail_after.data
