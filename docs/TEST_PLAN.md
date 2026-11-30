# Rencana & Matriks Pengujian — Phase 1 (Aligned)

## 1. Strategi Pengujian

Pengujian berjalan pada 3 lapisan yang sepenuhnya terisolasi dari database development:
1. **Unit Tests (Pure Engine)**: `services/budget_engine.py`, `services/reward_engine.py`, `models/validators.py`, `utils/formatting.py`.
2. **Integration & Regression Tests (SQLite + Service)**: menggunakan temporary SQLite DB (`tmp_path`), menguji migrasi `001` & `002` (idempotency + upgrade DB lama), *cash outflow*, *period closing/reopening*, penolakan mutasi pada periode tertutup, *soft delete/restore*, *historical recalculation*, dan seluruh 8 skenario UAT.
3. **UI Smoke & Live Browser Verification**: `streamlit.testing.v1.AppTest` untuk seluruh 9 halaman + `app.py`, dilanjutkan verifikasi browser nyata pada server Streamlit aktif dari branch `fix/phase-1-product-rule-alignment`.

---

## 2. Cakupan Regresi Product-Rule Alignment (Tambahan di Atas 34 Skenario Inti)

| Kelompok | Skenario Teruji | File Uji |
|---|---|---|
| Core, Reward & Cash Outflow | Core tidak memasukkan reward; adherence tidak turun akibat reward; `total_cash_outflow = core + reward`; tanpa double counting; soft-deleted reward keluar & restored reward masuk kembali | `tests/test_cash_outflow_and_period_closing.py` |
| Period Closing & Reopening | Tutup bulan selesai dengan konfirmasi eksplisit; tolak tanpa konfirmasi; tolak bulan berjalan & masa depan; reward locked saat terbuka (`Surplus berdasarkan transaksi tercatat`); reward unlocked setelah ditutup (`Penghematan periode terkonfirmasi`); tolak insert/edit/soft delete/restore pada periode tertutup; reopen mengunci reward ulang & mengizinkan mutasi lagi | `tests/test_cash_outflow_and_period_closing.py` |
| Migration Idempotency | Upgrade DB v001 lama ke v002 (`period_closed`, `closed_at`) dan jalankan `initialize_database()` dua kali tanpa error maupun kehilangan data | `tests/test_cash_outflow_and_period_closing.py` |
| Weekly Closing Rollover | Regresi Hari 1 `Rp30.000` & Hari 2 `Rp20.000` → weekly closing **`Rp20.000`** (bukan `Rp50.000`); normal full week; partial week awal/akhir bulan; minggu lintas dua bulan | `tests/test_weekly_monthly_forecast.py` |
| Integer Reward Rounding | `Rp333.333` × 10% = **`Rp33.333`** (bukan `Rp33.300`); cap `Rp100.000`; residual & kelebihan cap ke `savings_allocation`; nominal sangat kecil (`1..99`) & nol (`0`); total == confirmed savings | `tests/test_reward_mechanism.py` |
| UAT Scenarios 1–8 | Seluruh 8 skenario UAT (rollover, defisit, Hari 3 available, cash outflow, weekly closing rollover, open locked, closed unlocked, reopen locked) | `tests/test_uat_scenarios.py` |
| UI Smoke Tests | Seluruh 9 halaman di `pages/` + `app.py` bebas runtime exception | `tests/test_ui_pages.py` |

---

## 3. Cara Menjalankan Test & Verifikasi Migrasi

```bash
# Jalankan migrasi dua kali (uji idempotency)
python3 -m database.cli init
python3 -m database.cli init

# Jalankan seluruh test suite
pytest
```
