"""Pengujian integrasi database SQLite, soft delete, recalculation historis, validasi, dan seed data."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from database.migrations import initialize_database
from database.seed import load_dummy_data, reset_dummy_database
from models.validators import ValidationError
from services.budget_service import BudgetControlService
from utils.date_utils import shift_year_month


def test_database_initialization_is_safe_and_idempotent(tmp_path: Path) -> None:
    """Test #34: Inisialisasi database aman dijalankan ulang tanpa error atau duplikasi data."""
    db_path = tmp_path / "test_idempotent_dummy.db"

    initialize_database(db_path, seed_defaults=True)
    svc = BudgetControlService.from_sqlite(db_path)
    initial_cats = len(svc.list_categories(active_only=False))
    initial_settings = len(svc.list_settings())

    # Ubah satu setting dan simpan 1 periode budget sebelum re-init
    svc.save_budget_period(year=2026, month=11, monthly_budget=4_500_000, default_daily_budget=150_000)
    svc.settings_repo.upsert("default_monthly_budget", "4500000")

    # Jalankan initialize_database ulang beberapa kali
    initialize_database(db_path, seed_defaults=True)
    initialize_database(db_path, seed_defaults=True)

    svc_after = BudgetControlService.from_sqlite(db_path)
    assert len(svc_after.list_categories(active_only=False)) == initial_cats
    assert len(svc_after.list_settings()) == initial_settings
    period = svc_after.get_budget_period(2026, 11)
    assert period is not None and period.monthly_budget == 4_500_000
    setting = svc_after.settings_repo.get("default_monthly_budget")
    assert setting is not None and setting.value == "4500000"


