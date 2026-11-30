"""Pengujian agregasi mingguan (Senin–Minggu, partial week), bulanan, forecast, dan panjang bulan."""

from __future__ import annotations

from datetime import date

import pytest

from services.budget_engine import (
    calculate_daily_summaries,
    calculate_forecast,
    calculate_monthly_summary,
    calculate_weekly_summaries,
)
from tests.conftest import make_period, make_tx


def test_weekly_aggregation_monday_to_sunday_with_partial_weeks() -> None:
    """Test #4, #5, #6: Minggu kalender Senin–Minggu dengan partial week awal & akhir bulan."""
    # November 2026: 1 Nov adalah Minggu (partial 1 hari), 30 Nov adalah Senin (partial 1 hari)
    period = make_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    txs = [
        make_tx(date(2026, 11, 1), 60_000, tx_id=1),   # Minggu 1 (parsial 1 hari): close +40k
        make_tx(date(2026, 11, 2), 90_000, tx_id=2),   # Minggu 2 (Senin 2 Nov - Minggu 8 Nov)
        make_tx(date(2026, 11, 8), 110_000, tx_id=3),  # Minggu 2 total actual 200k
        make_tx(date(2026, 11, 30), 80_000, tx_id=4),  # Minggu 6 (parsial 1 hari Senin 30 Nov)
        # Transaksi luar bulan tidak boleh masuk!
        make_tx(date(2026, 10, 31), 500_000, tx_id=5),
        make_tx(date(2026, 12, 1), 500_000, tx_id=6),
    ]

    daily = calculate_daily_summaries(period, txs, as_of_date=date(2026, 12, 5))
    weekly = calculate_weekly_summaries(2026, 11, daily)

    assert len(weekly) == 6

    # Partial week awal bulan (Minggu 1 Nov)
    w1 = weekly[0]
    assert w1.start_date == date(2026, 11, 1)
    assert w1.end_date == date(2026, 11, 1)
    assert w1.days_in_week == 1
    assert w1.is_partial_week is True
    assert w1.planned_base_budget == 100_000
    assert w1.opening_rollover == 0
    assert w1.total_available == 100_000
    assert w1.actual_expenses == 60_000
    assert w1.closing_rollover == 40_000
    assert w1.variance == 40_000
    assert w1.adherence_percentage == 100.0

    # Full week Senin–Minggu (2 Nov – 8 Nov)
    w2 = weekly[1]
    assert w2.start_date == date(2026, 11, 2)
    assert w2.start_date.weekday() == 0  # Senin
    assert w2.end_date == date(2026, 11, 8)
    assert w2.end_date.weekday() == 6  # Minggu
    assert w2.days_in_week == 7
    assert w2.is_partial_week is False
    assert w2.planned_base_budget == 700_000
    assert w2.opening_rollover == 40_000
    assert w2.total_available == 740_000
    assert w2.actual_expenses == 200_000
    assert w2.variance == 540_000
    assert w2.closing_rollover == 540_000

    # Partial week akhir bulan (Senin 30 Nov)
    w6 = weekly[-1]
    assert w6.start_date == date(2026, 11, 30)
    assert w6.end_date == date(2026, 11, 30)
    assert w6.days_in_week == 1
    assert w6.is_partial_week is True
    assert w6.actual_expenses == 80_000

    # Pastikan transaksi Okt/Des tidak bocor ke total mingguan bulan Nov
    assert sum(w.actual_expenses for w in weekly) == 340_000


def test_monthly_aggregation_and_required_daily_limit() -> None:
    """Test #7: Agregasi bulanan lengkap pada pertengahan bulan."""
    period = make_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    txs = [
        make_tx(date(2026, 11, day), 90_000, tx_id=day)
        for day in range(1, 11)  # 10 hari x 90k = 900.000
    ]

    as_of = date(2026, 11, 10)
    daily = calculate_daily_summaries(period, txs, as_of_date=as_of)
    weekly = calculate_weekly_summaries(2026, 11, daily)
    forecast = calculate_forecast(period, daily, as_of_date=as_of)
    monthly = calculate_monthly_summary(period, daily, weekly, forecast, len(txs), as_of)

    assert monthly.expenses_to_date == 900_000
    assert monthly.remaining_budget == 2_100_000
    assert monthly.budget_utilization_pct == 30.0
    assert monthly.elapsed_days == 10
    assert monthly.remaining_days == 20
    assert monthly.time_elapsed_pct == pytest.approx(33.33, abs=0.01)
    assert monthly.pacing_index == pytest.approx(0.9, abs=0.0001)
    assert monthly.average_daily_spending == 90_000
    assert monthly.required_daily_spending_limit == 105_000  # 2.100.000 // 20
    assert monthly.accumulated_rollover == 100_000  # 10 x (100k - 90k)
    assert monthly.daily_adherence_pct == 100.0


