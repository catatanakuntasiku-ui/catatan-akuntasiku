from datetime import datetime, timedelta
from io import BytesIO
from openpyxl import load_workbook
from app.database.connection import open_connection, today_str
from app.services.notification_service import generate_due_notifications
from tests.conftest import login_as


def _date_offset(days: int) -> str:
    d = datetime.strptime(today_str(), "%Y-%m-%d").date() + timedelta(days=days)
    return d.strftime("%Y-%m-%d")


def test_one_active_admin_per_company_and_hutang_piutang(app, client):
    login_as(client, "owner", "Owner#2026!")

    # Coba buat admin kedua yang aktif untuk Citra Persada (store_id=1) -> harus ditolak!
    resp = client.post(
        "/users/create",
        data={
            "username": "citra_dup",
            "full_name": "Admin Duplikat",
            "role": "manajemen",
            "store_id": "1",
            "password": "Password#123",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"sudah memiliki satu akun Admin aktif" in resp.data
    client.post("/logout")

    # Citra Persada (toko1) mencatat Hutang & Piutang sekaligus dalam 1 perusahaan
    login_as(client, "toko1", "Toko1#2026!")
    client.post(
        "/debtors",
        data={"name": "PT Supplier Jaya", "category": "toko_rekanan", "phone": "08120000111", "registered_date": today_str()},
    )
    # Catat Piutang
    r_piu = client.post(
        "/receivables/sales/new",
        data={
            "entry_type": "piutang",
            "source_type": "penjualan_barang",
            "debtor_id": "1",
            "transaction_date": today_str(),
            "due_date": _date_offset(10),
            "description": "Penjualan kredit ke rekanan",
            "subtotal_amount": "4000000",
            "discount_amount": "0",
            "down_payment": "0",
        },
        follow_redirects=True,
    )
    assert r_piu.status_code == 200
    assert b"PIU-" in r_piu.data

    # Catat Hutang
    r_htg = client.post(
        "/receivables/payables/new",
        data={
            "entry_type": "hutang",
            "source_type": "pembelian_barang",
            "debtor_id": "1",
            "transaction_date": today_str(),
            "due_date": _date_offset(15),
            "description": "Pembelian stok kredit dari supplier",
            "item_name[]": ["Karton Packaging"],
            "quantity[]": ["10"],
            "unit_price[]": ["150000"],
            "discount_amount": "0",
            "down_payment": "500000",
        },
        follow_redirects=True,
    )
    assert r_htg.status_code == 200
    assert b"HTG-" in r_htg.data
    assert b"Rp 1.000.000" in r_htg.data

    # Laporan Hutang hanya menampilkan Rp 1.500.000 (sisa Rp 1.000.000)
    rep_htg = client.get("/reports?type=payables")
    assert rep_htg.status_code == 200
    assert b"Rp 1.500.000" in rep_htg.data
    assert b"Rp 4.000.000" not in rep_htg.data

    # Laporan Piutang hanya menampilkan Rp 4.000.000
    rep_piu = client.get("/reports?type=all")
    assert rep_piu.status_code == 200
    assert b"Rp 4.000.000" in rep_piu.data
    assert b"Rp 1.500.000" not in rep_piu.data

    # Admin bisa melihat halaman aktivitas perusahaannya sendiri (/activity-logs/my-company) tapi bukan /activity-logs
    assert client.get("/activity-logs").status_code == 403
    my_log = client.get("/activity-logs/my-company")
    assert my_log.status_code == 200
    assert b"CREATE_PAYABLE" in my_log.data


def test_intercompany_borrow_partial_damaged_lost_and_dual_resolution(client):
    today = today_str()
    due = _date_offset(7)

    # Citra Persada (toko1) meminjam 10 kursi dari Bmart (store_id=3)
    login_as(client, "toko1", "Toko1#2026!")
    create_resp = client.post(
        "/borrows/new",
        data={
            "owner_store_id": "3",
            "borrow_date": today,
            "target_return_date": due,
            "description": "Peminjaman kursi rapat tahunan",
            "item_name[]": ["Kursi Lipat"],
            "quantity[]": ["10"],
            "unit[]": ["unit"],
            "initial_condition[]": ["baik"],
        },
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    assert b"Menunggu Persetujuan" in create_resp.data
    assert b"Kursi Lipat" in create_resp.data
    client.post("/logout")

    # Toko Dua (toko2) TIDAK terlibat -> harus ditolak 403!
    login_as(client, "toko2", "Toko2#2026!")
    assert client.get("/borrows/1").status_code == 403
    assert client.post("/borrows/1/approve").status_code == 403
    client.post("/logout")

    # Bmart (toko3) menerima notifikasi, menyetujui, dan menyerahkan barang
    login_as(client, "toko3", "Toko3#2026!")
    notif3 = client.get("/notifications")
    assert b"Permintaan Peminjaman Barang" in notif3.data
    app_resp = client.post("/borrows/1/approve", follow_redirects=True)
    assert b"Disetujui" in app_resp.data

    # Uji upload bukti tidak valid (fake PDF) -> harus ditolak 400 / error flash!
    bad_ho = client.post(
        "/borrows/1/handover",
        data={
            "handover_notes": "Diserahkan lengkap",
            "attachment": (BytesIO(b"NOT A REAL PDF FILE"), "palsu.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Isi file tidak sesuai" in bad_ho.data

    # Upload PDF asli berhasil -> status Sedang Dipinjam
    ok_ho = client.post(
        "/borrows/1/handover",
        data={
            "handover_notes": "Diserahkan lengkap 10 kursi",
            "attachment": (BytesIO(b"%PDF-1.4\n%test\n"), "berita_acara.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Sedang Dipinjam" in ok_ho.data

    # Pengembalian tahap 1: 4 unit baik -> status Pengembalian Sebagian
    ret1 = client.post(
        "/borrows/1/return",
        data={
            "return_date": today,
            "borrow_item_id[]": ["1"],
            "quantity_returned[]": ["4"],
            "condition_status[]": ["baik"],
            "line_notes[]": ["Tahap 1"],
        },
        follow_redirects=True,
    )
    assert b"Pengembalian Sebagian" in ret1.data

    # Pengembalian tahap 2: 4 baik, 1 rusak, 1 hilang -> status BERMASALAH (TIDAK otomatis selesai!)
    ret2 = client.post(
        "/borrows/1/return",
        data={
            "return_date": today,
            "borrow_item_id[]": ["1", "1", "1"],
            "quantity_returned[]": ["4", "1", "1"],
            "condition_status[]": ["baik", "rusak", "hilang"],
            "line_notes[]": ["Kembali bagus", "Patah kaki", "Hilang saat acara"],
        },
        follow_redirects=True,
    )
    assert b"Bermasalah" in ret2.data
    assert b"KMB-" in ret2.data

    # Bmart setujui penyelesaian khusus (baru 1 pihak -> masih Bermasalah!)
    res_bmart = client.post(
        "/borrows/1/resolve",
        data={"resolution_type": "ganti_rugi", "resolution_notes": "Citra Persada mengganti 2 kursi"},
        follow_redirects=True,
    )
    assert b"Menunggu persetujuan pihak lain" in res_bmart.data
    assert b"Bermasalah" in res_bmart.data
    client.post("/logout")

    # Citra Persada setujui penyelesaian khusus (2/2 pihak -> SELESAI!)
    login_as(client, "toko1", "Toko1#2026!")
    res_citra = client.post(
        "/borrows/1/resolve",
        data={"resolution_type": "ganti_rugi", "resolution_notes": "Setuju ganti 2 kursi"},
        follow_redirects=True,
    )
    assert b"Selesai" in res_citra.data
    # Riwayat pengembalian tetap tersimpan!
    assert b"Patah kaki" in res_citra.data
    assert b"Hilang saat acara" in res_citra.data

    # Laporan peminjaman & pengembalian + Export Excel/PDF
    for rtype in ("borrows", "item_returns", "unreturned_items", "overdue_all", "admin_activity"):
        rp = client.get(f"/reports?type={rtype}")
        assert rp.status_code == 200
    xlsx = client.get("/reports/export/excel?type=borrows")
    assert xlsx.status_code == 200
    load_workbook(BytesIO(xlsx.data))
    pdf = client.get("/reports/export/pdf?type=item_returns")
    assert pdf.status_code == 200
    assert pdf.data.startswith(b"%PDF")


def test_corrections_internal_settled_and_intercompany_dual_approval(app, client):
    today = today_str()

    # 1. Buat transaksi internal di Citra Persada dan lunasi
    login_as(client, "toko1", "Toko1#2026!")
    client.post("/debtors", data={"name": "Debitur Lunas", "category": "perorangan", "phone": "081111999", "registered_date": today})
    client.post(
        "/receivables/loans/new",
        data={
            "debtor_id": "1",
            "entry_type": "piutang",
            "source_type": "pinjaman_uang",
            "transaction_date": today,
            "due_date": _date_offset(10),
            "description": "Pinjaman akan dilunasi",
            "total_amount": "1000000",
            "down_payment": "1000000",
        },
    )
    # Admin tidak boleh edit langsung (403)
    assert client.post("/receivables/1/edit", data={"debtor_id": "1", "transaction_date": today, "due_date": today, "description": "Hack", "total_amount": "900000"}).status_code == 403
    assert client.post("/receivables/1/cancel", data={"cancelled_reason": "Coba batal langsung"}).status_code == 403

    # Admin mengajukan koreksi atas transaksi yang SUDAH LUNAS -> ditolak Owner
    client.post(
        "/corrections/submit",
        data={
            "target_table": "receivables",
            "target_id": "1",
            "request_type": "edit",
            "new_total_amount": "1200000",
            "new_description": "Koreksi nominal lunas",
            "reason": "Salah catat pokok pinjaman",
        },
    )
    client.post("/logout")

    login_as(client, "owner", "Owner#2026!")
    rej = client.post("/corrections/1/decide", data={"decision": "rejected", "notes": "Bukti tidak lengkap"}, follow_redirects=True)
    assert b"Ditolak" in rej.data
    assert b"Rp 1.000.000" in client.get("/receivables/1").data

    # 2. Buat transaksi antarperusahaan Citra Persada (1) -> Toko Dua (2) Rp 5.000.000
    client.post(
        "/inter-store/new",
        data={
            "internal_type": "pinjaman_dana",
            "source_store_id": "1",
            "destination_store_id": "2",
            "transaction_date": today,
            "due_date": _date_offset(20),
            "amount": "5000000",
            "description": "Pinjaman dana awal",
        },
    )
    client.post("/logout")

    # Citra Persada mengajukan koreksi nominal -> Toko Dua menolak -> tidak berubah!
    login_as(client, "toko1", "Toko1#2026!")
    client.post(
        "/corrections/submit",
        data={
            "target_table": "inter_store_transactions",
            "target_id": "1",
            "request_type": "edit",
            "new_amount": "6000000",
            "new_description": "Tambahan dana",
            "reason": "Revisi nilai pinjaman",
        },
    )
    # Pengajuan koreksi pending ke-2 pada transaksi yang sama harus ditolak!
    dup_resp = client.post(
        "/corrections/submit",
        data={
            "target_table": "inter_store_transactions",
            "target_id": "1",
            "request_type": "edit",
            "new_amount": "7000000",
            "reason": "Pengajuan duplikat harus gagal",
        },
        follow_redirects=True,
    )
    assert b"sudah memiliki pengajuan koreksi yang menunggu persetujuan" in dup_resp.data
    client.post("/corrections/2/decide", data={"decision": "approved", "notes": "Setuju dari Citra"})
    client.post("/logout")

    login_as(client, "toko2", "Toko2#2026!")
    # Masih pending sebelum Toko Dua memutuskan
    assert b"Rp 5.000.000" in client.get("/inter-store/1").data
    client.post("/corrections/2/decide", data={"decision": "rejected", "notes": "Nominal tidak sesuai kesepakatan"})
    # Setelah salah satu menolak, nominal TIDAK berubah
    assert b"Rp 5.000.000" in client.get("/inter-store/1").data
    client.post("/logout")

    # Ajukan ulang koreksi -> KEDUA Admin menyetujui -> nominal berubah menjadi Rp 5.500.000!
    login_as(client, "toko1", "Toko1#2026!")
    client.post(
        "/corrections/submit",
        data={
            "target_table": "inter_store_transactions",
            "target_id": "1",
            "request_type": "edit",
            "new_amount": "5500000",
            "new_description": "Revisi disepakati",
            "reason": "Nominal final sudah disepakati",
        },
    )
    client.post("/corrections/3/decide", data={"decision": "approved", "notes": "Citra setuju"})
    client.post("/logout")

    login_as(client, "toko2", "Toko2#2026!")
    both_ok = client.post("/corrections/3/decide", data={"decision": "approved", "notes": "Toko Dua setuju"}, follow_redirects=True)
    assert b"Diterapkan" in both_ok.data
    assert b"Rp 5.500.000" in client.get("/inter-store/1").data


def test_tiered_due_reminders_and_no_duplicates(app, client):
    today = today_str()
    login_as(client, "toko1", "Toko1#2026!")
    client.post("/debtors", data={"name": "Debitur Tempo", "category": "perorangan", "phone": "081234", "registered_date": _date_offset(-40)})

    for offset, desc in [
        (25, "Tempo H-30"),
        (12, "Tempo H-14"),
        (5, "Tempo H-7"),
        (0, "Tempo Hari Ini"),
        (-3, "Tempo Terlambat"),
    ]:
        client.post(
            "/receivables/loans/new",
            data={
                "debtor_id": "1",
                "entry_type": "piutang",
                "source_type": "pinjaman_uang",
                "transaction_date": _date_offset(-40),
                "due_date": _date_offset(offset),
                "description": desc,
                "total_amount": "1000000",
                "down_payment": "0",
            },
        )

    with app.app_context():
        c1 = generate_due_notifications(today)
        assert c1 == 10  # 5 transaksi * (1 perusahaan + 1 owner)
        c2 = generate_due_notifications(today)
        assert c2 == 0  # TIDAK ADA duplikasi pada tanggal yang sama!

        conn = open_connection()
        stages = {
            r["reminder_stage"]
            for r in conn.execute("SELECT DISTINCT reminder_stage FROM notifications WHERE store_id = 1 AND notif_type = 'due_reminder'").fetchall()
        }
        assert stages == {"H-30", "H-14", "H-7", "H", "OVERDUE"}
        conn.close()

    client.post("/logout")
    # Toko Dua TIDAK menerima notifikasi jatuh tempo milik Citra Persada!
    login_as(client, "toko2", "Toko2#2026!")
    notif_t2 = client.get("/notifications")
    assert b"Tempo Terlambat" not in notif_t2.data
    assert b"Tempo H-30" not in notif_t2.data
