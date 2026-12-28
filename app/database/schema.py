SCHEMA_SQLITE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    store_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    address TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    is_primary INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('owner', 'manajemen')),
    store_id INTEGER REFERENCES stores(id),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (
        (role = 'owner' AND store_id IS NULL) OR
        (role = 'manajemen' AND store_id IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS debtor_identities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    identity_code TEXT NOT NULL UNIQUE,
    canonical_name TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS debtors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    store_id INTEGER NOT NULL REFERENCES stores(id),
    identity_id INTEGER REFERENCES debtor_identities(id),
    debtor_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('perorangan', 'kantor_instansi', 'toko_rekanan')),
    phone TEXT NOT NULL,
    address TEXT NOT NULL DEFAULT '',
    pic_name TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    registered_date TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS receivables (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_no TEXT NOT NULL UNIQUE,
    store_id INTEGER NOT NULL REFERENCES stores(id),
    debtor_id INTEGER NOT NULL REFERENCES debtors(id),
    entry_type TEXT NOT NULL DEFAULT 'piutang' CHECK (entry_type IN ('piutang', 'hutang')),
    receivable_type TEXT NOT NULL CHECK (receivable_type IN ('pinjaman_uang', 'penjualan_barang')),
    source_type TEXT NOT NULL DEFAULT '',
    counterparty_store_id INTEGER REFERENCES stores(id),
    transaction_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    description TEXT NOT NULL,
    subtotal_amount INTEGER NOT NULL CHECK (subtotal_amount > 0),
    discount_amount INTEGER NOT NULL DEFAULT 0 CHECK (discount_amount >= 0 AND discount_amount < subtotal_amount),
    total_amount INTEGER NOT NULL CHECK (total_amount > 0),
    down_payment INTEGER NOT NULL DEFAULT 0 CHECK (down_payment >= 0 AND down_payment <= total_amount),
    attachment_path TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    is_cancelled INTEGER NOT NULL DEFAULT 0 CHECK (is_cancelled IN (0, 1)),
    cancelled_reason TEXT NOT NULL DEFAULT '',
    cancelled_by INTEGER REFERENCES users(id),
    cancelled_at TEXT,
    created_by INTEGER NOT NULL REFERENCES users(id),
    updated_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS receivable_details (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    receivable_id INTEGER NOT NULL REFERENCES receivables(id) ON DELETE CASCADE,
    item_name TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price INTEGER NOT NULL CHECK (unit_price >= 0),
    subtotal INTEGER NOT NULL CHECK (subtotal >= 0),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    payment_no TEXT NOT NULL UNIQUE,
    receivable_id INTEGER NOT NULL REFERENCES receivables(id),
    store_id INTEGER NOT NULL REFERENCES stores(id),
    payment_date TEXT NOT NULL,
    amount INTEGER NOT NULL CHECK (amount > 0),
    payment_method TEXT NOT NULL CHECK (payment_method IN ('tunai', 'transfer', 'qris', 'lainnya')),
    notes TEXT NOT NULL DEFAULT '',
    attachment_path TEXT NOT NULL DEFAULT '',
    is_voided INTEGER NOT NULL DEFAULT 0 CHECK (is_voided IN (0, 1)),
    void_reason TEXT NOT NULL DEFAULT '',
    voided_by INTEGER REFERENCES users(id),
    voided_at TEXT,
    created_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS inter_store_transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_no TEXT NOT NULL UNIQUE,
    source_store_id INTEGER NOT NULL REFERENCES stores(id),
    destination_store_id INTEGER NOT NULL REFERENCES stores(id),
    internal_type TEXT NOT NULL CHECK (internal_type IN ('pinjaman_dana', 'pemindahan_wajib_kembali', 'barang_belum_lunas')),
    transaction_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    amount INTEGER NOT NULL CHECK (amount > 0),
    description TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    is_cancelled INTEGER NOT NULL DEFAULT 0 CHECK (is_cancelled IN (0, 1)),
    cancelled_reason TEXT NOT NULL DEFAULT '',
    cancelled_by INTEGER REFERENCES users(id),
    cancelled_at TEXT,
    created_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (source_store_id != destination_store_id)
);

CREATE TABLE IF NOT EXISTS inter_store_settlements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    settlement_no TEXT NOT NULL UNIQUE,
    inter_store_transaction_id INTEGER NOT NULL REFERENCES inter_store_transactions(id),
    settlement_date TEXT NOT NULL,
    amount INTEGER NOT NULL CHECK (amount > 0),
    payment_method TEXT NOT NULL CHECK (payment_method IN ('tunai', 'transfer', 'qris', 'lainnya')),
    notes TEXT NOT NULL DEFAULT '',
    attachment_path TEXT NOT NULL DEFAULT '',
    created_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id),
    username TEXT NOT NULL,
    role TEXT NOT NULL,
    store_id INTEGER REFERENCES stores(id),
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id INTEGER,
    description TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    ip_address TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transaction_attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL CHECK (entity_type IN ('receivable', 'payment', 'inter_store', 'inter_store_settlement', 'borrow', 'item_return')),
    entity_id INTEGER NOT NULL,
    store_id INTEGER REFERENCES stores(id),
    original_name TEXT NOT NULL DEFAULT '',
    file_path TEXT NOT NULL,
    mime_type TEXT NOT NULL DEFAULT '',
    file_size INTEGER NOT NULL DEFAULT 0,
    uploaded_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS company_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    store_id INTEGER NOT NULL REFERENCES stores(id),
    item_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT 'unit',
    default_condition TEXT NOT NULL DEFAULT 'baik',
    notes TEXT NOT NULL DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS borrow_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_no TEXT NOT NULL UNIQUE,
    owner_store_id INTEGER NOT NULL REFERENCES stores(id),
    borrower_store_id INTEGER NOT NULL REFERENCES stores(id),
    borrow_date TEXT NOT NULL,
    target_return_date TEXT NOT NULL,
    description TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    handover_notes TEXT NOT NULL DEFAULT '',
    handover_attachment_path TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'menunggu_persetujuan' CHECK (
        status IN (
            'menunggu_persetujuan',
            'disetujui',
            'sedang_dipinjam',
            'pengembalian_sebagian',
            'terlambat',
            'selesai',
            'ditolak',
            'bermasalah'
        )
    ),
    requested_by INTEGER NOT NULL REFERENCES users(id),
    approved_by INTEGER REFERENCES users(id),
    approved_at TEXT,
    rejected_reason TEXT NOT NULL DEFAULT '',
    handed_over_by INTEGER REFERENCES users(id),
    handed_over_at TEXT,
    resolution_type TEXT NOT NULL DEFAULT '',
    resolution_notes TEXT NOT NULL DEFAULT '',
    owner_resolution_approved_by INTEGER REFERENCES users(id),
    owner_resolution_approved_at TEXT,
    borrower_resolution_approved_by INTEGER REFERENCES users(id),
    borrower_resolution_approved_at TEXT,
    completed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (owner_store_id != borrower_store_id)
);

