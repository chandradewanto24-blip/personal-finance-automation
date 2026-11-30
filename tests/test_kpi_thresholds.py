"""Pengujian boundary threshold Pacing Index, Daily Adherence, dan struktur 8 KPI."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from services.budget_engine import (
    build_kpi_report,
    calculate_daily_summaries,
    calculate_forecast,
    calculate_monthly_summary,
    calculate_weekly_summaries,
    classify_adherence,
    classify_pacing_index,
)
from tests.conftest import make_period, make_tx


@pytest.mark.parametrize(
    ("pacing_value", "expected_label", "expected_tone"),
    [
        (Decimal("0.00"), "Lebih Hemat dari Rencana", "green"),
        (Decimal("0.89"), "Lebih Hemat dari Rencana", "green"),
        (Decimal("0.90"), "Lebih Hemat dari Rencana", "green"),     # exact boundary <= 0.90
        (Decimal("0.9001"), "Sesuai Rencana", "green"),              # just above 0.90
        (Decimal("1.00"), "Sesuai Rencana", "green"),
        (Decimal("1.05"), "Sesuai Rencana", "green"),                # exact boundary <= 1.05
        (Decimal("1.0501"), "Berisiko", "yellow"),                   # just above 1.05
        (Decimal("1.15"), "Berisiko", "yellow"),
        (Decimal("1.20"), "Berisiko", "yellow"),                     # exact boundary <= 1.20
        (Decimal("1.2001"), "Keluar Jalur", "red"),                  # just above 1.20
        (Decimal("1.50"), "Keluar Jalur", "red"),
        (None, "Belum Dimulai", "neutral"),
    ],
)
def test_pacing_index_all_boundary_thresholds(
    pacing_value: Decimal | None,
    expected_label: str,
    expected_tone: str,
) -> None:
    """Test #16: Klasifikasi Pacing Index tepat pada seluruh boundary threshold."""
    label, tone = classify_pacing_index(pacing_value)
    assert label == expected_label
    assert tone == expected_tone


@pytest.mark.parametrize(
    ("adherence_pct", "expected_label", "expected_tone"),
    [
        (Decimal("100.0"), "Sangat Baik", "green"),
        (Decimal("90.0"), "Sangat Baik", "green"),                   # exact boundary >= 90%
        (Decimal("89.99"), "Baik", "green"),                         # just below 90%
        (Decimal("80.0"), "Baik", "green"),                          # exact boundary >= 80%
        (Decimal("79.99"), "Perlu Dipantau", "yellow"),              # just below 80%
        (Decimal("70.0"), "Perlu Dipantau", "yellow"),               # exact boundary >= 70%
        (Decimal("69.99"), "Perlu Tindakan", "red"),                 # just below 70%
        (Decimal("0.0"), "Perlu Tindakan", "red"),
        (None, "Belum Dimulai", "neutral"),
    ],
)
def test_daily_adherence_all_boundary_thresholds(
    adherence_pct: Decimal | None,
    expected_label: str,
    expected_tone: str,
) -> None:
    """Test #17: Klasifikasi Daily Adherence tepat pada seluruh boundary threshold."""
    label, tone = classify_adherence(adherence_pct)
    assert label == expected_label
    assert tone == expected_tone


def test_kpi_report_contains_all_eight_documented_metrics() -> None:
    """Seluruh 8 KPI utama memiliki nilai, status, penjelasan, dan formula."""
    period = make_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    txs = [make_tx(date(2026, 11, d), 80_000, tx_id=d) for d in range(1, 11)]
    as_of = date(2026, 11, 10)

    daily = calculate_daily_summaries(period, txs, as_of_date=as_of)
    weekly = calculate_weekly_summaries(2026, 11, daily)
    forecast = calculate_forecast(period, daily, as_of_date=as_of)
    monthly = calculate_monthly_summary(period, daily, weekly, forecast, len(txs), as_of)
    report = build_kpi_report(monthly, forecast)

    metrics = report.as_list()
    assert len(metrics) == 8
    expected_keys = {
        "budget_utilization",
        "time_elapsed",
        "pacing_index",
        "daily_adherence",
        "weekly_adherence",
        "forecast_variance",
        "remaining_monthly_budget",
        "closing_rollover",
    }
    assert {m.key for m in metrics} == expected_keys
    for m in metrics:
        assert m.label
        assert m.formatted_value
        assert m.status_label
        assert m.explanation
        assert m.formula
        assert "NaN" not in m.formatted_value
        assert "inf" not in m.formatted_value.lower()
