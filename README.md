# Catatan Keuangan - Budget Harian, Rekening & Ekspor Excel

Aplikasi pencatatan keuangan pribadi berbasis **FastAPI**, tampilan web responsif **mobile-first** (HTML semantik, Vanilla CSS, dan Vanilla JS tanpa reload halaman), serta database **SQLite / PostgreSQL (Supabase)**. Desainnya menggabungkan kejelasan angka ala **Bank Indonesia** (tema terang default) dengan interaksi instan ala **TradingView** (termasuk mode gelap, panel geser, grafik crosshair, dan shortcut keyboard).

> **Mulai Bersih dari 0:** Saat pertama kali dijalankan dengan database baru, aplikasi langsung terbuka dalam kondisi bersih (`Rp0`, `sandbox_mode = "clean"`) dan tetap kosong saat halaman di-refresh. Kalau ingin mencoba simulasi lengkap 4 bulan, tinggal klik **Isi Data Contoh** di sidebar atau menu **Pengaturan**.

---

## 1. Tujuan & Aturan Inti

Semua aturan hitung keuangan di `services/`, `models/`, dan `repositories/` dijaga konsisten:
- **Rupiah bulat tanpa koma**: seluruh nominal uang memakai integer (`int` / `BIGINT`, menolak `float`).
- **Pemisahan arus kas**: pengeluaran budget (`core_budget_expense`), pengeluaran reward (`reward_expense`), dan total uang keluar (`total_cash_outflow = core_budget_expense + reward_expense`) selalu dipisah jelas.
- **Kontrol Sisa Kemarin (Rollover Guardrails)**: atur batas tambahan harian lewat `rollover_release_percentage`, `max_daily_rollover_cap`, dan `protected_savings_buffer`. Sisa hemat bisa dibatasi, sedangkan minus tetap dihitung penuh 100%.
- **Tutup Periode & Reward**: bulan yang sudah selesai bisa ditutup dengan konfirmasi manual untuk membuka evaluasi reward (pembagian 80/10/10 dengan batas Rp100.000) lalu dipindahkan ke Tabungan & Dompet Reward. Periode tertutup terkunci sampai dibuka kembali.
- **Multi-Akun & Ledger**: pantau saldo Bank, E-Wallet, Kas Tunai, Tabungan, dan Dompet Reward, lengkap dengan pemasukan, transfer + biaya admin, dan pencocokan saldo asli.
- **Sinkronisasi Dua Arah Google Sheets (`services/google_sheets_sync.py`)**: hubungkan Google Sheets lewat `GOOGLE_SHEET_ID` dan `GOOGLE_SERVICE_ACCOUNT_JSON` agar seluruh data tersimpan permanen di 5 tab otomatis (`Ringkasan`, `Kalender_Harian`, `Transaksi`, `Dompet_Akun`, `Pengaturan`). Setiap aksi tulis di web dikirim secara non-blocking di latar belakang (antrean debounce 1,5 detik + `batch_update` khusus tab yang berubah) dengan indikator halus `Menyimpan ke Sheets...`, lengkap dengan webhook `POST /api/sync/sheets-webhook` untuk update real-time dari Google Sheets. Jika belum dipasang, aplikasi otomatis berjalan normal memakai SQLite lokal tanpa error.
- **Ekspor Excel 6 Sheet (`.xlsx`)**: unduh laporan rapi dengan format Rupiah (*Ringkasan Bulan*, *Rincian Harian*, *Pengeluaran*, *Pemasukan*, *Transfer*, dan *Saldo Dompet*) untuk bulan aktif atau semua bulan.

---

## 2. 5 Menu Utama & Pengalaman Pakai

Navigasi disusun jadi **5 menu fokus** (sidebar kiri di desktop dengan shortcut `1` sampai `5`, dan navigasi bawah 5 menu di HP):

1. **Dashboard**:
   - Tab **Ringkasan & Grafik**: kartu utama **Sisa Jatah Hari Ini**, panduan 3 langkah saat masih kosong `0`, **Catat Cepat 1 baris** (shortcut `/`), 6 kartu ringkasan budget, ringkasan saldo dompet, dan 3 grafik interaktif SVG tanpa CDN eksternal (Tren Harian vs Jatah dengan crosshair hover, Mingguan Senin sampai Minggu, dan Pengeluaran per Kategori).
   - Tab **Analitik & Reward**: 8 Indikator Kesehatan Budget, perkiraan akhir bulan, tabel rincian mingguan & harian, tombol Tutup/Buka Periode, evaluasi syarat Reward, dan tombol pindahkan dana ke Tabungan & Dompet Reward.