CREATE TABLE IF NOT EXISTS borrow_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    borrow_request_id INTEGER NOT NULL REFERENCES borrow_requests(id) ON DELETE CASCADE,
    company_item_id INTEGER REFERENCES company_items(id),
    item_name TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT 'unit',
    quantity_borrowed INTEGER NOT NULL CHECK (quantity_borrowed > 0),
    quantity_returned_good INTEGER NOT NULL DEFAULT 0 CHECK (quantity_returned_good >= 0),
    quantity_damaged INTEGER NOT NULL DEFAULT 0 CHECK (quantity_damaged >= 0),
    quantity_lost INTEGER NOT NULL DEFAULT 0 CHECK (quantity_lost >= 0),
    initial_condition TEXT NOT NULL DEFAULT 'baik',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS item_returns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    return_no TEXT NOT NULL UNIQUE,
    borrow_request_id INTEGER NOT NULL REFERENCES borrow_requests(id),
    return_date TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    attachment_path TEXT NOT NULL DEFAULT '',
    recorded_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS item_return_details (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_return_id INTEGER NOT NULL REFERENCES item_returns(id) ON DELETE CASCADE,
    borrow_item_id INTEGER NOT NULL REFERENCES borrow_items(id),
    quantity_returned INTEGER NOT NULL CHECK (quantity_returned > 0),
    condition_status TEXT NOT NULL CHECK (condition_status IN ('baik', 'rusak', 'hilang')),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS correction_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_no TEXT NOT NULL UNIQUE,
    scope TEXT NOT NULL CHECK (scope IN ('internal', 'inter_store')),
    target_table TEXT NOT NULL CHECK (target_table IN ('receivables', 'payments', 'inter_store_transactions')),
    target_id INTEGER NOT NULL,
    request_type TEXT NOT NULL CHECK (request_type IN ('edit', 'cancel', 'void_payment')),
    primary_store_id INTEGER NOT NULL REFERENCES stores(id),
    secondary_store_id INTEGER REFERENCES stores(id),
    reason TEXT NOT NULL,
    before_json TEXT NOT NULL DEFAULT '{}',
    after_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'applied')),
    requested_by INTEGER NOT NULL REFERENCES users(id),
    applied_at TEXT,
    rejected_by INTEGER REFERENCES users(id),
    rejected_reason TEXT NOT NULL DEFAULT '',
    rejected_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS correction_approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    correction_request_id INTEGER NOT NULL REFERENCES correction_requests(id) ON DELETE CASCADE,
    approver_role TEXT NOT NULL CHECK (approver_role IN ('owner', 'store_admin')),
    store_id INTEGER REFERENCES stores(id),
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
    decided_by INTEGER NOT NULL REFERENCES users(id),
    notes TEXT NOT NULL DEFAULT '',
    decided_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    store_id INTEGER REFERENCES stores(id),
    for_owner INTEGER NOT NULL DEFAULT 0 CHECK (for_owner IN (0, 1)),
    notif_type TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'info' CHECK (severity IN ('info', 'warning', 'danger', 'success')),
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    entity_type TEXT NOT NULL DEFAULT '',
    entity_id INTEGER,
    link_url TEXT NOT NULL DEFAULT '',
    reminder_stage TEXT NOT NULL DEFAULT '',
    reminder_date TEXT,
    dedup_key TEXT UNIQUE,
    is_read INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0, 1)),
    read_by INTEGER REFERENCES users(id),
    read_at TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_stores_code ON stores(store_code);
CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);
CREATE INDEX IF NOT EXISTS idx_users_store ON users(store_id);
CREATE INDEX IF NOT EXISTS idx_debtors_store ON debtors(store_id);
CREATE INDEX IF NOT EXISTS idx_debtors_identity ON debtors(identity_id);
CREATE INDEX IF NOT EXISTS idx_debtors_name ON debtors(name);
CREATE INDEX IF NOT EXISTS idx_debtors_category ON debtors(category);
CREATE INDEX IF NOT EXISTS idx_receivables_store ON receivables(store_id);
CREATE INDEX IF NOT EXISTS idx_receivables_entry_type ON receivables(entry_type);
CREATE INDEX IF NOT EXISTS idx_receivables_debtor ON receivables(debtor_id);
CREATE INDEX IF NOT EXISTS idx_receivables_type ON receivables(receivable_type);
CREATE INDEX IF NOT EXISTS idx_receivables_dates ON receivables(transaction_date, due_date);
CREATE INDEX IF NOT EXISTS idx_receivables_txno ON receivables(transaction_no);
CREATE INDEX IF NOT EXISTS idx_rec_details_rec ON receivable_details(receivable_id);
CREATE INDEX IF NOT EXISTS idx_payments_rec ON payments(receivable_id);
CREATE INDEX IF NOT EXISTS idx_payments_store ON payments(store_id);
CREATE INDEX IF NOT EXISTS idx_payments_date ON payments(payment_date);
CREATE INDEX IF NOT EXISTS idx_inter_src ON inter_store_transactions(source_store_id);
CREATE INDEX IF NOT EXISTS idx_inter_dst ON inter_store_transactions(destination_store_id);
CREATE INDEX IF NOT EXISTS idx_inter_settle_tx ON inter_store_settlements(inter_store_transaction_id);
CREATE INDEX IF NOT EXISTS idx_logs_store ON activity_logs(store_id);
CREATE INDEX IF NOT EXISTS idx_logs_action ON activity_logs(action);
CREATE INDEX IF NOT EXISTS idx_logs_created ON activity_logs(created_at);
CREATE INDEX IF NOT EXISTS idx_attach_entity ON transaction_attachments(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_company_items_store ON company_items(store_id);
CREATE INDEX IF NOT EXISTS idx_borrow_owner ON borrow_requests(owner_store_id);
CREATE INDEX IF NOT EXISTS idx_borrow_borrower ON borrow_requests(borrower_store_id);
CREATE INDEX IF NOT EXISTS idx_borrow_status ON borrow_requests(status);
CREATE INDEX IF NOT EXISTS idx_borrow_items_req ON borrow_items(borrow_request_id);
CREATE INDEX IF NOT EXISTS idx_item_returns_req ON item_returns(borrow_request_id);
CREATE INDEX IF NOT EXISTS idx_corr_status ON correction_requests(status);
CREATE INDEX IF NOT EXISTS idx_corr_primary ON correction_requests(primary_store_id);
CREATE INDEX IF NOT EXISTS idx_corr_secondary ON correction_requests(secondary_store_id);
CREATE INDEX IF NOT EXISTS idx_corr_approvals_req ON correction_approvals(correction_request_id);
CREATE INDEX IF NOT EXISTS idx_notif_store ON notifications(store_id, is_read);
CREATE INDEX IF NOT EXISTS idx_notif_owner ON notifications(for_owner, is_read);
CREATE INDEX IF NOT EXISTS idx_notif_created ON notifications(created_at);
"""

SCHEMA_POSTGRES = (
    SCHEMA_SQLITE
    .replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")
    .replace("subtotal_amount INTEGER", "subtotal_amount BIGINT")
    .replace("discount_amount INTEGER", "discount_amount BIGINT")
    .replace("total_amount INTEGER", "total_amount BIGINT")
    .replace("down_payment INTEGER", "down_payment BIGINT")
    .replace("unit_price INTEGER", "unit_price BIGINT")
    .replace("subtotal INTEGER", "subtotal BIGINT")
    .replace("amount INTEGER", "amount BIGINT")
)
