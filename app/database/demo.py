import os
from datetime import datetime, timedelta
from flask import current_app
from werkzeug.security import generate_password_hash
from app.database.connection import close_db, now_str, open_connection, today_str
from app.database.schema import SCHEMA_SQLITE


def ensure_demo_db() -> None:
    """Memastikan database demo terpisah tersedia dan terisi jika belum ada."""
    demo_path = current_app.config["DEMO_DATABASE_PATH"]
    if not os.path.exists(demo_path):
        reset_demo_db()
        return
    conn = open_connection(force_demo=True)
    try:
        tbl = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='stores'"
        ).fetchone()
        if not tbl:
            conn.close()
            reset_demo_db()
            return
        cnt = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
        if cnt == 0:
            conn.close()
            reset_demo_db()
            return
        from app.database.migrations import init_db
        init_db(conn)
    finally:
        try:
            conn.close()
        except Exception:
            pass


def reset_demo_db() -> None:
    """Mereset ulang seluruh database demo (instance/piutang_demo.db) tanpa menyentuh database operasional."""
    demo_path = current_app.config["DEMO_DATABASE_PATH"]
    demo_dir = os.path.dirname(demo_path)
    if demo_dir:
        os.makedirs(demo_dir, exist_ok=True)

    close_db()
    for suffix in ("", "-wal", "-shm"):
        p = f"{demo_path}{suffix}"
        if os.path.exists(p):
            os.remove(p)

    conn = open_connection(force_demo=True)
    try:
        conn.executescript(SCHEMA_SQLITE)
        conn.begin_immediate()
        ts = now_str()
        today = today_str()
        d_today = datetime.strptime(today, "%Y-%m-%d").date()

        def offset_day(days: int) -> str:
            return (d_today + timedelta(days=days)).strftime("%Y-%m-%d")

        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (1, 'demo_multi_toko_schema', ?)",
            (ts,),
        )
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (2, 'intercompany_hutang_borrow_corrections_notifications', ?)",
            (ts,),
        )

        # 4 Perusahaan Contoh
        demo_stores = [
            ("TK-01", "Citra Persada (Demo)", "Jl. Sudirman No. 10, Jakarta", "021-5550101", "Perusahaan utama (Demo)", 1),
            ("TK-02", "Toko Dua (Demo)", "Jl. Pemuda No. 25, Jakarta Timur", "021-5550202", "Unit Toko Dua (Demo)", 0),
            ("TK-03", "Bmart (Demo)", "Jl. Daan Mogot No. 88, Jakarta Barat", "021-5550303", "Unit Bmart (Demo)", 0),
            ("TK-04", "Welcome Mart (Demo)", "Jl. Fatmawati No. 45, Jakarta Selatan", "021-5550404", "Unit Welcome Mart (Demo)", 0),
        ]
        sids = {}
        for idx, (code, name, addr, phone, desc, is_primary) in enumerate(demo_stores, start=1):
            sids[idx] = conn.insert_returning_id(
                """
                INSERT INTO stores (store_code, name, address, phone, description, is_primary, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (code, name, addr, phone, desc, is_primary, ts, ts),
            )

        # 1 Akun Demo Owner + 4 Akun Demo Manajemen
        owner_id = conn.insert_returning_id(
            """
            INSERT INTO users (username, full_name, password_hash, role, store_id, is_active, created_at, updated_at)
            VALUES (?, ?, ?, 'owner', NULL, 1, ?, ?)
            """,
            (
                current_app.config["DEMO_OWNER_USERNAME"],
                "Owner Demo",
                generate_password_hash(current_app.config["DEMO_OWNER_PASSWORD"]),
                ts,
                ts,
            ),
        )
        mids = {}
        for idx in range(1, 5):
            mids[idx] = conn.insert_returning_id(
                """
                INSERT INTO users (username, full_name, password_hash, role, store_id, is_active, created_at, updated_at)
                VALUES (?, ?, ?, 'manajemen', ?, 1, ?, ?)
                """,
                (
                    f"toko{idx}_demo",
                    f"Manajemen Toko {idx} (Demo)",
                    generate_password_hash(current_app.config["DEMO_STORE_PASSWORD"]),
                    sids[idx],
                    ts,
                    ts,
                ),
            )

        # Identitas Lintas Toko oleh Owner (untuk debitur yang berhutang di Toko 1 & Toko 2)
        ident_id = conn.insert_returning_id(
            """
            INSERT INTO debtor_identities (identity_code, canonical_name, notes, created_by, created_at)
            VALUES ('IDN-0001', 'CV Nusantara Abadi (Grup)', 'Bertransaksi kredit di Toko 1 dan Toko 2', ?, ?)
            """,
            (owner_id, ts),
        )

        # Debitur Contoh untuk 4 Toko
        d1 = conn.insert_returning_id(
            """
            INSERT INTO debtors (store_id, identity_id, debtor_code, name, category, phone, address, pic_name, notes, registered_date, is_active, created_by, created_at, updated_at)
            VALUES (?, ?, 'DEB-0001', 'CV Nusantara Abadi', 'toko_rekanan', '081211110001', 'Jl. Industri Raya No. 5', 'Bpk. Hendra', 'Rekanan distributor utama', ?, 1, ?, ?, ?)
            """,
            (sids[1], ident_id, offset_day(-40), mids[1], ts, ts),
        )
        d2 = conn.insert_returning_id(
            """
            INSERT INTO debtors (store_id, identity_id, debtor_code, name, category, phone, address, pic_name, notes, registered_date, is_active, created_by, created_at, updated_at)
            VALUES (?, NULL, 'DEB-0002', 'Budi Santoso', 'perorangan', '081211110002', 'Jl. Melati No. 14', '', 'Pelanggan tetap', ?, 1, ?, ?, ?)
            """,
            (sids[1], offset_day(-25), mids[1], ts, ts),
        )
        d3 = conn.insert_returning_id(
            """
            INSERT INTO debtors (store_id, identity_id, debtor_code, name, category, phone, address, pic_name, notes, registered_date, is_active, created_by, created_at, updated_at)
            VALUES (?, ?, 'DEB-0003', 'CV Nusantara Abadi (Cabang Timur)', 'toko_rekanan', '081211110001', 'Jl. Industri Timur No. 9', 'Ibu Rina', 'Tertaut dengan identitas CV Nusantara Abadi', ?, 1, ?, ?, ?)
            """,
            (sids[2], ident_id, offset_day(-30), mids[2], ts, ts),
        )
        d4 = conn.insert_returning_id(
            """
            INSERT INTO debtors (store_id, identity_id, debtor_code, name, category, phone, address, pic_name, notes, registered_date, is_active, created_by, created_at, updated_at)
            VALUES (?, NULL, 'DEB-0004', 'Koperasi Karyawan Sejahtera', 'kantor_instansi', '0217778889', 'Gd. Graha Karya Lt. 3', 'Ibu Sari', 'Pengadaan ATK kantor', ?, 1, ?, ?, ?)
            """,
            (sids[2], offset_day(-20), mids[2], ts, ts),
        )
        d5 = conn.insert_returning_id(
            """
            INSERT INTO debtors (store_id, identity_id, debtor_code, name, category, phone, address, pic_name, notes, registered_date, is_active, created_by, created_at, updated_at)
            VALUES (?, NULL, 'DEB-0005', 'Dinas Perdagangan Daerah', 'kantor_instansi', '0216665544', 'Jl. Merdeka Barat No. 2', 'Bpk. Wahyu', 'Pembelian perlengkapan kantor', ?, 1, ?, ?, ?)
            """,
            (sids[3], offset_day(-18), mids[3], ts, ts),
        )
        d6 = conn.insert_returning_id(
            """
            INSERT INTO debtors (store_id, identity_id, debtor_code, name, category, phone, address, pic_name, notes, registered_date, is_active, created_by, created_at, updated_at)
            VALUES (?, NULL, 'DEB-0006', 'Toko Sinar Baru', 'toko_rekanan', '081344445555', 'Pasar Induk Blok C-12', 'Bpk. Anton', 'Reseller grosir selatan', ?, 1, ?, ?, ?)
            """,
            (sids[4], offset_day(-15), mids[4], ts, ts),
        )

        ym = today[:7].replace("-", "")

        # Piutang Toko 1: 1 Penjualan Barang (Cicilan) + 1 Pinjaman Uang (Jatuh Tempo)
        r1 = conn.insert_returning_id(
            """
            INSERT INTO receivables (
                transaction_no, store_id, debtor_id, receivable_type, transaction_date, due_date,
                description, subtotal_amount, discount_amount, total_amount, down_payment, notes,
                is_cancelled, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, 'penjualan_barang', ?, ?, 'Penjualan barang grosir paket A', 12000000, 500000, 11500000, 2500000, 'Diskon rekanan Rp 500rb', 0, ?, ?, ?)
            """,
            (f"PIU-0001", sids[1], d1, offset_day(-12), offset_day(18), mids[1], ts, ts),
        )
        conn.executemany(
            "INSERT INTO receivable_details (receivable_id, item_name, quantity, unit_price, subtotal, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            [
                (r1, "Beras Premium 25kg", 20, 350000, 7000000, ts),
                (r1, "Minyak Goreng 10L", 25, 200000, 5000000, ts),
            ],
        )
        conn.execute(
            """
            INSERT INTO payments (payment_no, receivable_id, store_id, payment_date, amount, payment_method, notes, created_by, created_at)
            VALUES (?, ?, ?, ?, 3000000, 'transfer', 'Cicilan ke-1 via BCA', ?, ?)
            """,
            (f"PAY-0001", r1, sids[1], offset_day(-5), mids[1], ts),
        )

        # Toko 1 Pinjaman Uang (Jatuh Tempo)
        conn.execute(
            """
            INSERT INTO receivables (
                transaction_no, store_id, debtor_id, receivable_type, transaction_date, due_date,
                description, subtotal_amount, discount_amount, total_amount, down_payment, notes,
                is_cancelled, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, 'pinjaman_uang', ?, ?, 'Pinjaman modal kerja jangka pendek', 3500000, 0, 3500000, 0, 'Tanpa bunga sesuai kesepakatan', 0, ?, ?, ?)
            """,
            (f"PIU-0002", sids[1], d2, offset_day(-25), offset_day(-3), mids[1], ts, ts),
        )

        # Toko 2: Penjualan Barang (Lunas) & Pinjaman Uang (Belum Lunas)
        r3 = conn.insert_returning_id(
            """
            INSERT INTO receivables (
                transaction_no, store_id, debtor_id, receivable_type, transaction_date, due_date,
                description, subtotal_amount, discount_amount, total_amount, down_payment, notes,
                is_cancelled, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, 'penjualan_barang', ?, ?, 'Pengadaan ATK Koperasi', 4500000, 0, 4500000, 1500000, '', 0, ?, ?, ?)
            """,
            (f"PIU-0003", sids[2], d4, offset_day(-14), offset_day(10), mids[2], ts, ts),
        )
        conn.execute(
            "INSERT INTO receivable_details (receivable_id, item_name, quantity, unit_price, subtotal, created_at) VALUES (?, 'Paket Kertas & Printer', 15, 300000, 4500000, ?)",
            (r3, ts),
        )
        conn.execute(
            """
            INSERT INTO payments (payment_no, receivable_id, store_id, payment_date, amount, payment_method, notes, created_by, created_at)
            VALUES (?, ?, ?, ?, 3000000, 'qris', 'Pelunasan QRIS', ?, ?)
            """,
            (f"PAY-0002", r3, sids[2], offset_day(-2), mids[2], ts),
        )

        conn.execute(
            """
            INSERT INTO receivables (
                transaction_no, store_id, debtor_id, receivable_type, transaction_date, due_date,
                description, subtotal_amount, discount_amount, total_amount, down_payment, notes,
                is_cancelled, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, 'pinjaman_uang', ?, ?, 'Pinjaman dana talangan pengiriman CV Nusantara', 5000000, 0, 5000000, 0, '', 0, ?, ?, ?)
            """,
            (f"PIU-0004", sids[2], d3, offset_day(-4), offset_day(5), mids[2], ts, ts),
        )

        # Toko 3: Penjualan Barang (Mendekati Jatuh Tempo)
        r5 = conn.insert_returning_id(
            """
            INSERT INTO receivables (
                transaction_no, store_id, debtor_id, receivable_type, transaction_date, due_date,
                description, subtotal_amount, discount_amount, total_amount, down_payment, notes,
                is_cancelled, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, 'penjualan_barang', ?, ?, 'Pengadaan Peralatan Kantor', 8000000, 0, 8000000, 2000000, '', 0, ?, ?, ?)
            """,
            (f"PIU-0005", sids[3], d5, offset_day(-10), offset_day(4), mids[3], ts, ts),
        )
        conn.execute(
            "INSERT INTO receivable_details (receivable_id, item_name, quantity, unit_price, subtotal, created_at) VALUES (?, 'Meja & Kursi Kerja Set', 4, 2000000, 8000000, ?)",
            (r5, ts),
        )

        # Toko 4: Penjualan Barang (Belum Lunas)
        r6 = conn.insert_returning_id(
            """
            INSERT INTO receivables (
                transaction_no, store_id, debtor_id, receivable_type, transaction_date, due_date,
                description, subtotal_amount, discount_amount, total_amount, down_payment, notes,
                is_cancelled, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, 'penjualan_barang', ?, ?, 'Order stok grosir Toko Sinar Baru', 6200000, 200000, 6000000, 0, '', 0, ?, ?, ?)
            """,
            (f"PIU-0006", sids[4], d6, offset_day(-7), offset_day(20), mids[4], ts, ts),
        )
        conn.execute(
            "INSERT INTO receivable_details (receivable_id, item_name, quantity, unit_price, subtotal, created_at) VALUES (?, 'Paket Sembako Grosir', 20, 310000, 6200000, ?)",
            (r6, ts),
        )

        # Transaksi Piutang Antar Toko Sendiri (1 transaksi = 2 sisi konsisten!)
        int1 = conn.insert_returning_id(
            """
            INSERT INTO inter_store_transactions (
                transaction_no, source_store_id, destination_store_id, internal_type,
                transaction_date, due_date, amount, description, notes, is_cancelled, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, 'pinjaman_dana', ?, ?, 10000000, 'Dana talangan stok akhir tahun Toko 1 -> Toko 2', 'Disetujui Owner', 0, ?, ?, ?)
            """,
            (f"INT-0001", sids[1], sids[2], offset_day(-10), offset_day(20), owner_id, ts, ts),
        )
        conn.execute(
            """
            INSERT INTO inter_store_settlements (settlement_no, inter_store_transaction_id, settlement_date, amount, payment_method, notes, created_by, created_at)
            VALUES (?, ?, ?, 4000000, 'transfer', 'Pengembalian tahap 1 dari Toko 2 ke Toko 1', ?, ?)
            """,
            (f"STL-0001", int1, offset_day(-3), mids[2], ts),
        )

        conn.execute(
            """
            INSERT INTO inter_store_transactions (
                transaction_no, source_store_id, destination_store_id, internal_type,
                transaction_date, due_date, amount, description, notes, is_cancelled, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, 'barang_belum_lunas', ?, ?, 3500000, 'Mutasi stok barang Bmart -> Welcome Mart', 'Menunggu penyelesaian Welcome Mart', 0, ?, ?, ?)
            """,
            (f"INT-0002", sids[3], sids[4], offset_day(-5), offset_day(15), owner_id, ts, ts),
        )

        # Contoh Hutang perusahaan (pembelian barang secara kredit)
        conn.execute(
            """
            INSERT INTO receivables (
                transaction_no, store_id, debtor_id, entry_type, receivable_type, source_type,
                transaction_date, due_date, description, subtotal_amount, discount_amount, total_amount,
                down_payment, notes, is_cancelled, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, 'hutang', 'penjualan_barang', 'pembelian_barang', ?, ?, 'Pembelian stok kemasan kredit', 2500000, 0, 2500000, 500000, 'Jatuh tempo 14 hari', 0, ?, ?, ?)
            """,
            (f"HTG-0001", sids[1], d1, offset_day(-3), offset_day(14), mids[1], ts, ts),
        )

        # Contoh Peminjaman Barang Antarperusahaan: Citra Persada meminjam 10 kursi dari Bmart
        br1 = conn.insert_returning_id(
            """
            INSERT INTO borrow_requests (
                request_no, owner_store_id, borrower_store_id, borrow_date, target_return_date,
                description, notes, handover_notes, status, requested_by, approved_by, approved_at,
                handed_over_by, handed_over_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'Peminjaman kursi untuk acara rapat tahunan', 'Wajib kembali kondisi baik', 'Diserahterimakan lengkap', 'sedang_dipinjam', ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"PJM-0001", sids[3], sids[1], offset_day(-4), offset_day(5), mids[1], mids[3], ts, mids[3], ts, ts, ts),
        )
        conn.execute(
            """
            INSERT INTO borrow_items (
                borrow_request_id, item_name, unit, quantity_borrowed,
                quantity_returned_good, quantity_damaged, quantity_lost, initial_condition, notes, created_at
            ) VALUES (?, 'Kursi Lipat', 'unit', 10, 0, 0, 0, 'baik', 'Kondisi mulus', ?)
            """,
            (br1, ts),
        )

        conn.execute(
            """
            INSERT INTO activity_logs (user_id, username, role, store_id, action, entity_type, entity_id, description, details_json, ip_address, created_at)
            VALUES (?, 'owner_demo', 'owner', NULL, 'DEMO_SEED', 'system', NULL, 'Inisialisasi data demo 4 perusahaan (terpisah dari data operasional)', '{}', '127.0.0.1', ?)
            """,
            (owner_id, ts),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
