# Dokumen Data Model, Migrasi & Skema Cloud

Database SQLite memakai mode **WAL** (`journal_mode = WAL`) dengan `28` tabel domain ditambah tabel sistem `schema_migrations`. Seluruh nominal uang sejak migrasi `005` mendukung presisi 2 angka desimal/sen (`REAL` di SQLite, `NUMERIC(18, 2)` di PostgreSQL).

---

## 1. Diagram Relasi Inti (ERD)

```mermaid
erDiagram
    budget_periods {
        INTEGER id PK
        INTEGER year
        INTEGER month
        REAL monthly_budget
        REAL default_daily_budget
        INTEGER period_closed
        TEXT closed_at
        TEXT funding_mode
        TEXT effective_start_date
        TEXT effective_end_date
        INTEGER rollover_release_percentage
        REAL max_daily_rollover_cap
        REAL protected_savings_buffer
    }

    categories {
        INTEGER id PK
        TEXT name UK
        TEXT transaction_type
        TEXT budget_scope
        INTEGER is_active
    }

    accounts {
        INTEGER id PK
        TEXT name UK
        TEXT account_type
        REAL initial_balance
        REAL current_balance
        INTEGER interest_enabled
        INTEGER admin_fee_enabled
        INTEGER is_active
    }

    transactions {
        INTEGER id PK
        TEXT transaction_date
        REAL amount
        INTEGER category_id FK
        INTEGER account_id FK
        INTEGER locked_pocket_id FK
        INTEGER split_bill_id
        INTEGER is_reward
        TEXT idempotency_hash
        TEXT deleted_at
    }

    income_entries {
        INTEGER id PK
        INTEGER period_id FK
        INTEGER account_id FK
        TEXT date
        REAL amount
        TEXT source
        TEXT idempotency_hash
        INTEGER is_deleted
    }

    reimbursements {
        INTEGER id PK
        TEXT direction
        TEXT transaction_date
        TEXT counterparty
        REAL total_amount
        REAL personal_share
        REAL reimbursable_amount
        REAL paid_amount
        INTEGER account_id FK
        INTEGER linked_transaction_id FK
        INTEGER split_bill_id
        TEXT status
    }

    categories ||--o{ transactions : "categorizes"
    accounts ||--o{ transactions : "pays_from"
    accounts ||--o{ income_entries : "receives"
    budget_periods ||--o{ income_entries : "period_link"
    accounts ||--o{ reimbursements : "cash_flow"
    transactions ||--o| reimbursements : "personal_share_tx"
```

---

## 2. Pengelompokan 28 Tabel Domain

| Domain | Tabel |
|---|---|
| Inti Budget & Periode | `budget_periods`, `categories`, `transactions`, `application_settings`, `daily_budget_overrides`, `category_keywords` |
| Budget Planner | `budget_allocations`, `budget_funding_sources` |
| Dompet & Automasi | `accounts`, `income_entries`, `account_transfers`, `balance_reconciliations`, `account_automation_logs` |
| Tagihan Rutin | `recurring_transactions`, `recurring_occurrences` |
| Utang, Piutang & Split Bill | `reimbursements`, `reimbursement_payments`, `split_bills`, `split_bill_items`, `person_profiles` |
| Kekayaan & Checkup | `wealth_assets`, `wealth_asset_movements`, `wealth_liabilities`, `net_worth_snapshots`, `financial_goals`, `financial_goal_contributions`, `wealth_custom_categories` |
| Kompatibilitas Historis | `locked_pockets` (dipertahankan, lihat bagian 4) |

*(Selain 28 tabel di atas, SQLite memiliki tabel `schema_migrations` untuk melacak versi migrasi.)*

---

## 3. Daftar Migrasi SQLite Berversi (`database/migrations.py`)

Seluruh migrasi bersifat **idempotent** (aman dijalankan berulang kali dan mengecek keberadaan tabel/kolom sebelum mengubah skema):

