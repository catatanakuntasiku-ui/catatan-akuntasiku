# Sistem Informasi Pencatatan Piutang Multi-Toko

Aplikasi web pencatatan piutang terpusat untuk **satu pemilik usaha (Owner)** yang mengelola **empat unit toko dan empat tim manajemen** dalam **satu aplikasi dan satu database**.

---

## 1. Fitur & Ruang Lingkup

### Hak Akses & Isolasi Toko
- **OWNER:**
  - Melihat seluruh dashboard konsolidasi 4 toko dan memilih toko tertentu.
  - Mengelola unit toko (tambah, ubah nama/informasi toko secara dinamis, aktif/nonaktifkan tanpa menghapus riwayat).
  - Mengelola akun manajemen (`toko1`..`toko4` atau akun tambahan) dan melihat audit log seluruh aktivitas.
  - Mengelola data debitur seluruh toko serta menautkan identitas debitur yang sama lintas toko tanpa mencampur hak akses manajemen.
  - Melihat laporan gabungan piutang eksternal (mengeliminasi transaksi internal antar toko) serta laporan internal antar toko terpisah.
- **MANAJEMEN TOKO (1, 2, 3, 4):**
  - Terikat ketat di backend ke `store_id` pada akunnya (parameter `store_id` dari form/URL diabaikan; akses ID milik toko lain ditolak dengan HTTP `403`).
  - Mengelola debitur toko sendiri, mencatat Piutang Pinjaman Uang & Piutang Penjualan Barang, mencatat pembayaran, membatalkan/mengoreksi transaksi tokonya dengan alasan wajib di audit log, serta melihat piutang/kewajiban antar toko yang melibatkan tokonya.

### Modul Transaksi & Perhitungan
- **Data Debitur:** Kategori *Perorangan*, *Kantor / Instansi*, dan *Toko Rekanan Eksternal*.
- **Piutang Pinjaman Uang:** Pokok pinjaman murni tanpa bunga/denda, jatuh tempo, lampiran dokumen pendukung, dan cicilan/pelunasan.
- **Piutang Penjualan Barang:** Daftar barang otomatis menghitung subtotal, diskon opsional, pembayaran awal opsional (boleh Rp 0), dan sisa piutang otomatis.
- **Piutang Antar Toko Sendiri:** Satu record terhubung untuk sisi Toko Pemberi (*Piutang Internal*) dan Toko Penerima (*Kewajiban Internal*) dengan 3 jenis transaksi internal; setiap penyelesaian langsung memperbarui kedua sisi dan **dieliminasi dari laporan piutang eksternal konsolidasi**.
- **Status Otomatis:** `LUNAS` (saldo 0) > `JATUH TEMPO` (saldo > 0 & lewat tanggal jatuh tempo) > `CICILAN` (ada pembayaran & saldo > 0) > `BELUM LUNAS`.
- **Laporan & Ekspor:** 12 jenis laporan dengan filter tanggal, toko (Owner), kategori debitur, status, pencarian, ekspor **Excel (`.xlsx`)**, **PDF (`.pdf`)**, dan cetak bukti.

---

## 2. Teknologi & Struktur Folder

- **Backend:** Python 3.15, Flask 3.1.3
- **Database:** SQLite (`instance/piutang.db` untuk pengembangan) & siap produksi PostgreSQL via `DATABASE_URL` (`psycopg[binary]`)
- **Frontend:** HTML, CSS, JavaScript, Chart.js 4.4.7
- **Ekspor:** `openpyxl`, `reportlab`

```text
app/
├── __init__.py          # App factory, CSRF guard, session & store context
├── config.py            # Konfigurasi SQLite, PostgreSQL, Demo DB, & Upload
├── database/            # Database layer (connection.py, schema.py, migrations.py, demo.py)
├── decorators.py        # @login_required, @role_required, resolve_scoped_store_id
├── utils.py             # Format Rupiah, status otomatis, upload aman, audit logger
├── services/            # store, user, debtor, receivable, payment, inter_store, report
├── routes/              # auth, dashboard, stores, debtors, receivables, payments, inter_store, reports, reminders, users, activity_logs, profile
├── templates/           # Seluruh antarmuka Owner & Manajemen
└── static/              # CSS modern finance interaktif, app.js, chart.umd.min.js
instance/
├── backups/             # Backup database testing lama yang telah diverifikasi
├── piutang.db           # Database operasional bersih (tanpa data testing/demo)
└── piutang_demo.db      # Database Mode Demo terpisah untuk 4 toko contoh
tests/                   # Pengujian otomatis pytest (17 skenario wajib + CSRF + isolasi)
```

---

## 3. Akun Operasional Awal vs Mode Demo Terpisah

### A. Database Operasional Bersih (`instance/piutang.db`)
Dimulai dalam keadaan bersih (**0 debitur, 0 transaksi, 0 pembayaran, 0 data testing lama**) dengan 4 unit toko awal (`Toko 1`..`Toko 4` yang dapat diubah namanya oleh Owner):

| Role | Username | Password Awal | Cakupan |
| :--- | :--- | :--- | :--- |
| **Owner** | `owner` | `Owner#2026!` | Seluruh 4 toko & konsolidasi |
| **Manajemen Toko 1** | `toko1` | `Toko1#2026!` | Khusus Toko 1 |
| **Manajemen Toko 2** | `toko2` | `Toko2#2026!` | Khusus Toko 2 |
| **Manajemen Toko 3** | `toko3` | `Toko3#2026!` | Khusus Toko 3 |
| **Manajemen Toko 4** | `toko4` | `Toko4#2026!` | Khusus Toko 4 |

### B. Mode Demo Terpisah (`instance/piutang_demo.db`)
Untuk mencoba simulasi lengkap 4 toko tanpa mengotori database operasional, pilih **Mode Demo** di halaman Login:

| Role Demo | Username | Password |
| :--- | :--- | :--- |
| **Owner Demo** | `owner_demo` | `DemoOwner#2026!` |
| **Manajemen Demo Toko 1–4** | `toko1_demo` .. `toko4_demo` | `DemoToko#2026!` |

- **Reset Data Demo:** Saat login sebagai `owner_demo` di Mode Demo, klik tombol **Reset Demo** di topbar (atau `POST /demo/reset`) untuk mengembalikan `instance/piutang_demo.db` ke kondisi contoh awal **tanpa pernah menyentuh `instance/piutang.db`**.

---

## 4. Instalasi & Menjalankan Aplikasi

1. Instal dependensi:
   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
2. Jalankan aplikasi (SQLite dev):
   ```powershell
   .\.venv\Scripts\python.exe run.py
   ```
   *(Untuk produksi PostgreSQL, set environment variable `$env:DATABASE_URL = "postgresql://user:pass@host:5432/dbname"`).*
3. Buka browser di `http://127.0.0.1:5000`.

---

## 5. Pengujian Otomatis (`pytest`)

Jalankan seluruh pengujian wajib (17 skenario isolasi multi-toko, pinjaman uang, penjualan kredit, cicilan, jatuh tempo, transaksi antar toko 2 sisi, eliminasi konsolidasi, koreksi pembayaran, audit log, ekspor Excel/PDF, CSRF, dan reset demo):

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
