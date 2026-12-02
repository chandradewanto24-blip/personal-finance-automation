"""Pengujian Phase 2 Modul A — Kontrol Rollover Lanjutan (Rollover Guardrails)."""

from __future__ import annotations

from datetime import date

import pytest

from models.validators import ValidationError
from services.budget_engine import calculate_daily_summaries
from services.budget_service import BudgetControlService
from tests.conftest import make_period, make_tx


def test_rollover_release_percentage_50_percent_caps_positive_rollover_only() -> None:
    """rollover_release_percentage=50 hanya melepas 50% rollover positif dan membiarkan defisit 100% penuh."""
    period = make_period(
        year=2026,
        month=11,
        monthly_budget=3_000_000,
        default_daily_budget=100_000,
    )
    period.rollover_release_percentage = 50

    txs = [
        # Hari 1: belanja Rp0 -> closing_rollover = +100.000
        # Hari 2: opening +100.000 -> 50% dilepas = +50.000 -> effective_available = 150.000
        # Belanja Hari 2 = Rp260.000 -> closing_rollover = (100k + 100k) - 260k = -60.000
        make_tx(date(2026, 11, 2), 260_000, tx_id=1),
        # Hari 3: opening -60.000 (DEFISIT -> tidak dikurangi persentase!) -> effective_available = 40.000
        make_tx(date(2026, 11, 3), 30_000, tx_id=2),
    ]

    daily = calculate_daily_summaries(period, txs, as_of_date=date(2026, 11, 3))
    d1, d2, d3 = daily[0], daily[1], daily[2]

    assert d1.closing_rollover == 100_000

    assert d2.opening_rollover == 100_000
    assert d2.usable_opening_rollover == 50_000
    assert d2.effective_available_today == 150_000
    assert d2.rollover_guardrail_applied is True
    assert d2.is_monthly_cap_applied is False
    assert d2.guardrail_message is not None and "release 50%" in d2.guardrail_message
    assert d2.closing_rollover == -60_000

    # Defisit tetap penuh 100% (-60.000), bukan -30.000
    assert d3.opening_rollover == -60_000
    assert d3.usable_opening_rollover == -60_000
    assert d3.effective_available_today == 40_000
    assert d3.rollover_guardrail_applied is False
    assert d3.is_adherent is True


def test_max_daily_rollover_cap_limits_positive_rollover_per_day() -> None:
    """max_daily_rollover_cap=150.000 membatasi pelepasan rollover positif harian meski akumulasi lebih besar."""
    period = make_period(
        year=2026,
        month=11,
        monthly_budget=3_000_000,
        default_daily_budget=100_000,
    )
    period.max_daily_rollover_cap = 150_000

    # 3 hari tanpa pengeluaran -> Hari 4 punya opening_rollover = +300.000
    daily = calculate_daily_summaries(period, [], as_of_date=date(2026, 11, 4))
    d4 = daily[3]

    assert d4.opening_rollover == 300_000
    assert d4.usable_opening_rollover == 150_000
    assert d4.effective_available_today == 250_000  # 100k base + 150k cap
    assert d4.rollover_guardrail_applied is True
    assert d4.is_monthly_cap_applied is False
    assert d4.guardrail_message is not None and "cap harian" in d4.guardrail_message


def test_protected_savings_buffer_locks_rollover_and_monthly_capacity() -> None:
    """protected_savings_buffer mengunci nominal dari rollover positif sekaligus melindungi sisa bulanan."""
    period = make_period(
        year=2026,
        month=11,
        monthly_budget=500_000,
        default_daily_budget=100_000,
    )
    period.protected_savings_buffer = 100_000

    # Hari 1: belanja 0 -> closing +100k
    # Hari 2: opening +100k dikurangi protected 100k -> usable 0 -> effective 100k. Belanja 360k!
    # Hari 3: monthly_remaining_before = 500k - 360k = 140k; spendable = 140k - 100k = 40k!
    txs = [make_tx(date(2026, 11, 2), 360_000, tx_id=1)]
    daily = calculate_daily_summaries(period, txs, as_of_date=date(2026, 11, 3))
    d2, d3 = daily[1], daily[2]

    assert d2.opening_rollover == 100_000
    assert d2.usable_opening_rollover == 0
    assert d2.effective_available_today == 100_000
    assert d2.rollover_guardrail_applied is True

    # Di Hari 3, closing Hari 2 = (100k + 100k) - 360k = -160k -> usable_available = 100k - 160k = -60k <= 40k
    assert d3.effective_available_today <= max(0, d3.monthly_remaining_before_today)

    # Uji kasus di mana monthly_remaining positif tetapi hampir menyentuh protected_savings_buffer
    period2 = make_period(
        year=2026,
        month=11,
        monthly_budget=500_000,
        default_daily_budget=100_000,
    )
    period2.protected_savings_buffer = 100_000
    txs2 = [
        make_tx(date(2026, 11, 1), 100_000, tx_id=1),
        make_tx(date(2026, 11, 2), 100_000, tx_id=2),
        make_tx(date(2026, 11, 3), 100_000, tx_id=3),
        make_tx(date(2026, 11, 4), 60_000, tx_id=4),
    ]
    # Total keluar 4 hari = 360k -> sisa bulanan Hari 5 = 140k, dikurangi protected 100k -> max 40k!
    daily2 = calculate_daily_summaries(period2, txs2, as_of_date=date(2026, 11, 5))
    d5 = daily2[4]
    assert d5.monthly_remaining_before_today == 140_000
    assert d5.effective_available_today == 40_000
    assert d5.effective_available_today <= max(0, d5.monthly_remaining_before_today)
    assert d5.is_monthly_cap_applied is True
    assert d5.rollover_guardrail_applied is True