def test_forecast_normal_data() -> None:
    """Test #8: Forecast normal = rata-rata harian x jumlah hari dalam bulan."""
    period = make_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    # 10 hari berjalan, total belanja Rp1.100.000 -> rata-rata Rp110.000/hari -> proyeksi 30 hari = Rp3.300.000
    txs = [make_tx(date(2026, 11, day), 110_000, tx_id=day) for day in range(1, 11)]
    as_of = date(2026, 11, 10)

    daily = calculate_daily_summaries(period, txs, as_of_date=as_of)
    fc = calculate_forecast(period, daily, as_of_date=as_of)

    assert fc.actual_to_date == 1_100_000
    assert fc.average_daily_spending == 110_000
    assert fc.projected_end_of_month_spending == 3_300_000
    assert fc.projected_surplus_or_deficit == -300_000
    assert fc.is_projected_deficit is True


def test_forecast_zero_expenses() -> None:
    """Test #9: Forecast dengan zero expenses menghasilkan Rp0 proyeksi dan surplus penuh."""
    period = make_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    as_of = date(2026, 11, 15)

    daily = calculate_daily_summaries(period, [], as_of_date=as_of)
    fc = calculate_forecast(period, daily, as_of_date=as_of)

    assert fc.actual_to_date == 0
    assert fc.average_daily_spending == 0
    assert fc.projected_end_of_month_spending == 0
    assert fc.projected_surplus_or_deficit == 3_000_000
    assert fc.is_projected_deficit is False


def test_forecast_first_day_of_month() -> None:
    """Test #10: Forecast pada hari pertama bulan berjalan (elapsed_days = 1)."""
    period = make_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    txs = [make_tx(date(2026, 11, 1), 85_000, tx_id=1)]
    as_of = date(2026, 11, 1)

    daily = calculate_daily_summaries(period, txs, as_of_date=as_of)
    fc = calculate_forecast(period, daily, as_of_date=as_of)

    assert fc.elapsed_days == 1
    assert fc.average_daily_spending == 85_000
    assert fc.projected_end_of_month_spending == 2_550_000  # 85k * 30
    assert fc.projected_surplus_or_deficit == 450_000


def test_forecast_completed_month() -> None:
    """Test #11: Forecast untuk bulan yang sudah selesai sama dengan total actual bulan itu."""
    period = make_period(year=2026, month=10, monthly_budget=3_000_000, default_daily_budget=100_000)
    txs = [make_tx(date(2026, 10, 5), 1_234_567, tx_id=1)]
    as_of = date(2026, 11, 10)  # bulan Oktober sudah selesai

    daily = calculate_daily_summaries(period, txs, as_of_date=as_of)
    fc = calculate_forecast(period, daily, as_of_date=as_of)

    assert fc.period_status == "past"
    assert fc.elapsed_days == 31
    assert fc.remaining_days == 0
    assert fc.projected_end_of_month_spending == 1_234_567
    assert fc.projected_surplus_or_deficit == 3_000_000 - 1_234_567


@pytest.mark.parametrize(
    ("year", "month", "expected_days"),
    [
        (2026, 2, 28),  # Test #12: Februari 28 hari (non-kabisat)
        (2024, 2, 29),  # Test #13a: Februari 29 hari (tahun kabisat 2024)
        (2028, 2, 29),  # Test #13b: Februari 29 hari (tahun kabisat 2028)
        (2026, 11, 30), # Test #14: Bulan 30 hari
        (2026, 10, 31), # Test #15: Bulan 31 hari
    ],
)
def test_month_lengths_28_29_30_31_days(year: int, month: int, expected_days: int) -> None:
    """Test #12–#15: Mendukung kalender 28, 29 (kabisat), 30, dan 31 hari secara tepat."""
    period = make_period(year=year, month=month, monthly_budget=3_000_000, default_daily_budget=100_000)
    txs = [make_tx(date(year, month, 1), 100_000, tx_id=1)]
    as_of = date(year, month, 1)

    daily = calculate_daily_summaries(period, txs, as_of_date=as_of)
    fc = calculate_forecast(period, daily, as_of_date=as_of)

    assert len(daily) == expected_days
    assert fc.total_days_in_month == expected_days
    assert fc.projected_end_of_month_spending == 100_000 * expected_days


