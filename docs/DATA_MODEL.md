# Dokumen Data Model & Migrasi — Phase 1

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
Menyimpan target budget dan konfigurasi alokasi reward untuk setiap bulan kalender.
- **Primary Key**: `id` (`INTEGER PRIMARY KEY AUTOINCREMENT`)
- **Unique Constraint**: `UNIQUE (year, month)` — menjamin maksimal satu konfigurasi budget per bulan.
- **Check Constraints**:
  - `year >= 2000 AND year <= 2100`
  - `month >= 1 AND month <= 12`
  - `monthly_budget > 0`
  - `default_daily_budget > 0`
  - `savings_percentage`, `reward_percentage`, `next_month_buffer_percentage` masing-masing antara `0..100`
  - `savings_percentage + reward_percentage + next_month_buffer_percentage = 100`
  - `maximum_reward >= 0`

### 2.2 `categories`
Menyimpan daftar kategori transaksi pengeluaran.
- **Primary Key**: `id`
- **Unique Constraint**: `name UNIQUE`
- **Check Constraints**: `transaction_type IN ('expense')`, `is_active IN (0, 1)`
- **Index**: `idx_categories_active_type (is_active, transaction_type)`

### 2.3 `transactions`
Merupakan **Source of Truth** utama untuk seluruh perhitungan aktual, rollover, mingguan, bulanan, KPI, forecast, dan reward.
- **Primary Key**: `id`
- **Foreign Key**: `category_id REFERENCES categories(id) ON DELETE RESTRICT` (dibolehkan `NULL` pada level skema untuk mendeteksi dan menguji *uncategorized transaction* pada gerbang integritas reward, sementara form UI mewajibkan pemilihan kategori).
- **Check Constraints**:
  - `length(transaction_date) = 10` (format ISO `YYYY-MM-DD`)
  - `transaction_type IN ('expense')`
  - `amount > 0` (integer rupiah positif)
  - `is_reward IN (0, 1)`
  - `is_complete IN (0, 1)`
- **Soft Delete**: Kolom `deleted_at TEXT NULL`. Baris dengan `deleted_at IS NOT NULL` dikeluarkan dari seluruh perhitungan budget dan dapat dipulihkan.
- **Indexes**:
  - `idx_transactions_date (transaction_date)`
  - `idx_transactions_active_date (deleted_at, transaction_date)`
  - `idx_transactions_category (category_id)`

### 2.4 `application_settings`
Menyimpan konfigurasi sistem dan threshold KPI yang dapat disesuaikan tanpa mengubah kode.
- **Primary Key**: `key TEXT PRIMARY KEY`
- **Kolom**: `value TEXT NOT NULL`, `description TEXT NOT NULL`, `updated_at TEXT NOT NULL`

### 2.5 `schema_migrations`
Mencatat versi migrasi skema yang telah dijalankan agar inisialisasi bersifat **idempotent**.

---

## 3. Keputusan Tentang `daily_budget_snapshots`

Tabel `daily_budget_snapshots` **sengaja tidak dibuat pada Phase 1**.
- **Alasan**: Dengan skala transaksi personal finance (puluhan hingga ratusan baris per bulan), perhitungan langsung dari `transactions` berlangsung kurang dari 1 milidetik dan menjamin tidak pernah ada ketidakkonsistenan (*stale derived data*) ketika transaksi masa lalu diedit atau dihapus lembut.

---

## 4. Inisialisasi, Migrasi, dan Dummy Seed Data

- **Inisialisasi (`python -m database.cli init`)**: Mengaktifkan `PRAGMA foreign_keys = ON` dan `WAL`, menjalankan migrasi tertunda dari `database/migrations.py`, serta mengisi kategori default dan `application_settings` melalui `INSERT OR IGNORE`. Aman dijalankan berulang kali.
- **Dummy Seed Data (`python -m database.cli seed`)**: Memuat 3 periode bulan sintetis relatif terhadap tanggal hari ini:
  1. `M - 2` (bulan selesai): Skenario berisiko / keluar jalur (overspending, negative rollover, KPI merah, reward terkunci).
  2. `M - 1` (bulan selesai): Skenario sehat lengkap (hari Rp0, di bawah budget, tepat Rp100.000, overspending + negative rollover yang pulih, partial week, 8 kategori, KPI sehat, **reward terbuka**).
  3. `M` (bulan berjalan): Skenario aktif dengan campuran pola pengeluaran harian + 1 transaksi `is_reward = True` terpisah + reward terkunci karena bulan belum berakhir.
- **Reset (`python -m database.cli reset`)**: Dilindungi fungsi `is_safe_dummy_db_path()` yang menolak penghapusan apabila target bukan database dummy/development/test.