def test_combined_guardrails_respect_monthly_remaining_invariant() -> None:
    """Kombinasi ketiga guardrail tetap menjaga invariant effective_available_today <= max(0, monthly_remaining_before_today)."""
    period = make_period(
        year=2026,
        month=11,
        monthly_budget=1_000_000,
        default_daily_budget=100_000,
    )
    period.rollover_release_percentage = 50
    period.max_daily_rollover_cap = 150_000
    period.protected_savings_buffer = 50_000

    # Hari 1..5 belanja 0 -> Hari 6 opening +500k
    # after_protected = 450k -> 50% = 225k -> cap 150k -> usable_opening = 150k -> effective = 250k
    daily = calculate_daily_summaries(period, [], as_of_date=date(2026, 11, 10))
    d6 = daily[5]
    assert d6.opening_rollover == 500_000
    assert d6.usable_opening_rollover == 150_000
    assert d6.effective_available_today == 250_000

    for day in daily:
        assert day.effective_available_today <= max(0, day.monthly_remaining_before_today)


def test_rollover_guardrails_persistence_and_validation(
    service: BudgetControlService,
) -> None:
    """Konfigurasi guardrail tersimpan di SQLite (budget_periods & application_settings) dan divalidasi ketat."""
    saved = service.save_budget_period(
        year=2026,
        month=11,
        monthly_budget=3_000_000,
        default_daily_budget=100_000,
        rollover_release_percentage=50,
        max_daily_rollover_cap=150_000,
        protected_savings_buffer=250_000,
    )
    loaded = service.get_budget_period(2026, 11)
    assert loaded is not None
    assert loaded.rollover_release_percentage == 50
    assert loaded.max_daily_rollover_cap == 150_000
    assert loaded.protected_savings_buffer == 250_000
    assert saved.rollover_release_percentage == 50

    # Default sistem di application_settings juga memengaruhi periode baru yang belum tersimpan
    service.update_system_defaults(
        default_monthly_budget=3_000_000,
        default_daily_budget=100_000,
        default_savings_percentage=80,
        default_reward_percentage=10,
        default_next_month_buffer_percentage=10,
        default_maximum_reward=100_000,
        reward_min_adherence_pct=80.0,
        default_rollover_release_percentage=60,
        default_max_daily_rollover_cap=120_000,
        default_protected_savings_buffer=200_000,
    )
    default_dec, is_saved = service.get_or_default_budget_period(2026, 12)
    assert is_saved is False
    assert default_dec.rollover_release_percentage == 60
    assert default_dec.max_daily_rollover_cap == 120_000
    assert default_dec.protected_savings_buffer == 200_000

    # Validasi menolak persentase di luar 0..100, float, dan protected buffer > monthly budget
    with pytest.raises(ValidationError, match="rollover_release_percentage"):
        service.save_budget_period(
            year=2026,
            month=12,
            monthly_budget=3_000_000,
            default_daily_budget=100_000,
            rollover_release_percentage=120,
        )
    with pytest.raises(ValidationError, match="Protected savings buffer"):
        service.save_budget_period(
            year=2026,
            month=12,
            monthly_budget=1_000_000,
            default_daily_budget=50_000,
            protected_savings_buffer=1_500_000,
        )
    with pytest.raises(ValidationError, match="float|desimal"):
        service.save_budget_period(
            year=2026,
            month=12,
            monthly_budget=3_000_000,
            default_daily_budget=100_000,
            max_daily_rollover_cap=150_000.5,  # type: ignore[arg-type]
        )
