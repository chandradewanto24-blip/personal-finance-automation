"""Pengujian mekanisme reward: unlock/lock gates, cap, konfigurasi persentase, dan pembulatan rupiah."""

from __future__ import annotations

from datetime import date

import pytest

from services.budget_engine import (
    calculate_daily_summaries,
    calculate_forecast,
    calculate_monthly_summary,
    calculate_weekly_summaries,
)
from services.reward_engine import compute_savings_allocation_split, evaluate_reward
from tests.conftest import make_period, make_tx


def _run_reward(period, txs, as_of: date):
    daily = calculate_daily_summaries(period, txs, as_of_date=as_of)
    weekly = calculate_weekly_summaries(period.year, period.month, daily)
    forecast = calculate_forecast(period, daily, as_of_date=as_of)
    monthly = calculate_monthly_summary(period, daily, weekly, forecast, len(txs), as_of)
    return evaluate_reward(period, monthly, txs, as_of)


def test_reward_unlocked_when_all_seven_conditions_pass() -> None:
    """Test #18: Reward terbuka apabila periode ditutup & seluruh syarat terpenuhi."""
    period = make_period(
        year=2026,
        month=10,
        monthly_budget=3_000_000,
        default_daily_budget=100_000,
        period_closed=True,
    )
    # 31 hari x Rp80.000 = Rp2.480.000 -> confirmed savings = Rp520.000, adherence 100%
    txs = [make_tx(date(2026, 10, d), 80_000, tx_id=d) for d in range(1, 32)]

    rw = _run_reward(period, txs, as_of=date(2026, 11, 1))

    assert rw.is_unlocked is True
    assert rw.period_closed is True
    assert rw.savings_label == "Penghematan periode terkonfirmasi"
    assert rw.lock_reasons == []
    assert rw.verified_monthly_savings == 520_000
    assert rw.reward_allowance == 52_000          # 10% x 520k
    assert rw.next_month_buffer == 52_000         # 10% x 520k
    assert rw.savings_allocation == 416_000       # 80% x 520k
    assert rw.savings_allocation + rw.reward_allowance + rw.next_month_buffer == rw.verified_monthly_savings


def test_reward_locked_when_budget_exceeded() -> None:
    """Test #19: Reward terkunci jika pengeluaran melebihi monthly budget."""
    period = make_period(
        year=2026,
        month=10,
        monthly_budget=3_000_000,
        default_daily_budget=100_000,
        period_closed=True,
    )
    txs = [make_tx(date(2026, 10, d), 110_000, tx_id=d) for d in range(1, 32)]  # Rp3.410.000

    rw = _run_reward(period, txs, as_of=date(2026, 11, 1))

    assert rw.is_unlocked is False
    assert rw.reward_allowance == 0
    assert any("Budget terlampaui" in r for r in rw.lock_reasons)
    assert any("belum positif" in r for r in rw.lock_reasons)


def test_reward_locked_when_daily_adherence_below_80_percent() -> None:
    """Test #20: Reward terkunci jika daily adherence di bawah 80% meski total di bawah budget."""
    period = make_period(
        year=2026,
        month=10,
        monthly_budget=3_000_000,
        default_daily_budget=100_000,
        period_closed=True,
    )
    # Hari 1 overspending sangat besar (Rp2.500.000) -> closing -2.400.000 sehingga
    # hari 2..24 memiliki effective_available negatif (tidak adherent), total tetap < Rp3.000.000!
    txs = [make_tx(date(2026, 10, 1), 2_500_000, tx_id=1)]

    rw = _run_reward(period, txs, as_of=date(2026, 11, 1))

    assert rw.verified_monthly_savings == 500_000  # surplus positif!
    assert rw.actual_daily_adherence_pct is not None and rw.actual_daily_adherence_pct < 80.0
    assert rw.is_unlocked is False
    assert rw.reward_allowance == 0
    assert any("di bawah 80%" in r for r in rw.lock_reasons)


def test_reward_locked_when_month_not_completed() -> None:
    """Test #21: Reward terkunci jika bulan belum selesai (sedang berjalan)."""
    period = make_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    txs = [make_tx(date(2026, 11, d), 70_000, tx_id=d) for d in range(1, 20)]

    rw = _run_reward(period, txs, as_of=date(2026, 11, 20))

    assert rw.is_unlocked is False
    assert rw.reward_allowance == 0
    assert rw.savings_label == "Surplus berdasarkan transaksi tercatat"
    assert any("Bulan belum berakhir" in r for r in rw.lock_reasons)


