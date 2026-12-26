# Dokumen Arsitektur - Catatan Keuangan

## 1. Prinsip Arsitektur

1. **Aturan bisnis terpisah dari web framework**: seluruh kalkulasi budget, periode berantai, saldo akun, statistika, parser, dan impor CSV berada di `services/`, `models/`, `utils/`, dan `repositories/` sehingga bisa diuji langsung lewat `pytest` tanpa server HTTP.
2. **Orkestrator tipis + 7 domain mixin**: `services/budget_service.py` (~208 baris) hanya menyatukan dependency dan factory (`from_sqlite`, `from_database_url`, `from_env`), sementara implementasi domain dipisah rapi ke 7 mixin di `services/mixins/`.
3. **17 kontrak repository**: seluruh akses data melewati interface di `repositories/interfaces.py`. Backend bawaan adalah **SQLite WAL** (`repositories/sqlite_repositories.py`), sedangkan PostgreSQL/Supabase (`repositories/postgres_repositories.py`) dimuat secara lazy hanya bila `DATABASE_URL` diatur.
4. **Satu sumber data & hitung ulang deterministik**: saldo setiap rekening (`accounts.current_balance`) selalu dihitung ulang dari rumus tunggal pada transaksi, pemasukan, transfer, rekonsiliasi, automasi rekening, utang/piutang, mutasi aset, dan setoran target.
5. **Sinkronisasi aman non-blocking**: Google Sheets 2 arah (10 tab) berjalan via antrean debounce latar belakang dengan backup SQLite WAL, rollback otomatis, dan hirarki lock ketat.

---

## 2. Diagram Arsitektur

```mermaid
flowchart TD
    UI["Frontend SPA (web/static)<br/>HTML Semantik, Vanilla CSS, Vanilla JS, Grafik SVG"]
    API["FastAPI App (web/main.py)<br/>SecurityHeaders, PinLock, 12 Router REST, /healthz"]
    XLSX["Excel Exporter (web/excel_export.py)<br/>Workbook 6 Sheet (.xlsx)"]
    SYNC["Google Sheets Sync (services/google_sheets_sync.py)<br/>2 Arah 10 Tab, Backup WAL, Rollback"]
    SVC["BudgetControlService (services/budget_service.py)<br/>7 Domain Mixin (services/mixins)"]
    ENG["Mesin Murni<br/>budget_engine, stats_engine, reward_engine, wealth_engine"]
    HELP["Layanan Pendukung<br/>account_automation, person_ledger, smart_parser, csv, scanner"]
    MODEL["Model & Validator (models/)<br/>Presisi 2 Desimal/Sen"]
    IFACE["17 Kontrak Repository (repositories/interfaces.py)"]
    SQLITE["SQLite WAL (Default)<br/>database/migrations.py (001-012)"]
    PG["PostgreSQL / Supabase (Opsional)<br/>lazy driver via DATABASE_URL"]

    UI --> API
    API --> SVC
    API --> XLSX
    API --> SYNC
    API --> HELP
    XLSX --> SVC
    SYNC --> SVC
    SVC --> ENG
    SVC --> HELP
    SVC --> MODEL
    SVC --> IFACE
    SQLITE -. "implements" .-> IFACE
    PG -. "implements" .-> IFACE
```

---

## 3. Orkestrator & 7 Mixin (`services/budget_service.py` + `services/mixins/`)

File [services/budget_service.py](../services/budget_service.py) berukuran ~208 baris dan mewarisi 7 mixin domain (ditambah `_shared.py` untuk sentinel `_KEEP_EXISTING`):

| Modul | Kelas Mixin | Tanggung Jawab Utama |
|---|---|---|
| `services/mixins/core_mixin.py` | `BudgetCoreMixin` | Periode berantai (`start_new_period`, `save_budget_period`, anti-overlap), kunci/buka periode, kategori dan `budget_scope`, kamus keyword, serta `locked_pockets` (kompatibilitas data lama). |
| `services/mixins/ledger_mixin.py` | `TransactionLedgerMixin` | Pengeluaran, pemasukan, transfer + biaya admin, `mark_transaction_non_daily`, rekonsiliasi saldo, automasi bunga/biaya admin rekening, dan mutasi akun ala m-Banking. |
| `services/mixins/planner_mixin.py` | `PlannerDashboardMixin` | Visual Budget Planner (slider % Harian vs nominal Rp bebas Non-Harian), override jatah harian per tanggal, dan snapshot Ringkasan. |
| `services/mixins/debt_split_mixin.py` | `DebtSplitMixin` | Utang & Piutang 2 arah (pencairan masuk dompet vs talangan), cicilan/pelunasan bertahap, Split Bill per item, profil kontak, dan impas/netting. |
| `services/mixins/wealth_mixin.py` | `WealthMixin` | Aset likuid/investasi/tetap, mutasi aset (`topup`/`withdraw`/`revalue`), kewajiban, target finansial dan setoran, snapshot Net Worth, serta Financial Checkup 6 rasio. |
| `services/mixins/recurring_mixin.py` | `RecurringMixin` | Template tagihan/pemasukan rutin, pengingat jatuh tempo, dan aksi 1-klik catat atau lewati. |
| `services/mixins/analytics_mixin.py` | `AnalyticsMixin` | Drill-down kategori, perbandingan MoM, orkestrasi `get_rich_analytics`, dan `get_data_check_hints` (kartu **Perlu Dicek** 1-klik). |