| Versi | Nama Migrasi | Perubahan Utama |
|---|---|---|
| `001` | `create_phase1_core_tables` | Membuat `budget_periods`, `categories`, `transactions`, `application_settings`, serta indeks awal. |
| `002` | `add_period_closing_fields` | Menambah `period_closed` dan `closed_at` pada `budget_periods`. |
| `003` | `add_phase2_ledger_and_automation` | Membuat `accounts`, `income_entries`, `account_transfers`, `balance_reconciliations`; menambah kolom pengaman rollover dan `reward_disbursed_at` di `budget_periods`; menambah `account_id` dan `idempotency_hash` (+ partial unique index). |
| `004` | `add_planner_talangan_and_wealth_tables` | Menambah `funding_mode` di `budget_periods`; membuat `budget_allocations`, `budget_funding_sources`, `reimbursements`, `wealth_assets`, `wealth_liabilities`, dan `net_worth_snapshots`. |
| `005` | `upgrade_decimal_precision_and_financial_goals` | Membangun ulang tabel nominal uang dari integer ke `REAL` (presisi 2 desimal/sen) sambil menjaga seluruh baris/ID; membuat tabel `financial_goals`. |
| `006` | `precision_fintech_upgrade` | Menambah `budget_periods.effective_start_date`; membuat `locked_pockets`, `split_bills`, `split_bill_items`, `wealth_custom_categories`, `reimbursement_payments`, `wealth_asset_movements`, dan `financial_goal_contributions`; menambah `locked_pocket_id`/`split_bill_id` di `transactions`, kolom cicilan di `reimbursements`, serta tautan akun/aset/pos di `financial_goals`. |
| `007` | `person_profiles_and_netting` | Membuat `person_profiles` (profil kontak, alias custom, indeks pencarian pihak untuk impas/netting). |
| `008` | `automation_recurring_and_recon_fix` | Mengizinkan `actual_balance` negatif di `balance_reconciliations`; menambah kolom aturan bunga dan biaya admin di `accounts`; membuat `account_automation_logs`, `recurring_transactions`, dan `recurring_occurrences`. |
| `009` | `session2_dynamic_daily_overrides` | Membuat `daily_budget_overrides` untuk override jatah harian per tanggal di Kalender. |
| `010` | `session3_category_keywords` | Membuat `category_keywords` untuk auto-kategorisasi Catat Cepat. |
| `011` | `add_category_budget_scope` | Menambah `categories.budget_scope` (`'daily'` atau `'special'`, default `'daily'`) untuk memisahkan **Harian** vs **Non-Harian**. |
| `012` | `add_period_effective_end_date` | Menambah `budget_periods.effective_end_date` (`TEXT NULL`) untuk mendukung **Periode Berantai lintas bulan**. |

### Penanda `application_settings.categories_seeded`
Pada fungsi `initialize_database()`, sistem memeriksa dan mencatat kunci `categories_seeded = '1'` di tabel `application_settings`. Penanda ini memastikan kategori bawaan hanya diisi sekali saat database benar-benar baru dan **tidak muncul kembali** setelah pengguna menghapus seluruh atau sebagian kategori.

---

## 4. Catatan Kompatibilitas `locked_pockets`

Antarmuka manajemen Pos Terkunci di frontend telah disederhanakan menjadi **Harian vs Non-Harian** (`categories.budget_scope` dan pengecualian per transaksi), serta 2 file komponen frontend mati (`cashLayersCard.js` dan `lockedPocketsPanel.js`) telah dihapus.

Namun, hal-hal berikut **sengaja dipertahankan** demi kompatibilitas data historis dan sinkronisasi Google Sheets:
- Tabel `locked_pockets` di SQLite dan PostgreSQL.
- Kolom foreign key `transactions.locked_pocket_id`, `financial_goals.linked_pocket_id`, dan `recurring_transactions.locked_pocket_id`.
- Repository `LockedPocketRepository`, endpoint `/api/locked-pockets` (`web/routers/locked_pockets.py`), dan tab Google Sheets `Pos_Terkunci`.
- Aturan pembacaan di `services/stats_engine.py` yang tetap mengklasifikasikan transaksi lama ber-`locked_pocket_id` sebagai **Non-Harian**.

---

## 5. Skema PostgreSQL / Supabase (`database/postgres_schema.sql`)

Skema cloud menyediakan **28 tabel `public.*`** dengan:
- Tipe `NUMERIC(18, 2)` untuk seluruh kolom uang (tanpa `FLOAT`/`REAL`).
- `user_id UUID NOT NULL DEFAULT auth.uid() REFERENCES auth.users(id) ON DELETE CASCADE`.
- **Row Level Security (RLS)** aktif di seluruh tabel dengan kebijakan kepemilikan per `user_id`.
- Kolom terbaru sudah ikut diselaraskan: `categories.budget_scope`, `budget_periods.effective_start_date`, dan `budget_periods.effective_end_date`.
- Status saat ini: **diparkir sebagai opsi pasca-pakai** karena SQLite WAL + Google Sheets 2 arah sudah memadai untuk penggunaan pribadi 1 pengguna.

---

## 6. Mode Mulai dari 0 & Data Contoh (`database/seed.py`)

- `ensure_clean_database_ready()` di `database/bootstrap.py` memastikan web app selalu mulai bersih (`Rp0`, `sandbox_mode = "clean"`).
- `database/seed.py` menyediakan data contoh 4 bulan, dompet, pemasukan, transfer berbiaya admin, dan pencocokan saldo yang hanya dimuat saat pengguna menekan **Isi Data Contoh** pada mode non-produksi atau menjalankan `python3 -m database.cli reset`.
