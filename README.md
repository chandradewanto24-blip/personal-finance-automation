# Personal Auto-Finance — Kontrol Budget, Personal Ledger & Auto-Import (Phase 2)

Aplikasi **Personal Auto-Finance** berbasis Python, Streamlit, SQLite/PostgreSQL, Pandas, dan Plotly yang menggabungkan disiplin **kontrol budget dinamis (Phase 1)** dengan **Rollover Guardrails**, **Multi-Account Personal Ledger**, **Smart Quick-Input bahasa alami Indonesia**, **Batch Auto-Import CSV mutasi bank/e-wallet**, serta **kesiapan PostgreSQL / Supabase dengan Row Level Security (RLS)**.

> **Penting (Mode Default Lokal):** Secara default aplikasi berjalan lokal menggunakan **SQLite** dan **dummy data sintetis** (`data/phase1_dummy_finance.db`). Jangan mengunggah atau melakukan commit data finansial pribadi nyata maupun kredensial ke repository ini.

---

## 1. Tujuan Aplikasi

Membantu pengguna mengelola arus kas pribadi secara menyeluruh dan disiplin tanpa kehilangan kejelasan kontrol belanja harian:
- Menjaga **seluruh aturan inti Phase 1**: integer rupiah murni tanpa `float`, pemisahan `core_budget_expense` vs `reward_expense` vs `total_cash_outflow = core_budget_expense + reward_expense`, penutupan & konfirmasi periode akhir bulan, serta kunci mutasi periode tertutup.
- Menambahkan **Kontrol Rollover Lanjutan** (`rollover_release_percentage`, `max_daily_rollover_cap`, `protected_savings_buffer`) agar surplus harian tidak memicu belanja impulsif, sementara defisit tetap diterapkan 100%.
- Melacak **Multi-Account Personal Ledger** (Bank, E-Wallet, Tunai, Tabungan, Dompet Reward), pemasukan (`total_cash_inflow`, `net_cash_flow`), transfer antar-akun + biaya admin, rekonsiliasi saldo, serta penyaluran alokasi tabungan & reward periode tertutup ke akun tujuan.
- Mempercepat pencatatan transaksi melalui **Smart Quick-Input 1 baris** dan **Batch Auto-Import CSV** lengkap dengan *dry-run preview*, *auto-categorization*, dan pencegahan duplikat via `idempotency_hash`.
- Siap bermigrasi ke **PostgreSQL / Supabase** melalui `DATABASE_URL`, `repositories/postgres_repositories.py`, dan `database/postgres_schema.sql` (RLS per `user_id`).

---

## 2. Modul Utama (Phase 1 + Phase 2)

### A. Kontrol Budget & Rollover Guardrails (Phase 1 + Modul A)
- Target `monthly_budget` & `default_daily_budget` per periode bulan.
- Rollover harian penuh (buffer & defisit) + **Rollover Guardrails Phase 2**:
  1. `rollover_release_percentage` (`0–100%`, default `100%` agar backward-compatible).
  2. `max_daily_rollover_cap` (integer rupiah opsional; `0`/kosong = tanpa batas).
  3. `protected_savings_buffer` (integer rupiah default `0` yang dikunci dari kapasitas belanja harian).
- Invarian guardrail bulanan tetap terjaga: `effective_available_today <= max(0, monthly_remaining_before_today)`.
- Pemisahan `core_budget_expense`, `reward_expense`, `total_cash_outflow`, `total_cash_inflow`, dan `net_cash_flow`.
- Agregasi mingguan (Senin–Minggu, *partial week*, Saldo Rollover Akhir Minggu non-penjumlahan), bulanan, forecast, 8 KPI, serta penutupan & konfirmasi periode akhir bulan.

### B. Full Personal Ledger (Modul B)
- **Multi-Account**: tipe `bank`, `ewallet`, `cash`, `savings`, dan `reward_wallet` dengan perhitungan `current_balance` deterministik dari seluruh sumber transaksi.
- **Pemasukan (`income_entries`)**: menambah saldo akun, `total_cash_inflow`, dan `net_cash_flow` **tanpa mengubah `monthly_budget` secara otomatis**.
- **Transfer Antar-Akun (`account_transfers`)**: memindahkan pokok tanpa *double counting* pada core budget; jika ada `fee_amount > 0`, hanya biaya admin yang otomatis dicatat sebagai pengeluaran kas nyata.
- **Rekonsiliasi Saldo (`balance_reconciliations`)**: mencatat `system_balance`, `actual_balance`, dan `discrepancy_amount` secara audit-friendly.
- **Penyaluran Tabungan & Dompet Reward**: menyalurkan `savings_allocation` dan `reward_allowance` periode tertutup & *unlocked* ke akun `savings` dan `reward_wallet` (bebas biaya admin, sekali per periode).

