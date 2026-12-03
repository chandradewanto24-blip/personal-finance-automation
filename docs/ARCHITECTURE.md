# Dokumen Arsitektur - Catatan Keuangan & Budget Harian

## 1. Prinsip Utama

Struktur kode dipisah tegas per lapisan agar cepat, mudah diuji, dan tidak terikat ke satu jenis database:
1. **Aturan hitung terpisah dari web framework**: seluruh rumus budget, rollover, saldo rekening, parser kalimat, dan impor CSV berada di `services/`, `models/`, dan `repositories/` sehingga bisa diuji langsung lewat Pytest tanpa menjalankan HTTP server.
2. **Backend REST API FastAPI + SPA Mobile-First**: `web/` menyajikan REST API JSON dan antarmuka HTML/CSS/JS murni tanpa reload halaman, tanpa CDN eksternal untuk grafik, dan siap di-container-kan.
3. **Dua pilihan database (SQLite lokal & PostgreSQL/Supabase cloud)**:
   - Tanpa `DATABASE_URL`: memakai `repositories/sqlite_repositories.py` tanpa butuh driver PostgreSQL, dengan `threading.RLock` untuk melindungi operasi reset/seed dan `--workers 1` di produksi.
   - Dengan `DATABASE_URL=postgresql://...`: `BudgetControlService.from_env()` otomatis memakai `repositories/postgres_repositories.py` (memuat `psycopg` atau `psycopg2` hanya saat dipakai).
4. **Satu sumber data & hitung ulang otomatis**:
   - Semua angka budget, rollover, dan indikator dihitung langsung dari `transactions`, `income_entries`, dan `budget_periods`.
   - `accounts.current_balance` selalu dihitung ulang dari `initial_balance + active_incomes - active_expenses - transfers_out + transfers_in + reconciliation_discrepancies`.

---

## 2. Diagram Arsitektur

```mermaid
flowchart TD
    UI["Frontend SPA Mobile-First (web/static/)<br/>HTML Semantik + Vanilla CSS (BI Light / TV Dark) + Vanilla JS + Grafik SVG"]
    API["FastAPI Application (web/main.py)<br/>REST Routers (dashboard, calendar, transactions, wallets, settings) + /healthz"]
    XLSX["Excel Exporter (web/excel_export.py)<br/>Workbook 6 Sheet (.xlsx) via openpyxl"]
    AUTO["Layanan Otomatisasi<br/>services/smart_parser.py, services/statement_importer.py"]
    SVC["Layanan Inti & Rumus<br/>services/budget_service.py, budget_engine.py, reward_engine.py"]
    MODEL["Model Data & Validator<br/>models/domain.py, models/validators.py"]
    IFACE["8 Kontrak Repository<br/>repositories/interfaces.py"]
    SQLITE["Backend SQLite (Lokal + RLock)<br/>repositories/sqlite_repositories.py, database/bootstrap.py"]
    PG["Backend PostgreSQL / Supabase (DATABASE_URL)<br/>repositories/postgres_repositories.py, database/postgres_schema.sql (RLS)"]

    UI --> API
    API --> SVC
    API --> AUTO
    API --> XLSX
    XLSX --> SVC
    AUTO --> SVC
    SVC --> MODEL
    SVC --> IFACE
    SQLITE -. "implements" .-> IFACE
    PG -. "implements (lazy driver)" .-> IFACE
```

---

## 3. Peran Modul Utama

| Modul | Peran |
|---|---|
| `web/main.py` & `web/deps.py` | Entrypoint FastAPI, lifespan `ensure_clean_database_ready()`, handler galat Bahasa Indonesia, sanitasi teks bebas tanda strip panjang, dan `RLock` untuk operasi sandbox. |
| `web/routers/` | 5 router REST JSON (`dashboard.py`, `calendar.py`, `transactions.py`, `wallets.py`, `settings.py`) plus endpoint `GET /healthz`. |
| `web/excel_export.py` | Generator workbook `.xlsx` 6 sheet (*Ringkasan Bulan*, *Rincian Harian*, *Pengeluaran*, *Pemasukan*, *Transfer*, *Saldo Dompet*) dengan format Rupiah untuk bulan aktif atau semua bulan. |
| `web/static/` | SPA responsif dengan tema bawaan Bank Indonesia Light + toggle TradingView Dark, grafik SVG interaktif crosshair, slide-over panel (desktop) / bottom sheet (HP), dan shortcut keyboard. |
| `utils/budget_calendar.py` | Helper murni kalender budget bulanan (Senin sampai Minggu), 5 klasifikasi status harian, dan ringkasan kepatuhan bulanan. |
| `database/bootstrap.py` | Menyiapkan SQLite bersih `Rp0` saat cold-boot aplikasi web (`ensure_clean_database_ready()`), plus `reset_to_clean_zero()` dan `load_demo_sandbox()`. |
| `services/` | Rumus deterministik budget harian, rollover guardrails, reward 80/10/10, smart quick-input parser, dan CSV batch importer SHA-256. |
| `repositories/` | 8 kontrak repository dengan implementasi SQLite dan lazy PostgreSQL/Supabase (RLS). |
