# Catatan Keuangan - Budget Harian, Rekening & Impor Otomatis

Aplikasi pencatatan keuangan pribadi berbasis Python, Streamlit, SQLite/PostgreSQL, Pandas, dan Plotly. Fokusnya sederhana: bantu kamu atur jatah belanja harian, pantau saldo di banyak rekening, catat transaksi dalam 1 baris, dan impor mutasi CSV tanpa data ganda.

> **Catatan (Mode Simulasi Lokal):** Saat baru dijalankan secara lokal, aplikasi memakai **SQLite** dengan **data contoh** (`data/phase1_dummy_finance.db`). Jangan isi data rekening asli atau mengunggah file rahasia ke repository ini. Kalau mau pakai data sendiri dari nol, buka **Pengaturan -> Data & Reset -> Mulai dari 0**.

---

## 1. Tujuan Aplikasi

Membantu kamu mengatur arus kas harian dengan ringan, rapi, dan jelas:
- **Aturan inti tetap dijaga**: semua nominal uang memakai angka bulat rupiah (`int`, tanpa `float`). Pengeluaran budget (`core_budget_expense`), pengeluaran reward (`reward_expense`), dan total pengeluaran (`total_cash_outflow = core_budget_expense + reward_expense`) selalu dipisah jelas. Tutup bulan perlu konfirmasi manual, dan bulan yang sudah ditutup tidak bisa diubah sebelum dibuka lagi.
- **Kontrol Sisa Kemarin (Rollover)**: atur batas tambahan harian lewat `rollover_release_percentage`, `max_daily_rollover_cap`, dan `protected_savings_buffer`. Sisa hemat kemarin bisa dibatasi biar tidak memicu belanja berlebihan, sedangkan minus tetap dihitung penuh 100%.
- **Multi-Akun & Saldo Rekening**: pantau saldo Bank, E-Wallet, Tunai, Tabungan, dan Dompet Reward. Catat pemasukan (`total_cash_inflow`, `net_cash_flow`), transfer antar akun beserta biaya admin, pencocokan saldo asli, dan pindahkan tabungan atau jatah reward setelah bulan ditutup.
- **Catat Cepat & Impor CSV**: ketik transaksi dalam 1 baris pakai bahasa sehari-hari, atau unggah mutasi CSV lengkap dengan pratinjau, tebak kategori otomatis, dan cegah data ganda lewat `idempotency_hash`.
- **Siap Pakai Cloud (PostgreSQL / Supabase)**: tinggal pasang `DATABASE_URL` untuk pindah ke `repositories/postgres_repositories.py` dengan skema `database/postgres_schema.sql` (dilengkapi Row Level Security per `user_id`).

---

## 2. Fitur Utama

### A. Budget Harian & Batas Tambahan
- Target `monthly_budget` dan `default_daily_budget` per bulan.
- Sisa atau minus harian otomatis dibawa ke hari berikutnya, ditambah 3 pengaman:
  1. `rollover_release_percentage` (`0-100%`, bawaan `100%`).
  2. `max_daily_rollover_cap` (rupiah bulat; `0` atau kosong berarti bebas).
  3. `protected_savings_buffer` (rupiah bulat, bawaan `0`, langsung disisihkan dari jatah harian).
- Batas bulanan selalu dijaga: `effective_available_today <= max(0, monthly_remaining_before_today)`.
- Pemisahan jelas antara `core_budget_expense`, `reward_expense`, `total_cash_outflow`, `total_cash_inflow`, dan `net_cash_flow`.
- Ringkasan mingguan (Senin sampai Minggu, termasuk minggu parsial dan Sisa Akhir Minggu), bulanan, perkiraan akhir bulan, 8 indikator kesehatan budget, serta tutup bulan dengan konfirmasi.

### B. Dompet & Saldo Rekening
- **Banyak Akun**: dukung tipe `bank`, `ewallet`, `cash`, `savings`, dan `reward_wallet`. Nilai `current_balance` selalu dihitung ulang otomatis dari saldo awal dan seluruh riwayatnya.
- **Pemasukan (`income_entries`)**: menambah saldo akun, `total_cash_inflow`, dan `net_cash_flow` tanpa mengubah `monthly_budget`.
- **Transfer Antar Akun (`account_transfers`)**: memindahkan saldo antar akun tanpa terhitung dobel sebagai pengeluaran budget. Kalau ada `fee_amount > 0`, hanya biaya admin yang otomatis dicatat sebagai pengeluaran.
- **Cocokkan Saldo (`balance_reconciliations`)**: mencatat `system_balance`, `actual_balance`, dan selisihnya (`discrepancy_amount`).
- **Pindahkan ke Tabungan & Dompet Reward**: memindahkan `savings_allocation` dan `reward_allowance` dari bulan yang sudah ditutup dan lolos syarat ke akun `savings` dan `reward_wallet` (tanpa biaya admin, hanya sekali per bulan).