def test_weekly_closing_rollover_is_last_relevant_day_not_sum_regression() -> None:
    """Regresi Section E: Hari 1 closing Rp30.000 & Hari 2 closing Rp20.000 -> weekly closing Rp20.000 (BUKAN Rp50.000)."""
    # Juni 2026: 1 Juni adalah Senin, 2 Juni adalah Selasa (dalam satu minggu yang sama)
    period = make_period(year=2026, month=6, monthly_budget=3_000_000, default_daily_budget=100_000)
    txs = [
        make_tx(date(2026, 6, 1), 70_000, tx_id=1),   # closing Hari 1 = +30.000
        make_tx(date(2026, 6, 2), 110_000, tx_id=2),  # avail 130k - actual 110k -> closing Hari 2 = +20.000
    ]

    daily = calculate_daily_summaries(period, txs, as_of_date=date(2026, 6, 2))
    weekly = calculate_weekly_summaries(2026, 6, daily)

    assert daily[0].closing_rollover == 30_000
    assert daily[1].closing_rollover == 20_000

    w1 = weekly[0]
    assert w1.completed_days_count == 2
    assert w1.closing_rollover == 20_000
    assert w1.closing_rollover != 50_000  # bukan penjumlahan 30.000 + 20.000!


def test_weekly_closing_rollover_normal_full_week() -> None:
    """Regresi Section E: Normal full week (Senin–Minggu) mengambil closing hari Minggu."""
    # Juni 2026: Minggu 1 penuh adalah 1 Juni (Senin) – 7 Juni (Minggu)
    period = make_period(year=2026, month=6, monthly_budget=3_000_000, default_daily_budget=100_000)
    txs = [
        make_tx(date(2026, 6, 1), 80_000, tx_id=1),   # close +20k
        make_tx(date(2026, 6, 2), 90_000, tx_id=2),   # close +30k
        make_tx(date(2026, 6, 3), 100_000, tx_id=3),  # close +30k
        make_tx(date(2026, 6, 4), 100_000, tx_id=4),  # close +30k
        make_tx(date(2026, 6, 5), 100_000, tx_id=5),  # close +30k
        make_tx(date(2026, 6, 6), 100_000, tx_id=6),  # close +30k
        make_tx(date(2026, 6, 7), 115_000, tx_id=7),  # close +15k (hari Minggu!)
    ]

    daily = calculate_daily_summaries(period, txs, as_of_date=date(2026, 6, 30))
    weekly = calculate_weekly_summaries(2026, 6, daily)

    w1 = weekly[0]
    assert w1.is_partial_week is False
    assert w1.days_in_week == 7
    assert w1.closing_rollover == daily[6].closing_rollover == 15_000
    assert w1.closing_rollover != sum(d.closing_rollover for d in daily[:7])


def test_weekly_closing_rollover_partial_weeks_and_cross_month_boundary() -> None:
    """Regresi Section E: Partial week awal/akhir dan minggu lintas dua bulan tetap terisolasi dan tidak dijumlahkan."""
    # Oktober 2026: 1 Okt adalah Kamis (partial week awal 1–4 Okt, 4 hari; 28–30 Sep bulan lalu)
    # 31 Okt adalah Sabtu (partial week akhir 26–31 Okt, 6 hari; 1 Nov bulan depan)
    period = make_period(year=2026, month=10, monthly_budget=3_100_000, default_daily_budget=100_000)
    txs = [
        # Transaksi lintas bulan pada minggu yang sama harus diabaikan!
        make_tx(date(2026, 9, 30), 250_000, tx_id=100),
        make_tx(date(2026, 11, 1), 250_000, tx_id=101),
        # Partial week awal (1–4 Okt): base 400k, total actual 360k -> closing hari ke-4 = +40k
        make_tx(date(2026, 10, 1), 70_000, tx_id=1),   # close +30k
        make_tx(date(2026, 10, 2), 90_000, tx_id=2),   # close +40k
        make_tx(date(2026, 10, 3), 100_000, tx_id=3),  # close +40k
        make_tx(date(2026, 10, 4), 100_000, tx_id=4),  # close +40k
        # Hari 5..25 tepat 100k per hari -> rollover tetap +40k
        *[make_tx(date(2026, 10, d), 100_000, tx_id=d) for d in range(5, 26)],
        # Partial week akhir (26–31 Okt): 26..30 tepat 100k, 31 Okt belanja 115k -> closing +25k
        *[make_tx(date(2026, 10, d), 100_000, tx_id=d) for d in range(26, 31)],
        make_tx(date(2026, 10, 31), 115_000, tx_id=31),
    ]

    daily = calculate_daily_summaries(period, txs, as_of_date=date(2026, 11, 5))
    weekly = calculate_weekly_summaries(2026, 10, daily)

    first_week = weekly[0]
    assert first_week.start_date == date(2026, 10, 1)
    assert first_week.end_date == date(2026, 10, 4)
    assert first_week.is_partial_week is True
    assert first_week.actual_expenses == 360_000
    assert first_week.closing_rollover == 40_000
    assert first_week.closing_rollover != 30_000 + 40_000 + 40_000 + 40_000

    last_week = weekly[-1]
    assert last_week.start_date == date(2026, 10, 26)
    assert last_week.end_date == date(2026, 10, 31)
    assert last_week.is_partial_week is True
    assert last_week.actual_expenses == 615_000
    assert last_week.closing_rollover == 25_000

