"""Pengujian aturan daily budget, positive/negative rollover, dan guardrail batas bulanan."""

from __future__ import annotations

from datetime import date

from services.budget_engine import calculate_daily_summaries
from tests.conftest import make_period, make_tx


def test_positive_rollover_carries_to_next_day() -> None:
    """Test #1: Sisa positif (buffer) hari ke-1 diteruskan sebagai opening rollover hari ke-2."""
    period = make_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    txs = [make_tx(date(2026, 11, 1), 70_000)]

    daily = calculate_daily_summaries(period, txs, as_of_date=date(2026, 11, 2))
    day1, day2 = daily[0], daily[1]

    assert day1.opening_rollover == 0
    assert day1.effective_available_today == 100_000
    assert day1.actual_today == 70_000
    assert day1.closing_rollover == 30_000
    assert day1.is_adherent is True

    assert day2.opening_rollover == 30_000
    assert day2.available_before_monthly_cap == 130_000
    assert day2.effective_available_today == 130_000


def test_negative_rollover_after_overspending() -> None:
    """Test #2: Overspending menghasilkan negative closing rollover yang mengurangi hari berikutnya."""
    period = make_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    txs = [make_tx(date(2026, 11, 1), 150_000)]

    daily = calculate_daily_summaries(period, txs, as_of_date=date(2026, 11, 2))
    day1, day2 = daily[0], daily[1]

    assert day1.actual_today == 150_000  # actual tidak pernah diubah diam-diam
    assert day1.closing_rollover == -50_000
    assert day1.is_adherent is False

    assert day2.opening_rollover == -50_000
    assert day2.effective_available_today == 50_000


def test_multi_day_consecutive_rollover_matches_product_spec_example() -> None:
    """Test #3: Skenario rollover 4 hari berturut-turut persis sesuai spesifikasi produk."""
    period = make_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    txs = [
        make_tx(date(2026, 11, 1), 70_000, tx_id=1),
        make_tx(date(2026, 11, 2), 110_000, tx_id=2),
        make_tx(date(2026, 11, 3), 150_000, tx_id=3),
    ]

    daily = calculate_daily_summaries(period, txs, as_of_date=date(2026, 11, 4))

    # Hari 1: base 100k, open 0, avail 100k, actual 70k -> close +30k
    assert daily[0].opening_rollover == 0
    assert daily[0].effective_available_today == 100_000
    assert daily[0].actual_today == 70_000
    assert daily[0].closing_rollover == 30_000
    assert daily[0].is_adherent is True

    # Hari 2: base 100k, open +30k, avail 130k, actual 110k -> close +20k
    assert daily[1].opening_rollover == 30_000
    assert daily[1].effective_available_today == 130_000
    assert daily[1].actual_today == 110_000
    assert daily[1].closing_rollover == 20_000
    assert daily[1].is_adherent is True

    # Hari 3: base 100k, open +20k, avail 120k, actual 150k -> close -30k
    assert daily[2].opening_rollover == 20_000
    assert daily[2].effective_available_today == 120_000
    assert daily[2].actual_today == 150_000
    assert daily[2].closing_rollover == -30_000
    assert daily[2].is_adherent is False

    # Hari 4: base 100k, open -30k, avail 70k
    assert daily[3].opening_rollover == -30_000
    assert daily[3].effective_available_today == 70_000


def test_available_budget_does_not_mislead_against_monthly_remaining_budget() -> None:
    """Test #33: Effective available budget dibatasi sisa budget bulanan dengan guardrail jelas."""
    # 30 hari x 100k = 3.000.000, tetapi monthly_budget ditetapkan Rp500.000
    period = make_period(year=2026, month=11, monthly_budget=500_000, default_daily_budget=100_000)
    txs = [
        make_tx(date(2026, 11, 1), 100_000, tx_id=1),
        make_tx(date(2026, 11, 2), 100_000, tx_id=2),
        make_tx(date(2026, 11, 3), 100_000, tx_id=3),
        make_tx(date(2026, 11, 4), 100_000, tx_id=4),
        make_tx(date(2026, 11, 5), 70_000, tx_id=5),  # sisa bulanan tinggal Rp30.000, closing rollover +Rp30.000
    ]

    daily = calculate_daily_summaries(period, txs, as_of_date=date(2026, 11, 7))
    day6 = daily[5]

    # Sebelum cap: base 100k + opening 30k = 130k, tetapi sisa bulanan hanya 30k!
    assert day6.available_before_monthly_cap == 130_000
    assert day6.monthly_remaining_before_today == 30_000
    assert day6.effective_available_today == 30_000
    assert day6.effective_available_today <= day6.monthly_remaining_before_today
    assert day6.is_monthly_cap_applied is True
    assert day6.guardrail_message is not None
    assert "Guardrail" in day6.guardrail_message


def test_available_budget_guardrail_when_monthly_budget_already_exceeded() -> None:
    """Test #33b: Jika budget bulanan sudah habis/minus, effective available tidak boleh positif."""
    period = make_period(year=2026, month=11, monthly_budget=300_000, default_daily_budget=100_000)
    txs = [
        make_tx(date(2026, 11, 1), 100_000, tx_id=1),
        make_tx(date(2026, 11, 2), 250_000, tx_id=2),  # total 350k > 300k (monthly remaining = -50k)
        # Hari 3 base 100k + opening -150k = -50k; hari 4 base 100k + opening -50k = +50k sebelum cap
    ]

    daily = calculate_daily_summaries(period, txs, as_of_date=date(2026, 11, 4))
    day4 = daily[3]

    assert day4.monthly_remaining_before_today == -50_000
    assert day4.available_before_monthly_cap == 50_000
    assert day4.effective_available_today == 0
    assert day4.is_monthly_cap_applied is True
    assert day4.guardrail_message is not None


def test_reward_expense_is_separated_from_ordinary_eligible_expense() -> None:
    """Pengeluaran dengan is_reward=True dipisahkan agar tidak mengurangi budget reguler."""
    period = make_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    txs = [
        make_tx(date(2026, 11, 1), 60_000, is_reward=False, tx_id=1),
        make_tx(date(2026, 11, 1), 50_000, is_reward=True, tx_id=2),
    ]

    daily = calculate_daily_summaries(period, txs, as_of_date=date(2026, 11, 1))
    day1 = daily[0]

    assert day1.actual_today == 60_000
    assert day1.reward_spending_today == 50_000
    assert day1.closing_rollover == 40_000
