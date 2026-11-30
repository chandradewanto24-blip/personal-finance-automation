# Personal Finance Automation — Phase 1 Budget Control MVP

Aplikasi **kontrol budget pribadi dinamis** berbasis Python, Streamlit, SQLite, Pandas, dan Plotly yang dirancang untuk membantu pengendalian pengeluaran harian secara disiplin melalui mekanisme **daily rollover (buffer/deficit)**, pemisahan transparan **Pengeluaran Budget Utama vs Pengeluaran Reward vs Total Arus Kas Keluar**, **agregasi mingguan & bulanan**, **monitoring 8 KPI**, **forecast akhir bulan**, serta **konfirmasi penutupan periode akhir bulan dan reward bertanggung jawab**.

> **Penting (Mode Phase 1):** Aplikasi ini berjalan lokal menggunakan **SQLite** dan **dummy data sintetis**. Jangan memasukkan data finansial pribadi nyata, nomor rekening, nomor kartu, maupun kredensial pada Phase 1.

---

## 1. Tujuan Aplikasi

Membantu pengguna mengubah target budget bulanan menjadi panduan belanja harian yang jelas dan jujur terhadap arus kas:
- Membedakan **Budget Dasar Harian**, **Rollover Awal**, **Kapasitas Efektif Hari Ini**, **Sisa Budget Bulanan**, **Pengeluaran Hari Ini**, dan **Buffer/Defisit Penutupan**.
- Menunjukkan secara jujur bahwa **rollover positif adalah kapasitas berdasarkan sisa budget hari sebelumnya, bukan rekomendasi untuk menghabiskan seluruh nominal tersebut**.
- Memisahkan **Pengeluaran Reward** dari **Pengeluaran Budget Utama** agar penggunaan reward tidak merusak *adherence* budget utama, tetapi tetap mencatatnya pada **Total Arus Kas Keluar** tanpa *double counting*.
- Mewajibkan **penutupan & konfirmasi periode akhir bulan** sebelum reward dapat dibuka (*unlocked*).

---

## 2. Scope Phase 1

**Termasuk dalam Phase 1:**
- Budget bulanan & *daily base budget* per periode bulan
- Full daily rollover (buffer & deficit) dengan guardrail batas sisa bulanan dan Rollover UX 6 komponen
- Pemisahan `core_budget_expense`, `reward_expense`, dan `total_cash_outflow = core_budget_expense + reward_expense`
- Agregasi mingguan (kalender Senin–Minggu, *partial week*, dan **Saldo Rollover Akhir Minggu** non-penjumlahan)
- Agregasi bulanan, *required daily spending limit*, forecast akhir bulan, dan monitoring 8 KPI
- **Period Closing & Reopening** (`period_closed`, `closed_at`) dengan konfirmasi akhir bulan dan kunci mutasi pada periode tertutup
- Mekanisme reward bertanggung jawab dengan pembulatan integer langsung (`amount * percentage // 100`), cap Rp100.000, serta label dinamis (*Surplus berdasarkan transaksi tercatat* → *Penghematan periode terkonfirmasi*)
- Pencatatan pengeluaran harian, edit transaksi, *soft delete*, dan *restore*
- Dummy seed data sintetis (4 periode UAT) + automated test suite Pytest terisolasi + dokumentasi lengkap

**Di luar scope Phase 1 (disiapkan untuk Phase 2+):**
- *Configurable rollover release percentage*, *maximum usable daily rollover*, *protected savings buffer*
- Supabase / PostgreSQL / cloud database, deployment production, authentication, multi-user, Row Level Security
- Account & saldo, pencatatan income, transfer antar-account, rekonsiliasi saldo, buku besar dompet reward
- OCR struk, import rekening bank, AI categorization, external API, WhatsApp/Telegram bot, native mobile app

---

## 3. Fitur yang Tersedia

