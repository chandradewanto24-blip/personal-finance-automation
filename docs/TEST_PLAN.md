# Rencana & Daftar Pengujian

## 1. Ringkasan Suite Otomatis

Seluruh pengujian otomatis berjumlah **276 tes `pytest`** yang tersebar di **39 file uji** pada folder `tests/`, ditambah pemeriksaan gaya dan impor mati menggunakan **`ruff check .`**. Seluruh tes memakai database sementara terisolasi (`tmp_path`) sehingga database lokal tidak pernah ikut tersentuh.

- **Playwright CI tidak diaktifkan** untuk proyek pribadi 1 pengguna agar alur CI tetap cepat, murah, dan deterministik.
- Sebagai gantinya, kontrak shell navigasi, palet warna ergonomis, teks bahasa manusia (anti-jargon), serta larangan tanda strip panjang (em-dash/en-dash) diuji langsung lewat `pytest`.

---

## 2. Daftar Cakupan Uji (39 File, 276 Tes)

| Kelompok | Cakupan Utama | File Uji |
|---|---|---|
| Golden Master Lintas Periode | Skenario akuntansi penuh 2 periode berantai (dompet, pemasukan, transfer berbiaya, Harian, Non-Harian, utang, cicilan, bunga otomatis) | `tests/test_golden_master_finance.py` |
| Analitik Statistika & Anti-Jargon | Median/IQR/pagar atas/fallback MAD, MA-7/EWMA, proyeksi, konsentrasi 80%, pola hari, tren 4 periode, kartu **Perlu Dicek** 1-klik, dan bebas jargon/em-dash | `tests/test_stats_engine_and_data_checks.py` |
| Periode Berantai & Kategori | Pembuatan periode lintas bulan (`start_new_period`), potong otomatis periode lama, anti-overlap, `effective_end_date`, dan fix kategori terhapus (`categories_seeded`) | `tests/test_chained_periods_and_category_fix.py`, `tests/test_period_end_cutoff.py` |
| Harian vs Non-Harian & UX Bersih | Pemisahan `budget_scope` (`daily`/`special`), Budget Khusus nominal Rp bebas, penghapusan elemen gimmick lama, bebas em/en-dash | `tests/test_budget_scope_and_clean_ux.py`, `tests/test_flexible_special_budget_and_category_delete.py`, `tests/test_final_debt_pocket_alloc.py` |
| Struktur Modular Service | Ukuran `budget_service.py` (< 400 baris), 7 mixin tanpa konflik nama method, re-export kompatibilitas, bebas em/en-dash | `tests/test_service_modular_structure.py` |
| Ergonomi UI & Shell | Top Pill Nav, Bottom Bar + FAB `+`, palet `#F5F6F4`/`#0F766E`/`#C2410C`/`#1C2120`/`#121514`, kontrak komponen Ringkasan/Transaksi/Kalender/Dompet/Pengaturan, nol Streamlit, Excel 6 sheet, bebas em/en-dash di API/UI/docs | `tests/test_ui_ergonomics_copy_and_shell.py`, `tests/test_ui_pages.py` |
| Ketahanan Google Sheets 2 Arah | Backup WAL & rollback otomatis saat pull gagal, hirarki lock bebas deadlock, blokir sync destruktif di produksi, 10 tab & webhook Apps Script | `tests/test_sheets_resilience.py`, `tests/test_google_sheets_sync.py`, `tests/test_pin_and_sheets_v2.py` |
| Keamanan Produksi & Hardening | `APP_ENV=production` (blokir reset/demo & Swagger), `APP_PIN` + `APP_SECRET_KEY` (cookie HMAC `HttpOnly`, throttle), security headers HTTP, streaming upload limit | `tests/test_security_hardening.py` |
| Dompet, Ledger & Automasi Rekening | CRUD akun, hitung ulang saldo tunggal, pemasukan tanpa ubah budget, transfer + biaya admin, cocokkan saldo (termasuk negatif), bunga harian/bulanan & biaya admin otomatis | `tests/test_ledger_accounting.py`, `tests/test_session1_foundation_automation.py`, `tests/test_session2_ux_budget_cashflow.py`, `tests/test_session3_analytics_keywords_cashpos.py`, `tests/test_locked_pocket_and_income_edit.py` |
| Utang/Piutang, Split Bill & Netting | Utang masuk dompet vs talangan teman, cicilan/pelunasan bertahap, Split Bill per item & rekonsiliasi invarians, profil kontak & impas/netting | `tests/test_person_ledger_and_netting.py`, `tests/test_split_bill_reconciliation_invariants.py`, `tests/test_reimbursements_split_bill.py`, `tests/test_precision_fintech_upgrade.py` |
| Desimal, Scan Struk & Kekayaan | Presisi 2 desimal/sen, parser screenshot/struk, Net Worth, mutasi aset, target finansial, snapshot bulanan, dan 6 rasio Financial Checkup | `tests/test_decimals_scanner_and_wealth_pro.py`, `tests/test_wealth_and_checkup.py` |
| Inti Budget, Rollover & Reward | Sisa kemarin/rollover, 3 pengaman rollover, mingguan/bulanan/forecast, batas KPI, kasus ekstrem bebas NaN/bagi nol, arus kas & kunci periode, reward & UAT 1-8 | `tests/test_daily_rollover.py`, `tests/test_rollover_guardrails.py`, `tests/test_weekly_monthly_forecast.py`, `tests/test_kpi_thresholds.py`, `tests/test_edge_cases_and_safety.py`, `tests/test_cash_outflow_and_period_closing.py`, `tests/test_reward_mechanism.py`, `tests/test_uat_scenarios.py` |
| Parser, CSV, Kalender, Planner & DB | Catat Cepat, impor CSV SHA-256, kalender & cold-boot bersih `Rp0`, Visual Budget Planner, CRUD & mode clean, database/service, serta kesiapan skema Postgres RLS & `.gitignore` | `tests/test_smart_parser_and_importer.py`, `tests/test_budget_calendar_and_cold_boot.py`, `tests/test_budget_planner_and_projection.py`, `tests/test_crud_and_clean_mode.py`, `tests/test_database_and_service.py`, `tests/test_cloud_readiness.py` |

---

## 3. Gerbang CI GitHub & Proteksi Branch `main`

Workflow [.github/workflows/tests.yml](../.github/workflows/tests.yml) berjalan otomatis pada `push` ke `main`, setiap `pull_request`, dan `workflow_dispatch` (Python `3.12`, `cancel-in-progress: true`):
1. **`pytest`**: memasang `requirements-dev.txt` lalu menjalankan `pytest -q` (wajib 276 lulus).
2. **`lint`**: memasang `requirements-dev.txt` lalu menjalankan `ruff check .` (wajib 0 error).

Proteksi branch `main` aktif di GitHub:
- **Required status checks**: `pytest` dan `lint` dengan `strict: true` (branch PR wajib sinkron dengan `main` terbaru).
- **Enforce admins**: berlaku untuk seluruh commit termasuk pemilik repositori.
- **Force push & penghapusan branch**: diblokir.

---

## 4. Perintah Cek Cepat

```bash
# 1. Lint seluruh codebase Python
ruff check .

# 2. Jalankan seluruh 276 tes otomatis
pytest -q

# 3. Jalankan server FastAPI lokal
uvicorn web.main:app --host 0.0.0.0 --port 8000

# 4. Cek health endpoint
curl http://127.0.0.1:8000/healthz
```