2. **Kalender**:
   - Grid bulanan interaktif (Senin sampai Minggu) dengan 5 status warna (`Hemat`, `Rp0`, `Mepet`, `Lewat`, `Nanti`) dan penanda reward `★`.
   - Klik tanggal mana saja untuk membuka **panel samping geser** (desktop) atau **bottom sheet** (HP) berisi ringkasan hari itu, daftar transaksi dengan tombol Edit/Hapus langsung, dan form tambah cepat di tanggal terpilih.
3. **Transaksi**:
   - **Catat Cepat 1 baris** (contoh: `"makan siang 35rb bca"`, `"kopi 45k reward"`, `"gaji 8.5jt mandiri"`, `"tf bca ke gopay 200rb admin 2500"`).
   - **Catat Manual** dan **Impor Mutasi CSV** 3 langkah (unggah / pakai contoh, pemetaan kolom & pratinjau, simpan dengan cegah ganda SHA-256).
   - **Riwayat Transaksi** dengan pencarian, filter kategori/jenis, tombol **Edit** langsung (panel samping / bottom sheet), **Hapus** dengan toast **Urungkan**, dan **Pulihkan**.
4. **Dompet**:
   - 4 kartu saldo utama (*Total Kekayaan Bersih*, *Dana Cair*, *Saldo Tabungan*, *Dompet Reward*).
   - Kartu akun berwarna per jenis dengan tombol **Edit** dan **Hapus** langsung di tiap kartu, plus tab **Pemasukan**, **Transfer Antar Akun** (+ biaya admin), dan **Cocokkan Saldo**.
5. **Pengaturan**:
   - **Sinkronisasi Google Sheets 2 Arah**: indikator status koneksi (`Google Sheets Terhubung` atau `SQLite Lokal`), tombol **Sinkronkan Sekarang**, serta kode **Google Apps Script (`onEditSync`)** lengkap dengan tombol **Salin Script**.
   - **Ekspor Excel (`.xlsx`)** 6 sheet (pilih *Bulan Aktif* atau *Semua Bulan*).
   - **Reset ke 0** (permanen tetap kosong saat refresh) dan **Isi Data Contoh** (4 bulan simulasi).
   - Kelola **Target Budget Bulanan** (+ kontrol rollover, edit/hapus periode tersimpan), **Kategori Pengeluaran** (tambah/edit/hapus), dan **Pengaturan Bawaan Bulan Baru**.

---

## 3. Struktur Repository

```text
personal-finance-automation/
├── Dockerfile                          # Container produksi non-root untuk Docker & Render.com
├── render.yaml                         # Blueprint deploy gratis di Render.com (/healthz + env Sheets)
├── requirements.txt                    # Stack FastAPI + Uvicorn + OpenPyXL + gspread + google-auth
├── web/
│   ├── main.py                         # Entrypoint FastAPI, lifespan clean-0 & pull Sheets, /healthz
│   ├── deps.py                         # Dependency service, RLock SQLite, auto-push Sheets, sanitasi
│   ├── schemas.py                      # Skema request Pydantic
│   ├── excel_export.py                 # Generator workbook Excel (.xlsx) 6 sheet format Rupiah
│   ├── routers/                        # REST API: dashboard, calendar, transactions, wallets, settings, sync
│   └── static/                         # SPA mobile-first: index.html, css/ (BI Light & TV Dark), js/
├── config/                             # Batas indikator, default budget, deteksi DATABASE_URL
├── models/                             # Model domain & validator integer rupiah ketat
├── database/                           # SQLite WAL, migrasi 001-003, skema Postgres RLS, seed, bootstrap
├── repositories/                       # 8 kontrak repository + adapter SQLite & lazy PostgreSQL
├── services/                           # Rumus budget, rollover, reward, parser, CSV importer, Google Sheets sync
├── utils/                              # Utilitas murni kalender, pemilih periode, format rupiah & tanggal
├── tests/                              # Automated tests Pytest (backend + FastAPI + Sheets sync + Excel)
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

# Buka di browser: http://127.0.0.1:8000

# 3. Jalankan seluruh automated tests (memakai DB sementara terisolasi)
pytest -q
```

