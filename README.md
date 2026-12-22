# Catatan Keuangan - Budget Harian, Talangan, Kekayaan & Financial Checkup

Aplikasi pencatatan keuangan pribadi berbasis **FastAPI**, tampilan web responsif **mobile-first** (HTML semantik, Vanilla CSS, dan Vanilla JS tanpa reload halaman, teruji di desktop dan layar iPhone), serta database **SQLite / PostgreSQL (Supabase)** dan sinkronisasi dua arah **Google Sheets**. Desainnya menggabungkan kejelasan angka ala **Bank Indonesia** (tema terang default) dengan interaksi instan ala **TradingView** (mode gelap, grafik interaktif SVG, slider live, panel geser, dan shortcut keyboard).

> **Mulai Bersih dari 0:** Saat pertama kali dijalankan dengan database baru, aplikasi langsung terbuka dalam kondisi bersih (`Rp0`, `sandbox_mode = "clean"`) dan tetap kosong saat halaman di-refresh. Kalau ingin mencoba simulasi lengkap 4 bulan, kamu bisa klik **Isi Data Contoh** di menu **Pengaturan** (tombol trial sengaja ditempatkan di Pengaturan saja agar tidak rawan kepencet saat dipakai harian di HP).

---

## 1. Tujuan & Aturan Inti

Semua aturan hitung keuangan di `services/`, `models/`, dan `repositories/` dijaga konsisten:
- **Rupiah bulat tanpa koma**: seluruh nominal uang memakai integer (`int` / `BIGINT`, menolak `float`).
- **Pemisahan arus kas**: pengeluaran budget (`core_budget_expense`), pengeluaran reward (`reward_expense`), dan total uang keluar (`total_cash_outflow = core_budget_expense + reward_expense`) selalu dipisah jelas.
- **Kontrol Rollover Kemarin (Rollover Guardrails)**: atur batas tambahan harian lewat `rollover_release_percentage`, `max_daily_rollover_cap`, dan `protected_savings_buffer`. Sisa hemat bisa dibatasi, sedangkan minus tetap dihitung penuh 100%.
- **Akuntansi Bersih Talangan & Split Bill**: saldo rekening berkurang sesuai uang riil yang keluar, tetapi **budget harian hanya terpotong sebesar porsi pribadimu** (`Rp0` jika murni talangan/reimburse). Saat dilunasi 1 klik, saldo akun tujuan langsung bertambah tanpa dihitung sebagai pemasukan/gaji baru.
- **Tutup Periode & Reward**: bulan yang sudah selesai bisa ditutup dengan konfirmasi manual untuk membuka evaluasi reward (pembagian 80/10/10 dengan batas Rp100.000) lalu dipindahkan ke Tabungan & Dompet Reward. Periode tertutup terkunci sampai dibuka kembali.
- **Kunci PIN Opsional (`APP_PIN`)**: aktif otomatis jika env `APP_PIN` diatur (di Render atau lokal), memakai cookie bertanda tangan HMAC `HttpOnly` dan jeda otomatis bila terlalu banyak salah PIN.
- **Sinkronisasi Dua Arah Google Sheets (`services/google_sheets_sync.py`)**: hubungkan Google Sheets lewat `GOOGLE_SHEET_ID` dan `GOOGLE_SERVICE_ACCOUNT_JSON` agar seluruh data tersimpan permanen di **8 tab otomatis** (`Ringkasan`, `Kalender_Harian`, `Transaksi`, `Dompet_Akun`, `Pengaturan`, `Alokasi_Budget`, `Talangan_Split`, `Kekayaan_NetWorth`). Perubahan dikirim non-blocking di latar belakang (antrean debounce 1,5 detik + `batch_update` khusus tab yang berubah). Jika belum dipasang, aplikasi otomatis berjalan normal memakai SQLite lokal tanpa error.
- **Ekspor Excel 6 Sheet (`.xlsx`)**: unduh laporan rapi dengan format Rupiah (*Ringkasan Bulan*, *Rincian Harian*, *Pengeluaran*, *Pemasukan*, *Transfer*, dan *Saldo Dompet*) untuk bulan aktif atau semua bulan.

---

## 2. Pemisahan 2 Mode: Harian vs Kekayaan & Financial Checkup

Gunakan **Mode Switcher** di sidebar kiri (desktop) atau bar atas (HP) untuk berpindah cepat antara dua mode:

### Mode Harian (5 Menu Fokus)
1. **Dashboard**:
   - **Ringkasan & Grafik**: kartu utama **Sisa Jatah Hari Ini** (dengan label jelas **Rollover Kemarin**), **Catat Cepat 1 baris** (shortcut `/`), **Proyeksi Otomatis Bulan Ini** (jatah aman adaptif per sisa hari, burn rate harian, estimasi surplus atau tanggal habis), 6 kartu ringkasan budget, realisasi alokasi kategori, ringkasan saldo dompet, dan 3 grafik interaktif SVG.
   - **Budget Planner (Visual)**: tentukan target budget secara manual ATAU tarik persentase kombinasi dari saldo akun pakai slider live (memperlihatkan total budget terbentuk & sisa saldo aman per akun). Bagi porsi kategori lewat slider persentase live yang terhubung ke grafik donat SVG, konversi Rp/bulan & Rp/hari, dan 4 preset cepat (`50/30/20`, `Mode Hemat`, `Rekomendasi Riwayat`, `Bagi Rata`).
   - **Analitik & Reward**: 8 Indikator Kesehatan Budget, perkiraan akhir bulan, tabel rincian mingguan & harian, tombol Tutup/Buka Periode, evaluasi Reward, dan transfer ke Tabungan & Dompet Reward.
2. **Kalender**:
   - Grid bulanan interaktif (Senin sampai Minggu) dengan 5 status warna (`Hemat`, `Rp0`, `Mepet`, `Lewat`, `Nanti`) dan penanda reward `★`.
   - Di layar HP sempit (< 640px), sel tanggal tampil super rapi dan anti-kepotong (angka tanggal, titik warna status, dan nominal ringkas seperti `35rb`, `1,2jt`, `0`, atau `-`). Ketuk tanggal untuk membuka bottom sheet lega berisi jatah, terpakai, **Rollover Kemarin**, daftar transaksi, dan form tambah cepat.
3. **Transaksi**:
   - **Riwayat & Cepat**: Catat Cepat 1 baris (mendukung opsi langsung Talangan/Split Bill), pencarian, filter kategori/jenis, Edit/Hapus langsung dengan toast **Urungkan**.
   - **Talangan & Split**: pantau daftar **Belum Lunas** 2 arah (**Saya Talangin / Piutang** dan **Ditalangin Teman / Utang**), bantuan bagi rata otomatis (total dibagi jumlah orang) atau porsi pribadi manual, dan pelunasan **1 klik (Tandai Lunas)**.
   - **Catat Manual** (juga mendukung toggle Talangan / Split Bill) dan **Impor Mutasi CSV** 3 langkah (anti data ganda SHA-256).
4. **Dompet**:
   - Kartu akun berwarna per jenis (Bank, E-Wallet, Tunai, Tabungan, Dompet Reward) dengan Edit/Hapus langsung, plus tab **Pemasukan**, **Transfer Antar Akun** (+ biaya admin), dan **Cocokkan Saldo**.
5. **Pengaturan**:
   - **Visual Budget Planner**, status keamanan **Kunci PIN (`APP_PIN`)**, **Ekspor Excel 6 Sheet**, **Sinkronisasi Google Sheets 2 Arah (8 tab + Apps Script)**, tombol **Reset ke 0** & **Isi Data Contoh**, daftar periode tersimpan, kategori, dan pengaturan bawaan bulan baru.

### Mode Kekayaan & Financial Checkup (3 Sub-Halaman)
1. **Kekayaan Bersih (Net Worth)**: Aset Kas (otomatis menarik saldo Dompet + piutang talangan aktif), Aset Investasi (emas, saham, reksa dana, obligasi, crypto, deposito, dll.), dan Aset Tetap (kendaraan, laptop, properti, dll.), dikurangi Utang Jangka Pendek (termasuk utang talangan aktif) & Utang Jangka Panjang. Semua item manual bisa ditambah, diedit, dan dihapus.
2. **Progress Bulanan**: simpan snapshot Net Worth bulanan 1 klik (atau input riwayat manual) dan pantau grafik tren pertumbuhan SVG lengkap dengan selisih rupiah & `% growth` antar bulan.
3. **Financial Checkup (6 Rasio Otomatis)**: skor 0 sampai 100 dengan status warna (`Sehat` / `Waspada` / `Perlu Perbaikan`) untuk:
   1. Kecukupan Dana Darurat (target >= 6x pengeluaran bulanan)
   2. Arus Kas Bersih (target Positif)
   3. Rasio Cicilan vs Pendapatan (target < 30%)
   4. Rasio Investasi & Tabungan (target >= 10% sampai 20%+)
   5. Rasio Biaya Hidup (target < 60%)
   6. Rasio Solvabilitas Aset/Utang (target > 100%)
   - Dilengkapi panel **Sesuaikan Asumsi** agar pengguna bisa mengatur/override nominal Dana Darurat, Pendapatan Bulanan, Setoran Investasi/Tabungan, dan Biaya Hidup Bulanan jika dana jajan cair tercampur di dompet harian (bisa di-reset kembali ke otomatis 1 klik).

---

## 3. Struktur Repository

