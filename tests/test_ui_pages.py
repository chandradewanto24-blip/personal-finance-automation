"""Smoke & interactive UI test untuk 5 halaman fokus Streamlit, cold-boot auto-seed, dan Kalender Budget."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from database.bootstrap import count_core_rows
from database.seed import load_dummy_data

PROJECT_ROOT = Path(__file__).resolve().parent.parent

PAGE_FILES: tuple[str, ...] = (
    "pages/command_center.py",
    "pages/transactions_hub.py",
    "pages/wallets_ledger.py",
    "pages/analytics_reward.py",
    "pages/settings_hub.py",
)


@pytest.mark.parametrize("page_path", PAGE_FILES)
def test_streamlit_page_renders_without_exception(
    page_path: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Memastikan seluruh 5 workspace fokus berjalan tanpa runtime exception pada dummy DB terisolasi."""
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
    """Memastikan app.py sebagai entry point 5 workspace terbuka tanpa exception."""
    db_file = tmp_path / "app_entry_dummy.db"
    ref_date = date(2026, 11, 29)
    load_dummy_data(db_file, reference_date=ref_date, replace_existing=True)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / "app.py", default_timeout=20)
    at.run()

    assert not at.exception, f"app.py memicu exception: {at.exception}"
    assert at.session_state["active_year"] == 2026
    assert at.session_state["active_month"] == 11


def test_app_cold_boot_auto_seeds_empty_db_without_empty_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cold-boot pada database kosong otomatis seed dummy data dan memilih periode open terbaru tanpa pesan kosong."""
    db_file = tmp_path / "cold_boot_fresh_cloud.db"
    assert not db_file.exists()
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / "app.py", default_timeout=25)
    at.run()

    assert not at.exception, f"Cold-boot app.py memicu exception: {at.exception}"
    periods_cnt, tx_cnt = count_core_rows(db_file)
    assert periods_cnt == 4
    assert tx_cnt > 0
    assert at.session_state["active_year"] >= date.today().year
    assert at.session_state["active_year"] != 2025

    all_warnings = " ".join(w.value for w in at.warning)
    all_markdowns = " ".join(m.value for m in at.markdown)
    assert "Belum ada periode budget tersimpan" not in all_warnings
    assert "Belum ada periode budget tersimpan" not in all_markdowns


def test_command_center_renders_calendar_and_date_drilldown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Command Center merender Hero Card, Kalender Sen–Min, summary pills, dan drill-down tanggal terpilih."""
    db_file = tmp_path / "command_center_calendar.db"
    ref_date = date(2026, 11, 29)
    load_dummy_data(db_file, reference_date=ref_date, replace_existing=True)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / "pages/command_center.py", default_timeout=20)
    at.session_state["active_year"] = 2026
    at.session_state["active_month"] = 11
    at.session_state["reference_date"] = ref_date
    at.session_state["cal_pick_2026_11"] = date(2026, 11, 14)
    at.run()

    assert not at.exception, f"command_center.py memicu exception: {at.exception}"
    rendered_md = " ".join(m.value for m in at.markdown)
    assert "Sisa Jatah Hari Ini" in rendered_md
    assert "pfa-cal-wrap" in rendered_md
    assert "Hari Hemat:" in rendered_md
    assert "Hari Over-Budget:" in rendered_md
    assert "No-Spend Days:" in rendered_md
    assert "14 November 2026" in rendered_md


def test_analytics_reward_shows_phase2_disbursement_on_closed_unlocked_period(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Halaman Analitik & Reward pada periode M-1 (tertutup & unlocked) menampilkan panel penyaluran Phase 2 tanpa error."""
    db_file = tmp_path / "reward_disburse_ui_dummy.db"
    ref_date = date(2026, 11, 29)
    load_dummy_data(db_file, reference_date=ref_date, replace_existing=True)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / "pages/analytics_reward.py", default_timeout=20)
    at.session_state["active_year"] = 2026
    at.session_state["active_month"] = 10
    at.session_state["reference_date"] = ref_date
    at.run()

    assert not at.exception, f"analytics_reward.py (M-1) memicu exception: {at.exception}"
    subheaders = " ".join(s.value for s in at.subheader)
    assert "Penyaluran Alokasi ke Akun Tabungan & Dompet Reward" in subheaders


def test_transactions_hub_quick_input_renders_preview_without_exception(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Halaman Transaksi & Auto-Input merender pratinjau Quick-Input tanpa error."""
    db_file = tmp_path / "tx_hub_ui_dummy.db"
    ref_date = date(2026, 11, 29)
    load_dummy_data(db_file, reference_date=ref_date, replace_existing=True)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / "pages/transactions_hub.py", default_timeout=20)
    at.session_state["active_year"] = 2026
    at.session_state["active_month"] = 11
    at.session_state["reference_date"] = ref_date
    at.session_state["quick_input_text"] = "tf bca ke gopay 200rb admin 2500"
    at.run()

    assert not at.exception, f"transactions_hub.py memicu exception: {at.exception}"
