"""Fixtures Pytest bersama dengan temporary SQLite database terpisah.

Seluruh test menggunakan direktori sementara `tmp_path` dari Pytest sehingga
TIDAK PERNAH menyentuh atau memodifikasi database development.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from database.migrations import initialize_database
from models.domain import BudgetPeriod, Transaction
from services.budget_service import BudgetControlService


@pytest.fixture
def temp_db_path(tmp_path: Path) -> Path:
    """Path database SQLite sementara yang terisolasi per test."""
    db_file = tmp_path / "test_dummy_finance.db"
    initialize_database(db_file, seed_defaults=True)
    return db_file


@pytest.fixture
def service(temp_db_path: Path) -> BudgetControlService:
    """Instance BudgetControlService yang terhubung ke temporary test database."""
    return BudgetControlService.from_sqlite(temp_db_path)


@pytest.fixture
def default_category_id(service: BudgetControlService) -> int:
    """Mengembalikan ID kategori aktif pertama untuk kenyamanan test."""
    cats = service.list_categories(active_only=True)
    assert cats and cats[0].id is not None
    return cats[0].id


def make_period(
    year: int = 2026,
    month: int = 11,
    monthly_budget: int = 3_000_000,
    default_daily_budget: int = 100_000,
    savings_percentage: int = 80,
    reward_percentage: int = 10,
    next_month_buffer_percentage: int = 10,
    maximum_reward: int = 100_000,
    period_closed: bool = False,
    closed_at=None,
) -> BudgetPeriod:
    """Helper pembuat objek BudgetPeriod untuk unit test deterministik."""
    return BudgetPeriod(
        id=1,
        year=year,
        month=month,
        monthly_budget=monthly_budget,
        default_daily_budget=default_daily_budget,
        savings_percentage=savings_percentage,
        reward_percentage=reward_percentage,
        next_month_buffer_percentage=next_month_buffer_percentage,
        maximum_reward=maximum_reward,
        period_closed=period_closed,
        closed_at=closed_at,
    )


def make_tx(
    tx_date: date,
    amount: int,
    *,
    category_id: int | None = 1,
    category_name: str | None = "Makanan & Minuman",
    description: str = "Transaksi uji (dummy)",
    is_reward: bool = False,
    is_complete: bool = True,
    deleted_at=None,
    tx_id: int = 1,
) -> Transaction:
    """Helper pembuat objek Transaction untuk unit test."""
    return Transaction(
        id=tx_id,
        transaction_date=tx_date,
        transaction_type="expense",
        amount=amount,
        category_id=category_id,
        description=description,
        is_reward=is_reward,
        is_complete=is_complete,
        deleted_at=deleted_at,
        category_name=category_name,
    )
