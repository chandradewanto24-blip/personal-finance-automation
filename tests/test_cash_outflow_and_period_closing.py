"""Pengujian regresi untuk Cash Outflow (Core + Reward) dan Period Closing / Month-End Confirmation."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from database.migrations import initialize_database
from models.validators import ValidationError
from services.budget_service import BudgetControlService


# ======================================================================
# SECTION C: CORE EXPENSE, REWARD EXPENSE, DAN TOTAL CASH OUTFLOW
# ======================================================================


def test_core_expense_excludes_reward_and_adherence_is_not_hurt(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """Core budget expense tidak memasukkan reward; reward expense tidak menurunkan adherence."""
    service.save_budget_period(year=2026, month=10, monthly_budget=3_000_000, default_daily_budget=100_000)
    service.record_expense(
        transaction_date=date(2026, 10, 1),
        amount=80_000,
        category_id=default_category_id,
        description="Belanja harian core (dummy)",
        is_reward=False,
    )
    # Pengeluaran reward Rp250.000 pada hari yang sama tidak boleh membuat hari 1 jadi tidak patuh core budget!
    service.record_expense(
        transaction_date=date(2026, 10, 1),
        amount=250_000,
        category_id=default_category_id,
        description="Belanja reward terpisah (dummy)",
        is_reward=True,
    )

    snap = service.get_dashboard_snapshot(2026, 10, as_of_date=date(2026, 10, 1))
    day1 = snap.daily_summaries[0]
    ms = snap.monthly_summary

    assert day1.actual_today == 80_000
    assert day1.reward_spending_today == 250_000
    assert day1.total_cash_outflow_today == 330_000
    assert day1.closing_rollover == 20_000
    assert day1.is_adherent is True

    assert ms.core_budget_expense == 80_000
    assert ms.expenses_to_date == 80_000
    assert ms.reward_expense == 250_000
    assert ms.reward_expenses_to_date == 250_000
    assert ms.total_cash_outflow == 330_000
    assert ms.daily_adherence_pct == 100.0


def test_total_cash_outflow_includes_core_and_reward_without_double_counting(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """Total cash outflow = core_budget_expense + reward_expense tanpa double counting."""
    service.save_budget_period(year=2026, month=10, monthly_budget=3_000_000, default_daily_budget=100_000)
    # 25 hari x Rp100.000 = Rp2.500.000 core expense
    for d in range(1, 26):
        service.record_expense(
            transaction_date=date(2026, 10, d),
            amount=100_000,
            category_id=default_category_id,
            description=f"Core hari {d} (dummy)",
            is_reward=False,
        )
    # 2 transaksi reward: Rp60.000 + Rp40.000 = Rp100.000
    service.record_expense(
        transaction_date=date(2026, 10, 10),
        amount=60_000,
        category_id=default_category_id,
        description="Reward 1 (dummy)",
        is_reward=True,
    )
    service.record_expense(
        transaction_date=date(2026, 10, 20),
        amount=40_000,
        category_id=default_category_id,
        description="Reward 2 (dummy)",
        is_reward=True,
    )

    snap = service.get_dashboard_snapshot(2026, 10, as_of_date=date(2026, 11, 1))
    ms = snap.monthly_summary

    assert ms.core_budget_expense == 2_500_000
    assert ms.reward_expense == 100_000
    assert ms.total_cash_outflow == 2_600_000
    # Pastikan jumlah seluruh transaksi aktif sama persis dengan total_cash_outflow (tidak ada double counting)
    assert sum(tx.amount for tx in snap.transactions) == ms.total_cash_outflow
    assert sum(w.actual_expenses for w in snap.weekly_summaries) == 2_500_000
    assert sum(w.reward_expenses for w in snap.weekly_summaries) == 100_000
    assert sum(w.total_cash_outflow for w in snap.weekly_summaries) == 2_600_000


def test_soft_deleted_reward_excluded_and_restored_reward_included_again(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """Soft-deleted reward keluar dari reward_expense & total_cash_outflow; restore mengembalikannya."""
    service.save_budget_period(year=2026, month=10, monthly_budget=3_000_000, default_daily_budget=100_000)
    service.record_expense(
        transaction_date=date(2026, 10, 5),
        amount=75_000,
        category_id=default_category_id,
        description="Core expense (dummy)",
        is_reward=False,
    )
    reward_tx = service.record_expense(
        transaction_date=date(2026, 10, 5),
        amount=50_000,
        category_id=default_category_id,
        description="Reward expense (dummy)",
        is_reward=True,
    )
    assert reward_tx.id is not None

    snap_initial = service.get_dashboard_snapshot(2026, 10, as_of_date=date(2026, 11, 1))
    assert snap_initial.monthly_summary.core_budget_expense == 75_000
    assert snap_initial.monthly_summary.reward_expense == 50_000
    assert snap_initial.monthly_summary.total_cash_outflow == 125_000

    # Soft delete reward transaction
    assert service.soft_delete_transaction(reward_tx.id) is True
    snap_deleted = service.get_dashboard_snapshot(2026, 10, as_of_date=date(2026, 11, 1))
    assert snap_deleted.monthly_summary.core_budget_expense == 75_000
    assert snap_deleted.monthly_summary.reward_expense == 0
    assert snap_deleted.monthly_summary.total_cash_outflow == 75_000

    # Restore reward transaction
    assert service.restore_transaction(reward_tx.id) is True
    snap_restored = service.get_dashboard_snapshot(2026, 10, as_of_date=date(2026, 11, 1))
    assert snap_restored.monthly_summary.core_budget_expense == 75_000
    assert snap_restored.monthly_summary.reward_expense == 50_000
    assert snap_restored.monthly_summary.total_cash_outflow == 125_000


# ======================================================================
# SECTION D: PERIOD CLOSING, KONFIRMASI AKHIR BULAN & MIGRATION 002
# ======================================================================


def test_close_completed_period_and_reward_unlock_lifecycle(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """Periode terbuka mengunci reward; setelah ditutup & dikonfirmasi reward terbuka; reopen mengunci ulang."""
    service.save_budget_period(year=2026, month=10, monthly_budget=3_000_000, default_daily_budget=100_000)
    for d in range(1, 32):
        service.record_expense(
            transaction_date=date(2026, 10, d),
            amount=80_000,
            category_id=default_category_id,
            description=f"Belanja hari {d} (dummy)",
        )
    as_of = date(2026, 11, 5)

    # 1. Sebelum ditutup: reward wajib terkunci & label belum disebut penghematan terkonfirmasi
    snap_open = service.get_dashboard_snapshot(2026, 10, as_of_date=as_of)
    assert snap_open.budget_period.period_closed is False
    assert snap_open.reward_evaluation.is_unlocked is False
    assert snap_open.reward_evaluation.reward_allowance == 0
    assert snap_open.reward_evaluation.savings_label == "Surplus berdasarkan transaksi tercatat"
    assert any("terbuka" in r.lower() for r in snap_open.reward_evaluation.lock_reasons)

    # 2. Menutup tanpa centang konfirmasi ditolak
    with pytest.raises(ValidationError, match="Saya mengonfirmasi"):
        service.close_budget_period(2026, 10, confirmed=False, as_of_date=as_of)

    # 3. Tutup dengan konfirmasi eksplisit -> berhasil & closed_at terisi
    closed = service.close_budget_period(2026, 10, confirmed=True, as_of_date=as_of)
    assert closed.period_closed is True
    assert closed.closed_at is not None

    snap_closed = service.get_dashboard_snapshot(2026, 10, as_of_date=as_of)
    assert snap_closed.budget_period.period_closed is True
    assert snap_closed.reward_evaluation.is_unlocked is True
    assert snap_closed.reward_evaluation.savings_label == "Penghematan periode terkonfirmasi"
    assert snap_closed.reward_evaluation.reward_allowance == 52_000  # 10% x 520.000

    # 4. Reopen periode -> period_closed=False, closed_at=None, reward terkunci kembali!
    reopened = service.reopen_budget_period(2026, 10)
    assert reopened.period_closed is False
    assert reopened.closed_at is None

    snap_reopened = service.get_dashboard_snapshot(2026, 10, as_of_date=as_of)
    assert snap_reopened.reward_evaluation.is_unlocked is False
    assert snap_reopened.reward_evaluation.reward_allowance == 0
    assert snap_reopened.reward_evaluation.savings_label == "Surplus berdasarkan transaksi tercatat"


def test_reject_closing_current_month_and_future_month(
    service: BudgetControlService,
) -> None:
    """Bulan berjalan dan bulan masa depan tidak boleh ditutup."""
    service.save_budget_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    service.save_budget_period(year=2026, month=12, monthly_budget=3_000_000, default_daily_budget=100_000)

    as_of = date(2026, 11, 20)

    with pytest.raises(ValidationError, match="masih berjalan"):
        service.close_budget_period(2026, 11, confirmed=True, as_of_date=as_of)

    with pytest.raises(ValidationError, match="masa depan"):
        service.close_budget_period(2026, 12, confirmed=True, as_of_date=as_of)

    p_curr = service.get_budget_period(2026, 11)
    p_fut = service.get_budget_period(2026, 12)
    assert p_curr is not None and p_curr.period_closed is False
    assert p_fut is not None and p_fut.period_closed is False


def test_closed_period_rejects_insert_edit_soft_delete_and_restore(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """Periode tertutup menolak insert, edit, soft delete, dan restore hingga dibuka kembali."""
    service.save_budget_period(year=2026, month=10, monthly_budget=3_000_000, default_daily_budget=100_000)
    active_tx = service.record_expense(
        transaction_date=date(2026, 10, 5),
        amount=60_000,
        category_id=default_category_id,
        description="Transaksi aktif (dummy)",
    )
    deleted_tx = service.record_expense(
        transaction_date=date(2026, 10, 6),
        amount=40_000,
        category_id=default_category_id,
        description="Transaksi akan dihapus sebelum tutup (dummy)",
    )
    assert active_tx.id is not None and deleted_tx.id is not None
    assert service.soft_delete_transaction(deleted_tx.id) is True

    # Tutup periode Oktober 2026
    service.close_budget_period(2026, 10, confirmed=True, as_of_date=date(2026, 11, 1))

    # 1. Insert ditolak
    with pytest.raises(ValidationError, match="sudah ditutup"):
        service.record_expense(
            transaction_date=date(2026, 10, 10),
            amount=50_000,
            category_id=default_category_id,
            description="Insert saat tertutup (dummy)",
        )

    # 2. Edit ditolak
    with pytest.raises(ValidationError, match="sudah ditutup"):
        service.update_expense(
            active_tx.id,
            transaction_date=date(2026, 10, 5),
            amount=95_000,
            category_id=default_category_id,
            description="Edit saat tertutup (dummy)",
        )

    # 3. Soft delete ditolak
    with pytest.raises(ValidationError, match="sudah ditutup"):
        service.soft_delete_transaction(active_tx.id)

    # 4. Restore ditolak
    with pytest.raises(ValidationError, match="sudah ditutup"):
        service.restore_transaction(deleted_tx.id)

    # 5. Setelah reopen, seluruh mutasi diizinkan kembali
    service.reopen_budget_period(2026, 10)
    updated = service.update_expense(
        active_tx.id,
        transaction_date=date(2026, 10, 5),
        amount=70_000,
        category_id=default_category_id,
        description="Edit setelah reopen (dummy)",
    )
    assert updated.amount == 70_000
    assert service.restore_transaction(deleted_tx.id) is True


def test_migration_002_idempotent_and_upgrades_legacy_v001_database(tmp_path: Path) -> None:
    """Migration 002 aman dijalankan dua kali dan mampu meng-upgrade DB v001 lama tanpa kehilangan data."""
    db_file = tmp_path / "legacy_v001_dummy.db"

    # Buat DB versi 001 lama TANPA kolom period_closed & closed_at
    conn = sqlite3.connect(str(db_file))
    conn.executescript(
        """
        CREATE TABLE schema_migrations (
            version TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        );
        CREATE TABLE budget_periods (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            year INTEGER NOT NULL,
            month INTEGER NOT NULL,
            monthly_budget INTEGER NOT NULL,
            default_daily_budget INTEGER NOT NULL,
            savings_percentage INTEGER NOT NULL DEFAULT 80,
            reward_percentage INTEGER NOT NULL DEFAULT 10,
            next_month_buffer_percentage INTEGER NOT NULL DEFAULT 10,
            maximum_reward INTEGER NOT NULL DEFAULT 100000,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (year, month)
        );
        CREATE TABLE categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            transaction_type TEXT NOT NULL DEFAULT 'expense',
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            transaction_date TEXT NOT NULL,
            transaction_type TEXT NOT NULL DEFAULT 'expense',
            amount INTEGER NOT NULL,
            category_id INTEGER NULL,
            description TEXT NOT NULL DEFAULT '',
            is_reward INTEGER NOT NULL DEFAULT 0,
            is_complete INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT NULL
        );
        CREATE TABLE application_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        );
        INSERT INTO schema_migrations VALUES ('001', 'create_phase1_core_tables', '2026-10-01T00:00:00+00:00');
        INSERT INTO budget_periods (year, month, monthly_budget, default_daily_budget, created_at, updated_at)
        VALUES (2026, 10, 3000000, 100000, '2026-10-01T00:00:00+00:00', '2026-10-01T00:00:00+00:00');
        """
    )
    conn.commit()
    conn.close()

    # Jalankan initialize_database dua kali berurutan (idempotency test)
    initialize_database(db_file, seed_defaults=True)
    initialize_database(db_file, seed_defaults=True)

    # Verifikasi kolom baru ada, data lama terjaga, dan versi 002 tercatat sekali
    svc = BudgetControlService.from_sqlite(db_file)
    period = svc.get_budget_period(2026, 10)
    assert period is not None
    assert period.monthly_budget == 3_000_000
    assert period.period_closed is False
    assert period.closed_at is None

    conn = sqlite3.connect(str(db_file))
    versions = [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version;").fetchall()]
    conn.close()
    assert versions == ["001", "002", "003", "004", "005", "006", "007", "008", "009", "010", "011", "012", "013"]