### C. "Auto Finance" Smart Quick-Input & Batch Auto-Import CSV (Modul C)
- **Smart Quick-Input** (`services/smart_parser.py`) dengan pratinjau 1-klik yang dapat diedit sebelum simpan:
  - `"makan siang 35rb bca"` → Pengeluaran Rp35.000, *Makanan & Minuman*, Bank BCA
  - `"kopi 45k reward gopay"` → Pengeluaran Reward Rp45.000, *Reward Pribadi*, GoPay
  - `"gaji bulanan 8.5jt mandiri"` → Pemasukan Rp8.500.000, *Gaji Bulanan*, Bank Mandiri
  - `"tf bca ke gopay 200rb admin 2500"` → Transfer Bank BCA → GoPay Rp200.000 + Biaya Admin Rp2.500
- **Batch Auto-Import CSV** (`services/statement_importer.py`):
  - Mendukung pemetaan kolom fleksibel (kolom terpisah *Debit & Kredit* maupun kolom tunggal *Nominal + Tipe*, delimiter `,` / `;` / `\t`).
  - *Keyword auto-categorization*, deteksi duplikat deterministik (`idempotency_hash` SHA-256), penolakan otomatis pada periode tertutup, serta **Dry-Run Preview** wajib sebelum commit ke database.

### D. Kesiapan Cloud / Supabase & Privasi (Modul D)
- Default lokal tetap **SQLite** tanpa memerlukan driver PostgreSQL.
- Environment variable `DATABASE_URL` (`postgresql://...`) otomatis mengaktifkan `repositories/postgres_repositories.py` (lazy import `psycopg` / `psycopg2`).
- Skema produksi lengkap dengan `BIGINT` integer rupiah dan **Row Level Security (RLS)** tersedia di [`database/postgres_schema.sql`](database/postgres_schema.sql).

---

## 3. Halaman Aplikasi (5 Menu Utama & Kalender Budget)

Navigasi disusun menjadi **5 menu utama** dengan bahasa Indonesia sehari-hari, tata letak lega bergaya aplikasi bank digital modern (`.streamlit/config.toml` + `utils/ui_theme.py`), dan mode **Mulai dari 0** (`sandbox_mode = "clean"`) agar pengguna bisa memakai data sendiri tanpa terisi ulang data contoh saat refresh:

1. **Ringkasan & Kalender (`pages/command_center.py`)**:
   - Tata letak **2 kolom (65% kiri / 35% kanan)**: kolom kiri memuat **Catat Cepat 1 baris**, kartu utama **Sisa Jatah Hari Ini**, **Kalender Budget Bulanan** (7 kolom Senin s/d Minggu dengan tanggal mendatang yang bersih), dan ringkasan 6 kartu bulanan (*Terpakai dari Budget*, *Pengeluaran Reward*, *Total Pengeluaran*, *Total Pemasukan*, *Sisa Kas Bersih*, *Total Saldo Semua Akun*).
   - Kolom kanan menampilkan **Panel Detail Tanggal** yang otomatis terbuka di tanggal hari ini, lengkap dengan pemilih tanggal ringkas, ringkasan 2x2, daftar transaksi, dan form tambah cepat.
   - Saat database kosong (mode **Mulai dari 0**), tampil **Panduan 3 Langkah**: Tambah Akun & Saldo Awal, Atur Target Budget Bulanan, dan Sesuaikan Kategori.
2. **Transaksi (`pages/transactions_hub.py`)**:
   - Tab **Catat Cepat & Manual**, Tab **Impor Mutasi CSV** (3 langkah visual dengan pencegahan data ganda), dan Tab **Riwayat Transaksi** (filter, ubah, hapus, dan pulihkan).
3. **Dompet & Saldo (`pages/wallets_ledger.py`)**:
   - Ringkasan 4 kartu saldo + **Grid Kartu Akun Modern** + tab **Catat Pemasukan**, **Transfer Antar Akun**, **Cocokkan Saldo**, serta **Kelola Akun** (tambah, ubah nama/jenis/saldo awal/status, dan hapus akun).
4. **Analitik & Reward (`pages/analytics_reward.py`)**:
   - Tab **Tren & Ringkasan Bulanan** (3 grafik interaktif, 8 indikator kesehatan budget seperti *Laju Belanja*, *Konsistensi Harian*, dan *Estimasi Sisa Akhir Bulan*, serta rincian mingguan & harian).
   - Tab **Evaluasi Reward & Tutup Periode** (konfirmasi akhir bulan, pembagian *Porsi Tabungan*, *Jatah Reward*, *Cadangan Bulan Depan*, serta penyaluran ke Tabungan & Dompet Reward).
5. **Pengaturan (`pages/settings_hub.py`)**:
   - Tab **Target Budget** (atur, ubah, dan hapus target bulanan selama periode belum ditutup).
   - Tab **Kategori** (tambah, ubah nama/status, dan hapus kategori pengeluaran).
   - Tab **Data & Reset** (tombol **Mulai dari 0** permanen dengan `sandbox_mode = "clean"`, serta tombol **Isi Data Contoh** kapan saja dibutuhkan).

