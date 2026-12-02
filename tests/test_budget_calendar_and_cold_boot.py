"""Unit & integration test untuk Kalender Budget, format rupiah ringkas, Cold-Boot, dan Pemilih Periode."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from components.budget_calendar import (
    WEEKDAY_SHORT_LABELS,
    build_calendar_weeks_grid,
    classify_calendar_day_status,
    compute_calendar_month_stats,
    format_rupiah_short,
    render_budget_calendar_html,
    resolve_default_calendar_date,
)
from database.bootstrap import (
    SANDBOX_MODE_CLEAN,
    SANDBOX_MODE_DEMO,
    count_core_rows,
    ensure_database_ready,
    get_sandbox_mode,
    load_demo_sandbox,
    reset_to_clean_zero,
)
from models.domain import BudgetPeriod, DailyBudgetSummary
from services.budget_service import BudgetControlService
from utils.date_utils import get_days_in_month
from utils.period_selection import (
    build_period_options,
    format_period_option,
    resolve_default_active_period,
)


def _make_day(
    target_date: date,
    *,
    daily_base: int = 100_000,
    opening: int = 0,
    effective: int = 100_000,
    actual: int = 0,
    reward: int = 0,
    closing: int = 100_000,
    is_elapsed: bool = True,
    is_adherent: bool | None = True,
) -> DailyBudgetSummary:
    return DailyBudgetSummary(
        target_date=target_date,
        daily_base_budget=daily_base,
        opening_rollover=opening,
        available_before_monthly_cap=daily_base + opening,
        monthly_remaining_before_today=3_000_000,
        effective_available_today=effective,
        actual_today=actual,
        reward_spending_today=reward,
        closing_rollover=closing,
        is_monthly_cap_applied=False,
        guardrail_message=None,
        is_elapsed=is_elapsed,
        is_adherent=is_adherent,
        status_label="Sesuai Budget",
        status_tone="green",
        total_cash_outflow_today=actual + reward,
        usable_opening_rollover=opening,
        rollover_guardrail_applied=False,
    )


def test_classify_calendar_day_status_all_categories() -> None:
    """Seluruh 5 status kalender (Hemat, Rp0, Mepet, Lewat, Nanti) terklasifikasi tepat."""
    assert classify_calendar_day_status(_make_day(date(2026, 11, 25), is_elapsed=False, is_adherent=None)) == (
        "Nanti",
        "future",
    )
    assert classify_calendar_day_status(_make_day(date(2026, 11, 1), actual=0, closing=100_000)) == (
        "Rp0",
        "nospend",
    )
    assert classify_calendar_day_status(_make_day(date(2026, 11, 2), actual=60_000, closing=40_000)) == (
        "Hemat",
        "hemat",
    )
    assert classify_calendar_day_status(_make_day(date(2026, 11, 3), actual=90_000, closing=10_000)) == (
        "Mepet",
        "tight",
    )
    assert classify_calendar_day_status(
        _make_day(date(2026, 11, 4), actual=40_000, closing=-10_000, is_adherent=True)
    ) == ("Mepet", "tight")
    assert classify_calendar_day_status(
        _make_day(date(2026, 11, 5), actual=150_000, closing=-50_000, is_adherent=False)
    ) == ("Lewat", "over")


def test_format_rupiah_short_keeps_exact_under_million_and_compacts_millions() -> None:
    """Format rupiah ringkas mencegah teks terpotong di sel kalender."""
    assert format_rupiah_short(0) == "Rp0"
    assert format_rupiah_short(75_000) == "Rp75.000"
    assert format_rupiah_short(815_000) == "Rp815.000"
    assert format_rupiah_short(1_000_000) == "Rp1jt"
    assert format_rupiah_short(1_250_000) == "Rp1,25jt"
    assert format_rupiah_short(-1_500_000) == "-Rp1,5jt"


def test_compute_calendar_month_stats_counts_accurately() -> None:
    """Ringkasan bulanan menghitung Hari Hemat, Mepet, Lewat Batas, Tanpa Belanja, Belum Jalan, dan Reward."""
    days = [
        _make_day(date(2026, 11, 1), actual=0, closing=100_000),
        _make_day(date(2026, 11, 2), actual=50_000, closing=50_000, reward=45_000),
        _make_day(date(2026, 11, 3), actual=90_000, closing=10_000),
        _make_day(date(2026, 11, 4), actual=180_000, closing=-80_000, is_adherent=False, reward=30_000),
        _make_day(date(2026, 11, 5), is_elapsed=False, is_adherent=None),
    ]
    stats = compute_calendar_month_stats(days)
    assert stats.no_spend_days == 1
    assert stats.hemat_days == 1
    assert stats.mepet_days == 1
    assert stats.over_days == 1
    assert stats.upcoming_days == 1
    assert stats.reward_days == 2
    assert stats.elapsed_days == 4
    assert stats.adherent_days == 3


@pytest.mark.parametrize(
    ("year", "month", "expected_first_col"),
    [
        (2024, 2, 3),
        (2026, 2, 6),
        (2026, 11, 6),
        (2026, 12, 1),
    ],
)
def test_build_calendar_weeks_grid_monday_to_sunday_alignment(
    year: int,
    month: int,
    expected_first_col: int,
) -> None:
    """Grid kalender selalu 7 kolom (Sen s/d Min) dengan posisi hari yang tepat."""
    total_days = get_days_in_month(year, month)
    summaries = [_make_day(date(year, month, d)) for d in range(1, total_days + 1)]

    weeks = build_calendar_weeks_grid(year, month, summaries)
    assert len(weeks) >= 4
    seen_dates: list[date] = []
    for week in weeks:
        assert len(week) == 7
        for col_idx, cell in enumerate(week):
            if cell is not None:
                assert cell.target_date.weekday() == col_idx
                seen_dates.append(cell.target_date)

    assert len(seen_dates) == total_days
    assert weeks[0][expected_first_col] is not None
    assert weeks[0][expected_first_col].target_date == date(year, month, 1)


def test_render_budget_calendar_html_clean_future_days_and_commonmark_safety() -> None:
    """Tanggal mendatang hanya menampilkan budget dasar (tanpa proyeksi jutaan) dan aman untuk CommonMark."""
    days = [
        _make_day(
            date(2026, 11, d),
            daily_base=100_000,
            effective=2_900_000 if d > 20 else 120_000,
            actual=50_000 if d <= 20 and d != 10 else 0,
            reward=55_000 if d == 15 else 0,
            closing=25_000 if d != 12 else -15_000,
            is_elapsed=(d <= 20),
            is_adherent=(True if d <= 20 else None),
        )
        for d in range(1, 31)
    ]
    markup = render_budget_calendar_html(
        2026,
        11,
        days,
        reference_date=date(2026, 11, 20),
        selected_date=date(2026, 11, 15),
    )

    for weekday in WEEKDAY_SHORT_LABELS:
        assert f">{weekday}<" in markup
    assert "pfa-today" in markup
    assert "Hari Ini" in markup
    assert "pfa-selected" in markup
    assert "★" in markup
    assert "+Rp25.000" in markup
    assert "-Rp15.000" in markup
    assert "Budget dasar" in markup
    assert "Belum jalan" in markup
    # Pastikan proyeksi jutaan pada hari mendatang tidak ditampilkan di sel kalender
    assert "Rp2,9jt" not in markup
    assert "Rp2.900.000" not in markup
    for line in markup.splitlines():
        assert not line.startswith("    "), f"Baris HTML terindentasi dapat rusak di Markdown: {line!r}"


def test_resolve_default_calendar_date() -> None:
    """Tanggal detail awal mengikuti tanggal acuan jika di dalam bulan, atau akhir/awal bulan di luar bulan."""
    assert resolve_default_calendar_date(2026, 11, date(2026, 11, 18)) == date(2026, 11, 18)
    assert resolve_default_calendar_date(2026, 10, date(2026, 11, 18)) == date(2026, 10, 31)
    assert resolve_default_calendar_date(2026, 12, date(2026, 11, 18)) == date(2026, 12, 1)


def test_cold_boot_and_clean_zero_sandbox_mode(tmp_path: Path) -> None:
    """Cold-boot mengisi data contoh sekali; Mulai dari 0 mengunci mode clean agar tidak isi ulang saat refresh."""
    db_file = tmp_path / "cold_boot_sandbox.db"
    assert not db_file.exists()

    first = ensure_database_ready(db_file, reference_date=date(2026, 11, 29))
    assert first["seeded"] is True
    assert first["sandbox_mode"] == SANDBOX_MODE_DEMO
    assert first["periods"] == 4
    assert first["transactions"] > 0

    # Pemanggilan ulang tetap idempotent
    second = ensure_database_ready(db_file, reference_date=date(2026, 11, 29))
    assert second["seeded"] is False

    # Reset Mulai dari 0 mengosongkan semua data demo dan mengunci sandbox_mode = 'clean'
    clean_res = reset_to_clean_zero(db_file)
    assert clean_res["sandbox_mode"] == SANDBOX_MODE_CLEAN
    assert get_sandbox_mode(db_file) == SANDBOX_MODE_CLEAN
    assert count_core_rows(db_file) == (0, 0)

    # Refresh / cold-boot ulang TIDAK boleh mengisi ulang data contoh
    after_refresh = ensure_database_ready(db_file, reference_date=date(2026, 11, 29))
    assert after_refresh["seeded"] is False
    assert after_refresh["sandbox_mode"] == SANDBOX_MODE_CLEAN
    assert after_refresh["periods"] == 0
    assert after_refresh["transactions"] == 0
    assert after_refresh["accounts"] == 0

    # Isi Data Contoh mengembalikan simulasi dan mode demo
    demo_res = load_demo_sandbox(db_file, reference_date=date(2026, 11, 29))
    assert demo_res["sandbox_mode"] == SANDBOX_MODE_DEMO
    assert get_sandbox_mode(db_file) == SANDBOX_MODE_DEMO
    assert demo_res["periods_created"] == 4


def test_cold_boot_does_not_overwrite_existing_custom_period(tmp_path: Path) -> None:
    """Jika pengguna sudah menyimpan periode sendiri, auto-seed tidak menimpa database."""
    db_file = tmp_path / "custom_period_only.db"
    service = BudgetControlService.from_sqlite(db_file)
    service.save_budget_period(year=2026, month=11, monthly_budget=4_000_000, default_daily_budget=120_000)

    res = ensure_database_ready(db_file, reference_date=date(2026, 11, 29))
    assert res["seeded"] is False
    periods_cnt, tx_cnt = count_core_rows(db_file)
    assert periods_cnt == 1
    assert tx_cnt == 0


def test_resolve_default_active_period_picks_latest_open_never_2025() -> None:
    """Pemilih periode default selalu mengambil bulan terbuka terbaru, bukan 2025."""
    periods = [
        BudgetPeriod(id=1, year=2026, month=8, monthly_budget=3_000_000, default_daily_budget=100_000, period_closed=False),
        BudgetPeriod(id=2, year=2026, month=9, monthly_budget=2_800_000, default_daily_budget=90_000, period_closed=False),
        BudgetPeriod(id=3, year=2026, month=10, monthly_budget=3_000_000, default_daily_budget=100_000, period_closed=True),
        BudgetPeriod(id=4, year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000, period_closed=False),
    ]
    today = date(2026, 11, 29)
    assert resolve_default_active_period(periods, today) == (2026, 11)
    assert format_period_option((2026, 11), periods, today) == "November 2026 (Aktif)"
    assert format_period_option((2026, 10), periods, today) == "Oktober 2026 (Tertutup)"
    assert format_period_option((2026, 9), periods, today) == "September 2026 (Terbuka)"

    options = build_period_options(periods, date(2026, 12, 2))
    assert options == [(2026, 11), (2026, 10), (2026, 9), (2026, 8)]
    assert all(y != 2025 for y, _ in options)
