"""Pengujian Phase 2 Modul B — Multi-Account Personal Ledger, Income, Transfer, Rekonsiliasi, & Disbursement."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from database.migrations import initialize_database
from models.validators import ValidationError
from services.budget_service import BudgetControlService


def test_account_crud_and_expense_balance_lifecycle(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """Saldo akun berkurang/pulih secara deterministik saat expense dibuat, diubah, pindah akun, dihapus, dan dipulihkan."""
    service.save_budget_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)

    bca = service.create_account(name="Bank BCA", account_type="bank", initial_balance=5_000_000)
    gopay = service.create_account(name="GoPay", account_type="ewallet", initial_balance=500_000)
    assert bca.id is not None and gopay.id is not None

    # Duplikat nama & tipe tidak valid ditolak
    with pytest.raises(ValidationError, match="sudah terdaftar"):
        service.create_account(name="bank bca", account_type="bank", initial_balance=0)
    with pytest.raises(ValidationError, match="Tipe akun"):
        service.create_account(name="Crypto", account_type="crypto", initial_balance=0)
    with pytest.raises(ValidationError, match="2 angka di belakang koma|desimal"):
        service.create_account(name="Dompet", account_type="cash", initial_balance=10_000.555)

    # Catat pengeluaran Rp75.000 dari Bank BCA
    tx = service.record_expense(
        transaction_date=date(2026, 11, 5),
        amount=75_000,
        category_id=default_category_id,
        description="Belanja harian (dummy)",
        account_id=bca.id,
    )
    assert tx.id is not None
    assert service.get_account(bca.id).current_balance == 4_925_000  # type: ignore[union-attr]

    # Edit nominal menjadi Rp120.000 dan pindahkan ke akun GoPay -> BCA pulih ke 5jt, GoPay jadi 380k
    service.update_expense(
        tx.id,
        transaction_date=date(2026, 11, 5),
        amount=120_000,
        category_id=default_category_id,
        description="Belanja harian dikoreksi (dummy)",
        account_id=gopay.id,
    )
    assert service.get_account(bca.id).current_balance == 5_000_000  # type: ignore[union-attr]
    assert service.get_account(gopay.id).current_balance == 380_000  # type: ignore[union-attr]

    # Soft delete -> saldo GoPay pulih ke 500k; Restore -> kembali ke 380k
    assert service.soft_delete_transaction(tx.id) is True
    assert service.get_account(gopay.id).current_balance == 500_000  # type: ignore[union-attr]

    assert service.restore_transaction(tx.id) is True
    assert service.get_account(gopay.id).current_balance == 380_000  # type: ignore[union-attr]


def test_income_updates_cash_flow_without_mutating_monthly_budget(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """Pemasukan menambah saldo akun, total_cash_inflow, dan net_cash_flow TANPA mengubah monthly_budget."""
    service.save_budget_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    mandiri = service.create_account(name="Bank Mandiri", account_type="bank", initial_balance=1_000_000)
    assert mandiri.id is not None

    inc = service.record_income(
        account_id=mandiri.id,
        entry_date=date(2026, 11, 1),
        amount=8_500_000,
        source="Gaji Bulanan",
        notes="Gaji bulan November (dummy)",
    )
    assert inc.id is not None

    service.record_expense(
        transaction_date=date(2026, 11, 2),
        amount=250_000,
        category_id=default_category_id,
        description="Belanja pokok (dummy)",
        account_id=mandiri.id,
    )
    service.record_expense(
        transaction_date=date(2026, 11, 3),
        amount=50_000,
        category_id=default_category_id,
        description="Kopi reward (dummy)",
        is_reward=True,
        account_id=mandiri.id,
    )

    snap = service.get_dashboard_snapshot(2026, 11, as_of_date=date(2026, 11, 10))
    # Target monthly_budget tetap Rp3.000.000 (tidak ikut naik menjadi Rp8.500.000!)
    assert snap.budget_period.monthly_budget == 3_000_000
    assert snap.monthly_summary.monthly_budget == 3_000_000
    assert snap.monthly_summary.core_budget_expense == 250_000
    assert snap.monthly_summary.reward_expense == 50_000
    assert snap.monthly_summary.total_cash_outflow == 300_000
    assert snap.monthly_summary.total_cash_inflow == 8_500_000
    assert snap.monthly_summary.net_cash_flow == 8_200_000
    assert service.get_account(mandiri.id).current_balance == 9_200_000  # type: ignore[union-attr]

    # Soft delete pemasukan -> saldo & inflow kembali akurat
    assert service.soft_delete_income(inc.id) is True
    assert service.get_account(mandiri.id).current_balance == 700_000  # type: ignore[union-attr]
    snap_after = service.get_dashboard_snapshot(2026, 11, as_of_date=date(2026, 11, 10))
    assert snap_after.monthly_summary.total_cash_inflow == 0
    assert snap_after.monthly_summary.net_cash_flow == -300_000


def test_transfer_moves_principal_without_double_counting_and_records_admin_fee_as_expense(
    service: BudgetControlService,
) -> None:
    """Transfer tidak menganggap pokok sebagai core expense, namun mencatat biaya admin sebagai expense nyata."""
    service.save_budget_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    bca = service.create_account(name="Bank BCA", account_type="bank", initial_balance=5_000_000)
    gopay = service.create_account(name="GoPay", account_type="ewallet", initial_balance=100_000)
    assert bca.id is not None and gopay.id is not None

    # Transfer gratis Rp300.000 -> total net worth tetap Rp5.100.000 & core expense tetap Rp0
    tr_free = service.record_transfer(
        from_account_id=bca.id,
        to_account_id=gopay.id,
        transfer_date=date(2026, 11, 2),
        amount=300_000,
        fee_amount=0,
        notes="Transfer bebas admin (dummy)",
    )
    assert tr_free.fee_transaction_id is None
    assert service.get_account(bca.id).current_balance == 4_700_000  # type: ignore[union-attr]
    assert service.get_account(gopay.id).current_balance == 400_000  # type: ignore[union-attr]
    assert service.get_ledger_summary().total_net_worth == 5_100_000
    snap_free = service.get_dashboard_snapshot(2026, 11, as_of_date=date(2026, 11, 5))
    assert snap_free.monthly_summary.core_budget_expense == 0

    # Transfer Rp200.000 + biaya admin Rp2.500 -> BCA -202.500, GoPay +200.000, Core Expense = Rp2.500 (bukan 202.500!)
    tr_fee = service.record_transfer(
        from_account_id=bca.id,
        to_account_id=gopay.id,
        transfer_date=date(2026, 11, 3),
        amount=200_000,
        fee_amount=2_500,
        notes="Top-up GoPay (dummy)",
    )
    assert tr_fee.fee_transaction_id is not None
    assert service.get_account(bca.id).current_balance == 4_497_500  # type: ignore[union-attr]
    assert service.get_account(gopay.id).current_balance == 600_000  # type: ignore[union-attr]
    assert service.get_ledger_summary().total_net_worth == 5_097_500

    snap_fee = service.get_dashboard_snapshot(2026, 11, as_of_date=date(2026, 11, 5))
    assert snap_fee.monthly_summary.core_budget_expense == 2_500
    assert snap_fee.monthly_summary.total_cash_outflow == 2_500

    # Transfer ke akun yang sama ditolak
    with pytest.raises(ValidationError, match="harus berbeda"):
        service.record_transfer(
            from_account_id=bca.id,
            to_account_id=bca.id,
            transfer_date=date(2026, 11, 4),
            amount=50_000,
        )


def test_balance_reconciliation_records_discrepancy_and_preserves_subsequent_accuracy(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """Rekonsiliasi mencatat selisih aktual vs sistem dan tetap presisi setelah transaksi/rekonsiliasi berikutnya."""
    service.save_budget_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    cash = service.create_account(name="Dompet Tunai", account_type="cash", initial_balance=1_000_000)
    assert cash.id is not None

    service.record_expense(
        transaction_date=date(2026, 11, 1),
        amount=200_000,
        category_id=default_category_id,
        description="Belanja tunai (dummy)",
        account_id=cash.id,
    )
    assert service.get_account(cash.id).current_balance == 800_000  # type: ignore[union-attr]

    rec1 = service.reconcile_account_balance(
        account_id=cash.id,
        actual_balance=790_000,
        reconciliation_date=date(2026, 11, 2),
        notes="Uang receh tercecer (dummy)",
    )
    assert rec1.system_balance == 800_000
    assert rec1.actual_balance == 790_000
    assert rec1.discrepancy_amount == -10_000
    assert service.get_account(cash.id).current_balance == 790_000  # type: ignore[union-attr]

    # Pengeluaran berikutnya Rp40.000 -> saldo menjadi Rp750.000
    service.record_expense(
        transaction_date=date(2026, 11, 3),
        amount=40_000,
        category_id=default_category_id,
        description="Parkir & makan (dummy)",
        account_id=cash.id,
    )
    assert service.get_account(cash.id).current_balance == 750_000  # type: ignore[union-attr]

    # Rekonsiliasi ke-2 (+Rp5.000) -> saldo menjadi Rp755.000
    rec2 = service.reconcile_account_balance(
        account_id=cash.id,
        actual_balance=755_000,
        reconciliation_date=date(2026, 11, 4),
        notes="Kembalian ditemukan (dummy)",
    )
    assert rec2.system_balance == 750_000
    assert rec2.discrepancy_amount == 5_000
    assert service.get_account(cash.id).current_balance == 755_000  # type: ignore[union-attr]


def test_reward_and_savings_disbursement_requires_closed_unlocked_period_and_prevents_double_payout(
    service: BudgetControlService,
    default_category_id: int,
) -> None:
    """Penyaluran tabungan & reward hanya berhasil setelah periode ditutup + unlocked, dan tidak bisa dobel."""
    service.save_budget_period(year=2026, month=10, monthly_budget=3_000_000, default_daily_budget=100_000)
    bca = service.create_account(name="Bank BCA", account_type="bank", initial_balance=5_000_000)
    savings = service.create_account(name="Tabungan Utama", account_type="savings", initial_balance=10_000_000)
    reward_w = service.create_account(name="Dompet Reward", account_type="reward_wallet", initial_balance=0)
    assert bca.id and savings.id and reward_w.id

    # Catat pengeluaran sehat di Oktober 2026: 31 hari x Rp80.000 = Rp2.480.000 -> surplus Rp520.000
    for day in range(1, 32):
        service.record_expense(
            transaction_date=date(2026, 10, day),
            amount=80_000,
            category_id=default_category_id,
            description=f"Pengeluaran sehat hari {day} (dummy)",
            account_id=bca.id,
        )

    as_of = date(2026, 11, 5)
    # Belum ditutup -> ditolak!
    with pytest.raises(ValidationError, match="belum ditutup"):
        service.disburse_period_reward_and_savings(2026, 10, as_of_date=as_of)

    # Tutup & konfirmasi periode Oktober 2026
    service.close_budget_period(2026, 10, confirmed=True, as_of_date=as_of)
    snap_before = service.get_dashboard_snapshot(2026, 10, as_of_date=as_of)
    assert snap_before.reward_evaluation.is_unlocked is True
    # Surplus = 520.000 -> reward 10% = 52.000, buffer 10% = 52.000, savings 80% = 416.000
    assert snap_before.reward_evaluation.reward_allowance == 52_000
    assert snap_before.reward_evaluation.savings_allocation == 416_000

    net_worth_before = service.get_ledger_summary().total_net_worth
    bca_before = service.get_account(bca.id).current_balance  # type: ignore[union-attr]

    # Salurkan alokasi ke Tabungan Utama & Dompet Reward
    result = service.disburse_period_reward_and_savings(
        2026,
        10,
        source_account_id=bca.id,
        savings_account_id=savings.id,
        reward_account_id=reward_w.id,
        disbursement_date=as_of,
        as_of_date=as_of,
    )
    assert result.savings_amount == 416_000
    assert result.reward_amount == 52_000
    assert result.period.reward_disbursed_at is not None

    assert service.get_account(savings.id).current_balance == 10_416_000  # type: ignore[union-attr]
    assert service.get_account(reward_w.id).current_balance == 52_000  # type: ignore[union-attr]
    assert service.get_account(bca.id).current_balance == bca_before - 468_000  # type: ignore[union-attr]
    # Net worth total tidak berubah dan core expense periode tertutup tidak berubah!
    assert service.get_ledger_summary().total_net_worth == net_worth_before
    snap_after = service.get_dashboard_snapshot(2026, 10, as_of_date=as_of)
    assert snap_after.monthly_summary.core_budget_expense == snap_before.monthly_summary.core_budget_expense

    # Penyaluran kedua pada periode yang sama wajib ditolak
    with pytest.raises(ValidationError, match="sudah pernah disalurkan"):
        service.disburse_period_reward_and_savings(2026, 10, as_of_date=as_of)


def test_migration_003_idempotent_and_upgrades_legacy_v002_database(tmp_path: Path) -> None:
    """Migration 003 aman dijalankan ulang dan berhasil meng-upgrade DB versi 002 tanpa kehilangan data."""
    db_file = tmp_path / "legacy_v002_dummy.db"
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
            period_closed INTEGER NOT NULL DEFAULT 0,
            closed_at TEXT NULL,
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
        INSERT INTO schema_migrations VALUES ('002', 'add_period_closing_fields', '2026-10-02T00:00:00+00:00');
        INSERT INTO budget_periods (year, month, monthly_budget, default_daily_budget, period_closed, created_at, updated_at)
        VALUES (2026, 10, 3000000, 100000, 1, '2026-10-01T00:00:00+00:00', '2026-10-01T00:00:00+00:00');
        """
    )
    conn.commit()
    conn.close()

    initialize_database(db_file, seed_defaults=True)
    initialize_database(db_file, seed_defaults=True)

    svc = BudgetControlService.from_sqlite(db_file)
    period = svc.get_budget_period(2026, 10)
    assert period is not None
    assert period.monthly_budget == 3_000_000
    assert period.period_closed is True
    assert period.rollover_release_percentage == 100
    assert period.max_daily_rollover_cap is None
    assert period.protected_savings_buffer == 0

    acc = svc.create_account(name="Bank BCA", account_type="bank", initial_balance=1_000_000)
    assert acc.id is not None and acc.current_balance == 1_000_000

    conn = sqlite3.connect(str(db_file))
    versions = [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version;").fetchall()]
    conn.close()
    assert versions == ["001", "002", "003", "004", "005", "006", "007", "008", "009", "010", "011", "012", "013"]
