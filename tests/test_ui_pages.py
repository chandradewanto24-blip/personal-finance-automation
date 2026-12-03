"""Smoke, interactive UI, clean-zero onboarding, dan copy hygiene test untuk 5 halaman Streamlit."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from database.bootstrap import count_core_rows, reset_to_clean_zero
from database.seed import load_dummy_data

PROJECT_ROOT = Path(__file__).resolve().parent.parent

PAGE_FILES: tuple[str, ...] = (
    "pages/command_center.py",
    "pages/transactions_hub.py",
    "pages/wallets_ledger.py",
    "pages/analytics_reward.py",
    "pages/settings_hub.py",
)

UI_SOURCE_FILES: tuple[str, ...] = (
    "app.py",
    *PAGE_FILES,
    "components/__init__.py",
    "components/budget_calendar.py",
    "components/charts.py",
    "components/metrics.py",
    "components/quick_input.py",
    "components/section_nav.py",
    "components/sidebar.py",
    "components/styles.py",
    "utils/__init__.py",
    "utils/date_utils.py",
    "utils/formatting.py",
    "utils/ui_theme.py",
    "utils/period_selection.py",
    "config/settings.py",
)

DOC_FILES: tuple[str, ...] = (
    "README.md",
    "docs/PRODUCT_REQUIREMENTS.md",
    "docs/ARCHITECTURE.md",
    "docs/BUDGET_RULES.md",
    "docs/DATA_MODEL.md",
    "docs/DECISIONS.md",
    "docs/TEST_PLAN.md",
)


@pytest.mark.parametrize("page_path", PAGE_FILES)
def test_streamlit_page_renders_without_exception(
    page_path: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Seluruh 5 halaman berjalan tanpa runtime exception pada dummy DB terisolasi."""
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
    """app.py terbuka tanpa exception, memilih periode aktif terbaru, dan memakai bahasa ramah."""
    db_file = tmp_path / "app_entry_dummy.db"
    ref_date = date(2026, 11, 29)
    load_dummy_data(db_file, reference_date=ref_date, replace_existing=True)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / "app.py", default_timeout=20)
    at.run()

    assert not at.exception, f"app.py memicu exception: {at.exception}"
    assert at.session_state["active_year"] == 2026
    assert at.session_state["active_month"] == 11

    sidebar_md = " ".join(m.value for m in at.sidebar.markdown)
    sidebar_cap = " ".join(c.value for c in at.sidebar.caption)
    sidebar_btns = [b.label for b in at.sidebar.button]
    assert "Atur budget harian &amp; catatan rekening" in sidebar_md
    assert "Mode Simulasi" in sidebar_md
    assert "Ini masih pakai data contoh, jangan isi data rekening asli dulu." in sidebar_cap
    assert "Reset ke 0 (Mode Trial)" in sidebar_btns
    assert "Isi Data Contoh" in sidebar_btns


