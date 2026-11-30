# Personal Finance Automation — Phase 1 Budget Control MVP

Aplikasi **kontrol budget pribadi dinamis** berbasis Python, Streamlit, SQLite, Pandas, dan Plotly yang dirancang untuk membantu pengendalian pengeluaran harian secara disiplin melalui mekanisme **daily rollover (buffer/deficit)**, **agregasi mingguan & bulanan**, **monitoring KPI**, **forecast akhir bulan**, serta **mekanisme reward yang bertanggung jawab**.

> **Penting (Mode Phase 1):** Aplikasi ini berjalan lokal menggunakan **SQLite** dan **dummy data sintetis**. Jangan memasukkan data finansial pribadi nyata, nomor rekening, nomor kartu, maupun kredensial pada Phase 1.

---

## 1. Tujuan Aplikasi

Membantu pengguna mengubah target budget bulanan menjadi panduan belanja harian yang konkret dan adaptif:
- Berhemat hari ini menghasilkan **buffer positif** untuk hari berikutnya.
- Melebihi budget hari ini menghasilkan **defisit negatif** yang otomatis mengurangi jatah hari berikutnya (tanpa menyembunyikan angka pengeluaran aktual).
- Penghematan bulanan yang terverifikasi tidak langsung dihabiskan seluruhnya, melainkan diprioritaskan ke tabungan (80%) dengan batas reward yang sehat (maksimal 10% dan cap Rp100.000/bulan).

---

## 2. Scope Phase 1

**Termasuk dalam Phase 1:**
- Budget bulanan & daily base budget per periode bulan
- Daily rollover (buffer & deficit) dengan guardrail sisa budget bulanan
- Agregasi mingguan (kalender Senin–Minggu termasuk *partial week*)
- Agregasi bulanan, *required daily spending limit*, dan forecast akhir bulan
- Monitoring 8 KPI budgeting dengan threshold terpusat
- Mekanisme reward bertanggung jawab (7 syarat *unlock*, alasan *lock*, pembulatan integer rupiah)
- Pencatatan pengeluaran harian, edit transaksi, *soft delete*, dan *restore*
- Dummy seed data sintetis (3 periode: selesai-berisiko, selesai-sehat/reward terbuka, bulan berjalan)
- Automated test suite Pytest terisolasi + dokumentasi lengkap

**Di luar scope Phase 1 (disiapkan untuk Phase 2+):**
- Supabase / PostgreSQL / cloud database, deployment production, authentication, multi-user, Row Level Security
- Account & saldo, pencatatan income, transfer antar-account, rekonsiliasi saldo
- OCR struk, import rekening bank, AI categorization, external API, WhatsApp/Telegram bot, native mobile app

---

## 3. Fitur yang Tersedia

1. **Dashboard**: 10 metrik inti + grafik tren harian, grafik mingguan rencana vs aktual, dan distribusi kategori bulanan.
2. **Catat Pengeluaran**: Form input transaksi dengan validasi ketat integer rupiah, kategori wajib, penanda `is_reward`, dan penambahan kategori baru.
3. **Riwayat Transaksi**: Filter kategori/jenis, **Edit Transaksi** (langsung menghitung ulang rollover historis), **Soft Delete**, dan **Restore**.
4. **Ringkasan Harian**: Audit lengkap setiap hari kalender termasuk *guardrail* batas bulanan.
5. **Ringkasan Mingguan**: Agregasi kalender Senin–Minggu dengan penanda *partial week* awal & akhir bulan.
6. **Ringkasan Bulanan & KPI**: Audit 8 KPI beserta status, penjelasan, formula, dan forecast akhir bulan.
7. **Evaluasi Reward**: Tampilan terpisah *Verified Savings*, *Savings Allocation*, *Reward Allowance*, *Next-Month Buffer*, *Maksimum Reward*, serta daftar syarat terpenuhi & alasan reward terkunci.
8. **Pengaturan Budget**: Pengaturan target bulanan, harian, persentase 80/10/10, dan cap reward per periode.
9. **Pengaturan & Dummy Data**: Pengaturan default `application_settings` serta tombol *Init*, *Seed*, dan *Reset Dummy DB* dengan pengaman khusus database dummy.

---

## 4. Arsitektur

Aplikasi menerapkan **layered architecture** (*arsitektur berlapis*) dan **Repository Pattern** agar lapisan logika bisnis (`services/`) **tidak bergantung pada Streamlit maupun SQLite**:

```text
Streamlit UI (app.py, pages/, components/)
        ↓
Application & Domain Services (services/budget_service.py, budget_engine.py, reward_engine.py)
        ↓                                  ↓
Models & Validators (models/)     Repository Interfaces (repositories/interfaces.py)
                                           ↑
                            SQLite Repositories & Migrations
                        (repositories/sqlite_repositories.py, database/)
```

- **Source of Truth**: Tabel `transactions` dan `budget_periods`. Tidak menggunakan `daily_budget_snapshots` agar perubahan transaksi masa lalu selalu menghasilkan perhitungan ulang yang deterministik dan bebas inkonsistensi.
- **Siap Phase 2**: Migrasi ke PostgreSQL / Supabase cukup dengan membuat implementasi repository baru terhadap `repositories/interfaces.py`.

Detail lengkap tersedia di [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) dan [docs/DECISIONS.md](docs/DECISIONS.md).

---

## 5. Struktur Repository

```text
personal-finance-automation/
├── app.py                        # Entry point multipage Streamlit (st.navigation)
├── requirements.txt              # Dependency Python Phase 1
├── pyproject.toml                # Konfigurasi proyek dan Pytest
├── .streamlit/config.toml        # Konfigurasi tema & tampilan Streamlit
├── config/                       # Sumber kebenaran tunggal threshold KPI & default
├── models/                       # Dataclass domain & validator ketat integer rupiah
├── database/                     # Koneksi SQLite, migrasi idempotent, seed dummy, CLI
├── repositories/                 # Kontrak interface repository & implementasi SQLite
├── services/                     # Engine budget, rollover, KPI, forecast, reward & orkestrasi
├── components/                   # Komponen UI dapat ulang (CSS, kartu metrik, grafik Plotly, sidebar)
├── pages/                        # 9 halaman Streamlit (nama file Inggris, label UI Bahasa Indonesia)
├── utils/                        # Utilitas format rupiah Indonesia & kalender deterministik
├── tests/                        # Suite automated tests Pytest (temporary DB terisolasi)
└── docs/                         # Dokumentasi produk, arsitektur, formula, data model, ADR, test plan
```

---

## 6. Prasyarat

- Python **3.11** atau lebih baru (teruji pada Python 3.12)
- `pip` dan `venv`
- Git

---

## 7. Setup Environment

```bash
git clone https://github.com/chandradewanto24-blip/personal-finance-automation.git
cd personal-finance-automation
git checkout feat/phase-1-budget-control

python3 -m venv .venv
source .venv/bin/activate
```

---

## 8. Install Dependency

```bash
pip install -r requirements.txt
```

---

## 9. Initialize Database

Menjalankan migrasi skema secara aman (*idempotent*, aman dijalankan ulang):

```bash
python3 -m database.cli init
```

File database lokal tersimpan di `data/phase1_dummy_finance.db` (diabaikan oleh `.gitignore`).

---

## 10. Load Dummy Data

Memuat 3 periode bulan dummy sintetis (bulan selesai-berisiko, bulan selesai-sehat/reward terbuka, dan bulan berjalan):

```bash
python3 -m database.cli seed
```

Untuk mereset database dummy development ke kondisi awal:

```bash
python3 -m database.cli reset
```

Untuk memeriksa status isi database lokal:

```bash
python3 -m database.cli status
```

---

## 11. Menjalankan Aplikasi

```bash
streamlit run app.py
```

Aplikasi akan terbuka melalui browser pada alamat lokal Streamlit (default port `8501`).

---

## 12. Menjalankan Test

Seluruh test menggunakan temporary SQLite database terpisah (`tmp_path`) dan tidak menyentuh database development:

```bash
pytest
```

---

## 13. Formula Budgeting (Ringkasan & Contoh Angka)

Semua nominal uang disimpan sebagai **integer rupiah** (contoh: `Rp100.000` → `100000`).

### A. Daily Budget & Rollover
- `available_before_monthly_cap = daily_base_budget + opening_rollover`
- `effective_available_today = min(available_before_monthly_cap, max(0, monthly_remaining_before_today))`
- `closing_rollover = available_before_monthly_cap - actual_today`

**Contoh (`daily_base_budget = Rp100.000`):**
- **Hari 1**: Opening `Rp0` → Available `Rp100.000` → Actual `Rp70.000` → Closing **`+Rp30.000`** (buffer)
- **Hari 2**: Opening `+Rp30.000` → Available `Rp130.000` → Actual `Rp110.000` → Closing **`+Rp20.000`** (buffer)
- **Hari 3**: Opening `+Rp20.000` → Available `Rp120.000` → Actual `Rp150.000` → Closing **`-Rp30.000`** (defisit)
- **Hari 4**: Opening `-Rp30.000` → Available **`Rp70.000`**