### Opsional: CLI Database Lokal
```bash
python3 -m database.cli init     # Buat/perbarui skema SQLite
python3 -m database.cli reset    # Isi data contoh 4 bulan (opsional)
python3 -m database.cli status   # Cek jumlah baris DB lokal
```

---

## 5. Sinkronisasi Dua Arah Google Sheets & Deploy Gratis di Render.com

### Menghubungkan Google Sheets (Penyimpanan Permanen 2 Arah)
Jika `GOOGLE_SHEET_ID` belum diatur, aplikasi otomatis memakai **SQLite Lokal** tanpa error. Untuk mengaktifkan Google Sheets sebagai penyimpanan permanen sekaligus spreadsheet real-time:

1. Buat Service Account di Google Cloud Console (aktifkan **Google Sheets API** dan **Google Drive API**), lalu unduh key JSON-nya.
2. Buat Google Spreadsheet baru, lalu bagikan akses **Editor** ke alamat `client_email` milik Service Account tersebut.
3. Pasang 3 environment variable di Render.com atau terminal lokal (jangan pernah di-commit ke git):
   - `GOOGLE_SHEET_ID`: bisa berupa ID spreadsheet maupun URL lengkap Google Sheets.
   - `GOOGLE_SERVICE_ACCOUNT_JSON`: isi penuh teks JSON Service Account.
   - `SYNC_SECRET`: token rahasia bebas untuk mengamankan endpoint webhook `POST /api/sync/sheets-webhook`.
4. Saat server menyala, aplikasi otomatis membuat **5 tab** jika belum ada (`Ringkasan`, `Kalender_Harian`, `Transaksi`, `Dompet_Akun`, `Pengaturan`) dan memuat data terbaru dari Sheets.
5. Untuk sinkronisasi real-time dari Google Sheets ke Web saat kamu mengedit langsung di spreadsheet, buka menu **Pengaturan**, klik **Salin Script**, tempel di **Extensions -> Apps Script** pada Google Sheets, lalu buat Trigger **On edit** untuk fungsi `onEditSync`.

### Jalankan dengan Docker
```bash
docker build -t catatan-keuangan .
docker run --rm -p 8000:8000 catatan-keuangan
# Cek kesehatan server: curl http://127.0.0.1:8000/healthz
```

### Deploy di Render.com (Blueprint)
1. Hubungkan repository ini di dashboard **Render.com** -> **New Blueprint** (otomatis membaca `render.yaml` dengan `plan: free` dan `healthCheckPath: /healthz`).
2. Tanpa environment variable tambahan, aplikasi langsung jalan memakai SQLite lokal dalam mode bersih `Rp0`.
3. Untuk penyimpanan permanen saat instance paket gratis tidur (idle 15 menit) atau redeploy, isi `GOOGLE_SHEET_ID`, `GOOGLE_SERVICE_ACCOUNT_JSON`, dan `SYNC_SECRET` di menu Environment Render (atau isi `DATABASE_URL` untuk PostgreSQL/Supabase).

---

## 6. Keamanan & Privasi

- File database lokal (`*.db`, `*.sqlite*`), file rahasia (`.env`, `.streamlit/secrets.toml`), dan folder berkas keuangan (`imports/`, `exports/`, `receipts/`, `backups/`) diabaikan di `.gitignore`.
- Operasi reset dilindungi oleh `is_safe_dummy_db_path()` dan `threading.RLock`.
- Tag backup git `backup-streamlit` menyimpan versi Streamlit lama sebelum rombak total ke FastAPI.

---

## Dokumentasi Lainnya

- [Kebutuhan Produk (PRD)](docs/PRODUCT_REQUIREMENTS.md)
- [Arsitektur Sistem](docs/ARCHITECTURE.md)
- [Aturan & Rumus Budget dan Saldo](docs/BUDGET_RULES.md)
- [Data Model, Migrasi & Skema Postgres](docs/DATA_MODEL.md)
- [Catatan Keputusan Desain (ADR)](docs/DECISIONS.md)
- [Rencana & Daftar Pengujian](docs/TEST_PLAN.md)