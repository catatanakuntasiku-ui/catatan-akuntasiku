# Panduan Deploy `catatan_akuntasiku` ke Vercel + Supabase (Akun Client)

## 1. Sebelum `git push`
File `.gitignore` sudah dibuat agar `.venv/`, `instance/`, `*.db`, `.env`, dan `.secret_key` **tidak ikut ter-upload** ke GitHub.

Cek dulu sebelum push:
```bash
git status
```
Pastikan **tidak ada** file di folder `instance/`, `.venv/`, atau `.env` yang ikut di-stage.

---

## 2. Setup Supabase (di Akun Client)
1. Buat project baru di **Supabase** (region terdekat: **Singapore / `ap-southeast-1`**).
2. Buka menu **Connect** → pilih **Session Pooler** (IPv4, port `5432`) atau **Transaction Pooler** (port `6543`) → salin `DATABASE_URL` dan tambahkan `?sslmode=require` di akhir.
3. Buka menu **Storage** → buat **Private Bucket** (centang *non-public*) bernama **`attachments`**.
4. Buka **Settings → API** → salin:
   - `Project URL` → untuk `SUPABASE_URL`
   - `service_role` / Secret key → untuk `SUPABASE_SERVICE_ROLE_KEY` (**jangan pernah taruh di frontend!**)

> Setelah aplikasi pertama kali diakses (tabel otomatis dibuat oleh Flask), jalankan SQL berikut di **Supabase SQL Editor** agar tabel `public` tidak bisa diakses publik lewat Data API:
```sql
DO $$
DECLARE
  t text;
BEGIN
  FOR t IN
    SELECT tablename FROM pg_tables WHERE schemaname = 'public'
  LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY;', t);
    EXECUTE format('REVOKE ALL ON TABLE public.%I FROM anon, authenticated;', t);
  END LOOP;
END $$;
```

---

## 3. Deploy ke Vercel (di Akun Client)
1. Login ke **Vercel** akun client → **Add New → Project** → import repo GitHub client.
2. Biarkan Framework Preset default (**Other / Python**), karena `vercel.json` dan `api/index.py` sudah disiapkan.
3. Tambahkan **Environment Variables** (lihat contoh di `.env.example`):
   - `SECRET_KEY` *(wajib — buat dengan `python -c "import secrets; print(secrets.token_hex(32))"`)*
   - `DATABASE_URL` *(Session/Transaction Pooler Supabase + `?sslmode=require`)*
   - `SHOW_DEMO_SWITCH` = `0`
   - `DEMO_ONLY` = `0`
   - `COMPANY_NAME` = `catatan_akuntasiku`
   - `INITIAL_OWNER_PASSWORD` = *(password kuat)*
   - `INITIAL_TOKO1_PASSWORD` .. `INITIAL_TOKO4_PASSWORD` = *(password kuat)*
   - `SUPABASE_URL` = `https://PROJECT_REF.supabase.co`
   - `SUPABASE_SERVICE_ROLE_KEY` = *(secret key Supabase)*
   - `SUPABASE_STORAGE_BUCKET` = `attachments`
4. Klik **Deploy**.
   - *Catatan:* jika repo GitHub bersifat **private** dan Vercel memakai plan **Hobby (gratis)**, push dari akun collaborator biasanya tidak memicu deploy otomatis — cukup minta akun **client** merge PR atau klik *Redeploy* di Vercel.

---

## 4. Checklist Pasca-Deploy
- [ ] Login sebagai `owner` & ganti password jika perlu.
- [ ] Login sebagai `toko1`–`toko4`, pastikan sidebar menampilkan nama perusahaan masing-masing (`Citra Persada`, `Toko Dua`, `Bmart`, `Welcome Mart`) dengan subjudul `catatan_akuntasiku`.
- [ ] Tes buat 1 transaksi + upload bukti gambar/PDF → pastikan bisa diunduh ulang setelah refresh.
- [ ] Tes unduh **Rekap Lengkap (.xlsx)** dan **Export PDF**.
- [ ] Jalankan SQL RLS di langkah 2 pada Supabase SQL Editor.
- [ ] Gunakan backup otomatis di dashboard **Supabase** (menu Database → Backups) karena SQLite lokal tidak dipakai di produksi.
