# Catatan Keuangan

Aplikasi pencatatan keuangan pribadi berbasis **FastAPI**, antarmuka web responsif (HTML semantik, Vanilla CSS, dan Vanilla JS tanpa reload halaman serta tanpa CDN grafik), **SQLite WAL**, sinkronisasi dua arah **Google Sheets (10 tab)** dengan backup WAL, dan ekspor **Excel 6 sheet (`.xlsx`)**.

> **Mulai Bersih dari 0:** Saat pertama kali dijalankan dengan database baru, aplikasi langsung terbuka bersih (`Rp0`, `sandbox_mode = "clean"`) dan tetap kosong saat halaman di-refresh. Pada mode lokal/pengembangan, tersedia tombol **Isi Data Contoh** dan **Reset ke 0** di menu **Pengaturan**. Pada mode produksi (`APP_ENV=production`), endpoint reset dan demo dinonaktifkan otomatis.

---

## 1. Fitur Inti Versi Final

- **Periode Berantai Lintas Bulan**: rentang periode tidak harus tanggal 1 sampai akhir bulan (`effective_start_date` sampai `effective_end_date`). Tombol **+ Periode Baru** membuat periode berikutnya lintas bulan, memotong otomatis tanggal akhir periode lama yang masih terbuka, menghitung ulang jatah harian, dan menolak rentang yang bertumpuk.
- **Pembagian Harian vs Non-Harian**: setiap kategori memiliki `budget_scope` (`daily` untuk **Harian**, `special` untuk **Non-Harian**). Transaksi berkategori Harian juga bisa dikecualikan per transaksi lewat opsi *"Jangan potong jatah hari ini"* atau aksi 1-klik **Pindahkan ke Non-Harian**. Pada **Atur Budget**, kategori Harian memakai slider persentase (maksimal 100%) dan Non-Harian memakai nominal Rp bebas.
- **Analitik 4 Grafik Statistika (Bahasa Sehari-hari)**: **Laju Belanja Periode Ini**, **Pola Belanja Harian** (dengan garis arah kebiasaan dan penanda hari lonjakan), **Pengeluaran per Kategori & 5 Pengeluaran Terbesar**, serta **Pola Hari** dan **Tren Antar Periode**. Seluruh teks tampilan memakai bahasa manusia tanpa jargon teknis.
- **Kartu Perlu Dicek 1-Klik**: mendeteksi otomatis hingga 3 kartu teratas di Ringkasan (dari 4 jenis pemeriksaan: pengeluaran besar masuk Harian, indikasi catatan kembar, kategori Lainnya terlalu besar, dan dompet yang lebih dari 14 hari belum disamakan dengan bank).
- **Utang & Piutang / Split Bill 2 Arah**: memisahkan pencairan utang masuk dompet vs ditalangin teman, mendukung cicilan atau pelunasan bertahap, impas/netting per kontak, Split Bill per item, dan scan struk opsional via Gemini Vision.
- **Dompet & Samakan dengan Bank**: multi-akun (Bank, E-Wallet, Tunai, Tabungan, Dompet Reward), drawer mutasi ala m-Banking, pemasukan, transfer beserta biaya admin, rekonsiliasi saldo (termasuk saldo negatif), automasi bunga dan biaya admin rekening, serta tagihan rutin 1-klik.
- **Mode Kekayaan**: memantau **Kekayaan Bersih** (kas likuid, investasi, aset tetap, kewajiban), mutasi aset (top-up, tarik, revaluasi), target finansial dan setoran, **Arus Kas**, serta **Progress Bulanan** (snapshot bulanan dan dukungan 6 rasio Financial Checkup di engine).
- **UI Bento Ergonomis Desktop & Mobile**: navigasi atas **Top Pill Navigation** (`Ringkasan`, `Budget`, `Transaksi`, `Dompet`, `Kekayaan`) dan tata letak **Bento 3 kolom** di desktop, serta **Bottom Bar dengan tombol `+` di tengah** pada layar mobile. Palet ramah mata mode terang (`#F5F6F4`, `#0F766E`, `#C2410C`, `#1C2120`) dan gelap (`#121514`) mengacu pada [DESIGN.md](DESIGN.md).
- **Google Sheets 2 Arah (10 Tab) + Backup WAL**: sinkronisasi latar belakang non-blocking (debounce 1,5 detik), backup SQLite aman WAL sebelum pull, rollback otomatis bila pull gagal, dan hirarki lock ketat. Bila kredensial Google Sheets belum dipasang, aplikasi berjalan penuh memakai SQLite lokal.
- **Ekspor Excel 6 Sheet (`.xlsx`)**: unduh laporan berformat Rupiah (*Ringkasan Bulan*, *Rincian Harian*, *Pengeluaran*, *Pemasukan*, *Transfer*, dan *Saldo Dompet*).
- **Nominal Presisi 2 Desimal/Sen**: seluruh perhitungan memakai `Decimal` (mendukung hingga 2 angka sen; menolak `bool`, `NaN`, atau lebih dari 2 angka desimal).

