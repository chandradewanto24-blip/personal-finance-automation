"""Test CRUD penuh untuk Akun, Kategori, dan Target Budget (ubah & hapus aman) serta mode Mulai dari 0."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from models.validators import ValidationError
from services.budget_service import BudgetControlService


def test_account_edit_recalculates_balance_and_delete_protects_used_accounts(tmp_path: Path) -> None:
    """Mengubah saldo awal akun menghitung ulang saldo terkini; hapus ditolak jika masih dipakai."""
    db_file = tmp_path / "crud_accounts_dummy.db"
    svc = BudgetControlService.from_sqlite(db_file)
    cats = svc.list_categories(active_only=True)
    cat_id = int(cats[0].id)

    acc = svc.create_account(name="Bank Jago", account_type="bank", initial_balance=1_000_000)
    assert acc.id is not None

    # Catat pengeluaran 150rb -> saldo turun menjadi 850rb
    svc.record_expense(
        transaction_date=date(2026, 11, 10),
        amount=150_000,
        category_id=cat_id,
        description="Belanja",
        account_id=acc.id,
    )
    after_spend = svc.get_account(acc.id)
    assert after_spend is not None and after_spend.current_balance == 850_000

    # Edit nama + saldo awal menjadi 1.500.000 -> saldo terkini otomatis menjadi 1.350.000
    updated = svc.update_account(
        acc.id,
        name="Bank Jago Utama",
        account_type="bank",
        initial_balance=1_500_000,
        is_active=True,
    )
    assert updated.name == "Bank Jago Utama"
    assert updated.initial_balance == 1_500_000
    assert updated.current_balance == 1_350_000

    # Hapus akun yang masih punya transaksi wajib ditolak dengan pesan ramah
    with pytest.raises(ValidationError, match="masih terhubung"):
        svc.delete_account(acc.id)

    # Akun baru tanpa riwayat dapat dihapus permanen
    unused = svc.create_account(name="Dompet Cadangan", account_type="cash", initial_balance=50_000)
    assert unused.id is not None
    assert svc.delete_account(unused.id) is True
    assert svc.get_account(unused.id) is None


def test_category_edit_and_delete_protects_used_categories(tmp_path: Path) -> None:
    """Kategori bisa diubah nama/status dan dihapus jika belum dipakai transaksi."""
    db_file = tmp_path / "crud_categories_dummy.db"
    svc = BudgetControlService.from_sqlite(db_file)

    cat = svc.create_category("Olahraga")
    assert cat.id is not None

    updated = svc.update_category(cat.id, name="Gym & Lari", is_active=True)
    assert updated.name == "Gym & Lari"

    # Kategori yang belum dipakai bisa dihapus permanen
    assert svc.delete_category(cat.id) is True

    # Kategori yang dipakai transaksi tidak boleh dihapus permanen
    cat_used = svc.create_category("Kopi Harian")
    assert cat_used.id is not None
    svc.record_expense(
        transaction_date=date(2026, 11, 11),
        amount=25_000,
        category_id=cat_used.id,
        description="Es kopi",
    )
    with pytest.raises(ValidationError, match="masih dipakai"):
        svc.delete_category(cat_used.id)

    # Namun tetap bisa dinonaktifkan dengan aman
    deactivated = svc.update_category(cat_used.id, name="Kopi Harian", is_active=False)
    assert deactivated.is_active is False


def test_budget_period_delete_allowed_when_open_and_blocked_when_closed(tmp_path: Path) -> None:
    """Target budget periode terbuka dapat dihapus, sedangkan periode tertutup tetap terlindungi."""
    db_file = tmp_path / "crud_periods_dummy.db"
    svc = BudgetControlService.from_sqlite(db_file)

    svc.save_budget_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    assert svc.delete_budget_period(2026, 11) is True
    assert svc.get_budget_period(2026, 11) is None

    # Periode lampau yang ditutup tidak boleh dihapus sebelum dibuka kembali
    svc.save_budget_period(year=2026, month=10, monthly_budget=3_000_000, default_daily_budget=100_000)
    svc.close_budget_period(2026, 10, confirmed=True, as_of_date=date(2026, 11, 29))
    with pytest.raises(ValidationError, match="ditutup"):
        svc.delete_budget_period(2026, 10)

    # Setelah dibuka kembali, barulah boleh dihapus
    svc.reopen_budget_period(2026, 10)
    assert svc.delete_budget_period(2026, 10) is True
    assert svc.get_budget_period(2026, 10) is None
