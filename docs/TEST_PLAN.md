# Rencana & Matriks Pengujian — Phase 1 + Phase 2 Personal Auto-Finance

## 1. Strategi Pengujian

Seluruh pengujian berjalan terisolasi menggunakan direktori sementara `tmp_path` dari Pytest sehingga tidak pernah memodifikasi database lokal development:
1. **Unit Tests (Pure Engines & Parsers)**: `services/budget_engine.py`, `services/reward_engine.py`, `services/smart_parser.py`, `models/validators.py`, `utils/formatting.py`.
2. **Integration & Accounting Tests (SQLite + Service)**: migrasi `001`–`003` (idempotency + upgrade DB v001 & v002), cash outflow, period closing/reopening, multi-account ledger, income, transfer + admin fee, rekonsiliasi saldo, penyaluran reward & tabungan, serta CSV batch importer (dry-run, commit, deduplikasi, closed-period lock).
3. **Cloud Readiness & Privacy Hygiene Tests**: deteksi `DATABASE_URL`, lazy wiring `Postgres*` adapter, verifikasi 8 tabel + `BIGINT` + RLS di `database/postgres_schema.sql`, serta pengecekan `.gitignore`.
4. **UI Smoke, Kalender Budget & Cold-Boot Tests**: `streamlit.testing.v1.AppTest` untuk seluruh **5 workspace fokus** di `pages/` + `app.py`, auto-seed cold-boot pada DB kosong, Kalender Budget Interaktif & drill-down tanggal, penyaluran reward M-1, dan pratinjau Smart Quick-Input.

---

## 2. Matriks Cakupan Pengujian

| Kelompok | Cakupan Utama | File Uji |
|---|---|---|
| Daily Rollover (Phase 1) | Rollover positif/negatif, guardrail bulanan, pemisahan reward | `tests/test_daily_rollover.py` |
| Rollover Guardrails (Phase 2) | `rollover_release_percentage` (50%), `max_daily_rollover_cap` (Rp150k), `protected_savings_buffer`, kombinasi guardrail, defisit tetap 100%, persistensi & validasi | `tests/test_rollover_guardrails.py` |
| Weekly, Monthly & Forecast | Senin–Minggu, *partial week*, Saldo Rollover Akhir Minggu non-penjumlahan, 28/29/30/31 hari | `tests/test_weekly_monthly_forecast.py` |
| KPI Thresholds & Edge Cases | Seluruh boundary Pacing Index & Adherence, 8 KPI, nol NaN/Inf/division-by-zero | `tests/test_kpi_thresholds.py`, `tests/test_edge_cases_and_safety.py` |
| Cash Outflow & Period Closing | Core vs reward vs total outflow, tutup/buka periode, kunci mutasi, upgrade v001→v003 | `tests/test_cash_outflow_and_period_closing.py` |
| Reward Mechanism & UAT 1–8 | Integer rounding `amount * pct // 100`, cap Rp100k, semua syarat lock/unlock, UAT 1–8 | `tests/test_reward_mechanism.py`, `tests/test_uat_scenarios.py` |
| Full Personal Ledger (Phase 2) | Multi-account CRUD, lifecycle saldo expense/edit/delete/restore, income tanpa ubah budget, transfer + admin fee tanpa double-count, rekonsiliasi berlapis, penyaluran reward & tabungan + cegah dobel, migrasi `003` & upgrade v002 | `tests/test_ledger_accounting.py` |
| Smart Parser & CSV Auto-Import | Shorthand nominal Indonesia, 4 contoh kalimat Quick-Input, auto-categorization, CSV Debit/Kredit & Amount+Tipe (`;` & `,`), dry-run preview, commit, deduplikasi `idempotency_hash`, tolak periode tertutup | `tests/test_smart_parser_and_importer.py` |
| Cloud Readiness & Privasi | `DATABASE_URL` vs SQLite default, lazy Postgres repositories, 8 tabel + RLS di `postgres_schema.sql`, `.gitignore` hygiene | `tests/test_cloud_readiness.py` |
| Kalender Budget & Cold-Boot | Klasifikasi 5 status harian, statistik bulanan, grid Sen–Min 28/29/30/31 hari, HTML CommonMark safety, cold-boot auto-seed idempotent, pemilihan periode `open` terbaru | `tests/test_budget_calendar_and_cold_boot.py` |
| Database, Seed & UI Smoke | Idempotency DB, dummy seed 4 periode + 6 akun, reset guardrail, AppTest 5 workspace + `app.py` + cold-boot + kalender drill-down + interaktif | `tests/test_database_and_service.py`, `tests/test_ui_pages.py` |

---

## 3. Perintah Verifikasi Quality Gates

```bash
# 1. Uji idempotency migrasi 001-003
python3 -m database.cli init
python3 -m database.cli init

# 2. Reset & cek status dummy DB Phase 2
python3 -m database.cli reset
python3 -m database.cli status

# 3. Jalankan seluruh automated tests
pytest -v
```
