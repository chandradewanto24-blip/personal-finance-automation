"""Smoke test halaman-halaman Streamlit menggunakan AppTest pada temporary database terpisah."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from database.seed import load_dummy_data

PROJECT_ROOT = Path(__file__).resolve().parent.parent

PAGE_FILES: tuple[str, ...] = (
    "pages/dashboard.py",
    "pages/budget_setup.py",
    "pages/record_expense.py",
    "pages/transactions.py",
    "pages/daily_summary.py",
    "pages/weekly_summary.py",
    "pages/monthly_kpi_forecast.py",
    "pages/reward_center.py",
    "pages/settings.py",
)


@pytest.mark.parametrize("page_path", PAGE_FILES)
def test_streamlit_page_renders_without_exception(
    page_path: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Memastikan setiap halaman Streamlit berjalan tanpa runtime exception pada dummy DB terisolasi."""
    db_file = tmp_path / "ui_smoke_dummy.db"
    ref_date = date(2026, 11, 29)
    load_dummy_data(db_file, reference_date=ref_date, replace_existing=True)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / page_path, default_timeout=20)
    at.session_state["active_year"] = 2026
    at.session_state["active_month"] = 11
    at.session_state["reference_date"] = ref_date
    at.run()

    assert not at.exception, f"Halaman {page_path} memicu exception: {at.exception}"


def test_app_entry_point_renders_without_exception(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Memastikan app.py sebagai entry point utama terbuka tanpa exception."""
    db_file = tmp_path / "app_entry_dummy.db"
    ref_date = date(2026, 11, 29)
    load_dummy_data(db_file, reference_date=ref_date, replace_existing=True)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / "app.py", default_timeout=20)
    at.run()

    assert not at.exception, f"app.py memicu exception: {at.exception}"