### C. Catat Cepat & Impor Mutasi CSV
- **Catat Cepat** (`services/smart_parser.py`) dengan pratinjau yang bisa diedit sebelum simpan:
  - `"makan siang 35rb bca"` -> Pengeluaran Rp35.000, *Makanan & Minuman*, Bank BCA
  - `"kopi 45k reward gopay"` -> Pengeluaran Reward Rp45.000, *Reward Pribadi*, GoPay
  - `"gaji bulanan 8.5jt mandiri"` -> Pemasukan Rp8.500.000, *Gaji Bulanan*, Bank Mandiri
  - `"tf bca ke gopay 200rb admin 2500"` -> Transfer Bank BCA ke GoPay Rp200.000 + Biaya Admin Rp2.500
- **Impor Mutasi CSV** (`services/statement_importer.py`):
  - Bisa pakai kolom terpisah *Debit & Kredit* atau kolom tunggal *Nominal + Tipe* dengan pemisah `,`, `;`, atau `\t`.
  - Tebak kategori otomatis dari kata kunci, cegah data ganda lewat `idempotency_hash` SHA-256, lewati baris pada bulan yang sudah ditutup, dan selalu tampilkan pratinjau dulu sebelum disimpan.

### D. Kesiapan Cloud / Supabase
- Secara bawaan berjalan di **SQLite** tanpa butuh driver PostgreSQL.
- Jika environment variable `DATABASE_URL` (`postgresql://...`) diisi, aplikasi otomatis memakai `repositories/postgres_repositories.py` (memuat `psycopg` atau `psycopg2` hanya saat dibutuhkan).
- Skema PostgreSQL lengkap memakai `BIGINT` dan **Row Level Security (RLS)** ada di [`database/postgres_schema.sql`](database/postgres_schema.sql).

---

## 3. 5 Menu Utama & Kalender Budget

Navigasi aplikasi diringkas jadi **5 menu fokus** dengan bahasa Indonesia sehari-hari, tata letak lega ala aplikasi bank digital (`.streamlit/config.toml` + `utils/ui_theme.py`), dan mode **Mulai dari 0** (`sandbox_mode = "clean"`) supaya data kosong tidak terisi ulang data contoh saat halaman di-refresh:

1. **Ringkasan & Kalender (`pages/command_center.py`)**:
   - Tata letak **2 kolom (65% kiri / 35% kanan)**. Kolom kiri berisi **Catat Cepat 1 baris**, kartu utama **Sisa Jatah Hari Ini**, **Kalender Budget Bulanan** (7 kolom Senin sampai Minggu), dan 6 kartu ringkasan bulan ini (*Terpakai dari Budget*, *Pengeluaran Reward*, *Total Pengeluaran*, *Total Pemasukan*, *Sisa Kas Bersih*, *Total Saldo Semua Akun*).
   - Kolom kanan menampilkan **Panel Detail Tanggal** yang langsung terbuka di hari ini, lengkap dengan pemilih tanggal, ringkasan 2x2, daftar transaksi, dan form tambah cepat.
   - Saat data masih kosong (mode **Mulai dari 0**), muncul **Panduan 3 Langkah**: Tambah Akun & Saldo Awal, Atur Target Budget Bulanan, dan Sesuaikan Kategori.
2. **Transaksi (`pages/transactions_hub.py`)**:
   - Tab **Catat Cepat & Manual**, Tab **Impor Mutasi CSV** (3 langkah visual), dan Tab **Riwayat Transaksi** (filter, ubah, hapus, dan pulihkan).
3. **Dompet & Saldo (`pages/wallets_ledger.py`)**:
   - Ringkasan 4 kartu saldo + **Grid Kartu Akun** + tab **Catat Pemasukan**, **Transfer Antar Akun**, **Cocokkan Saldo**, dan **Kelola Akun** (tambah, ubah nama/jenis/saldo awal/status, dan hapus akun).
4. **Analitik & Reward (`pages/analytics_reward.py`)**:
   - Tab **Tren & Ringkasan Bulanan** (3 grafik interaktif, 8 indikator kesehatan budget seperti *Laju Belanja*, *Konsistensi Harian*, *Perkiraan Sisa Akhir Bulan*, serta rincian mingguan dan harian).
   - Tab **Evaluasi Reward & Tutup Periode** (konfirmasi akhir bulan, pembagian *Porsi Tabungan*, *Jatah Reward*, *Cadangan Bulan Depan*, serta tombol pindahkan dana ke Tabungan & Dompet Reward).