---

## 2. Navigasi Utama

1. **Ringkasan**: sub-tab **Ringkasan** (Bento 3 kolom: *Boleh Belanja Hari Ini*, dompet mini, batas harian periode, 4 kartu metrik, grafik laju belanja ringkas, pengingat tagihan rutin, kartu **Perlu Dicek**, *Terpakai vs Rencana*, dan *Aktivitas Terakhir*) serta sub-tab **Analitik** (ringkasan proporsi Harian vs Non-Harian, 4 grafik statistika lengkap, 5 pengeluaran terbesar, dan **Kunci Periode**).
2. **Budget**: sub-tab **Kalender Harian** (grid bulanan dan rincian harian, termasuk penanda Non-Harian serta override jatah per tanggal) dan **Atur Budget** (slider % untuk Harian, nominal Rp bebas untuk Non-Harian, dan mode sumber saldo akun).
3. **Transaksi**: sub-tab **Riwayat** (filter dompet, kategori, jenis, pencarian, toggle bunga/biaya otomatis, Catat Cepat, input manual, impor mutasi CSV SHA-256), **Utang & Piutang**, dan **Split Bill**.
4. **Dompet**: sub-tab **Rekening** (kartu saldo, mutasi m-Banking, pemasukan, transfer, automasi bunga/biaya) dan **Samakan dengan Bank**.
5. **Kekayaan**: sub-tab **Kekayaan Bersih**, **Arus Kas**, dan **Progress Bulanan**.
6. **Pengaturan** (ikon roda gigi di kanan atas): sub-tab **Kategori** (Harian vs Non-Harian), **Tagihan Rutin**, dan **Sheets, PIN & Backup** (status Google Sheets, Apps Script, PIN, tema, ekspor Excel, serta reset/data contoh saat mode non-produksi).

---

## 3. Struktur Repository

```text
personal-finance-automation/
├── .github/workflows/tests.yml   # CI GitHub Actions (pytest & ruff)
├── DESIGN.md                     # Spesifikasi palet, tipografi, dial, & WCAG AA
├── Dockerfile                    # Container produksi non-root untuk Render
├── render.yaml                   # Blueprint deploy di Render (/healthz)
├── requirements.txt              # Dependency produksi
├── requirements-dev.txt          # Dependency produksi + pytest, ruff, pip-tools
├── config/                       # Konfigurasi env, threshold, dan default sistem
├── database/                     # Koneksi SQLite WAL, migrasi 001-012, seed, bootstrap, skema Postgres
├── models/                       # Model domain dan validator nominal presisi sen
├── repositories/                 # 17 kontrak repository + adapter SQLite & lazy PostgreSQL
├── services/
│   ├── budget_service.py         # Orkestrator utama (~208 baris)
│   ├── mixins/                   # 7 domain mixin (core, ledger, planner, debt_split, wealth, recurring, analytics)
│   ├── budget_engine.py          # Rumus deterministik budget harian, rollover, mingguan, bulanan, KPI
│   ├── stats_engine.py           # Mesin statistika deterministik bebas DB/HTTP
│   ├── google_sheets_sync.py     # Sinkronisasi 2 arah 10 tab + backup WAL & rollback
│   ├── reward_engine.py          # Evaluasi reward & pembagian sisa periode
│   ├── wealth_engine.py          # Kalkulasi Net Worth & 6 rasio Financial Checkup
│   ├── account_automation.py     # Hitungan bunga harian/bulanan & biaya admin rekening
│   ├── person_ledger.py          # Rekonsiliasi kontak & impas/netting
│   ├── smart_parser.py           # Parser kalimat Catat Cepat & tebak kategori
│   ├── statement_importer.py     # Impor mutasi CSV anti-duplikat SHA-256
│   └── receipt_scanner.py        # Scan struk / screenshot opsional (Gemini Vision)
├── web/
│   ├── main.py                   # Entrypoint FastAPI, SecurityHeadersMiddleware, PinLockMiddleware
│   ├── auth.py                   # Kunci PIN opsional + cookie HMAC HttpOnly + rate limit
│   ├── deps.py                   # Serializer, sanitasi teks, SANDBOX_LOCK, batas upload streaming
│   ├── schemas.py                # Skema request Pydantic
│   ├── excel_export.py           # Generator Excel (.xlsx) 6 sheet
│   ├── routers/                  # 12 router REST API
│   └── static/                   # SPA HTML, CSS (tokens/base/layout/components), JS (views & components)
├── utils/                        # Helper tanggal WIB, format Rupiah, kalender budget, pemilihan periode
├── tests/                        # 39 file uji, 276 tes pytest otomatis
└── docs/                         # PRD, Arsitektur, Aturan Budget, Data Model, ADR, Test Plan, Alur Kerja
```

