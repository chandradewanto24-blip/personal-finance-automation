# Rencana & Daftar Pengujian

## 1. Cara Pengujian Dijalankan

Semua automated tests berjalan di folder sementara (`tmp_path` milik Pytest), jadi database lokal tidak pernah ikut berubah:
1. **Unit Tests (Rumus & Parser)**: `services/budget_engine.py`, `services/reward_engine.py`, `services/smart_parser.py`, `models/validators.py`, `utils/formatting.py`.
2. **Integration Tests (SQLite + Service)**: migrasi `001` sampai `003` (aman diulang dan upgrade dari v001/v002), arus kas, tutup/buka periode, banyak akun, pemasukan, transfer + biaya admin, cocokkan saldo, pindah dana reward & tabungan, CRUD ubah/hapus penuh, dan impor CSV (pratinjau, simpan, cegah data ganda, kunci bulan tertutup).
3. **Cloud & Privasi Tests**: deteksi `DATABASE_URL`, lazy wiring adapter Postgres, cek 8 tabel + `BIGINT` + RLS di `database/postgres_schema.sql`, serta aturan `.gitignore`.
4. **UI Tests (AppTest & Copy Hygiene)**: `streamlit.testing.v1.AppTest` untuk semua 5 halaman di `pages/` dan `app.py`, auto-seed saat DB baru, mode **Mulai dari 0** permanen + panduan 3 langkah, kalender budget + panel detail tanggal, pindah dana reward M-1, pratinjau Catat Cepat, cek bebas circular import, serta cek bebas tanda strip panjang dan istilah kaku.

---

## 2. Daftar Cakupan Uji

| Kelompok | Hal yang Diuji | File Uji |
|---|---|---|
| Rollover Harian | Sisa lebih, minus, batas bulanan, pemisahan reward | `tests/test_daily_rollover.py` |
| Batas Tambahan Harian | `rollover_release_percentage` (50%), `max_daily_rollover_cap` (Rp150rb), `protected_savings_buffer`, gabungan aturan, minus tetap 100%, simpan & validasi | `tests/test_rollover_guardrails.py` |
| Mingguan, Bulanan & Perkiraan | Senin sampai Minggu, minggu parsial, Sisa Akhir Minggu non-penjumlahan, bulan 28/29/30/31 hari | `tests/test_weekly_monthly_forecast.py` |
| Batas Indikator & Kasus Khusus | Semua batas Laju Belanja & Konsistensi, 8 indikator, bebas NaN/Inf/bagi nol | `tests/test_kpi_thresholds.py`, `tests/test_edge_cases_and_safety.py` |
| Arus Kas & Tutup Periode | Budget vs reward vs total pengeluaran, tutup/buka bulan, kunci perubahan, upgrade v001 ke v003 | `tests/test_cash_outflow_and_period_closing.py` |
| Reward & Skenario UAT 1-8 | Pembulatan `amount * pct // 100`, batas Rp100rb, semua syarat buka/kunci reward, skenario UAT 1 sampai 8 | `tests/test_reward_mechanism.py`, `tests/test_uat_scenarios.py` |
| Dompet & Saldo Rekening | CRUD akun, ubah/hapus kategori & periode, hitung ulang saldo saat tambah/ubah/hapus/pulihkan, pemasukan tanpa ubah budget, transfer + biaya admin, cocokkan saldo, pindah dana reward & tabungan, migrasi `003` | `tests/test_ledger_accounting.py` |
| Catat Cepat & Impor CSV | Singkatan nominal (rb/k/jt), 4 contoh kalimat, tebak kategori, CSV Debit/Kredit & Nominal+Tipe (`;` dan `,`), pratinjau, simpan, cegah data ganda `idempotency_hash`, tolak bulan tertutup | `tests/test_smart_parser_and_importer.py` |
| Cloud & Privasi | `DATABASE_URL` vs SQLite lokal, lazy Postgres repositories, 8 tabel + RLS di `postgres_schema.sql`, `.gitignore` | `tests/test_cloud_readiness.py` |
| Kalender Budget & Bootstrap | 5 status harian, ringkasan bulanan, grid Senin sampai Minggu 28/29/30/31 hari, HTML aman, auto-seed, mode `clean` Mulai dari 0, pilih bulan aktif terbaru | `tests/test_budget_calendar_and_cold_boot.py` |
| Database, Seed & UI Pages | Idempotency DB, data contoh 4 bulan + 6 akun, pengaman reset, AppTest 5 halaman + `app.py` + sidebar + kalender + bebas circular import & strip panjang | `tests/test_database_and_service.py`, `tests/test_ui_pages.py` |

---

## 3. Perintah Cek Cepat

```bash
# 1. Cek migrasi 001-003 aman dijalankan berulang
python3 -m database.cli init
python3 -m database.cli init

# 2. Reset & lihat status data contoh lokal
python3 -m database.cli reset
python3 -m database.cli status

# 3. Jalankan seluruh automated tests
pytest -v
```