5. **Pengaturan (`pages/settings_hub.py`)**:
   - Tab **Target Budget** (atur, ubah, dan hapus target bulan selama periode belum ditutup).
   - Tab **Kategori** (tambah, ubah nama/status, dan hapus kategori pengeluaran).
   - Tab **Data & Reset** (tombol **Mulai dari 0** permanen dan tombol **Isi Data Contoh** kalau mau balik ke Mode Simulasi).

---

## 4. Struktur Repository

```text
personal-finance-automation/
├── .streamlit/config.toml              # Tema tampilan modern (#F8FAFC, #FFFFFF, #0F766E)
├── app.py                              # Entry point: bootstrap DB, sidebar ringkas, 5 menu utama
├── config/                             # Batas indikator, nilai bawaan budget, deteksi DATABASE_URL
├── models/                             # Model data & validator ketat rupiah bulat
├── database/
│   ├── bootstrap.py                    # Isi data contoh saat awal & simpan mode Mulai dari 0
│   ├── connection.py                   # Koneksi SQLite (WAL & foreign_keys=ON)
│   ├── migrations.py                   # Migrasi SQLite berversi (001, 002, 003)
│   ├── postgres_schema.sql             # Skema PostgreSQL / Supabase lengkap dengan RLS
│   ├── seed.py                         # Data contoh (4 bulan, 6 akun, pemasukan, transfer, cek saldo)
│   └── cli.py                          # CLI: init, seed, reset, status
├── repositories/
│   ├── interfaces.py                   # 8 kontrak repository
│   ├── sqlite_repositories.py          # Implementasi SQLite & hitung ulang saldo akun
│   └── postgres_repositories.py        # Adapter PostgreSQL / Supabase (lazy psycopg/psycopg2)
├── services/
│   ├── budget_engine.py                # Rollover, batas aman, mingguan, bulanan, perkiraan, 8 indikator
│   ├── reward_engine.py                # Syarat reward, tutup periode, pembulatan rupiah
│   ├── budget_service.py               # Layanan utama budget, saldo akun, dan pindah dana reward
│   ├── smart_parser.py                 # Parser Catat Cepat bahasa Indonesia & tebak kategori
│   └── statement_importer.py           # Impor CSV dengan pratinjau & cegah data ganda
├── components/                         # Kalender Budget, grafik Plotly, kartu ringkasan, quick-input, sidebar
├── pages/                              # 5 halaman utama Streamlit berbahasa Indonesia
├── utils/                              # Tema UI (ui_theme.py), pemilih periode, format rupiah & tanggal
├── tests/                              # Automated tests Pytest (DB sementara terisolasi + UI AppTest)
└── docs/                               # Dokumentasi PRD, Arsitektur, Rumus, Data Model, ADR, Rencana Uji
```

---

## 5. Cara Menjalankan Lokal & Pengujian

```bash
# 1. Siapkan virtual environment & pasang dependency
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. Buat atau perbarui tabel SQLite lokal (aman dijalankan berulang)
python3 -m database.cli init

# 3. Reset & isi data contoh (4 bulan, 6 akun, pemasukan, transfer, pencocokan saldo)
python3 -m database.cli reset
python3 -m database.cli status

# 4. Jalankan aplikasi Streamlit
streamlit run app.py

# 5. Jalankan semua automated tests (pakai DB sementara, tidak menyentuh DB lokal)
pytest
```

### Pindah ke PostgreSQL / Supabase (Opsional)
```bash
# 1. Jalankan file database/postgres_schema.sql di SQL Editor Supabase atau psql

# 2. Pasang driver PostgreSQL:
pip install "psycopg[binary]"

# 3. Isi environment variable DATABASE_URL (jangan pernah di-commit ke git):
export DATABASE_URL="postgresql://<USER>:<PASSWORD>@<HOST>:5432/<DATABASE>?sslmode=require"
streamlit run app.py
```

---

## 6. Keamanan & Privasi

- File database lokal (`*.db`, `*.sqlite*`), file rahasia (`.env`, `.streamlit/secrets.toml`), dan folder berkas keuangan (`imports/`, `exports/`, `receipts/`, `backups/`) diabaikan di `.gitignore`.
- Fungsi `reset_dummy_database()` dijaga oleh `is_safe_dummy_db_path()` supaya tidak pernah menghapus database asli.
- Data contoh sepenuhnya rekayasa tanpa nomor rekening, kartu, atau data pribadi asli.

---

## Dokumentasi Lainnya

- [Kebutuhan Produk (PRD)](docs/PRODUCT_REQUIREMENTS.md)
- [Arsitektur Sistem](docs/ARCHITECTURE.md)
- [Aturan & Rumus Budget dan Saldo](docs/BUDGET_RULES.md)
- [Data Model, Migrasi & Skema Postgres](docs/DATA_MODEL.md)
- [Catatan Keputusan Desain (ADR)](docs/DECISIONS.md)
- [Rencana & Daftar Pengujian](docs/TEST_PLAN.md)