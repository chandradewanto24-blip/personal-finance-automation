# Rencana & Matriks Pengujian — Phase 1

## 1. Strategi Pengujian

Pengujian Phase 1 terdiri dari tiga lapisan:
1. **Unit Tests (Pure Engine)** — menguji langsung `services/budget_engine.py`, `services/reward_engine.py`, `utils/formatting.py`, dan `models/validators.py` tanpa bergantung pada database maupun UI.
2. **Integration Tests (SQLite & Service)** — menguji `BudgetControlService`, `SQLite*Repository`, migrasi idempotent, *soft delete*, *historical recalculation*, validasi, persistensi lintas reload, dan dummy seed data menggunakan **temporary SQLite database terisolasi (`tmp_path`)** sehingga tidak pernah menyentuh database development.
3. **UI Smoke & Manual Verification** — menguji rendering seluruh 9 halaman + `app.py` melalui `streamlit.testing.v1.AppTest` pada temporary DB, dilanjutkan verifikasi manual pada aplikasi Streamlit aktif (init DB, load dummy data, tambah pengeluaran dummy lewat UI, cek perubahan seluruh metrik, dan cek persistensi setelah refresh halaman).

---

## 2. Pemetaan 34+ Skenario Uji Wajib ke Automated Tests

| No | Skenario Wajib | File Uji | Fungsi Test |
|---:|---|---|---|
| 1 | Positive rollover ke hari berikutnya | `tests/test_daily_rollover.py` | `test_positive_rollover_carries_to_next_day` |
| 2 | Negative rollover setelah overspending | `tests/test_daily_rollover.py` | `test_negative_rollover_after_overspending` |
| 3 | Rollover beberapa hari berturut-turut | `tests/test_daily_rollover.py` | `test_multi_day_consecutive_rollover_matches_product_spec_example` |
| 4 | Weekly aggregation Senin sampai Minggu | `tests/test_weekly_monthly_forecast.py` | `test_weekly_aggregation_monday_to_sunday_with_partial_weeks` |
| 5 | Partial week pada awal bulan | `tests/test_weekly_monthly_forecast.py` | `test_weekly_aggregation_monday_to_sunday_with_partial_weeks` |
| 6 | Partial week pada akhir bulan | `tests/test_weekly_monthly_forecast.py` | `test_weekly_aggregation_monday_to_sunday_with_partial_weeks` |
| 7 | Monthly aggregation | `tests/test_weekly_monthly_forecast.py` | `test_monthly_aggregation_and_required_daily_limit` |
| 8 | Forecast dengan normal data | `tests/test_weekly_monthly_forecast.py` | `test_forecast_normal_data` |
| 9 | Forecast dengan zero expenses | `tests/test_weekly_monthly_forecast.py` | `test_forecast_zero_expenses` |
| 10 | Forecast pada hari pertama bulan | `tests/test_weekly_monthly_forecast.py` | `test_forecast_first_day_of_month` |
| 11 | Forecast untuk bulan yang sudah selesai | `tests/test_weekly_monthly_forecast.py` | `test_forecast_completed_month` |
| 12 | Bulan 28 hari (Februari non-kabisat) | `tests/test_weekly_monthly_forecast.py` | `test_month_lengths_28_29_30_31_days[2026-2-28]` |
| 13 | Leap year dengan 29 hari | `tests/test_weekly_monthly_forecast.py` | `test_month_lengths_28_29_30_31_days[2024-2-29]`, `[2028-2-29]` |
| 14 | Bulan 30 hari | `tests/test_weekly_monthly_forecast.py` | `test_month_lengths_28_29_30_31_days[2026-11-30]` |
| 15 | Bulan 31 hari | `tests/test_weekly_monthly_forecast.py` | `test_month_lengths_28_29_30_31_days[2026-10-31]` |
| 16 | Pacing index pada setiap boundary threshold | `tests/test_kpi_thresholds.py` | `test_pacing_index_all_boundary_thresholds` (12 kasus) |
| 17 | Daily adherence pada setiap boundary threshold | `tests/test_kpi_thresholds.py` | `test_daily_adherence_all_boundary_thresholds` (9 kasus) |
| 18 | Reward unlocked | `tests/test_reward_mechanism.py` | `test_reward_unlocked_when_all_seven_conditions_pass` |
| 19 | Reward locked karena budget terlampaui | `tests/test_reward_mechanism.py` | `test_reward_locked_when_budget_exceeded` |
| 20 | Reward locked karena adherence < 80% | `tests/test_reward_mechanism.py` | `test_reward_locked_when_daily_adherence_below_80_percent` |
| 21 | Reward locked karena bulan belum selesai | `tests/test_reward_mechanism.py` | `test_reward_locked_when_month_not_completed` |
| 22 | Reward locked karena transaksi belum lengkap | `tests/test_reward_mechanism.py` | `test_reward_locked_when_incomplete_transaction_exists` |
| 23 | Reward locked karena uncategorized transaction | `tests/test_reward_mechanism.py` | `test_reward_locked_when_uncategorized_transaction_exists` |
| 24 | Reward cap Rp100.000 | `tests/test_reward_mechanism.py` | `test_reward_cap_rp100000_applied_and_excess_goes_to_savings` |
| 25 | Persentase reward configurable | `tests/test_reward_mechanism.py` | `test_reward_percentage_is_configurable` |
| 26 | Integer rupiah rounding | `tests/test_reward_mechanism.py` | `test_integer_rupiah_rounding_and_allocation_sum_equals_verified_savings` (7 kasus) |
| 27 | Allocation total sama dengan verified savings | `tests/test_reward_mechanism.py` | `test_integer_rupiah_rounding_and_allocation_sum_equals_verified_savings` |
| 28 | Soft-deleted transaction tidak masuk perhitungan | `tests/test_database_and_service.py` | `test_soft_deleted_transaction_excluded_from_calculations` |
| 29 | Historical transaction change memicu recalculation | `tests/test_database_and_service.py` | `test_historical_transaction_change_triggers_rollover_recalculation` |
| 30 | Tidak ada NaN | `tests/test_edge_cases_and_safety.py` | `test_future_month_has_no_nan_infinity_or_division_by_zero`, dll. |
| 31 | Tidak ada Infinity | `tests/test_edge_cases_and_safety.py` | `test_zero_expenses_mid_month_and_completed_month_no_nan_inf`, dll. |
| 32 | Tidak ada division-by-zero | `tests/test_edge_cases_and_safety.py` | `test_future_month_has_no_nan_infinity_or_division_by_zero`, `test_extreme_overspending_no_nan_inf` |
| 33 | Available budget tidak menyesatkan terhadap sisa bulanan | `tests/test_daily_rollover.py` | `test_available_budget_does_not_mislead_against_monthly_remaining_budget`, `test_available_budget_guardrail_when_monthly_budget_already_exceeded` |
| 34 | Database initialization aman dijalankan ulang | `tests/test_database_and_service.py` | `test_database_initialization_is_safe_and_idempotent` |
| Tambahan | Validasi ketat float/negatif/kategori kosong | `tests/test_database_and_service.py` | `test_validation_rejects_float_zero_negative_and_missing_category` |
| Tambahan | Persistensi setelah service reload & dummy seed | `tests/test_database_and_service.py` | `test_persistence_survives_service_reload_and_updates_all_summaries`, `test_dummy_seed_data_covers_all_required_scenarios` |
| Tambahan | Guardrail keamanan reset DB non-dummy | `tests/test_database_and_service.py` | `test_reset_dummy_database_refuses_non_dummy_path` |
| Tambahan | Smoke test seluruh 9 halaman + `app.py` | `tests/test_ui_pages.py` | `test_streamlit_page_renders_without_exception` (9 halaman), `test_app_entry_point_renders_without_exception` |

---

## 3. Cara Menjalankan Pengujian

```bash
pytest
```

## 4. Prosedur Verifikasi Manual End-to-End

1. Jalankan `python -m database.cli init` lalu `python -m database.cli seed --replace`.
2. Jalankan `streamlit run app.py`.
3. Pastikan halaman utama **Dashboard** dan seluruh 8 halaman lainnya terbuka tanpa error.
4. Catat metrik awal (Actual Hari Ini, Closing Rollover, Weekly Actual, Monthly Expenses, Budget Utilization / Pacing).
5. Buka **Catat Pengeluaran**, tambahkan satu transaksi dummy (misalnya Rp45.000), lalu simpan.
6. Verifikasi transaksi tersimpan di **Riwayat Transaksi**, serta Daily Actual, Closing Rollover, Weekly Summary, Monthly Summary, dan KPI berubah sesuai formula.
7. Refresh browser dan pastikan transaksi dummy yang baru ditambahkan tetap tersimpan.
