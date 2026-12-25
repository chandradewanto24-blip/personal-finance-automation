"""Layanan orkestrasi utama aplikasi Catatan Keuangan (Budget Harian & Mode Kekayaan).

Lapisan ini menjembatani UI/API dan repository (SQLite/PostgreSQL),
menjalankan validasi input, membaca konfigurasi threshold terpusat, mengelola
multi-account personal ledger, Pos Terkunci, Split Bill, Utang/Piutang,
serta menghitung seluruh metrik secara deterministik.
"""

from __future__ import annotations

from pathlib import Path

from database.connection import SQLiteConnectionManager
from database.migrations import initialize_database
from models.validators import ValidationError
from repositories.interfaces import (
    AccountAutomationRepository,
    AccountRepository,
    BudgetPeriodRepository,
    BudgetPlannerRepository,
    CategoryKeywordRepository,
    CategoryRepository,
    IncomeRepository,
    LockedPocketRepository,
    PersonProfileRepository,
    ReconciliationRepository,
    RecurringTransactionRepository,
    ReimbursementRepository,
    SettingsRepository,
    SplitBillRepository,
    TransactionRepository,
    TransferRepository,
    WealthRepository,
)
from repositories.sqlite_repositories import (
    SQLiteAccountAutomationRepository,
    SQLiteAccountRepository,
    SQLiteBudgetPeriodRepository,
    SQLiteBudgetPlannerRepository,
    SQLiteCategoryKeywordRepository,
    SQLiteCategoryRepository,
    SQLiteIncomeRepository,
    SQLiteLockedPocketRepository,
    SQLitePersonProfileRepository,
    SQLiteReconciliationRepository,
    SQLiteRecurringTransactionRepository,
    SQLiteReimbursementRepository,
    SQLiteSettingsRepository,
    SQLiteSplitBillRepository,
    SQLiteTransactionRepository,
    SQLiteTransferRepository,
    SQLiteWealthRepository,
)
from services.mixins import (
    _KEEP_EXISTING,
    AnalyticsMixin,
    BudgetCoreMixin,
    DebtSplitMixin,
    PlannerDashboardMixin,
    RecurringMixin,
    TransactionLedgerMixin,
    WealthMixin,
)

__all__ = [
    "BudgetControlService",
    "ValidationError",
    "_KEEP_EXISTING",
    "BudgetCoreMixin",
    "TransactionLedgerMixin",
    "PlannerDashboardMixin",
    "DebtSplitMixin",
    "WealthMixin",
    "RecurringMixin",
    "AnalyticsMixin",
]