1. **Dashboard**: 6 komponen Rollover UX harian + 3 kartu Arus Kas Keluar (*Pengeluaran Budget Utama*, *Pengeluaran Reward*, *Total Arus Kas Keluar*) + KPI + Forecast + Status Reward + 3 grafik Plotly interaktif berlabel jelas.
2. **Catat Pengeluaran**: Form input integer rupiah dengan validasi ketat, kategori wajib, `is_reward`, `is_complete`, dan penolakan otomatis pada periode tertutup.
3. **Riwayat Transaksi**: Filter, 4 kartu ringkasan termasuk *Total Arus Kas Keluar*, **Edit Transaksi**, **Soft Delete**, dan **Restore** (dikunci pada periode tertutup).
4. **Ringkasan Harian**: Audit 6 komponen harian, guardrail batas bulanan, dan tabel harian lengkap termasuk *Total Arus Kas Keluar*.
5. **Ringkasan Mingguan**: Agregasi Senin–Minggu termasuk *partial week* dan **Saldo Rollover Akhir Minggu**.
6. **Ringkasan Bulanan & KPI**: Ringkasan Arus Kas Keluar bulanan, 8 KPI dengan formula & status, batas belanja sisa bulan, dan forecast.
7. **Evaluasi Reward**: Panel **Konfirmasi & Penutupan Periode Akhir Bulan** (*"Saya mengonfirmasi bahwa seluruh transaksi untuk periode ini sudah dicatat."*), tombol Tutup/Buka Kembali Periode via service layer, alokasi tabungan/reward/buffer, dan daftar alasan terkunci.
8. **Pengaturan Budget**: Pengaturan target bulanan, harian, split 80/10/10, cap reward, dan status penutupan periode.
9. **Pengaturan & Dummy Data**: Pengaturan default `application_settings` serta manajemen *init*, *seed*, dan *reset* database dummy.

---

## 4. Arsitektur & Struktur Repository

Aplikasi menerapkan **layered architecture** dan **Repository Pattern** agar `services/` bebas dari ketergantungan Streamlit maupun SQLite:

```text
personal-finance-automation/
├── app.py                        # Entry point multipage Streamlit (st.navigation)
├── config/                       # Sumber kebenaran tunggal threshold KPI & default
├── models/                       # Dataclass domain & validator ketat integer rupiah
├── database/                     # Koneksi SQLite, migrasi idempotent (001 & 002), seed 4 periode, CLI
├── repositories/                 # Kontrak interface repository & implementasi SQLite
├── services/                     # Engine budget, cash outflow, rollover, KPI, forecast, reward & period closing
├── components/                   # Komponen UI dapat ulang (CSS, kartu metrik, grafik Plotly, sidebar)
├── pages/                        # 9 halaman Streamlit (nama file Inggris, label UI Bahasa Indonesia)
├── utils/                        # Utilitas format rupiah Indonesia & kalender deterministik
├── tests/                        # Suite automated tests Pytest (temporary DB terisolasi)
└── docs/                         # Dokumentasi produk, arsitektur, formula, data model, ADR, test plan
```

---

## 5. Setup, Menjalankan Aplikasi, dan Pengujian

```bash
# 1. Setup & install dependency
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. Initialize / migrate database (idempotent, aman dijalankan ulang)
python3 -m database.cli init

# 3. Muat dummy data sintetis (4 periode UAT)
python3 -m database.cli seed

# 4. Jalankan aplikasi Streamlit
streamlit run app.py

# 5. Jalankan seluruh automated tests (temporary DB terpisah)
pytest

# 6. Reset database dummy ke kondisi awal
python3 -m database.cli reset
```

---

## 6. Formula Budgeting Utama (Dengan Contoh Angka)

Semua nominal uang disimpan sebagai **integer rupiah** (`Rp100.000` → `100000`).

### A. Core Expense, Reward Expense, dan Total Cash Outflow
- `total_cash_outflow = core_budget_expense + reward_expense` (tanpa *double counting*).
- **Contoh**: `core_budget_expense = Rp2.500.000` + `reward_expense = Rp100.000` → **`total_cash_outflow = Rp2.600.000`**.