---

## 4. Struktur Repository

```text
personal-finance-automation/
├── .streamlit/config.toml              # Tema fintech tenang (#F8FAFC, #FFFFFF, #0F766E)
├── app.py                              # Entry point: cold-boot auto-seed, sidebar ringkas, 5 workspace fokus
├── config/                             # Threshold KPI, default budget/rollover, dan deteksi DATABASE_URL
├── models/                             # Dataclass domain Phase 1 & 2 + validator ketat integer rupiah
├── database/
│   ├── bootstrap.py                    # Auto-seed cold-boot idempotent saat SQLite masih kosong
│   ├── connection.py                   # SQLiteConnectionManager (WAL & foreign_keys=ON)
│   ├── migrations.py                   # Migrasi SQLite idempotent (001, 002, 003)
│   ├── postgres_schema.sql             # DDL PostgreSQL / Supabase lengkap dengan RLS policies
│   ├── seed.py                         # Dummy seed sintetis (4 periode, 6 akun, pemasukan, transfer, rekonsiliasi)
│   └── cli.py                          # CLI: init, seed, reset, status
├── repositories/
│   ├── interfaces.py                   # 8 kontrak interface repository
│   ├── sqlite_repositories.py          # Implementasi SQLite lengkap + recalculation saldo deterministik
│   └── postgres_repositories.py        # Adapter PostgreSQL / Supabase (lazy psycopg/psycopg2)
├── services/
│   ├── budget_engine.py                # Rollover + guardrails, mingguan, bulanan, cash flow, forecast, KPI
│   ├── reward_engine.py                # Kelayakan reward, period closing, integer rounding
│   ├── budget_service.py               # Orkestrasi layanan budget, ledger, dan penyaluran reward
│   ├── smart_parser.py                 # Smart Quick-Input parser Indonesia & auto-categorization
│   └── statement_importer.py           # CSV batch importer (dry-run preview & idempotency_hash)
├── components/                         # Kalender Budget interaktif, grafik Plotly, kartu metrik, quick-input, sidebar
├── pages/                              # 5 workspace fokus Streamlit berbahasa Indonesia
├── utils/                              # Design system (ui_theme.py), period selection, format rupiah & kalender
├── tests/                              # Suite Pytest lengkap (temporary DB terisolasi + UI AppTest)
└── docs/                               # Dokumentasi PRD, Arsitektur, Formula, Data Model, ADR, Test Plan
```

---

## 5. Cara Menjalankan Lokal & Pengujian

```bash
# 1. Setup virtual environment & install dependency
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. Inisialisasi / migrasi skema SQLite lokal (idempotent)
python3 -m database.cli init

# 3. Reset & muat dummy data sintetis Phase 2 (4 periode, 6 akun, pemasukan, transfer, rekonsiliasi)
python3 -m database.cli reset
python3 -m database.cli status

# 4. Jalankan aplikasi Streamlit
streamlit run app.py

# 5. Jalankan seluruh automated tests (menggunakan temporary DB terisolasi)
pytest
```

### Mengaktifkan Backend PostgreSQL / Supabase (Opsional)
```bash
# 1. Terapkan DDL + RLS policies pada project Supabase / PostgreSQL Anda:
#    Jalankan file database/postgres_schema.sql di SQL Editor Supabase / psql

# 2. Pasang driver PostgreSQL:
pip install "psycopg[binary]"

# 3. Atur environment variable DATABASE_URL (jangan pernah di-commit ke git):
export DATABASE_URL="postgresql://<USER>:<PASSWORD>@<HOST>:5432/<DATABASE>?sslmode=require"
streamlit run app.py
```

---

## 6. Keamanan & Privasi

- Seluruh database lokal (`*.db`, `*.sqlite*`), file rahasia (`.env`, `.streamlit/secrets.toml`), serta folder berkas finansial (`imports/`, `exports/`, `receipts/`, `backups/`) dikecualikan secara ketat di `.gitignore`.
- Operasi `reset_dummy_database()` dilengkapi guardrail `is_safe_dummy_db_path()` agar tidak pernah menghapus database produksi.
- Dummy seed data 100% sintetis tanpa nomor rekening, kartu, maupun informasi pribadi nyata.

---

## Dokumentasi Lengkap

- [Kebutuhan Produk (PRD)](docs/PRODUCT_REQUIREMENTS.md)
- [Arsitektur Sistem](docs/ARCHITECTURE.md)
- [Aturan Bisnis & Formula Budgeting & Ledger](docs/BUDGET_RULES.md)
- [Data Model, Migrasi & Schema Postgres](docs/DATA_MODEL.md)
- [Keputusan Arsitektur (ADR)](docs/DECISIONS.md)
- [Rencana & Matriks Pengujian](docs/TEST_PLAN.md)