class BudgetControlService(
    BudgetCoreMixin,
    TransactionLedgerMixin,
    PlannerDashboardMixin,
    DebtSplitMixin,
    WealthMixin,
    RecurringMixin,
    AnalyticsMixin,
):
    """Service utama yang mengorkestrasi logika bisnis, ledger, dan perhitungan deterministik."""

    def __init__(
        self,
        period_repo: BudgetPeriodRepository,
        category_repo: CategoryRepository,
        transaction_repo: TransactionRepository,
        settings_repo: SettingsRepository,
        account_repo: AccountRepository | None = None,
        income_repo: IncomeRepository | None = None,
        transfer_repo: TransferRepository | None = None,
        reconciliation_repo: ReconciliationRepository | None = None,
        planner_repo: BudgetPlannerRepository | None = None,
        reimbursement_repo: ReimbursementRepository | None = None,
        wealth_repo: WealthRepository | None = None,
        locked_pocket_repo: LockedPocketRepository | None = None,
        split_bill_repo: SplitBillRepository | None = None,
        person_profile_repo: PersonProfileRepository | None = None,
        automation_repo: AccountAutomationRepository | None = None,
        recurring_repo: RecurringTransactionRepository | None = None,
        keyword_repo: CategoryKeywordRepository | None = None,
    ) -> None:
        self.period_repo = period_repo
        self.category_repo = category_repo
        self.transaction_repo = transaction_repo
        self.settings_repo = settings_repo
        self.account_repo = account_repo
        self.income_repo = income_repo
        self.transfer_repo = transfer_repo
        self.reconciliation_repo = reconciliation_repo
        self.planner_repo = planner_repo
        self.reimbursement_repo = reimbursement_repo
        self.wealth_repo = wealth_repo
        self.locked_pocket_repo = locked_pocket_repo
        self.split_bill_repo = split_bill_repo
        self.person_profile_repo = person_profile_repo
        self.automation_repo = automation_repo
        self.recurring_repo = recurring_repo
        self.keyword_repo = keyword_repo

    @classmethod
    def from_sqlite(cls, db_path: str | Path | None = None) -> BudgetControlService:
        """Composition root untuk merakit service dengan implementasi SQLite lengkap."""
        resolved_path = initialize_database(db_path, seed_defaults=True)
        cm = SQLiteConnectionManager(resolved_path)
        return cls(
            period_repo=SQLiteBudgetPeriodRepository(cm),
            category_repo=SQLiteCategoryRepository(cm),
            transaction_repo=SQLiteTransactionRepository(cm),
            settings_repo=SQLiteSettingsRepository(cm),
            account_repo=SQLiteAccountRepository(cm),
            income_repo=SQLiteIncomeRepository(cm),
            transfer_repo=SQLiteTransferRepository(cm),
            reconciliation_repo=SQLiteReconciliationRepository(cm),
            planner_repo=SQLiteBudgetPlannerRepository(cm),
            reimbursement_repo=SQLiteReimbursementRepository(cm),
            wealth_repo=SQLiteWealthRepository(cm),
            locked_pocket_repo=SQLiteLockedPocketRepository(cm),
            split_bill_repo=SQLiteSplitBillRepository(cm),
            person_profile_repo=SQLitePersonProfileRepository(cm),
            automation_repo=SQLiteAccountAutomationRepository(cm),
            recurring_repo=SQLiteRecurringTransactionRepository(cm),
            keyword_repo=SQLiteCategoryKeywordRepository(cm),
        )

    @classmethod
    def from_database_url(cls, database_url: str) -> BudgetControlService:
        """Composition root untuk backend PostgreSQL / Supabase menggunakan `DATABASE_URL`."""
        from repositories.postgres_repositories import (
            PostgresAccountAutomationRepository,
            PostgresAccountRepository,
            PostgresBudgetPeriodRepository,
            PostgresBudgetPlannerRepository,
            PostgresCategoryKeywordRepository,
            PostgresCategoryRepository,
            PostgresConnectionManager,
            PostgresIncomeRepository,
            PostgresLockedPocketRepository,
            PostgresPersonProfileRepository,
            PostgresReconciliationRepository,
            PostgresRecurringTransactionRepository,
            PostgresReimbursementRepository,
            PostgresSettingsRepository,
            PostgresSplitBillRepository,
            PostgresTransactionRepository,
            PostgresTransferRepository,
            PostgresWealthRepository,
        )

        cm = PostgresConnectionManager(database_url)
        return cls(
            period_repo=PostgresBudgetPeriodRepository(cm),
            category_repo=PostgresCategoryRepository(cm),
            transaction_repo=PostgresTransactionRepository(cm),
            settings_repo=PostgresSettingsRepository(cm),
            account_repo=PostgresAccountRepository(cm),
            income_repo=PostgresIncomeRepository(cm),
            transfer_repo=PostgresTransferRepository(cm),
            reconciliation_repo=PostgresReconciliationRepository(cm),
            planner_repo=PostgresBudgetPlannerRepository(cm),
            reimbursement_repo=PostgresReimbursementRepository(cm),
            wealth_repo=PostgresWealthRepository(cm),
            locked_pocket_repo=PostgresLockedPocketRepository(cm),
            split_bill_repo=PostgresSplitBillRepository(cm),
            person_profile_repo=PostgresPersonProfileRepository(cm),
            automation_repo=PostgresAccountAutomationRepository(cm),
            recurring_repo=PostgresRecurringTransactionRepository(cm),
            keyword_repo=PostgresCategoryKeywordRepository(cm),
        )


    @classmethod
    def from_env(cls, db_path: str | Path | None = None) -> BudgetControlService:
        """Memilih backend secara otomatis dari environment (`DATABASE_URL` -> PostgreSQL, selain itu SQLite lokal)."""
        from config.settings import get_database_backend, get_database_url

        if db_path is None and get_database_backend() == "postgres":
            url = get_database_url()
            if url:
                return cls.from_database_url(url)
        return cls.from_sqlite(db_path)