### B. Daily Budget & Rollover (`monthly_budget = Rp3.000.000`, `daily_base_budget = Rp100.000`)
- **Hari 1**: Budget Dasar `Rp100.000`, Rollover Awal `Rp0`, Pengeluaran `Rp70.000` → Penutupan **`+Rp30.000`**
- **Hari 2**: Budget Dasar `Rp100.000`, Rollover Awal `+Rp30.000`, Kapasitas Efektif `Rp130.000`, Pengeluaran `Rp150.000` → Defisit Penutupan **`-Rp20.000`**
- **Hari 3**: Budget Dasar `Rp100.000`, Rollover Awal `-Rp20.000` → Kapasitas Efektif **`Rp80.000`**
- **Guardrail**: `effective_available_today = min(daily_base_budget + opening_rollover, max(0, monthly_remaining_before_today))`.

### C. Weekly Closing Rollover (Saldo Rollover Akhir Minggu)
- **Saldo Rollover Akhir Minggu** adalah `closing_rollover` pada hari berjalan terakhir yang relevan dalam minggu tersebut (**bukan** penjumlahan rollover harian).
- **Contoh**: Hari 1 closing `Rp30.000`, Hari 2 closing `Rp20.000` → Saldo Rollover Akhir Minggu = **`Rp20.000`** (bukan `Rp50.000`).

### D. Period Closing & Pembulatan Reward Integer (`amount * percentage // 100`)
- Reward hanya **Terbuka** jika bulan sudah selesai, **periode sudah ditutup & dikonfirmasi oleh pengguna**, tidak over-budget, daily adherence `>= 80%`, surplus positif, 0 transaksi incomplete/uncategorized, dan integritas data memadai.
- Sebelum ditutup: dilabeli **"Surplus berdasarkan transaksi tercatat"**; setelah ditutup: **"Penghematan periode terkonfirmasi"**.
- **Contoh Pembulatan**: Penghematan terkonfirmasi `Rp333.333` (80% Tabungan / 10% Reward / 10% Buffer, cap `Rp100.000`):
  - `reward_allowance = 333333 * 10 // 100 = Rp33.333` (**bukan** `Rp33.300`)
  - `next_month_buffer = 333333 * 10 // 100 = Rp33.333`
  - `savings_allocation = 333333 - 33333 - 33333 = Rp266.667` (menyerap +Rp1 residual)
  - Total = `Rp333.333`.

Detail lengkap tersedia di [docs/BUDGET_RULES.md](docs/BUDGET_RULES.md).

---

## 7. Known Limitations & Security Notes

- **Known Limitations**: SQLite lokal single-user tanpa autentikasi/RLS; hanya mendukung tipe `expense` (belum ada income/account/saldo/transfer/rekonsiliasi); forecast masih linear sederhana; belum ada batas pelepasan rollover parsial (*rollover release cap*).
- **Security & Privacy**: Jangan gunakan data finansial nyata. Seluruh file database (`*.db`, `*.sqlite*`), `.env`, `.streamlit/secrets.toml`, `exports/`, `imports/`, `receipts/`, dan `backups/` dikecualikan di `.gitignore`. Reset DB dibatasi khusus database dummy melalui `is_safe_dummy_db_path()`.

---

## 8. Rencana Phase 2 (Menunggu Persetujuan Product Owner)

1. Kontrol rollover lanjutan: **configurable rollover release percentage**, **maximum usable daily rollover**, dan **protected savings buffer**
2. **Account & Saldo**, **Income**, **Transfer antar-account**, **Reconciliation**, dan buku besar saldo reward
3. Migrasi database ke **PostgreSQL / Supabase** melalui `repositories/interfaces.py`
4. **Authentication**, **Row Level Security (RLS)**, dan **Deployment** terkontrol

---

## Dokumentasi Lengkap

- [Kebutuhan Produk (PRD)](docs/PRODUCT_REQUIREMENTS.md)
- [Arsitektur Sistem](docs/ARCHITECTURE.md)
- [Aturan Bisnis & Formula Budgeting](docs/BUDGET_RULES.md)
- [Data Model & Migrasi](docs/DATA_MODEL.md)
- [Keputusan Arsitektur (ADR)](docs/DECISIONS.md)
- [Rencana & Matriks Pengujian](docs/TEST_PLAN.md)