---

## 4. Menjalankan Lokal & Pengujian

```bash
# 1. Buat virtual environment & pasang dependency pengembangan
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

# 2. Jalankan server FastAPI lokal (bersih dari Rp0 secara default)
uvicorn web.main:app --host 0.0.0.0 --port 8000 --reload

# Opsional: aktifkan kunci PIN saat lokal
APP_PIN=1234 uvicorn web.main:app --host 0.0.0.0 --port 8000

# Buka di browser: http://127.0.0.1:8000

# 3. Jalankan lint dan seluruh tes otomatis (DB sementara terisolasi)
ruff check .
pytest -q
```

---

## 5. Konfigurasi Produksi di Render

### 4 Environment Variable Produksi Utama
1. `APP_ENV=production`: menonaktifkan endpoint reset/demo, menutup dokumentasi API publik (`/docs`, `/redoc`, `/openapi.json`), dan memblokir sync destruktif (`reset_zero`, `load_demo`).
2. `PFA_DB_PATH=/app/data/finance.db`: lokasi file SQLite produksi (tanpa kata `dummy`/`test`, terpisah dari database simulasi lokal).
3. `APP_PIN`: mengaktifkan layar kunci PIN otomatis dan melindungi seluruh endpoint `/api/*` dengan cookie `HttpOnly` bertanda tangan HMAC-SHA256 (jeda otomatis setelah 5 kali salah dalam 5 menit).
4. `APP_SECRET_KEY`: kunci rahasia penandatangan cookie sesi PIN agar sesi tetap valid lintas restart server (`generateValue: true` di [render.yaml](render.yaml)).

### Environment Variable Opsional
- `GOOGLE_SHEET_ID`: ID atau URL lengkap spreadsheet Google Sheets untuk sinkronisasi 2 arah 10 tab.
- `GOOGLE_SERVICE_ACCOUNT_JSON`: teks penuh kredensial JSON Google Service Account (jangan di-commit ke git).
- `SYNC_SECRET`: token rahasia untuk webhook `POST /api/sync/sheets-webhook`.
- `GEMINI_API_KEY` dan `GEMINI_MODEL`: mengaktifkan fitur scan struk/screenshot opsional.
- `APP_TIMEZONE`: zona waktu aplikasi (default `Asia/Jakarta`).
- `DATABASE_URL`: opsional bila suatu saat ingin beralih ke PostgreSQL / Supabase (saat ini diparkir sebagai opsi pasca-pakai).

---

## 6. Keamanan & Privasi

- File database lokal (`*.db`, `*.db-wal`, `*.db-shm`, `*.sqlite*`), `.env`, dan folder berkas pribadi (`exports/`, `imports/`, `receipts/`, `backups/`) diabaikan di `.gitignore`.
- Seluruh respons menambahkan header keamanan `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, dan `Referrer-Policy: strict-origin-when-cross-origin`.
- Unggahan file dibaca secara streaming dengan batas keras 10 MB (gambar) dan 5 MB (CSV).
- Operasi reset ditolak otomatis pada mode produksi dan tetap dilindungi `is_safe_dummy_db_path()` serta `SQLITE_WRITE_LOCK`.

---

## Dokumentasi Terkait

- [Sistem Desain & Palet (DESIGN.md)](DESIGN.md)
- [Kebutuhan Produk (PRD)](docs/PRODUCT_REQUIREMENTS.md)
- [Arsitektur Sistem](docs/ARCHITECTURE.md)
- [Aturan & Rumus Budget dan Saldo](docs/BUDGET_RULES.md)
- [Data Model, Migrasi & Skema Cloud](docs/DATA_MODEL.md)
- [Catatan Keputusan Desain (ADR)](docs/DECISIONS.md)
- [Rencana & Daftar Pengujian](docs/TEST_PLAN.md)
- [Alur Kerja Perubahan Kode](docs/ALUR_KERJA.md)