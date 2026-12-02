"""Unit & integration test untuk Kalender Budget Bulanan Interaktif, Auto-Seed Cold-Boot, dan Pemilih Periode."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from components.budget_calendar import (
    WEEKDAY_SHORT_LABELS,
    build_calendar_weeks_grid,
    classify_calendar_day_status,
    compute_calendar_month_stats,
    render_budget_calendar_html,
    resolve_default_calendar_date,
)
from database.bootstrap import count_core_rows, ensure_database_ready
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
    """Memastikan seluruh 5 status kalender (Hemat, No-Spend, Mepet, Over, Mendatang) terklasifikasi tepat."""
    assert classify_calendar_day_status(_make_day(date(2026, 11, 25), is_elapsed=False, is_adherent=None)) == (
        "Mendatang",
        "future",
    )
    assert classify_calendar_day_status(_make_day(date(2026, 11, 1), actual=0, closing=100_000)) == (
        "No-Spend",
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
    ) == ("Over", "over")


def test_compute_calendar_month_stats_counts_accurately() -> None:
    """Ringkasan kepatuhan bulanan menghitung Hari Hemat, Mepet, Over, No-Spend, Mendatang, dan Reward secara akurat."""
    days = [
        _make_day(date(2026, 11, 1), actual=0, closing=100_000),  # No-Spend
        _make_day(date(2026, 11, 2), actual=50_000, closing=50_000, reward=45_000),  # Hemat + Reward
        _make_day(date(2026, 11, 3), actual=90_000, closing=10_000),  # Mepet
        _make_day(date(2026, 11, 4), actual=180_000, closing=-80_000, is_adherent=False, reward=30_000),  # Over + Reward
        _make_day(date(2026, 11, 5), is_elapsed=False, is_adherent=None),  # Mendatang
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
        (2024, 2, 3),  # 1 Feb 2024 = Kamis (kabisat 29 hari)
        (2026, 2, 6),  # 1 Feb 2026 = Minggu (28 hari)
        (2026, 11, 6),  # 1 Nov 2026 = Minggu (30 hari)
        (2026, 12, 1),  # 1 Des 2026 = Selasa (31 hari)
    ],
)
def test_build_calendar_weeks_grid_monday_to_sunday_alignment(
    year: int,
    month: int,
    expected_first_col: int,
) -> None:
    """Grid kalender selalu memiliki 7 kolom (Sen–Min) dan menempatkan tiap tanggal pada hari yang tepat."""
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


def test_render_budget_calendar_html_markers_and_commonmark_safety() -> None:
    """HTML kalender memuat header Sen–Min, highlight Hari Ini, ikon ★ reward, dan tanpa indentasi blok kode."""
    days = [
        _make_day(date(2026, 11, d), actual=50_000 if d != 10 else 0, reward=55_000 if d == 15 else 0, closing=25_000 if d != 12 else -15_000)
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
    assert "Jatah:" in markup
    # Pastikan tidak ada baris berindentasi >= 4 spasi yang dapat berubah menjadi <pre><code> di CommonMark
    for line in markup.splitlines():
        assert not line.startswith("    "), f"Baris HTML terindentasi dapat rusak di Markdown: {line!r}"


def test_resolve_default_calendar_date() -> None:
    """Tanggal drill-down default mengikuti As-of Date jika di dalam bulan, atau akhir/awal bulan di luar bulan."""
    assert resolve_default_calendar_date(2026, 11, date(2026, 11, 18)) == date(2026, 11, 18)
    assert resolve_default_calendar_date(2026, 10, date(2026, 11, 18)) == date(2026, 10, 31)
    assert resolve_default_calendar_date(2026, 12, date(2026, 11, 18)) == date(2026, 12, 1)


def test_cold_boot_ensure_database_ready_auto_seeds_empty_db_idempotently(tmp_path: Path) -> None:
    """Cold-boot pada database kosong otomatis menginisialisasi & seed dummy data tanpa duplikasi saat dipanggil ulang."""
    db_file = tmp_path / "cold_boot_sandbox.db"
    assert not db_file.exists()

    first = ensure_database_ready(db_file, reference_date=date(2026, 11, 29))
    assert first["seeded"] is True
    assert first["periods"] == 4
    assert first["transactions"] > 0

    # Pemanggilan kedua bersifat idempotent dan tidak menambah/menimpa data
    second = ensure_database_ready(db_file, reference_date=date(2026, 11, 29))
    assert second["seeded"] is False
    assert second["periods"] == first["periods"]
    assert second["transactions"] == first["transactions"]


def test_cold_boot_does_not_overwrite_existing_custom_period(tmp_path: Path) -> None:
    """Jika user sudah menyimpan periode sendiri (meski 0 transaksi), auto-seed tidak menimpa database."""
    db_file = tmp_path / "custom_period_only.db"
    service = BudgetControlService.from_sqlite(db_file)
    service.save_budget_period(year=2026, month=11, monthly_budget=4_000_000, default_daily_budget=120_000)

    res = ensure_database_ready(db_file, reference_date=date(2026, 11, 29))
    assert res["seeded"] is False
    periods_cnt, tx_cnt = count_core_rows(db_file)
    assert periods_cnt == 1
    assert tx_cnt == 0


def test_resolve_default_active_period_picks_latest_open_never_2025() -> None:
    """Pemilih periode default selalu mengambil periode open terbaru, tidak pernah jatuh ke tahun 2025."""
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