---

## 4. Mesin Murni & Layanan Pendukung (`services/`)

- **`services/stats_engine.py`**: mesin statistika deterministik bebas database dan HTTP. Menghitung statistik harian tahan lonjakan (median, kuartil, pagar atas, fallback MAD), deret kumulatif harian beserta MA-7 dan EWMA (`alpha = 0.3`), perkiraan akhir periode, peta kategori Harian vs Non-Harian, konsentrasi 80%, 5 pengeluaran terbesar, pola hari Senin-Minggu, dan tren hingga 4 periode terakhir.
- **`services/budget_engine.py`**: mesin deterministik untuk jatah harian, sisa kemarin (rollover) dan guardrails, agregasi mingguan/bulanan, indikator kinerja, dan proyeksi.
- **Layanan pendukung lain**: `reward_engine.py`, `wealth_engine.py`, `account_automation.py`, `person_ledger.py`, `smart_parser.py`, `statement_importer.py`, dan `receipt_scanner.py`.

---

## 5. Ketahanan Google Sheets Sync (`services/google_sheets_sync.py`)

- **10 Tab Otomatis**: `Ringkasan`, `Kalender_Harian`, `Transaksi`, `Dompet_Akun`, `Pengaturan`, `Alokasi_Budget`, `Pos_Terkunci`, `Utang_Piutang`, `Split_Bill`, dan `Kekayaan_NetWorth`.
- **Debounce Non-Blocking**: perubahan data menjadwalkan push latar belakang dengan jendela debounce 1,5 detik dan `batch_update` hanya untuk tab yang berubah.
- **Backup WAL & Rollback Otomatis**: sebelum membersihkan tabel saat proses pull dari Sheets, sistem membuat snapshot SQLite sementara memakai `sqlite3.Connection.backup()` (aman terhadap mode WAL). Jika terjadi kegagalan di tengah pull setelah tabel dibersihkan, database langsung dikembalikan dari snapshot backup tersebut.
- **Hirarki Lock Ketat**: untuk mencegah deadlock antara endpoint web dan sinkronisasi latar belakang, seluruh penguncian mengikuti urutan:
  `SHEETS_SYNC_LOCK -> SQLITE_WRITE_LOCK (SANDBOX_LOCK) -> _QUEUE_LOCK`.
- **Pengaman Produksi**: saat `APP_ENV=production`, reason sync destruktif (`reset_zero`, `load_demo`) ditolak otomatis.

---

## 6. Lapisan Web (`web/`) & Frontend SPA (`web/static/`)

### Backend (`web/`)
- **`web/main.py`**: factory `create_app()`, `SecurityHeadersMiddleware`, `PinLockMiddleware`, lifespan (migrasi bersih, automasi bunga/biaya saat startup, flush antrean Sheets saat shutdown), dan penutupan Swagger pada mode produksi.
- **`web/auth.py`**: autentikasi PIN opsional (`APP_PIN`), cookie `HttpOnly` HMAC-SHA256 berbasis `APP_SECRET_KEY`, dan throttle 5 percobaan gagal per 5 menit.
- **`web/deps.py`**: pembungkus lock tulis otomatis `wrap_router_write_routes()`, serialisasi, sanitasi bahasa bebas strip panjang, dan pembacaan upload streaming `read_upload_file_limited()` (10 MB gambar, 5 MB CSV).
- **`web/excel_export.py`**: generator workbook Excel `.xlsx` 6 sheet.
- **12 Router (`web/routers/`)**: `dashboard.py`, `calendar.py`, `transactions.py`, `wallets.py`, `locked_pockets.py` (dipertahankan untuk kompatibilitas data lama), `settings.py`, `planner.py`, `recurring.py`, `reimbursements.py`, `split_bills.py`, `wealth.py`, dan `sync.py`.

### Frontend SPA (`web/static/`, sesuai `DESIGN.md`)
- **`index.html`**: shell responsif dengan Top Pill Navigation di desktop (`>= 1024px`) dan Bottom Bar dengan tombol `+` di tengah di mobile (`<= 1023px`), drawer geser/bottom sheet, modal konfirmasi, layar kunci PIN, indikator sync, dan toast.
- **`css/`**: `tokens.css` (palet ramah mata `#F5F6F4`, `#0F766E`, `#C2410C`, `#1C2120`, gelap `#121514`), `base.css`, `layout.css`, dan `components.css`.
- **`js/`**: `app.js`, `api.js`, `charts.js` (grafik SVG tanpa CDN), dan `utils.js`.
- **`js/views/` (7 modul)**: `dashboard.js`, `budget.js`, `calendar.js`, `transactions.js`, `wallets.js`, `wealth.js`, dan `settings.js`.
- **`js/components/` (9 komponen aktif)**: `accountMutationsDrawer.js`, `budgetPlanner.js`, `categoryDrawer.js`, `debtLedger.js`, `editors.js`, `pinLock.js`, `quickAddModal.js`, `quickInput.js`, dan `recurringSection.js`.
  *(2 file mati lama `cashLayersCard.js` dan `lockedPocketsPanel.js` telah dihapus pada cleanup akhir.)*
