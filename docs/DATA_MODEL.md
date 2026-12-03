# Dokumen Data Model, Migrasi & Skema Cloud

## 1. Diagram Relasi Tabel (ERD)

```mermaid
erDiagram
    budget_periods {
        INTEGER id PK
        INTEGER year
        INTEGER month
        INTEGER monthly_budget
        INTEGER default_daily_budget
        INTEGER savings_percentage
        INTEGER reward_percentage
        INTEGER next_month_buffer_percentage
        INTEGER maximum_reward
        INTEGER period_closed
        TEXT closed_at
        INTEGER rollover_release_percentage
        INTEGER max_daily_rollover_cap
        INTEGER protected_savings_buffer
        TEXT reward_disbursed_at
    }

    categories {
        INTEGER id PK
        TEXT name UK
        TEXT transaction_type
        INTEGER is_active
    }

    accounts {
        INTEGER id PK
        TEXT name UK
        TEXT account_type
        INTEGER initial_balance
        INTEGER current_balance
        INTEGER is_active
    }

    transactions {
        INTEGER id PK
        TEXT transaction_date
        TEXT transaction_type
        INTEGER amount
        INTEGER category_id FK
        INTEGER account_id FK
        TEXT description
        INTEGER is_reward
        INTEGER is_complete
        TEXT idempotency_hash
        TEXT deleted_at
    }

    income_entries {
        INTEGER id PK
        INTEGER period_id FK
        INTEGER account_id FK
        TEXT date
        INTEGER amount
        TEXT source
        TEXT notes
        INTEGER is_deleted
        TEXT idempotency_hash
    }

    account_transfers {
        INTEGER id PK
        INTEGER from_account_id FK
        INTEGER to_account_id FK
        TEXT date
        INTEGER amount
        INTEGER fee_amount
        INTEGER fee_transaction_id FK
        TEXT notes
    }

    balance_reconciliations {
        INTEGER id PK
        INTEGER account_id FK
        TEXT date
        INTEGER system_balance
        INTEGER actual_balance
        INTEGER discrepancy_amount
        TEXT notes
    }

    categories ||--o{ transactions : "categorizes"
    accounts ||--o{ transactions : "pays_from"
    accounts ||--o{ income_entries : "receives"
    budget_periods ||--o{ income_entries : "period_link"
    accounts ||--o{ account_transfers : "from_or_to"
    transactions ||--o| account_transfers : "admin_fee_tx"
    accounts ||--o{ balance_reconciliations : "reconciles"
```

---

## 2. Daftar Migrasi SQLite Berversi

| Versi | Nama Migrasi | Perubahan | Aman Dijalankan Berulang |
|---|---|---|---|
| `001` | `create_phase1_core_tables` | Membuat `budget_periods`, `categories`, `transactions`, `application_settings`, dan 4 indeks awal. | Memakai `CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, dan dicatat di `schema_migrations`. |
| `002` | `add_period_closing_fields` | Menambahkan `period_closed` (`DEFAULT 0`) dan `closed_at` (`NULL`) pada `budget_periods`. | Mengecek `PRAGMA table_info(budget_periods)` sebelum `ALTER TABLE`. |
| `003` | `add_phase2_ledger_and_automation` | Membuat tabel `accounts`, `income_entries`, `account_transfers`, `balance_reconciliations`; menambah `rollover_release_percentage`, `max_daily_rollover_cap`, `protected_savings_buffer`, `reward_disbursed_at` di `budget_periods`; menambah `account_id` dan `idempotency_hash` (+ partial unique index) di `transactions` dan `income_entries`. | Memakai `CREATE TABLE IF NOT EXISTS`, cek kolom via `PRAGMA table_info(...)` sebelum `ALTER TABLE`, dan `CREATE [UNIQUE] INDEX IF NOT EXISTS`. |

---

## 3. Skema PostgreSQL / Supabase (`database/postgres_schema.sql`)

- Semua 8 tabel tersedia di namespace `public.*` dengan:
  - `BIGINT` untuk semua nominal rupiah bulat (tanpa `FLOAT`, `DOUBLE PRECISION`, atau `REAL`).
  - `user_id UUID NOT NULL DEFAULT auth.uid() REFERENCES auth.users(id) ON DELETE CASCADE`.
  - Partial unique index `(user_id, idempotency_hash)` pada `transactions` (`WHERE deleted_at IS NULL`) dan `income_entries` (`WHERE is_deleted = FALSE`).
  - **Row Level Security (RLS)** aktif (`ENABLE ROW LEVEL SECURITY`) dengan aturan `USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id)` pada semua 8 tabel.

---

## 4. Data Contoh untuk Mode Simulasi (`database/seed.py`)

Perintah `python3 -m database.cli reset` memuat data contoh yang konsisten:
- **4 Bulan Contoh**: `M-3` (hemat, masih terbuka), `M-2` (lewat batas), `M-1` (hemat, sudah ditutup dan reward terbuka + pengeluaran reward Rp55.000, siap dipindah ke Tabungan & Dompet Reward), dan `M` (bulan berjalan).
- **6 Akun Contoh**: `Bank BCA`, `Bank Mandiri`, `GoPay`, `Dompet Tunai`, `Tabungan Utama`, dan `Dompet Reward`.
- **Pemasukan Contoh**: gaji bulanan dan honor proyek/tunjangan di setiap bulan.
- **Transfer Antar Akun**: transfer gratis dan 1 contoh isi saldo GoPay dengan biaya admin Rp2.500 di bulan berjalan `M`.
- **1 Pencocokan Saldo**: contoh cek uang fisik di `Dompet Tunai`.
- **Mode Mulai dari 0 (`sandbox_mode = "clean"`)**: aplikasi web FastAPI langsung memulai kondisi awal bersih `Rp0` (`ensure_clean_database_ready()`). Pengguna dapat mengosongkan data lagi kapan saja lewat tombol **Reset ke 0** (tetap kosong saat refresh) atau memuat data contoh lewat **Isi Data Contoh** di menu Pengaturan.