def test_reward_locked_when_incomplete_transaction_exists() -> None:
    """Test #22: Reward terkunci jika terdapat transaksi dengan is_complete=False."""
    period = make_period(
        year=2026,
        month=10,
        monthly_budget=3_000_000,
        default_daily_budget=100_000,
        period_closed=True,
    )
    txs = [
        make_tx(date(2026, 10, 1), 80_000, is_complete=True, tx_id=1),
        make_tx(date(2026, 10, 2), 60_000, is_complete=False, tx_id=2),
    ]

    rw = _run_reward(period, txs, as_of=date(2026, 11, 1))

    assert rw.is_unlocked is False
    assert rw.incomplete_transaction_count == 1
    assert any("belum lengkap" in r for r in rw.lock_reasons)


def test_reward_locked_when_uncategorized_transaction_exists() -> None:
    """Test #23: Reward terkunci jika terdapat transaksi tanpa kategori (category_id=None)."""
    period = make_period(
        year=2026,
        month=10,
        monthly_budget=3_000_000,
        default_daily_budget=100_000,
        period_closed=True,
    )
    txs = [
        make_tx(date(2026, 10, 1), 80_000, category_id=1, tx_id=1),
        make_tx(date(2026, 10, 2), 50_000, category_id=None, category_name=None, tx_id=2),
    ]

    rw = _run_reward(period, txs, as_of=date(2026, 11, 1))

    assert rw.is_unlocked is False
    assert rw.uncategorized_transaction_count == 1
    assert any("tanpa kategori" in r for r in rw.lock_reasons)


def test_reward_locked_when_period_has_no_transactions_integrity_gate() -> None:
    """Syarat integritas: Periode kosong tanpa transaksi tidak boleh membuka reward."""
    period = make_period(
        year=2026,
        month=10,
        monthly_budget=3_000_000,
        default_daily_budget=100_000,
        period_closed=True,
    )
    rw = _run_reward(period, [], as_of=date(2026, 11, 1))

    assert rw.is_unlocked is False
    assert any("Integritas data periode" in r for r in rw.lock_reasons)


def test_reward_cap_rp100000_applied_and_excess_goes_to_savings() -> None:
    """Test #24: Reward dibatasi cap Rp100.000; kelebihan otomatis masuk savings allocation."""
    period = make_period(
        year=2026,
        month=10,
        monthly_budget=3_000_000,
        default_daily_budget=100_000,
        savings_percentage=80,
        reward_percentage=10,
        next_month_buffer_percentage=10,
        maximum_reward=100_000,
        period_closed=True,
    )
    # Total belanja Rp1.000.000 -> confirmed savings = Rp2.000.000
    # 10% = Rp200.000 -> dibatasi cap Rp100.000!
    txs = [make_tx(date(2026, 10, d), 50_000, tx_id=d) for d in range(1, 21)]

    rw = _run_reward(period, txs, as_of=date(2026, 11, 1))

    assert rw.is_unlocked is True
    assert rw.verified_monthly_savings == 2_000_000
    assert rw.reward_cap_applied is True
    assert rw.reward_allowance == 100_000
    assert rw.next_month_buffer == 200_000
    assert rw.savings_allocation == 1_700_000
    assert rw.savings_allocation + rw.reward_allowance + rw.next_month_buffer == 2_000_000


def test_reward_percentage_is_configurable() -> None:
    """Test #25: Persentase alokasi dan cap reward dapat dikonfigurasi per periode."""
    period = make_period(
        year=2026,
        month=10,
        monthly_budget=3_000_000,
        default_daily_budget=100_000,
        savings_percentage=70,
        reward_percentage=15,
        next_month_buffer_percentage=15,
        maximum_reward=250_000,
        period_closed=True,
    )
    txs = [make_tx(date(2026, 10, d), 50_000, tx_id=d) for d in range(1, 21)]  # total 1.000.000

    rw = _run_reward(period, txs, as_of=date(2026, 11, 1))

    assert rw.is_unlocked is True
    assert rw.verified_monthly_savings == 2_000_000
    # 15% x 2.000.000 = 300.000 -> cap 250.000
    assert rw.reward_allowance == 250_000
    assert rw.next_month_buffer == 300_000
    assert rw.savings_allocation == 1_450_000
    assert rw.savings_allocation + rw.reward_allowance + rw.next_month_buffer == 2_000_000


