"""Pengujian service-level untuk seluruh 8 Skenario User Acceptance Testing (Section J)."""

from __future__ import annotations

from datetime import date

from services.budget_service import BudgetControlService


def test_uat_scenarios_1_2_3_rollover_deficit_and_day3_available(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """UAT Skenario 1, 2, dan 3: rollover positif, defisit overspending, dan available Hari 3."""
    service.save_budget_period(year=2026, month=6, monthly_budget=3_000_000, default_daily_budget=100_000)

    # Skenario 1: Hari 1 expense Rp70.000 -> expected closing rollover Rp30.000
    service.record_expense(
        transaction_date=date(2026, 6, 1),
        amount=70_000,
        category_id=default_category_id,
        description="UAT Hari 1 (dummy)",
    )
    # Skenario 2: Hari 2 opening Rp30.000, available Rp130.000, actual Rp150.000 -> closing -Rp20.000
    service.record_expense(
        transaction_date=date(2026, 6, 2),
        amount=150_000,
        category_id=default_category_id,
        description="UAT Hari 2 (dummy)",
    )

    snap = service.get_dashboard_snapshot(2026, 6, as_of_date=date(2026, 6, 3))
    day1, day2, day3 = snap.daily_summaries[0], snap.daily_summaries[1], snap.daily_summaries[2]

    # Skenario 1
    assert day1.daily_base_budget == 100_000
    assert day1.actual_today == 70_000
    assert day1.closing_rollover == 30_000

    # Skenario 2
    assert day2.opening_rollover == 30_000
    assert day2.effective_available_today == 130_000
    assert day2.actual_today == 150_000
    assert day2.closing_rollover == -20_000

    # Skenario 3: Hari 3 expected available Rp80.000
    assert day3.opening_rollover == -20_000
    assert day3.effective_available_today == 80_000


def test_uat_scenario_4_core_reward_and_total_cash_outflow(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """UAT Skenario 4: core Rp2.500.000 + reward Rp100.000 -> total cash outflow Rp2.600.000."""
    service.save_budget_period(year=2026, month=6, monthly_budget=3_000_000, default_daily_budget=100_000)
    for day in range(1, 26):
        service.record_expense(
            transaction_date=date(2026, 6, day),
            amount=100_000,
            category_id=default_category_id,
            description=f"UAT Core hari {day} (dummy)",
            is_reward=False,
        )
    service.record_expense(
        transaction_date=date(2026, 6, 15),
        amount=100_000,
        category_id=default_category_id,
        description="UAT Reward (dummy)",
        is_reward=True,
    )

    snap = service.get_dashboard_snapshot(2026, 6, as_of_date=date(2026, 7, 1))
    assert snap.monthly_summary.core_budget_expense == 2_500_000
    assert snap.monthly_summary.reward_expense == 100_000
    assert snap.monthly_summary.total_cash_outflow == 2_600_000


def test_uat_scenario_5_weekly_closing_rollover_not_summed(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """UAT Skenario 5: Day 1 closing Rp30.000 + Day 2 closing Rp20.000 -> weekly closing Rp20.000."""
    service.save_budget_period(year=2026, month=6, monthly_budget=3_000_000, default_daily_budget=100_000)
    service.record_expense(
        transaction_date=date(2026, 6, 1),
        amount=70_000,
        category_id=default_category_id,
        description="UAT Minggu Day 1 (dummy)",
    )
    service.record_expense(
        transaction_date=date(2026, 6, 2),
        amount=110_000,
        category_id=default_category_id,
        description="UAT Minggu Day 2 (dummy)",
    )

    snap = service.get_dashboard_snapshot(2026, 6, as_of_date=date(2026, 6, 2))
    assert snap.daily_summaries[0].closing_rollover == 30_000
    assert snap.daily_summaries[1].closing_rollover == 20_000
    assert snap.weekly_summaries[0].closing_rollover == 20_000


def test_uat_scenarios_6_7_8_open_close_unlock_and_reopen_lock(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """UAT Skenario 6, 7, 8: period terbuka -> locked; ditutup -> unlocked; dibuka kembali -> locked."""
    service.save_budget_period(year=2026, month=6, monthly_budget=3_000_000, default_daily_budget=100_000)
    for day in range(1, 31):
        service.record_expense(
            transaction_date=date(2026, 6, day),
            amount=80_000,
            category_id=default_category_id,
            description=f"UAT Juni hari {day} (dummy)",
        )
    as_of = date(2026, 7, 5)

    # Skenario 6: period terbuka -> reward locked
    snap_open = service.get_dashboard_snapshot(2026, 6, as_of_date=as_of)
    assert snap_open.reward_evaluation.is_unlocked is False

    # Skenario 7: period ditutup & syarat terpenuhi -> reward unlocked
    service.close_budget_period(2026, 6, confirmed=True, as_of_date=as_of)
    snap_closed = service.get_dashboard_snapshot(2026, 6, as_of_date=as_of)
    assert snap_closed.reward_evaluation.is_unlocked is True
    assert snap_closed.reward_evaluation.reward_allowance == 60_000  # 10% x 600.000

    # Skenario 8: period dibuka kembali -> reward locked kembali
    service.reopen_budget_period(2026, 6)
    snap_reopened = service.get_dashboard_snapshot(2026, 6, as_of_date=as_of)
    assert snap_reopened.reward_evaluation.is_unlocked is False
    assert snap_reopened.reward_evaluation.reward_allowance == 0