def test_soft_deleted_transaction_excluded_from_calculations(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """Test #28: Transaksi yang di-soft-delete keluar dari seluruh perhitungan budget dan dapat dipulihkan."""
    service.save_budget_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    tx1 = service.record_expense(
        transaction_date=date(2026, 11, 1),
        amount=60_000,
        category_id=default_category_id,
        description="Makan pagi (dummy)",
    )
    tx2 = service.record_expense(
        transaction_date=date(2026, 11, 1),
        amount=90_000,
        category_id=default_category_id,
        description="Belanja besar (dummy)",
    )
    assert tx1.id is not None and tx2.id is not None

    snap_before = service.get_dashboard_snapshot(2026, 11, as_of_date=date(2026, 11, 2))
    assert snap_before.daily_summaries[0].actual_today == 150_000
    assert snap_before.daily_summaries[0].closing_rollover == -50_000
    assert snap_before.daily_summaries[1].opening_rollover == -50_000

    # Soft delete tx2 (Rp90.000)
    assert service.soft_delete_transaction(tx2.id) is True

    snap_after = service.get_dashboard_snapshot(2026, 11, as_of_date=date(2026, 11, 2))
    assert snap_after.daily_summaries[0].actual_today == 60_000
    assert snap_after.daily_summaries[0].closing_rollover == 40_000
    assert snap_after.daily_summaries[1].opening_rollover == 40_000
    assert snap_after.monthly_summary.expenses_to_date == 60_000

    # Pulihkan kembali tx2
    assert service.restore_transaction(tx2.id) is True
    snap_restored = service.get_dashboard_snapshot(2026, 11, as_of_date=date(2026, 11, 2))
    assert snap_restored.monthly_summary.expenses_to_date == 150_000


def test_historical_transaction_change_triggers_rollover_recalculation(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """Test #29: Perubahan transaksi masa lalu otomatis menghitung ulang rollover hari-hari berikutnya."""
    service.save_budget_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    tx_day1 = service.record_expense(
        transaction_date=date(2026, 11, 1),
        amount=70_000,
        category_id=default_category_id,
        description="Hari 1 (dummy)",
    )
    service.record_expense(
        transaction_date=date(2026, 11, 2),
        amount=100_000,
        category_id=default_category_id,
        description="Hari 2 (dummy)",
    )
    service.record_expense(
        transaction_date=date(2026, 11, 3),
        amount=80_000,
        category_id=default_category_id,
        description="Hari 3 (dummy)",
    )
    assert tx_day1.id is not None

    snap1 = service.get_dashboard_snapshot(2026, 11, as_of_date=date(2026, 11, 4))
    # Awal: Day1 close +30k -> Day2 close +30k -> Day3 close +50k -> Day4 open +50k
    assert snap1.daily_summaries[0].closing_rollover == 30_000
    assert snap1.daily_summaries[2].closing_rollover == 50_000
    assert snap1.daily_summaries[3].opening_rollover == 50_000

    # Edit transaksi Hari 1 dari Rp70.000 menjadi Rp180.000 (overspending historis!)
    service.update_expense(
        tx_day1.id,
        transaction_date=date(2026, 11, 1),
        amount=180_000,
        category_id=default_category_id,
        description="Hari 1 dikoreksi (dummy)",
    )

    snap2 = service.get_dashboard_snapshot(2026, 11, as_of_date=date(2026, 11, 4))
    # Setelah koreksi (-110k pada hari 1):
    # Day1 close -80k -> Day2 close -80k -> Day3 close -60k -> Day4 open -60k, avail 40k
    assert snap2.daily_summaries[0].closing_rollover == -80_000
    assert snap2.daily_summaries[1].opening_rollover == -80_000
    assert snap2.daily_summaries[2].closing_rollover == -60_000
    assert snap2.daily_summaries[3].opening_rollover == -60_000
    assert snap2.daily_summaries[3].effective_available_today == 40_000
    assert snap2.monthly_summary.expenses_to_date == 360_000


def test_validation_rejects_float_zero_negative_and_missing_category(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """Validasi ketat: menolak >2 desimal, nominal <= 0, kategori kosong, dan deskripsi terlalu panjang."""
    with pytest.raises(ValidationError, match="2 angka di belakang koma|desimal"):
        service.record_expense(
            transaction_date=date(2026, 11, 5),
            amount=50_000.555,
            category_id=default_category_id,
        )

    with pytest.raises(ValidationError, match="2 angka|sen|desimal"):
        service.record_expense(
            transaction_date=date(2026, 11, 5),
            amount="50000.259",  # type: ignore[arg-type]
            category_id=default_category_id,
        )

    # Nominal dengan 2 desimal (sen) wajib diterima dan disimpan presisi
    tx_cent = service.record_expense(
        transaction_date=date(2026, 11, 5),
        amount=50_000.5,
        category_id=default_category_id,
    )
    assert tx_cent.amount == 50_000.5
    service.soft_delete_transaction(tx_cent.id)  # type: ignore[arg-type]

    with pytest.raises(ValidationError, match="lebih besar dari Rp0"):
        service.record_expense(
            transaction_date=date(2026, 11, 5),
            amount=0,
            category_id=default_category_id,
        )

    with pytest.raises(ValidationError, match="lebih besar dari Rp0"):
        service.record_expense(
            transaction_date=date(2026, 11, 5),
            amount=-15_000,
            category_id=default_category_id,
        )

    with pytest.raises(ValidationError, match="Kategori"):
        service.record_expense(
            transaction_date=date(2026, 11, 5),
            amount=25_000,
            category_id=None,
            require_category=True,
        )

    with pytest.raises(ValidationError, match="terlalu panjang"):
        service.record_expense(
            transaction_date=date(2026, 11, 5),
            amount=25_000,
            category_id=default_category_id,
            description="x" * 201,
        )


def test_persistence_survives_service_reload_and_updates_all_summaries(
    temp_db_path: Path,
    default_category_id: int,
) -> None:
    """Simulasi refresh aplikasi: transaksi tersimpan di SQLite dan mengubah seluruh agregasi."""
    svc1 = BudgetControlService.from_sqlite(temp_db_path)
    svc1.save_budget_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)

    ref = date(2026, 11, 10)
    before = svc1.get_dashboard_snapshot(2026, 11, as_of_date=ref)

    svc1.record_expense(
        transaction_date=ref,
        amount=75_000,
        category_id=default_category_id,
        description="Verifikasi persistensi (dummy)",
    )

    # Buat instance service baru seolah-olah halaman Streamlit di-refresh
    svc2 = BudgetControlService.from_sqlite(temp_db_path)
    after = svc2.get_dashboard_snapshot(2026, 11, as_of_date=ref)

    assert after.focus_day is not None and before.focus_day is not None
    assert after.focus_day.actual_today == before.focus_day.actual_today + 75_000
    assert after.focus_day.closing_rollover == before.focus_day.closing_rollover - 75_000
    assert after.monthly_summary.expenses_to_date == before.monthly_summary.expenses_to_date + 75_000
    assert after.monthly_summary.budget_utilization_pct > before.monthly_summary.budget_utilization_pct
    assert len(after.transactions) == len(before.transactions) + 1


def test_dummy_seed_data_covers_all_required_scenarios(tmp_path: Path) -> None:
    """Memastikan dummy seed data menyediakan skenario lengkap (sehat terbuka, sehat tertutup, berisiko, berjalan)."""
    db_path = tmp_path / "seed_verify_dummy.db"
    ref = date(2026, 11, 29)
    summary = load_dummy_data(db_path, reference_date=ref, replace_existing=True)
    assert summary["periods_created"] == 4
    assert summary["transactions_created"] > 80

    svc = BudgetControlService.from_sqlite(db_path)

    # Bulan M-3 (Agustus 2026): selesai, TERBUKA & sehat -> reward masih terkunci hingga ditutup
    y3, m3 = shift_year_month(ref.year, ref.month, -3)
    snap_open_healthy = svc.get_dashboard_snapshot(y3, m3, as_of_date=ref)
    assert snap_open_healthy.budget_period.period_closed is False
    assert snap_open_healthy.reward_evaluation.is_unlocked is False
    assert snap_open_healthy.reward_evaluation.savings_label == "Surplus berdasarkan transaksi tercatat"

    # Bulan M-1 (Oktober 2026): selesai, TERTUTUP & sehat -> reward terbuka + punya reward expense
    y1, m1 = shift_year_month(ref.year, ref.month, -1)
    snap_healthy = svc.get_dashboard_snapshot(y1, m1, as_of_date=ref)
    assert snap_healthy.budget_period.period_closed is True
    assert snap_healthy.reward_evaluation.is_unlocked is True
    assert snap_healthy.reward_evaluation.savings_label == "Penghematan periode terkonfirmasi"
    assert snap_healthy.monthly_summary.reward_expense == 55_000
    assert (
        snap_healthy.monthly_summary.total_cash_outflow
        == snap_healthy.monthly_summary.core_budget_expense + 55_000
    )
    assert any(d.is_elapsed and d.actual_today == 0 for d in snap_healthy.daily_summaries)
    assert any(
        d.is_elapsed and d.actual_today == snap_healthy.budget_period.default_daily_budget
        for d in snap_healthy.daily_summaries
    )
    assert any(d.is_elapsed and d.closing_rollover > 0 for d in snap_healthy.daily_summaries)
    assert any(d.is_elapsed and d.closing_rollover < 0 for d in snap_healthy.daily_summaries)
    assert any(w.is_partial_week for w in snap_healthy.weekly_summaries)
    assert len(snap_healthy.category_breakdown) >= 5

    # Bulan M-2 (September 2026): berisiko & reward terkunci
    y2, m2 = shift_year_month(ref.year, ref.month, -2)
    snap_risky = svc.get_dashboard_snapshot(y2, m2, as_of_date=ref)
    assert snap_risky.reward_evaluation.is_unlocked is False
    assert snap_risky.monthly_summary.pacing_status_tone in ("yellow", "red")


def test_reset_dummy_database_refuses_non_dummy_path() -> None:
    """Guardrail keamanan: reset_dummy_database menolak target database non-dummy."""
    unsafe_path = Path("/home/antigravity/production_personal_ledger.db")
    with pytest.raises(PermissionError, match="bukan database dummy"):
        reset_dummy_database(unsafe_path)