def test_reward_rounding_333333_at_10_percent_is_exact_33333_not_33300() -> None:
    """Regresi Section F: Rp333.333 dengan reward 10% -> Rp33.333 (BUKAN Rp33.300)."""
    savings, reward, buffer, cap_applied = compute_savings_allocation_split(
        333_333,
        savings_percentage=80,
        reward_percentage=10,
        next_month_buffer_percentage=10,
        maximum_reward=100_000,
    )
    assert reward == 33_333
    assert reward != 33_300
    assert buffer == 33_333
    assert savings == 266_667  # menyerap +Rp1 sisa pembulatan
    assert cap_applied is False
    assert savings + reward + buffer == 333_333


@pytest.mark.parametrize("tiny_amount", [0, 1, 2, 5, 9, 10, 11, 99])
def test_reward_allocation_very_small_and_zero_amounts(tiny_amount: int) -> None:
    """Regresi Section F: nominal nol dan sangat kecil bebas float & tanpa rupiah hilang/tercipta."""
    savings, reward, buffer, cap_applied = compute_savings_allocation_split(
        tiny_amount,
        savings_percentage=80,
        reward_percentage=10,
        next_month_buffer_percentage=10,
        maximum_reward=100_000,
    )
    assert isinstance(savings, int) and isinstance(reward, int) and isinstance(buffer, int)
    assert cap_applied is False
    assert savings >= 0 and reward >= 0 and buffer >= 0
    assert savings + reward + buffer == tiny_amount


@pytest.mark.parametrize(
    ("verified_savings", "sav_pct", "rew_pct", "buf_pct", "cap"),
    [
        (100_001, 80, 10, 10, 100_000),
        (333_333, 80, 10, 10, 100_000),
        (999_999, 75, 13, 12, 100_000),
        (103, 33, 33, 34, 100_000),
        (1, 0, 50, 50, 100_000),
        (2_500_007, 80, 10, 10, 100_000),
        (77_777, 85, 7, 8, 50_000),
    ],
)
def test_integer_rupiah_rounding_and_allocation_sum_equals_verified_savings(
    verified_savings: int,
    sav_pct: int,
    rew_pct: int,
    buf_pct: int,
    cap: int,
) -> None:
    """Test #26 & #27: Pembulatan integer rupiah konsisten, residual masuk savings, total == verified_savings."""
    savings, reward, buffer, _ = compute_savings_allocation_split(
        verified_savings,
        savings_percentage=sav_pct,
        reward_percentage=rew_pct,
        next_month_buffer_percentage=buf_pct,
        maximum_reward=cap,
    )

    assert isinstance(savings, int)
    assert isinstance(reward, int)
    assert isinstance(buffer, int)
    assert savings >= 0
    assert reward >= 0
    assert buffer >= 0
    assert reward <= cap
    # Invarian kritis: jumlah alokasi harus tepat sama dengan confirmed savings (residual ke savings)
    assert savings + reward + buffer == verified_savings
    # Pastikan residual pembulatan minimal tidak mengurangi savings di bawah floor persentasenya
    assert savings >= (verified_savings * sav_pct) // 100


def test_unused_reward_is_never_counted_as_actual_expense() -> None:
    """Reward allowance yang terbuka tetapi belum dipakai tidak pernah menambah actual expense."""
    period = make_period(
        year=2026,
        month=10,
        monthly_budget=3_000_000,
        default_daily_budget=100_000,
        period_closed=True,
    )
    txs = [make_tx(date(2026, 10, d), 80_000, tx_id=d) for d in range(1, 32)]  # total 2.480.000
    as_of = date(2026, 11, 1)

    daily = calculate_daily_summaries(period, txs, as_of_date=as_of)
    weekly = calculate_weekly_summaries(2026, 10, daily)
    forecast = calculate_forecast(period, daily, as_of_date=as_of)
    monthly = calculate_monthly_summary(period, daily, weekly, forecast, len(txs), as_of)
    rw = evaluate_reward(period, monthly, txs, as_of)

    assert rw.is_unlocked is True
    assert rw.reward_allowance == 52_000
    assert monthly.expenses_to_date == 2_480_000  # tidak ditambah 52.000!
    assert monthly.reward_expenses_to_date == 0
    assert monthly.total_cash_outflow == 2_480_000