```text
personal-finance-automation/
├── Dockerfile                          # Container produksi non-root untuk Docker & Render.com
├── render.yaml                         # Blueprint deploy gratis di Render.com (/healthz + env Sheets & APP_PIN)
├── requirements.txt                    # Stack FastAPI + Uvicorn + OpenPyXL + gspread + google-auth
├── web/
│   ├── main.py                         # Entrypoint FastAPI, PinLockMiddleware, lifespan clean-0 & pull Sheets
│   ├── auth.py                         # Kunci PIN opsional berbasis APP_PIN + cookie HMAC HttpOnly
│   ├── deps.py                         # Dependency service, serializer, RLock SQLite, auto-push Sheets
│   ├── schemas.py                      # Skema request Pydantic
│   ├── excel_export.py                 # Generator workbook Excel (.xlsx) 6 sheet format Rupiah
│   ├── routers/                        # REST API: dashboard, planner, calendar, transactions, reimbursements, wallets, wealth, settings, sync
│   └── static/                         # SPA mobile-first: index.html, css/ (BI Light & TV Dark), js/
├── config/                             # Batas indikator, default budget, APP_PIN, deteksi DATABASE_URL
├── models/                             # Model domain & validator integer rupiah ketat
├── database/                           # SQLite WAL, migrasi 001-004, skema Postgres RLS, seed, bootstrap
├── repositories/                       # Kontrak repository + adapter SQLite & lazy PostgreSQL
├── services/                           # Rumus budget, proyeksi, wealth/checkup engine, parser, CSV, Google Sheets 8 tab
├── utils/                              # Utilitas murni kalender (termasuk format mobile), format rupiah & tanggal
├── tests/                              # Automated tests Pytest (backend + API + PIN + Sheets 8 tab + Excel)
└── docs/                               # PRD, Arsitektur, Rumus, Data Model, ADR, Rencana Uji
```

---

## 4. Cara Menjalankan Lokal & Pengujian

```bash
# 1. Siapkan virtual environment & pasang dependency
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. Jalankan aplikasi web FastAPI (mulai bersih dari 0 secara default)
uvicorn web.main:app --host 0.0.0.0 --port 8000 --reload

# Opsional: aktifkan layar kunci PIN saat lokal
APP_PIN=1234 uvicorn web.main:app --host 0.0.0.0 --port 8000

# Buka di browser: http://127.0.0.1:8000

# 3. Jalankan seluruh automated tests (memakai DB sementara terisolasi)
pytest -q
```

---

## 5. Sinkronisasi Google Sheets (8 Tab) & Deploy Gratis di Render.com

### Environment Variables di Render.com / Lokal (Semua Opsional)
- `GOOGLE_SHEET_ID`: ID spreadsheet atau URL lengkap Google Sheets (tanpa ini aplikasi berjalan normal di SQLite lokal).
- `GOOGLE_SERVICE_ACCOUNT_JSON`: isi penuh teks JSON Google Service Account (jangan di-commit ke git).
- `SYNC_SECRET`: token rahasia bebas untuk mengamankan webhook `POST /api/sync/sheets-webhook`.
- `APP_PIN`: kode PIN pribadi (misal 4 sampai 8 digit) untuk mengaktifkan layar kunci PIN otomatis.
- `DATABASE_URL`: opsional bila ingin memakai PostgreSQL / Supabase.

Saat server menyala dengan Google Sheets terhubung, aplikasi otomatis membuat **8 tab** jika belum ada (`Ringkasan`, `Kalender_Harian`, `Transaksi`, `Dompet_Akun`, `Pengaturan`, `Alokasi_Budget`, `Talangan_Split`, `Kekayaan_NetWorth`) dan menyinkronkan data dua arah.

---

## 6. Keamanan & Privasi

- File database lokal (`*.db`, `*.sqlite*`), file rahasia (`.env`), dan folder berkas keuangan (`imports/`, `exports/`, `receipts/`, `backups/`) diabaikan di `.gitignore`.
- Layar kunci PIN opsional (`APP_PIN`) melindungi seluruh endpoint `/api/*` dengan cookie `HttpOnly` bertanda tangan HMAC-SHA256 dan batas percobaan salah PIN, sambil tetap menjaga `/healthz` dan webhook sync tetap aktif.
- Operasi reset dilindungi oleh `is_safe_dummy_db_path()` dan `threading.RLock`.

---

## Dokumentasi Lainnya

- [Kebutuhan Produk (PRD)](docs/PRODUCT_REQUIREMENTS.md)
- [Arsitektur Sistem](docs/ARCHITECTURE.md)
- [Aturan & Rumus Budget dan Saldo](docs/BUDGET_RULES.md)
- [Data Model, Migrasi & Skema Postgres](docs/DATA_MODEL.md)
- [Catatan Keputusan Desain (ADR)](docs/DECISIONS.md)
- [Rencana & Daftar Pengujian](docs/TEST_PLAN.md)
- [Alur Kerja Perubahan Kode (Branch, PR, CI)](docs/ALUR_KERJA.md)