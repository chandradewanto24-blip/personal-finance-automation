# Dokumen Data Model, Migrasi & Schema Cloud — Phase 2

## 1. Diagram Entitas Relasional (ERD Phase 2)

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

## 2. Daftar Migrasi SQLite Berversi & Idempotent

| Versi | Nama Migrasi | Perubahan | Jaminan Idempotency |
|---|---|---|---|
| `001` | `create_phase1_core_tables` | Membuat `budget_periods`, `categories`, `transactions`, `application_settings`, dan 4 indeks awal. | `CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, dicatat di `schema_migrations`. |
| `002` | `add_period_closing_fields` | Menambahkan `period_closed` (`DEFAULT 0`) dan `closed_at` (`NULL`) pada `budget_periods`. | Memeriksa `PRAGMA table_info(budget_periods)` sebelum `ALTER TABLE`. |
| `003` | `add_phase2_ledger_and_automation` | Membuat tabel `accounts`, `income_entries`, `account_transfers`, `balance_reconciliations`; menambahkan `rollover_release_percentage`, `max_daily_rollover_cap`, `protected_savings_buffer`, `reward_disbursed_at` pada `budget_periods`; menambahkan `account_id` dan `idempotency_hash` (+ partial unique index) pada `transactions` & `income_entries`. | `CREATE TABLE IF NOT EXISTS`, pemeriksaan `PRAGMA table_info(...)` sebelum setiap `ALTER TABLE`, `CREATE [UNIQUE] INDEX IF NOT EXISTS`. |

---

## 3. Skema PostgreSQL / Supabase (`database/postgres_schema.sql`)

- Seluruh 8 tabel tersedia pada namespace `public.*` dengan:
  - `BIGINT` untuk seluruh nominal integer rupiah (tanpa `FLOAT` / `DOUBLE PRECISION` / `REAL`).
  - `user_id UUID NOT NULL DEFAULT auth.uid() REFERENCES auth.users(id) ON DELETE CASCADE`.
  - Partial unique index `(user_id, idempotency_hash)` pada `transactions` (`WHERE deleted_at IS NULL`) dan `income_entries` (`WHERE is_deleted = FALSE`).
  - **Row Level Security (RLS)** aktif (`ENABLE ROW LEVEL SECURITY`) + policy `USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id)` pada seluruh 8 tabel.

---

## 4. Dummy Seed Data Sintetis Phase 2 (`database/seed.py`)

`python3 -m database.cli reset` memuat secara deterministik:
- **4 Periode Budget UAT**: `M-3` (sehat terbuka), `M-2` (berisiko/over-budget), `M-1` (sehat tertutup & *unlocked* + reward expense Rp55.000, siap disalurkan ke Tabungan & Dompet Reward), `M` (bulan berjalan).
- **6 Akun Sintetis**: `Bank BCA`, `Bank Mandiri`, `GoPay`, `Dompet Tunai`, `Tabungan Utama`, `Dompet Reward`.
- **Pemasukan Sintetis**: gaji bulanan + honor proyek/tunjangan di setiap periode.
- **Transfer Antar-Akun**: transfer bebas admin + 1 contoh top-up GoPay dengan biaya admin Rp2.500 di bulan berjalan `M`.
- **1 Rekonsiliasi Saldo**: contoh audit fisik uang tunai pada `Dompet Tunai`.