def test_sidebar_period_switch_updates_active_month(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Memastikan perpindahan dropdown periode di sidebar dan request_period_switch mengubah bulan aktif."""
    db_file = tmp_path / "sidebar_switch_dummy.db"
    ref_date = date(2026, 11, 29)
    load_dummy_data(db_file, reference_date=ref_date, replace_existing=True)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    script = (
        "from components.sidebar import render_shared_sidebar, request_period_switch\n"
        "import streamlit as st\n"
        "y, m, _ = render_shared_sidebar()\n"
        "st.write(f'ACTIVE={y}-{m:02d}')\n"
        "if st.button('JumpSep'):\n"
        "    request_period_switch(2026, 9)\n"
        "    st.rerun()\n"
    )
    at = AppTest.from_string(script, default_timeout=20).run()
    assert not at.exception
    assert at.session_state["active_year"] == 2026
    assert at.session_state["active_month"] == 11

    at.sidebar.selectbox[0].select_index(1).run()
    assert not at.exception
    assert at.session_state["active_year"] == 2026
    assert at.session_state["active_month"] == 10

    at.button[0].click().run()
    assert not at.exception
    assert at.session_state["active_year"] == 2026
    assert at.session_state["active_month"] == 9


def test_sidebar_reset_to_zero_one_click_confirm_persists_across_reload(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tombol Reset ke 0 (Mode Trial) di sidebar menghapus semua data jadi 0 dan bertahan saat reload."""
    db_file = tmp_path / "sidebar_reset_trial_dummy.db"
    ref_date = date(2026, 11, 29)
    load_dummy_data(db_file, reference_date=ref_date, replace_existing=True)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / "app.py", default_timeout=25).run()
    assert not at.exception
    assert count_core_rows(db_file)[0] == 4

    # Klik tombol Reset ke 0 (Mode Trial) di sidebar lalu konfirmasi 1 klik
    reset_btn = next(b for b in at.sidebar.button if b.label == "Reset ke 0 (Mode Trial)")
    reset_btn.click().run()
    assert not at.exception

    confirm_btn = next(b for b in at.sidebar.button if b.label == "Ya, Reset ke 0")
    confirm_btn.click().run()
    assert not at.exception
    assert count_core_rows(db_file) == (0, 0)

    # Sesi baru (simulasi refresh) harus tetap 0 dan menampilkan Mode Pribadi
    at2 = AppTest.from_file(PROJECT_ROOT / "app.py", default_timeout=25).run()
    assert not at2.exception
    assert count_core_rows(db_file) == (0, 0)
    assert "Mode Pribadi" in " ".join(m.value for m in at2.sidebar.markdown)


def test_app_cold_boot_auto_seeds_empty_db_without_empty_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cold-boot pada database baru otomatis memuat data contoh dan memilih bulan aktif terbaru."""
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


def test_clean_zero_mode_persists_and_shows_three_step_onboarding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Setelah Mulai dari 0, refresh tidak mengisi ulang data contoh dan menampilkan panduan 3 langkah."""
    db_file = tmp_path / "clean_zero_ui_dummy.db"
    load_dummy_data(db_file, reference_date=date(2026, 11, 29), replace_existing=True)
    reset_to_clean_zero(db_file)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / "app.py", default_timeout=25)
    at.run()

    assert not at.exception, f"Clean-zero app.py memicu exception: {at.exception}"
    assert count_core_rows(db_file) == (0, 0)

    rendered_md = " ".join(m.value for m in at.markdown)
    sidebar_md = " ".join(m.value for m in at.sidebar.markdown)
    assert "Mode Pribadi" in sidebar_md
    assert "Tambah Akun &amp; Saldo Awal" in rendered_md
    assert "Atur Target Budget Bulanan" in rendered_md
    assert "Sesuaikan Kategori" in rendered_md
    assert "Target budget bulan ini masih Rp0" in rendered_md


