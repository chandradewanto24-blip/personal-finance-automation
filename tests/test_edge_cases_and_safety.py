"""Pengujian keamanan numerik: tidak ada NaN, tidak ada Infinity, dan tidak ada division-by-zero."""

from __future__ import annotations

import math
from datetime import date

from services.budget_engine import (
    build_kpi_report,
    calculate_daily_summaries,
    calculate_forecast,
    calculate_monthly_summary,
    calculate_weekly_summaries,
)
from services.reward_engine import evaluate_reward
from tests.conftest import make_period, make_tx
from utils.formatting import format_pacing_index, format_percentage, format_rupiah, safe_float


def _assert_no_nan_or_inf_in_snapshot(period, txs, as_of: date) -> None:
    daily = calculate_daily_summaries(period, txs, as_of_date=as_of)
    weekly = calculate_weekly_summaries(period.year, period.month, daily)
    forecast = calculate_forecast(period, daily, as_of_date=as_of)
    monthly = calculate_monthly_summary(period, daily, weekly, forecast, len(txs), as_of)
    kpi = build_kpi_report(monthly, forecast)
    reward = evaluate_reward(period, monthly, txs, as_of)

    # Periksa seluruh field float tidak pernah NaN / Infinity
    float_candidates = [
        monthly.budget_utilization_pct,
        monthly.time_elapsed_pct,
        monthly.pacing_index,
        monthly.daily_adherence_pct,
        monthly.weekly_adherence_pct,
        reward.actual_daily_adherence_pct,
        *[w.adherence_percentage for w in weekly],
    ]
    for val in float_candidates:
        if val is not None:
            assert math.isfinite(val), f"Ditemukan nilai non-finite: {val}"
            assert not math.isnan(val)
            assert not math.isinf(val)

    for metric in kpi.as_list():
        lowered = metric.formatted_value.lower()
        assert "nan" not in lowered
        assert "inf" not in lowered
        assert "undefined" not in lowered
        assert "none" not in lowered


def test_future_month_has_no_nan_infinity_or_division_by_zero() -> None:
    """Test #30, #31, #32: Bulan di masa depan (0 hari berjalan) ditangani aman tanpa ZeroDivisionError."""
    period = make_period(year=2027, month=3, monthly_budget=3_000_000, default_daily_budget=100_000)
    as_of = date(2026, 11, 29)  # jauh sebelum Maret 2027

    _assert_no_nan_or_inf_in_snapshot(period, [], as_of)

    daily = calculate_daily_summaries(period, [], as_of_date=as_of)
    weekly = calculate_weekly_summaries(2027, 3, daily)
    forecast = calculate_forecast(period, daily, as_of_date=as_of)
    monthly = calculate_monthly_summary(period, daily, weekly, forecast, 0, as_of)

    assert monthly.elapsed_days == 0
    assert monthly.time_elapsed_pct == 0.0
    assert monthly.pacing_index is None
    assert monthly.daily_adherence_pct is None
    assert forecast.projected_end_of_month_spending == 0
    assert all(d.is_adherent is None for d in daily)
    assert all(w.completed_days_count == 0 for w in weekly)


def test_zero_expenses_mid_month_and_completed_month_no_nan_inf() -> None:
    """Test #30, #31, #32: Pengeluaran nol di tengah bulan dan akhir bulan bebas NaN/Infinity."""
    period = make_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    _assert_no_nan_or_inf_in_snapshot(period, [], date(2026, 11, 1))
    _assert_no_nan_or_inf_in_snapshot(period, [], date(2026, 11, 15))
    _assert_no_nan_or_inf_in_snapshot(period, [], date(2026, 12, 1))


def test_extreme_overspending_no_nan_inf() -> None:
    """Test #30, #31, #32: Overspending ekstrem tetap menghasilkan angka finite yang jelas."""
    period = make_period(year=2026, month=11, monthly_budget=1_000_000, default_daily_budget=50_000)
    txs = [make_tx(date(2026, 11, 1), 25_000_000, tx_id=1)]
    _assert_no_nan_or_inf_in_snapshot(period, txs, date(2026, 11, 1))
    _assert_no_nan_or_inf_in_snapshot(period, txs, date(2026, 12, 5))


def test_formatting_helpers_handle_nan_inf_and_rupiah_cleanly() -> None:
    """Utilitas pemformatan menolak tampilan NaN/Infinity dan memformat rupiah secara konsisten."""
    assert format_rupiah(0) == "Rp0"
    assert format_rupiah(100_000) == "Rp100.000"
    assert format_rupiah(-30_000) == "-Rp30.000"
    assert format_percentage(float("nan")) == "Belum Tersedia"
    assert format_percentage(float("inf")) == "Belum Tersedia"
    assert format_pacing_index(float("nan")) == "Belum Tersedia"
    assert safe_float(float("nan"), fallback=0.0) == 0.0
    assert safe_float(float("inf"), fallback=0.0) == 0.0


def test_deterministic_calculation_same_input_identical_output() -> None:
    """Rule #9: Input yang sama selalu menghasilkan output perhitungan yang identik."""
    period = make_period(year=2026, month=10, monthly_budget=3_000_000, default_daily_budget=100_000)
    txs = [
        make_tx(date(2026, 10, 1), 70_000, tx_id=1),
        make_tx(date(2026, 10, 2), 110_000, tx_id=2),
        make_tx(date(2026, 10, 3), 150_000, tx_id=3),
    ]
    as_of = date(2026, 10, 15)

    d1 = calculate_daily_summaries(period, txs, as_of_date=as_of)
    d2 = calculate_daily_summaries(period, txs, as_of_date=as_of)
    assert d1 == d2

    w1 = calculate_weekly_summaries(2026, 10, d1)
    w2 = calculate_weekly_summaries(2026, 10, d2)
    assert w1 == w2

    f1 = calculate_forecast(period, d1, as_of_date=as_of)
    f2 = calculate_forecast(period, d2, as_of_date=as_of)
    assert f1 == f2
