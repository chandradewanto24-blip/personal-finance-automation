# Dokumen Data Model & Migrasi — Phase 1 (Aligned)

## 1. Diagram Entitas Relasional (ERD)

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
        TEXT created_at
        TEXT updated_at
    }

    categories {
        INTEGER id PK
        TEXT name UK
        TEXT transaction_type
        INTEGER is_active
        TEXT created_at
        TEXT updated_at
    }

    transactions {
        INTEGER id PK
        TEXT transaction_date
        TEXT transaction_type
        INTEGER amount
        INTEGER category_id FK
        TEXT description
        INTEGER is_reward
        INTEGER is_complete
        TEXT created_at
        TEXT updated_at
        TEXT deleted_at
    }

    application_settings {
        TEXT key PK
        TEXT value
        TEXT description
        TEXT updated_at
    }

    schema_migrations {
        TEXT version PK
        TEXT name
        TEXT applied_at
    }

    categories ||--o{ transactions : "categorizes"
```

---

## 2. Spesifikasi Tabel, Constraint, dan Index

### 2.1 `budget_periods`
Menyimpan target budget, konfigurasi alokasi reward, serta status penutupan akhir bulan untuk setiap bulan kalender.
- **Primary Key**: `id` (`INTEGER PRIMARY KEY AUTOINCREMENT`)
- **Unique Constraint**: `UNIQUE (year, month)` — menjamin maksimal satu konfigurasi budget per bulan.
- **Kolom Penutupan Periode (Migration `002`)**:
  - `period_closed INTEGER NOT NULL DEFAULT 0 CHECK (period_closed IN (0, 1))` — status apakah periode sudah ditutup & dikonfirmasi oleh pengguna.
  - `closed_at TEXT NULL` — timestamp UTC ISO-8601 saat periode ditutup (`NULL` ketika periode terbuka atau dibuka kembali).
- **Check Constraints Lainnya**:
  - `year >= 2000 AND year <= 2100`, `month >= 1 AND month <= 12`
  - `monthly_budget > 0`, `default_daily_budget > 0`, `maximum_reward >= 0`
  - `savings_percentage + reward_percentage + next_month_buffer_percentage = 100` (masing-masing `0..100`)

### 2.2 `categories`
- **Primary Key**: `id`, **Unique**: `name`, **Check**: `transaction_type IN ('expense')`, `is_active IN (0, 1)`
- **Index**: `idx_categories_active_type (is_active, transaction_type)`

### 2.3 `transactions`
Merupakan **Source of Truth** utama untuk seluruh perhitungan *core budget expense*, *reward expense*, *total cash outflow*, rollover, mingguan, bulanan, KPI, forecast, dan reward.
- **Primary Key**: `id`
- **Foreign Key**: `category_id REFERENCES categories(id) ON DELETE RESTRICT` (`NULL` diperbolehkan pada level skema untuk mendeteksi transaksi *uncategorized* di gerbang integritas reward; UI mewajibkan kategori).
- **Pemisahan Arus Kas**:
  - `is_reward = 0` → `core_budget_expense`
  - `is_reward = 1` → `reward_expense`
  - Keduanya dijumlahkan tanpa *double counting* ke `total_cash_outflow`.
- **Soft Delete**: Kolom `deleted_at TEXT NULL`. Baris terhapus dikecualikan dari seluruh perhitungan (baik core maupun reward) dan dapat dipulihkan selama periode masih terbuka.
- **Indexes**: `idx_transactions_date`, `idx_transactions_active_date`, `idx_transactions_category`.

### 2.4 `application_settings` & `schema_migrations`
- `application_settings`: menyimpan nilai default sistem dan threshold KPI terpusat (`key PK`, `value`, `description`, `updated_at`).
- `schema_migrations`: mencatat versi migrasi yang sudah diterapkan (`version PK`, `name`, `applied_at`).

---

## 3. Daftar Migrasi Berversi & Idempotent

| Versi | Nama Migrasi | Perubahan | Jaminan Idempotency |
|---|---|---|---|
| `001` | `create_phase1_core_tables` | Membuat 4 tabel inti (`budget_periods`, `categories`, `transactions`, `application_settings`) dan 4 index. | Menggunakan `CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, dan pencatatan di `schema_migrations`. |
| `002` | `add_period_closing_fields` | Menambahkan kolom `period_closed` (`DEFAULT 0`) dan `closed_at` (`NULL`) ke `budget_periods`. | Memeriksa `PRAGMA table_info(budget_periods)` sebelum `ALTER TABLE` dan mencatat versi `002` di `schema_migrations`; aman dijalankan berulang kali dan aman meng-upgrade DB `001` lama. |

---

## 4. Strategi Dummy Seed Data (4 Periode Sintetis)

`python3 -m database.cli seed` (dan `reset`) menghasilkan 4 periode dummy sintetis relatif terhadap tanggal berjalan (`M`):
1. **`M - 3` (Bulan Selesai, Terbuka, Sehat)**: Memungkinkan pengujian langsung konfirmasi & penutupan periode hingga reward berubah dari *Terkunci* menjadi *Terbuka*.
2. **`M - 2` (Bulan Selesai, Terbuka, Berisiko / Over-budget)**: Memungkinkan pengujian KPI berisiko/keluar jalur dan reward terkunci karena melampaui budget & adherence rendah.
3. **`M - 1` (Bulan Selesai, Tertutup & Terkonfirmasi, Sehat + Reward Expense)**: Memungkinkan pengujian **Reward Terbuka**, label **"Penghematan periode terkonfirmasi"**, **Total Arus Kas Keluar** (`core + reward`), penolakan edit/hapus pada periode tertutup, serta aksi **Reopen Period**.
4. **`M` (Bulan Berjalan, Terbuka)**: Memungkinkan pengujian rollover positif, defisit setelah overspending, *partial week*, pemisahan `core + reward = total_cash_outflow`, serta penolakan penutupan bulan berjalan.