def test_command_center_renders_two_column_calendar_and_quick_edit_panels(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Halaman utama merender Hero Card, Kalender, Panel Detail, dan tombol cepat ubah budget/saldo."""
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
    assert "Tanpa Belanja:" in rendered_md
    assert "Detail Tanggal" in rendered_md
    assert "14 November 2026" in rendered_md
    assert "Terpakai dari Budget" in rendered_md
    assert "Total Pengeluaran" in rendered_md

    # Buka panel cepat Ubah Target Budget lalu Ubah Saldo Awal Akun
    next(b for b in at.button if b.label == "Ubah Target Budget").click().run()
    assert not at.exception
    assert "Ubah Cepat Target Budget" in " ".join(m.value for m in at.markdown)

    next(b for b in at.button if b.label == "Ubah Saldo Awal Akun").click().run()
    assert not at.exception
    assert "Ubah Cepat Saldo Awal Akun" in " ".join(m.value for m in at.markdown)


def test_wallets_ledger_inline_edit_delete_and_stateful_section_nav(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dompet & Saldo merender kartu native dengan tombol Edit & Hapus langsung tanpa lompat tab."""
    db_file = tmp_path / "wallets_interactive_dummy.db"
    ref_date = date(2026, 11, 29)
    load_dummy_data(db_file, reference_date=ref_date, replace_existing=True)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / "pages/wallets_ledger.py", default_timeout=20)
    at.session_state["active_year"] = 2026
    at.session_state["active_month"] = 11
    at.session_state["reference_date"] = ref_date
    at.run()
    assert not at.exception

    # Pindah ke bagian Tambah Akun Baru lalu klik Edit pada kartu akun -> bagian aktif TIDAK lompat balik
    next(b for b in at.button if b.label == "Tambah Akun Baru").click().run()
    assert not at.exception
    assert at.session_state["wallets_active_section"] == "Tambah Akun Baru"

    edit_btns = [b for b in at.button if b.label == "Edit"]
    assert len(edit_btns) >= 6
    edit_btns[0].click().run()
    assert not at.exception
    assert at.session_state["wallets_active_section"] == "Tambah Akun Baru"
    assert "Edit Akun:" in " ".join(m.value for m in at.markdown)


def test_transactions_hub_stays_on_history_and_switches_edit_rows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Transaksi tetap berada di Riwayat Transaksi saat Edit/Hapus diklik dan form langsung berubah."""
    db_file = tmp_path / "tx_history_stateful_dummy.db"
    ref_date = date(2026, 11, 29)
    load_dummy_data(db_file, reference_date=ref_date, replace_existing=True)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / "pages/transactions_hub.py", default_timeout=20)
    at.session_state["active_year"] = 2026
    at.session_state["active_month"] = 11
    at.session_state["reference_date"] = ref_date
    at.run()
    assert not at.exception

    next(b for b in at.button if b.label == "Riwayat Transaksi").click().run()
    assert not at.exception
    assert at.session_state["tx_active_section"] == "Riwayat Transaksi"

    edit_btns = [b for b in at.button if b.label == "Edit"]
    assert len(edit_btns) >= 2

    # Klik Edit pada baris pertama
    edit_btns[0].click().run()
    assert not at.exception
    assert at.session_state["tx_active_section"] == "Riwayat Transaksi"
    first_id = at.session_state["tx_editing_id"]

    # Klik Edit pada baris kedua -> form langsung pindah ke transaksi kedua
    edit_btns = [b for b in at.button if b.label == "Edit"]
    edit_btns[1].click().run()
    assert not at.exception
    assert at.session_state["tx_active_section"] == "Riwayat Transaksi"
    assert at.session_state["tx_editing_id"] != first_id


def test_analytics_reward_shows_phase2_disbursement_on_closed_unlocked_period(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Halaman Analitik & Reward pada periode tertutup & terbuka reward menampilkan panel pindah dana."""
    db_file = tmp_path / "reward_disburse_ui_dummy.db"
    ref_date = date(2026, 11, 29)
    load_dummy_data(db_file, reference_date=ref_date, replace_existing=True)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / "pages/analytics_reward.py", default_timeout=20)
    at.session_state["active_year"] = 2026
    at.session_state["active_month"] = 10
    at.session_state["reference_date"] = ref_date
    at.session_state["analytics_active_section"] = "Evaluasi Reward & Tutup Periode"
    at.run()

    assert not at.exception, f"analytics_reward.py (M-1) memicu exception: {at.exception}"
    subheaders = " ".join(s.value for s in at.subheader)
    assert "Pindahkan ke Tabungan & Dompet Reward" in subheaders