### B. Weekly & Monthly Aggregation
- **Minggu kalender**: Senin–Minggu (dipotong mengikuti batas bulan aktif untuk *partial week*).
- `weekly_variance = total_available - actual_expenses`
- `budget_utilization = (eligible_expenses_to_date / monthly_budget) × 100%`
- `time_elapsed = (elapsed_days / total_days_in_month) × 100%`
- `pacing_index = budget_utilization / time_elapsed`
  - `<= 0,90`: **Lebih Hemat dari Rencana** | `<= 1,05`: **Sesuai Rencana** | `<= 1,20`: **Berisiko** | `> 1,20`: **Keluar Jalur**

### C. Forecast Akhir Bulan
- `projected_end_of_month_spending = round_half_up((actual_to_date / elapsed_days) × total_days_in_month)`
- `projected_surplus_or_deficit = monthly_budget - projected_end_of_month_spending`
- **Contoh**: Bulan 30 hari, budget `Rp3.000.000`, 10 hari berjalan dengan belanja `Rp1.100.000` → rata-rata `Rp110.000/hari` → proyeksi akhir bulan **`Rp3.300.000`** → **Proyeksi Defisit Rp300.000**.

### D. Mekanisme Reward (80% Tabungan / 10% Reward / 10% Buffer, Cap Rp100.000)
- `verified_monthly_savings = monthly_budget - eligible_monthly_expenses`
- Reward hanya **Terbuka** jika seluruh 7 syarat terpenuhi: bulan selesai, tidak over-budget, daily adherence `>= 80%`, savings positif, tidak ada transaksi incomplete, tidak ada transaksi uncategorized, dan integritas data periode memadai.
- Pembulatan menggunakan *floor integer* (`// 100`) untuk reward dan buffer; sisa rupiah pembulatan dan kelebihan di atas cap otomatis masuk ke `savings_allocation`.
- **Contoh**: `verified_monthly_savings = Rp333.333` → Reward `Rp33.333`, Buffer `Rp33.333`, Savings `Rp266.667` (total tepat `Rp333.333`).

Dokumentasi formula lengkap tersedia di [docs/BUDGET_RULES.md](docs/BUDGET_RULES.md).

---

## 14. Known Limitations (Keterbatasan Phase 1)

- Hanya berjalan lokal dengan **SQLite** single-user tanpa autentikasi.
- Hanya mencatat transaksi tipe pengeluaran (`expense`); belum mencakup income, saldo dompet/rekening, transfer antar-account, dan rekonsiliasi saldo.
- Forecast Phase 1 menggunakan metode linear sederhana (rata-rata harian × total hari), belum memisahkan pengeluaran tetap (*fixed bills*) vs variabel.
- Saldo kumulatif dompet reward lintas bulan belum disimpan sebagai akun terpisah.
- Belum mendukung import bank, OCR struk, maupun notifikasi eksternal.

---

## 15. Security and Privacy Notes

- **Jangan gunakan data finansial nyata** pada Phase 1.
- Seluruh file database lokal (`*.db`, `*.sqlite`, `*.sqlite3`), `.env`, `.streamlit/secrets.toml`, serta folder `exports/`, `imports/`, `receipts/`, dan `backups/` dikecualikan di `.gitignore`.
- Seluruh query SQLite menggunakan *parameterized query* untuk mencegah SQL injection.
- Operasi reset database dilindungi guardrail `is_safe_dummy_db_path()` agar hanya dapat dijalankan pada database dummy/development/test.

---

## 16. Rencana Phase 2

Tahap selanjutnya (menunggu keputusan Product Owner) diprioritaskan pada:
1. Manajemen **Account & Saldo** (dompet, bank, e-wallet)
2. Pencatatan **Income** dan **Transfer antar-account**
3. **Reconciliation** saldo periodik
4. Migrasi database dari SQLite ke **PostgreSQL / Supabase** melalui kontrak `repositories/interfaces.py`
5. **Authentication** dan **Row Level Security (RLS)**
6. **Deployment** terkontrol

---

## Dokumentasi Lengkap

- [Kebutuhan Produk (PRD)](docs/PRODUCT_REQUIREMENTS.md)
- [Arsitektur Sistem](docs/ARCHITECTURE.md)
- [Aturan Bisnis & Formula Budgeting](docs/BUDGET_RULES.md)
- [Data Model & Migrasi](docs/DATA_MODEL.md)
- [Keputusan Arsitektur (ADR)](docs/DECISIONS.md)
- [Rencana & Matriks Pengujian](docs/TEST_PLAN.md)