def test_transactions_hub_quick_input_renders_preview_without_exception(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Halaman Transaksi merender pratinjau Catat Cepat tanpa error."""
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


def test_settings_hub_stays_on_category_section_when_editing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pengaturan tetap berada di bagian Kategori saat tombol Edit per baris diklik."""
    db_file = tmp_path / "settings_cat_stateful_dummy.db"
    ref_date = date(2026, 11, 29)
    load_dummy_data(db_file, reference_date=ref_date, replace_existing=True)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / "pages/settings_hub.py", default_timeout=20)
    at.session_state["active_year"] = 2026
    at.session_state["active_month"] = 11
    at.session_state["reference_date"] = ref_date
    at.run()
    assert not at.exception

    next(b for b in at.button if b.label == "Kategori").click().run()
    assert not at.exception
    assert at.session_state["settings_active_section"] == "Kategori"

    next(b for b in at.button if b.label == "Edit").click().run()
    assert not at.exception
    assert at.session_state["settings_active_section"] == "Kategori"
    assert "Edit Kategori:" in " ".join(m.value for m in at.markdown)


def test_budget_calendar_imports_cleanly_without_circular_or_stale_module_crash(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Impor components.budget_calendar bebas circular import dan pulih dari cache modul lama."""
    import subprocess
    import sys

    probe = (
        "import sys; "
        "from components.budget_calendar import "
        "render_budget_calendar_panel, render_date_detail_panel, render_interactive_budget_calendar; "
        "assert callable(render_budget_calendar_panel); "
        "assert callable(render_date_detail_panel); "
        "assert callable(render_interactive_budget_calendar); "
        "assert 'components.sidebar' not in sys.modules, 'Eager import sidebar terdeteksi!'; "
        "import components; "
        "assert components.render_budget_calendar_panel is render_budget_calendar_panel"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Gagal impor bersih budget_calendar: {proc.stderr}"

    import components.budget_calendar as bc_mod

    monkeypatch.delattr(bc_mod, "render_budget_calendar_panel")
    assert not hasattr(bc_mod, "render_budget_calendar_panel")

    db_file = tmp_path / "stale_reload_dummy.db"
    ref_date = date(2026, 11, 29)
    load_dummy_data(db_file, reference_date=ref_date, replace_existing=True)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    at = AppTest.from_file(PROJECT_ROOT / "pages/command_center.py", default_timeout=20)
    at.session_state["active_year"] = 2026
    at.session_state["active_month"] = 11
    at.session_state["reference_date"] = ref_date
    at.run()

    assert not at.exception, f"command_center.py gagal pulih dari stale module: {at.exception}"
    assert hasattr(bc_mod, "render_budget_calendar_panel")


def test_interactive_pages_do_not_use_st_tabs() -> None:
    """Memastikan seluruh halaman interaktif memakai navigasi session_state (bukan st.tabs)."""
    for rel_path in (
        "pages/transactions_hub.py",
        "pages/wallets_ledger.py",
        "pages/analytics_reward.py",
        "pages/settings_hub.py",
    ):
        content = (PROJECT_ROOT / rel_path).read_text(encoding="utf-8")
        assert "st.tabs(" not in content, f"st.tabs() masih ditemukan di {rel_path}"


def test_ui_and_docs_have_natural_copy_and_zero_em_or_en_dashes() -> None:
    """Memastikan seluruh file UI, utilitas, config, README, dan docs bebas strip panjang & kata kaku."""
    forbidden_ui_jargon = (
        "Core Budget Expense",
        "Total Cash Outflow",
        "Pacing Index",
        "Daily Adherence",
        "SQLite Sandbox",
        "sintetis",
        "secara menyeluruh",
        "deterministik",
        "invarian",
        "secara eksplisit",
    )
    for rel_path in (*UI_SOURCE_FILES, *DOC_FILES):
        content = (PROJECT_ROOT / rel_path).read_text(encoding="utf-8")
        assert "\u2014" not in content, f"Em-dash ditemukan di {rel_path}"
        assert "\u2013" not in content, f"En-dash ditemukan di {rel_path}"
        if rel_path != "config/settings.py":
            for phrase in forbidden_ui_jargon:
                assert phrase not in content, f"Istilah kaku '{phrase}' masih ditemukan di {rel_path}"

