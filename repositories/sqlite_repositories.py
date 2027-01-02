"""Implementasi SQLite untuk seluruh kontrak repository (Phase 1 & Phase 2)."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from database.connection import SQLiteConnectionManager
from models.domain import (
    Account,
    AccountAutomationLog,
    AccountTransfer,
    ApplicationSetting,
    BalanceReconciliation,
    BudgetAllocation,
    BudgetFundingSource,
    BudgetPeriod,
    Category,
    CategoryKeyword,
    DailyBudgetOverride,
    FinancialGoal,
    FinancialGoalContribution,
    IncomeEntry,
    LockedPocket,
    MoneyAmount,
    NetWorthSnapshot,
    PersonProfile,
    RecurringOccurrence,
    RecurringTransaction,
    ReimbursementEntry,
    ReimbursementPayment,
    SplitBill,
    SplitBillItem,
    Transaction,
    WealthAsset,
    WealthAssetMovement,
    WealthCustomCategory,
    WealthLiability,
    WealthLiabilityPayment,
)
from repositories.interfaces import (
    AccountAutomationRepository,
    AccountRepository,
    BudgetPeriodRepository,
    BudgetPlannerRepository,
    CategoryRepository,
    CategoryKeywordRepository,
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
from services.person_ledger import (
    clean_person_label,
    normalize_person_key,
    rewrite_split_bill_person_names,
)
from utils.date_utils import get_today_wib
from utils.formatting import to_money_decimal, to_money_number


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value)


class SQLiteBudgetPeriodRepository(BudgetPeriodRepository):
    """Implementasi SQLite untuk `budget_periods`."""

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> BudgetPeriod:
        keys = row.keys()
        raw_cap = row["max_daily_rollover_cap"] if "max_daily_rollover_cap" in keys else None
        return BudgetPeriod(
            id=int(row["id"]),
            year=int(row["year"]),
            month=int(row["month"]),
            monthly_budget=to_money_number(row["monthly_budget"]),
            default_daily_budget=to_money_number(row["default_daily_budget"]),
            savings_percentage=int(row["savings_percentage"]),
            reward_percentage=int(row["reward_percentage"]),
            next_month_buffer_percentage=int(row["next_month_buffer_percentage"]),
            maximum_reward=to_money_number(row["maximum_reward"]),
            period_closed=bool(row["period_closed"]) if "period_closed" in keys else False,
            closed_at=_parse_dt(row["closed_at"]) if "closed_at" in keys else None,
            rollover_release_percentage=(
                int(row["rollover_release_percentage"])
                if "rollover_release_percentage" in keys and row["rollover_release_percentage"] is not None
                else 100
            ),
            max_daily_rollover_cap=to_money_number(raw_cap) if raw_cap is not None else None,
            protected_savings_buffer=(
                to_money_number(row["protected_savings_buffer"])
                if "protected_savings_buffer" in keys and row["protected_savings_buffer"] is not None
                else 0
            ),
            reward_disbursed_at=(
                _parse_dt(row["reward_disbursed_at"]) if "reward_disbursed_at" in keys else None
            ),
            funding_mode=(
                str(row["funding_mode"])
                if "funding_mode" in keys and row["funding_mode"] in ("manual", "accounts")
                else "manual"
            ),
            effective_start_date=(
                date.fromisoformat(str(row["effective_start_date"]))
                if "effective_start_date" in keys and row["effective_start_date"]
                else None
            ),
            effective_end_date=(
                date.fromisoformat(str(row["effective_end_date"]))
                if "effective_end_date" in keys and row["effective_end_date"]
                else None
            ),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    def get_by_year_month(self, year: int, month: int) -> BudgetPeriod | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM budget_periods
                WHERE year = ? AND month = ?;
                """,
                (year, month),
            ).fetchone()
        return self._row_to_model(row) if row else None

    def list_all(self) -> list[BudgetPeriod]:
        with self._cm.connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM budget_periods
                ORDER BY year DESC, month DESC;
                """
            ).fetchall()
        return [self._row_to_model(r) for r in rows]

    def upsert(self, period: BudgetPeriod) -> BudgetPeriod:
        now_iso = _utc_now_iso()
        closed_at_iso = (
            period.closed_at.isoformat(timespec="seconds") if period.closed_at is not None else None
        )
        disbursed_at_iso = (
            period.reward_disbursed_at.isoformat(timespec="seconds")
            if period.reward_disbursed_at is not None
            else None
        )
        effective_start_iso = (
            period.effective_start_date.isoformat()
            if period.effective_start_date is not None
            else None
        )
        effective_end_iso = (
            period.effective_end_date.isoformat()
            if period.effective_end_date is not None
            else None
        )
        clean_mode = period.funding_mode if period.funding_mode in ("manual", "accounts") else "manual"
        with self._cm.connection() as conn:
            conn.execute(
                """
                INSERT INTO budget_periods (
                    year, month, monthly_budget, default_daily_budget,
                    savings_percentage, reward_percentage,
                    next_month_buffer_percentage, maximum_reward,
                    period_closed, closed_at,
                    rollover_release_percentage, max_daily_rollover_cap,
                    protected_savings_buffer, reward_disbursed_at,
                    funding_mode, effective_start_date, effective_end_date,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(year, month) DO UPDATE SET
                    monthly_budget = excluded.monthly_budget,
                    default_daily_budget = excluded.default_daily_budget,
                    savings_percentage = excluded.savings_percentage,
                    reward_percentage = excluded.reward_percentage,
                    next_month_buffer_percentage = excluded.next_month_buffer_percentage,
                    maximum_reward = excluded.maximum_reward,
                    rollover_release_percentage = excluded.rollover_release_percentage,
                    max_daily_rollover_cap = excluded.max_daily_rollover_cap,
                    protected_savings_buffer = excluded.protected_savings_buffer,
                    funding_mode = excluded.funding_mode,
                    effective_start_date = excluded.effective_start_date,
                    effective_end_date = excluded.effective_end_date,
                    updated_at = excluded.updated_at;
                """,
                (
                    period.year,
                    period.month,
                    to_money_number(period.monthly_budget),
                    to_money_number(period.default_daily_budget),
                    period.savings_percentage,
                    period.reward_percentage,
                    period.next_month_buffer_percentage,
                    to_money_number(period.maximum_reward),
                    1 if period.period_closed else 0,
                    closed_at_iso,
                    period.rollover_release_percentage,
                    (
                        to_money_number(period.max_daily_rollover_cap)
                        if period.max_daily_rollover_cap is not None
                        else None
                    ),
                    to_money_number(period.protected_savings_buffer),
                    disbursed_at_iso,
                    clean_mode,
                    effective_start_iso,
                    effective_end_iso,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute(
                "SELECT * FROM budget_periods WHERE year = ? AND month = ?;",
                (period.year, period.month),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)


    def set_period_closed(
        self,
        year: int,
        month: int,
        *,
        period_closed: bool,
        closed_at: datetime | None,
    ) -> BudgetPeriod:
        now_iso = _utc_now_iso()
        closed_at_iso = (
            closed_at.isoformat(timespec="seconds") if closed_at is not None else None
        )
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE budget_periods
                SET period_closed = ?,
                    closed_at = ?,
                    updated_at = ?
                WHERE year = ? AND month = ?;
                """,
                (
                    1 if period_closed else 0,
                    closed_at_iso,
                    now_iso,
                    year,
                    month,
                ),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Periode budget {year}-{month:02d} tidak ditemukan.")
            row = conn.execute(
                "SELECT * FROM budget_periods WHERE year = ? AND month = ?;",
                (year, month),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def set_reward_disbursed(
        self,
        year: int,
        month: int,
        *,
        disbursed_at: datetime | None,
    ) -> BudgetPeriod:
        now_iso = _utc_now_iso()
        disbursed_iso = (
            disbursed_at.isoformat(timespec="seconds") if disbursed_at is not None else None
        )
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE budget_periods
                SET reward_disbursed_at = ?,
                    updated_at = ?
                WHERE year = ? AND month = ?;
                """,
                (disbursed_iso, now_iso, year, month),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Periode budget {year}-{month:02d} tidak ditemukan.")
            row = conn.execute(
                "SELECT * FROM budget_periods WHERE year = ? AND month = ?;",
                (year, month),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def delete(self, year: int, month: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute(
                "DELETE FROM budget_periods WHERE year = ? AND month = ?;",
                (year, month),
            )
            return cursor.rowcount > 0


class SQLiteCategoryRepository(CategoryRepository):
    """Implementasi SQLite untuk `categories`."""

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> Category:
        keys = row.keys()
        raw_scope = str(row["budget_scope"]).strip().lower() if "budget_scope" in keys and row["budget_scope"] else "daily"
        scope = "special" if raw_scope == "special" else "daily"
        return Category(
            id=int(row["id"]),
            name=str(row["name"]),
            transaction_type=str(row["transaction_type"]),
            is_active=bool(row["is_active"]),
            budget_scope=scope,
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    def list_all(self, *, active_only: bool = True) -> list[Category]:
        sql = "SELECT * FROM categories"
        if active_only:
            sql += " WHERE is_active = 1"
        sql += " ORDER BY name ASC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql).fetchall()
        return [self._row_to_model(r) for r in rows]

    def get_by_id(self, category_id: int) -> Category | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                "SELECT * FROM categories WHERE id = ?;", (category_id,)
            ).fetchone()
        return self._row_to_model(row) if row else None

    def get_by_name(self, name: str) -> Category | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                "SELECT * FROM categories WHERE lower(name) = lower(?);", (name.strip(),)
            ).fetchone()
        return self._row_to_model(row) if row else None

    def create(
        self,
        name: str,
        transaction_type: str = "expense",
        *,
        budget_scope: str = "daily",
    ) -> Category:
        now_iso = _utc_now_iso()
        clean_scope = "special" if str(budget_scope or "").strip().lower() == "special" else "daily"
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO categories (name, transaction_type, budget_scope, is_active, created_at, updated_at)
                VALUES (?, ?, ?, 1, ?, ?);
                """,
                (name.strip(), transaction_type, clean_scope, now_iso, now_iso),
            )
            row = conn.execute(
                "SELECT * FROM categories WHERE id = ?;", (cursor.lastrowid,)
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def update(
        self,
        category_id: int,
        *,
        name: str,
        is_active: bool,
        budget_scope: str | None = None,
    ) -> Category:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            if budget_scope is not None:
                clean_scope = "special" if str(budget_scope).strip().lower() == "special" else "daily"
                cursor = conn.execute(
                    """
                    UPDATE categories
                    SET name = ?, is_active = ?, budget_scope = ?, updated_at = ?
                    WHERE id = ?;
                    """,
                    (name.strip(), 1 if is_active else 0, clean_scope, now_iso, category_id),
                )
            else:
                cursor = conn.execute(
                    """
                    UPDATE categories
                    SET name = ?, is_active = ?, updated_at = ?
                    WHERE id = ?;
                    """,
                    (name.strip(), 1 if is_active else 0, now_iso, category_id),
                )
            if cursor.rowcount == 0:
                raise LookupError(f"Kategori ID {category_id} tidak ditemukan.")
            row = conn.execute(
                "SELECT * FROM categories WHERE id = ?;", (category_id,)
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def count_usage(self, category_id: int) -> int:
        with self._cm.connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM transactions WHERE category_id = ? AND deleted_at IS NULL;",
                (category_id,),
            ).fetchone()
        return int(row["cnt"]) if row else 0

    def delete(self, category_id: int) -> bool:
        with self._cm.connection() as conn:
            conn.execute(
                "UPDATE transactions SET category_id = NULL WHERE category_id = ? AND deleted_at IS NOT NULL;",
                (category_id,),
            )
            conn.execute(
                "DELETE FROM budget_allocations WHERE category_id = ?;",
                (category_id,),
            )
            cursor = conn.execute(
                "DELETE FROM categories WHERE id = ?;", (category_id,)
            )
            return cursor.rowcount > 0


class SQLiteLockedPocketRepository(LockedPocketRepository):
    """Implementasi SQLite untuk `locked_pockets` (Pos Terkunci Non-Operasional)."""

    _BASE_SELECT = """
        SELECT
            lp.*,
            a.name AS account_name,
            COALESCE((
                SELECT SUM(t.amount)
                FROM transactions t
                WHERE t.locked_pocket_id = lp.id
                  AND t.transaction_type = 'expense'
                  AND t.deleted_at IS NULL
            ), 0) AS spent_amount
        FROM locked_pockets lp
        LEFT JOIN accounts a ON a.id = lp.account_id
    """

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> LockedPocket:
        allocated = to_money_number(row["allocated_amount"])
        spent = to_money_number(row["spent_amount"])
        remaining = max(0, to_money_number(to_money_decimal(allocated) - to_money_decimal(spent)))
        return LockedPocket(
            id=int(row["id"]),
            name=str(row["name"]),
            pocket_type=str(row["pocket_type"]),
            allocated_amount=allocated,
            account_id=int(row["account_id"]) if row["account_id"] is not None else None,
            notes=str(row["notes"]),
            is_active=bool(row["is_active"]),
            spent_amount=spent,
            remaining_amount=remaining,
            account_name=str(row["account_name"]) if row["account_name"] is not None else None,
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    def list_all(self, *, active_only: bool = False) -> list[LockedPocket]:
        sql = self._BASE_SELECT
        if active_only:
            sql += " WHERE lp.is_active = 1"
        sql += " ORDER BY lp.is_active DESC, lp.name ASC, lp.id ASC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql).fetchall()
        return [self._row_to_model(r) for r in rows]

    def get_by_id(self, pocket_id: int) -> LockedPocket | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE lp.id = ?;",
                (pocket_id,),
            ).fetchone()
        return self._row_to_model(row) if row else None

    def create(self, pocket: LockedPocket) -> LockedPocket:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO locked_pockets (
                    name, pocket_type, allocated_amount, account_id,
                    notes, is_active, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    pocket.name.strip(),
                    pocket.pocket_type,
                    to_money_number(pocket.allocated_amount),
                    pocket.account_id,
                    pocket.notes,
                    1 if pocket.is_active else 0,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE lp.id = ?;",
                (cursor.lastrowid,),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def update(self, pocket: LockedPocket) -> LockedPocket:
        if pocket.id is None:
            raise ValueError("ID Pos Terkunci wajib tersedia untuk pembaruan.")
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE locked_pockets
                SET name = ?,
                    pocket_type = ?,
                    allocated_amount = ?,
                    account_id = ?,
                    notes = ?,
                    is_active = ?,
                    updated_at = ?
                WHERE id = ?;
                """,
                (
                    pocket.name.strip(),
                    pocket.pocket_type,
                    to_money_number(pocket.allocated_amount),
                    pocket.account_id,
                    pocket.notes,
                    1 if pocket.is_active else 0,
                    now_iso,
                    pocket.id,
                ),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Pos Terkunci ID {pocket.id} tidak ditemukan.")
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE lp.id = ?;",
                (pocket.id,),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def delete(self, pocket_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute(
                "DELETE FROM locked_pockets WHERE id = ?;",
                (pocket_id,),
            )
        return cursor.rowcount > 0


class SQLiteTransactionRepository(TransactionRepository):
    """Implementasi SQLite untuk `transactions` dengan dukungan soft delete, account link, dan idempotency."""

    _BASE_SELECT = """
        SELECT
            t.*,
            c.name AS category_name,
            COALESCE(c.budget_scope, 'daily') AS category_budget_scope,
            a.name AS account_name,
            lp.name AS locked_pocket_name
        FROM transactions t
        LEFT JOIN categories c ON c.id = t.category_id
        LEFT JOIN accounts a ON a.id = t.account_id
        LEFT JOIN locked_pockets lp ON lp.id = t.locked_pocket_id
    """

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> Transaction:
        keys = row.keys()
        raw_cat_scope = (
            str(row["category_budget_scope"]).strip().lower()
            if "category_budget_scope" in keys and row["category_budget_scope"]
            else "daily"
        )
        cat_scope = "special" if raw_cat_scope == "special" else "daily"
        return Transaction(
            id=int(row["id"]),
            transaction_date=date.fromisoformat(str(row["transaction_date"])),
            transaction_type=str(row["transaction_type"]),
            amount=to_money_number(row["amount"]),
            category_id=int(row["category_id"]) if row["category_id"] is not None else None,
            description=str(row["description"]),
            is_reward=bool(row["is_reward"]),
            is_complete=bool(row["is_complete"]),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
            deleted_at=_parse_dt(row["deleted_at"]),
            category_name=str(row["category_name"]) if row["category_name"] is not None else None,
            account_id=(
                int(row["account_id"])
                if "account_id" in keys and row["account_id"] is not None
                else None
            ),
            account_name=(
                str(row["account_name"])
                if "account_name" in keys and row["account_name"] is not None
                else None
            ),
            idempotency_hash=(
                str(row["idempotency_hash"])
                if "idempotency_hash" in keys and row["idempotency_hash"] is not None
                else None
            ),
            locked_pocket_id=(
                int(row["locked_pocket_id"])
                if "locked_pocket_id" in keys and row["locked_pocket_id"] is not None
                else None
            ),
            locked_pocket_name=(
                str(row["locked_pocket_name"])
                if "locked_pocket_name" in keys and row["locked_pocket_name"] is not None
                else None
            ),
            split_bill_id=(
                int(row["split_bill_id"])
                if "split_bill_id" in keys and row["split_bill_id"] is not None
                else None
            ),
            category_budget_scope=cat_scope,
        )

    def create(self, transaction: Transaction) -> Transaction:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO transactions (
                    transaction_date, transaction_type, amount, category_id,
                    description, is_reward, is_complete,
                    account_id, idempotency_hash,
                    locked_pocket_id, split_bill_id,
                    created_at, updated_at, deleted_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL);
                """,
                (
                    transaction.transaction_date.isoformat(),
                    transaction.transaction_type,
                    to_money_number(transaction.amount),
                    transaction.category_id,
                    transaction.description,
                    1 if transaction.is_reward else 0,
                    1 if transaction.is_complete else 0,
                    transaction.account_id,
                    transaction.idempotency_hash,
                    transaction.locked_pocket_id,
                    transaction.split_bill_id,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE t.id = ?;",
                (cursor.lastrowid,),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def get_by_id(self, transaction_id: int, *, include_deleted: bool = False) -> Transaction | None:
        sql = f"{self._BASE_SELECT} WHERE t.id = ?"
        if not include_deleted:
            sql += " AND t.deleted_at IS NULL"
        sql += ";"
        with self._cm.connection() as conn:
            row = conn.execute(sql, (transaction_id,)).fetchone()
        return self._row_to_model(row) if row else None

    def list_by_date_range(
        self,
        start_date: date,
        end_date: date,
        *,
        include_deleted: bool = False,
    ) -> list[Transaction]:
        sql = f"{self._BASE_SELECT} WHERE t.transaction_date >= ? AND t.transaction_date <= ?"
        if not include_deleted:
            sql += " AND t.deleted_at IS NULL"
        sql += " ORDER BY t.transaction_date ASC, t.id ASC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql, (start_date.isoformat(), end_date.isoformat())).fetchall()
        return [self._row_to_model(r) for r in rows]

    def list_recent(self, *, limit: int = 20) -> list[Transaction]:
        clean_limit = max(0, int(limit))
        if clean_limit == 0:
            return []
        sql = (
            f"{self._BASE_SELECT} "
            "WHERE t.deleted_at IS NULL "
            "ORDER BY t.transaction_date DESC, t.id DESC "
            "LIMIT ?;"
        )
        with self._cm.connection() as conn:
            rows = conn.execute(sql, (clean_limit,)).fetchall()
        return [self._row_to_model(r) for r in rows]

    def update(self, transaction: Transaction) -> Transaction:
        if transaction.id is None:
            raise ValueError("ID transaksi wajib tersedia untuk pembaruan.")
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE transactions
                SET transaction_date = ?,
                    transaction_type = ?,
                    amount = ?,
                    category_id = ?,
                    description = ?,
                    is_reward = ?,
                    is_complete = ?,
                    account_id = ?,
                    locked_pocket_id = ?,
                    split_bill_id = ?,
                    updated_at = ?
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (
                    transaction.transaction_date.isoformat(),
                    transaction.transaction_type,
                    to_money_number(transaction.amount),
                    transaction.category_id,
                    transaction.description,
                    1 if transaction.is_reward else 0,
                    1 if transaction.is_complete else 0,
                    transaction.account_id,
                    transaction.locked_pocket_id,
                    transaction.split_bill_id,
                    now_iso,
                    transaction.id,
                ),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Transaksi ID {transaction.id} tidak ditemukan atau sudah dihapus.")
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE t.id = ?;",
                (transaction.id,),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def soft_delete(self, transaction_id: int) -> bool:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE transactions
                SET deleted_at = ?, updated_at = ?
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (now_iso, now_iso, transaction_id),
            )
        return cursor.rowcount > 0

    def restore(self, transaction_id: int) -> bool:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE transactions
                SET deleted_at = NULL, updated_at = ?
                WHERE id = ? AND deleted_at IS NOT NULL;
                """,
                (now_iso, transaction_id),
            )
        return cursor.rowcount > 0

    def exists_by_idempotency_hash(self, idempotency_hash: str) -> bool:
        with self._cm.connection() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM transactions
                WHERE idempotency_hash = ? AND deleted_at IS NULL
                LIMIT 1;
                """,
                (idempotency_hash,),
            ).fetchone()
        return row is not None


class SQLiteSettingsRepository(SettingsRepository):
    """Implementasi SQLite untuk `application_settings`."""

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> ApplicationSetting:
        return ApplicationSetting(
            key=str(row["key"]),
            value=str(row["value"]),
            description=str(row["description"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    def get(self, key: str) -> ApplicationSetting | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                "SELECT * FROM application_settings WHERE key = ?;", (key,)
            ).fetchone()
        return self._row_to_model(row) if row else None

    def list_all(self) -> list[ApplicationSetting]:
        with self._cm.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM application_settings ORDER BY key ASC;"
            ).fetchall()
        return [self._row_to_model(r) for r in rows]

    def upsert(self, key: str, value: str, description: str = "") -> ApplicationSetting:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            conn.execute(
                """
                INSERT INTO application_settings (key, value, description, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    description = CASE
                        WHEN excluded.description != '' THEN excluded.description
                        ELSE application_settings.description
                    END,
                    updated_at = excluded.updated_at;
                """,
                (key, value, description, now_iso),
            )
            row = conn.execute(
                "SELECT * FROM application_settings WHERE key = ?;", (key,)
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)


class SQLiteAccountRepository(AccountRepository):
    """Implementasi SQLite untuk `accounts` dengan perhitungan saldo deterministik."""

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> Account:
        keys = set(row.keys()) if hasattr(row, "keys") else set()
        raw_start = row["interest_start_date"] if "interest_start_date" in keys else None
        return Account(
            id=int(row["id"]),
            name=str(row["name"]),
            account_type=str(row["account_type"]),
            initial_balance=to_money_number(row["initial_balance"]),
            current_balance=to_money_number(row["current_balance"]),
            is_active=bool(row["is_active"]),
            interest_enabled=bool(row["interest_enabled"]) if "interest_enabled" in keys else False,
            interest_rate_pa=float(row["interest_rate_pa"] or 0) if "interest_rate_pa" in keys else 0.0,
            interest_frequency=str(row["interest_frequency"] or "daily") if "interest_frequency" in keys else "daily",
            interest_day=int(row["interest_day"] or 1) if "interest_day" in keys else 1,
            interest_day_count=int(row["interest_day_count"] or 365) if "interest_day_count" in keys else 365,
            interest_rounding=str(row["interest_rounding"] or "floor_rupiah") if "interest_rounding" in keys else "floor_rupiah",
            interest_start_date=date.fromisoformat(str(raw_start)) if raw_start else None,
            interest_tax_mode=str(row["interest_tax_mode"] or "auto_id_7_5m") if "interest_tax_mode" in keys else "auto_id_7_5m",
            interest_tax_rate=float(row["interest_tax_rate"] or 0) if "interest_tax_rate" in keys else 0.0,
            admin_fee_enabled=bool(row["admin_fee_enabled"]) if "admin_fee_enabled" in keys else False,
            monthly_admin_fee=to_money_number(row["monthly_admin_fee"] or 0) if "monthly_admin_fee" in keys else 0,
            admin_fee_day=int(row["admin_fee_day"] or 1) if "admin_fee_day" in keys else 1,
            admin_fee_affects_budget=bool(row["admin_fee_affects_budget"]) if "admin_fee_affects_budget" in keys else False,
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    def list_all(self, *, active_only: bool = True) -> list[Account]:
        sql = "SELECT * FROM accounts"
        if active_only:
            sql += " WHERE is_active = 1"
        sql += " ORDER BY id ASC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql).fetchall()
        return [self._row_to_model(r) for r in rows]

    def get_by_id(self, account_id: int) -> Account | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                "SELECT * FROM accounts WHERE id = ?;", (account_id,)
            ).fetchone()
        return self._row_to_model(row) if row else None

    def get_by_name(self, name: str) -> Account | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                "SELECT * FROM accounts WHERE lower(name) = lower(?);", (name.strip(),)
            ).fetchone()
        return self._row_to_model(row) if row else None

    def create(self, account: Account) -> Account:
        now_iso = _utc_now_iso()
        init_bal = to_money_number(account.initial_balance)
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO accounts (
                    name, account_type, initial_balance, current_balance, is_active,
                    interest_enabled, interest_rate_pa, interest_frequency, interest_day,
                    interest_day_count, interest_rounding, interest_start_date,
                    interest_tax_mode, interest_tax_rate,
                    admin_fee_enabled, monthly_admin_fee, admin_fee_day, admin_fee_affects_budget,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    account.name.strip(),
                    account.account_type,
                    init_bal,
                    init_bal,
                    1 if account.is_active else 0,
                    1 if account.interest_enabled else 0,
                    float(account.interest_rate_pa or 0),
                    account.interest_frequency or "daily",
                    int(account.interest_day or 1),
                    int(account.interest_day_count or 365),
                    account.interest_rounding or "floor_rupiah",
                    account.interest_start_date.isoformat() if account.interest_start_date else None,
                    account.interest_tax_mode or "auto_id_7_5m",
                    float(account.interest_tax_rate or 0),
                    1 if account.admin_fee_enabled else 0,
                    to_money_number(account.monthly_admin_fee or 0),
                    int(account.admin_fee_day or 1),
                    1 if account.admin_fee_affects_budget else 0,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute(
                "SELECT * FROM accounts WHERE id = ?;", (cursor.lastrowid,)
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def update(
        self,
        account_id: int,
        *,
        name: str,
        account_type: str,
        initial_balance: MoneyAmount,
        is_active: bool,
    ) -> Account:
        now_iso = _utc_now_iso()
        clean_init = to_money_number(initial_balance)
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE accounts
                SET name = ?, account_type = ?, initial_balance = ?, is_active = ?, updated_at = ?
                WHERE id = ?;
                """,
                (name.strip(), account_type, clean_init, 1 if is_active else 0, now_iso, account_id),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Akun ID {account_id} tidak ditemukan.")
            return self._recalculate_in_conn(conn, account_id)

    def update_automation_rules(
        self,
        account_id: int,
        *,
        interest_enabled: bool,
        interest_rate_pa: float,
        interest_frequency: str,
        interest_day: int,
        interest_day_count: int,
        interest_rounding: str,
        interest_start_date: date | None,
        interest_tax_mode: str,
        interest_tax_rate: float,
        admin_fee_enabled: bool,
        monthly_admin_fee: MoneyAmount,
        admin_fee_day: int,
        admin_fee_affects_budget: bool,
    ) -> Account:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE accounts
                SET interest_enabled = ?,
                    interest_rate_pa = ?,
                    interest_frequency = ?,
                    interest_day = ?,
                    interest_day_count = ?,
                    interest_rounding = ?,
                    interest_start_date = ?,
                    interest_tax_mode = ?,
                    interest_tax_rate = ?,
                    admin_fee_enabled = ?,
                    monthly_admin_fee = ?,
                    admin_fee_day = ?,
                    admin_fee_affects_budget = ?,
                    updated_at = ?
                WHERE id = ?;
                """,
                (
                    1 if interest_enabled else 0,
                    float(interest_rate_pa or 0),
                    interest_frequency,
                    int(interest_day),
                    int(interest_day_count),
                    interest_rounding,
                    interest_start_date.isoformat() if interest_start_date else None,
                    interest_tax_mode,
                    float(interest_tax_rate or 0),
                    1 if admin_fee_enabled else 0,
                    to_money_number(monthly_admin_fee or 0),
                    int(admin_fee_day),
                    1 if admin_fee_affects_budget else 0,
                    now_iso,
                    account_id,
                ),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Akun ID {account_id} tidak ditemukan.")
            row = conn.execute("SELECT * FROM accounts WHERE id = ?;", (account_id,)).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def count_references(self, account_id: int) -> dict[str, int]:
        with self._cm.connection() as conn:
            tx_cnt = int(
                conn.execute(
                    "SELECT COUNT(*) AS cnt FROM transactions WHERE account_id = ?;",
                    (account_id,),
                ).fetchone()["cnt"]
            )
            inc_cnt = int(
                conn.execute(
                    "SELECT COUNT(*) AS cnt FROM income_entries WHERE account_id = ?;",
                    (account_id,),
                ).fetchone()["cnt"]
            )
            tr_cnt = int(
                conn.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM account_transfers
                    WHERE from_account_id = ? OR to_account_id = ?;
                    """,
                    (account_id, account_id),
                ).fetchone()["cnt"]
            )
            rec_cnt = int(
                conn.execute(
                    "SELECT COUNT(*) AS cnt FROM balance_reconciliations WHERE account_id = ?;",
                    (account_id,),
                ).fetchone()["cnt"]
            )
            reimb_cnt = int(
                conn.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM reimbursements
                    WHERE deleted_at IS NULL AND (account_id = ? OR settlement_account_id = ?);
                    """,
                    (account_id, account_id),
                ).fetchone()["cnt"]
            )
            reimb_pay_cnt = int(
                conn.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM reimbursement_payments rp
                    JOIN reimbursements r ON r.id = rp.reimbursement_id
                    WHERE rp.account_id = ? AND r.deleted_at IS NULL;
                    """,
                    (account_id,),
                ).fetchone()["cnt"]
            )
            pocket_cnt = int(
                conn.execute(
                    "SELECT COUNT(*) AS cnt FROM locked_pockets WHERE account_id = ?;",
                    (account_id,),
                ).fetchone()["cnt"]
            )
            split_cnt = int(
                conn.execute(
                    "SELECT COUNT(*) AS cnt FROM split_bills WHERE deleted_at IS NULL AND account_id = ?;",
                    (account_id,),
                ).fetchone()["cnt"]
            )
            asset_mov_cnt = int(
                conn.execute(
                    "SELECT COUNT(*) AS cnt FROM wealth_asset_movements WHERE account_id = ?;",
                    (account_id,),
                ).fetchone()["cnt"]
            )
            goal_contrib_cnt = int(
                conn.execute(
                    "SELECT COUNT(*) AS cnt FROM financial_goal_contributions WHERE account_id = ?;",
                    (account_id,),
                ).fetchone()["cnt"]
            )
            liab_pay_cnt = int(
                conn.execute(
                    "SELECT COUNT(*) AS cnt FROM wealth_liability_payments WHERE account_id = ?;",
                    (account_id,),
                ).fetchone()["cnt"]
            )
            auto_log_cnt = int(
                conn.execute(
                    "SELECT COUNT(*) AS cnt FROM account_automation_logs WHERE account_id = ?;",
                    (account_id,),
                ).fetchone()["cnt"]
            )
        return {
            "transactions": tx_cnt,
            "incomes": inc_cnt,
            "transfers": tr_cnt,
            "reconciliations": rec_cnt,
            "reimbursements": reimb_cnt,
            "reimbursement_payments": reimb_pay_cnt,
            "locked_pockets": pocket_cnt,
            "split_bills": split_cnt,
            "wealth_asset_movements": asset_mov_cnt,
            "financial_goal_contributions": goal_contrib_cnt,
            "wealth_liability_payments": liab_pay_cnt,
            "account_automation_logs": auto_log_cnt,
        }

    def delete(self, account_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute("DELETE FROM accounts WHERE id = ?;", (account_id,))
            return cursor.rowcount > 0

    def set_active(self, account_id: int, *, is_active: bool) -> Account:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE accounts
                SET is_active = ?, updated_at = ?
                WHERE id = ?;
                """,
                (1 if is_active else 0, now_iso, account_id),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Akun ID {account_id} tidak ditemukan.")
            row = conn.execute(
                "SELECT * FROM accounts WHERE id = ?;", (account_id,)
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def _recalculate_in_conn(self, conn: sqlite3.Connection, account_id: int) -> Account:
        now_iso = _utc_now_iso()
        calc_row = conn.execute(
            """
            SELECT
                a.initial_balance
                + COALESCE((
                    SELECT SUM(amount) FROM income_entries
                    WHERE account_id = a.id AND is_deleted = 0
                ), 0)
                - COALESCE((
                    SELECT SUM(amount) FROM transactions
                    WHERE account_id = a.id AND deleted_at IS NULL AND transaction_type = 'expense'
                ), 0)
                - COALESCE((
                    SELECT SUM(amount) FROM account_transfers
                    WHERE from_account_id = a.id
                ), 0)
                + COALESCE((
                    SELECT SUM(amount) FROM account_transfers
                    WHERE to_account_id = a.id
                ), 0)
                - COALESCE((
                    SELECT SUM(fee_amount) FROM account_transfers
                    WHERE from_account_id = a.id AND fee_transaction_id IS NULL
                ), 0)
                + COALESCE((
                    SELECT SUM(discrepancy_amount) FROM balance_reconciliations
                    WHERE account_id = a.id
                ), 0)
                + COALESCE((
                    SELECT SUM(net_amount) FROM account_automation_logs
                    WHERE account_id = a.id AND status = 'applied' AND linked_transaction_id IS NULL
                ), 0)
                - COALESCE((
                    SELECT SUM(reimbursable_amount) FROM reimbursements
                    WHERE account_id = a.id AND direction = 'receivable' AND deleted_at IS NULL
                ), 0)
                + COALESCE((
                    SELECT SUM(reimbursable_amount) FROM reimbursements
                    WHERE account_id = a.id AND direction = 'payable' AND split_bill_id IS NULL AND deleted_at IS NULL
                ), 0)
                + COALESCE((
                    SELECT SUM(rp.amount)
                    FROM reimbursement_payments rp
                    JOIN reimbursements r ON r.id = rp.reimbursement_id
                    WHERE rp.account_id = a.id AND r.direction = 'receivable' AND r.deleted_at IS NULL
                ), 0)
                - COALESCE((
                    SELECT SUM(rp.amount)
                    FROM reimbursement_payments rp
                    JOIN reimbursements r ON r.id = rp.reimbursement_id
                    WHERE rp.account_id = a.id AND r.direction = 'payable' AND r.deleted_at IS NULL
                ), 0)
                - COALESCE((
                    SELECT SUM(amount) FROM wealth_asset_movements
                    WHERE account_id = a.id AND movement_type = 'topup'
                ), 0)
                + COALESCE((
                    SELECT SUM(amount) FROM wealth_asset_movements
                    WHERE account_id = a.id AND movement_type = 'withdraw'
                ), 0)
                - COALESCE((
                    SELECT SUM(amount) FROM financial_goal_contributions
                    WHERE account_id = a.id
                ), 0)
                - COALESCE((
                    SELECT SUM(amount) FROM wealth_liability_payments
                    WHERE account_id = a.id
                ), 0) AS computed_balance
            FROM accounts a
            WHERE a.id = ?;
            """,
            (account_id,),
        ).fetchone()

        if calc_row is None:
            raise LookupError(f"Akun ID {account_id} tidak ditemukan.")
        computed = to_money_number(calc_row["computed_balance"])
        conn.execute(
            """
            UPDATE accounts
            SET current_balance = ?, updated_at = ?
            WHERE id = ?;
            """,
            (computed, now_iso, account_id),
        )
        updated_row = conn.execute(
            "SELECT * FROM accounts WHERE id = ?;", (account_id,)
        ).fetchone()
        assert updated_row is not None
        return self._row_to_model(updated_row)

    def recalculate_balance(self, account_id: int) -> Account:
        with self._cm.connection() as conn:
            return self._recalculate_in_conn(conn, account_id)

    def recalculate_all_balances(self) -> list[Account]:
        with self._cm.connection() as conn:
            rows = conn.execute("SELECT id FROM accounts ORDER BY id ASC;").fetchall()
            return [self._recalculate_in_conn(conn, int(r["id"])) for r in rows]


class SQLiteIncomeRepository(IncomeRepository):
    """Implementasi SQLite untuk `income_entries`."""

    _BASE_SELECT = """
        SELECT i.*, a.name AS account_name
        FROM income_entries i
        LEFT JOIN accounts a ON a.id = i.account_id
    """

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> IncomeEntry:
        keys = row.keys()
        return IncomeEntry(
            id=int(row["id"]),
            period_id=int(row["period_id"]) if row["period_id"] is not None else None,
            account_id=int(row["account_id"]),
            entry_date=date.fromisoformat(str(row["date"])),
            amount=to_money_number(row["amount"]),
            source=str(row["source"]),
            notes=str(row["notes"]),
            is_deleted=bool(row["is_deleted"]),
            created_at=_parse_dt(row["created_at"]),
            account_name=str(row["account_name"]) if row["account_name"] is not None else None,
            idempotency_hash=(
                str(row["idempotency_hash"])
                if "idempotency_hash" in keys and row["idempotency_hash"] is not None
                else None
            ),
        )

    def create(self, income: IncomeEntry) -> IncomeEntry:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO income_entries (
                    period_id, account_id, date, amount, source,
                    notes, is_deleted, idempotency_hash, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?);
                """,
                (
                    income.period_id,
                    income.account_id,
                    income.entry_date.isoformat(),
                    to_money_number(income.amount),
                    income.source,
                    income.notes,
                    income.idempotency_hash,
                    now_iso,
                ),
            )
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE i.id = ?;",
                (cursor.lastrowid,),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def get_by_id(self, income_id: int, *, include_deleted: bool = False) -> IncomeEntry | None:
        sql = f"{self._BASE_SELECT} WHERE i.id = ?"
        if not include_deleted:
            sql += " AND i.is_deleted = 0"
        sql += ";"
        with self._cm.connection() as conn:
            row = conn.execute(sql, (income_id,)).fetchone()
        return self._row_to_model(row) if row else None

    def list_by_date_range(
        self,
        start_date: date,
        end_date: date,
        *,
        include_deleted: bool = False,
    ) -> list[IncomeEntry]:
        sql = f"{self._BASE_SELECT} WHERE i.date >= ? AND i.date <= ?"
        if not include_deleted:
            sql += " AND i.is_deleted = 0"
        sql += " ORDER BY i.date ASC, i.id ASC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql, (start_date.isoformat(), end_date.isoformat())).fetchall()
        return [self._row_to_model(r) for r in rows]

    def update(self, income: IncomeEntry) -> IncomeEntry:
        if income.id is None:
            raise ValueError("ID pemasukan wajib tersedia untuk pembaruan.")
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE income_entries
                SET period_id = ?,
                    account_id = ?,
                    date = ?,
                    amount = ?,
                    source = ?,
                    notes = ?
                WHERE id = ? AND is_deleted = 0;
                """,
                (
                    income.period_id,
                    income.account_id,
                    income.entry_date.isoformat(),
                    to_money_number(income.amount),
                    income.source,
                    income.notes,
                    income.id,
                ),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Catatan pemasukan ID {income.id} tidak ditemukan atau sudah dihapus.")
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE i.id = ?;",
                (income.id,),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def soft_delete(self, income_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute(
                "UPDATE income_entries SET is_deleted = 1 WHERE id = ? AND is_deleted = 0;",
                (income_id,),
            )
        return cursor.rowcount > 0

    def restore(self, income_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute(
                "UPDATE income_entries SET is_deleted = 0 WHERE id = ? AND is_deleted = 1;",
                (income_id,),
            )
        return cursor.rowcount > 0

    def exists_by_idempotency_hash(self, idempotency_hash: str) -> bool:
        with self._cm.connection() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM income_entries
                WHERE idempotency_hash = ? AND is_deleted = 0
                LIMIT 1;
                """,
                (idempotency_hash,),
            ).fetchone()
        return row is not None


class SQLiteTransferRepository(TransferRepository):
    """Implementasi SQLite untuk `account_transfers`."""

    _BASE_SELECT = """
        SELECT
            tr.*,
            fa.name AS from_account_name,
            ta.name AS to_account_name
        FROM account_transfers tr
        LEFT JOIN accounts fa ON fa.id = tr.from_account_id
        LEFT JOIN accounts ta ON ta.id = tr.to_account_id
    """

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> AccountTransfer:
        return AccountTransfer(
            id=int(row["id"]),
            from_account_id=int(row["from_account_id"]),
            to_account_id=int(row["to_account_id"]),
            transfer_date=date.fromisoformat(str(row["date"])),
            amount=to_money_number(row["amount"]),
            fee_amount=to_money_number(row["fee_amount"]),
            notes=str(row["notes"]),
            fee_transaction_id=(
                int(row["fee_transaction_id"]) if row["fee_transaction_id"] is not None else None
            ),
            created_at=_parse_dt(row["created_at"]),
            from_account_name=(
                str(row["from_account_name"]) if row["from_account_name"] is not None else None
            ),
            to_account_name=(
                str(row["to_account_name"]) if row["to_account_name"] is not None else None
            ),
        )

    def create(self, transfer: AccountTransfer) -> AccountTransfer:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO account_transfers (
                    from_account_id, to_account_id, date, amount,
                    fee_amount, fee_transaction_id, notes, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    transfer.from_account_id,
                    transfer.to_account_id,
                    transfer.transfer_date.isoformat(),
                    to_money_number(transfer.amount),
                    to_money_number(transfer.fee_amount),
                    transfer.fee_transaction_id,
                    transfer.notes,
                    now_iso,
                ),
            )
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE tr.id = ?;",
                (cursor.lastrowid,),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def get_by_id(self, transfer_id: int) -> AccountTransfer | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE tr.id = ?;",
                (transfer_id,),
            ).fetchone()
        return self._row_to_model(row) if row is not None else None

    def list_all(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[AccountTransfer]:
        clauses: list[str] = []
        params: list[str] = []
        if start_date is not None:
            clauses.append("tr.date >= ?")
            params.append(start_date.isoformat())
        if end_date is not None:
            clauses.append("tr.date <= ?")
            params.append(end_date.isoformat())
        sql = self._BASE_SELECT
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY tr.date DESC, tr.id DESC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._row_to_model(r) for r in rows]

    def update(self, transfer: AccountTransfer) -> AccountTransfer:
        if transfer.id is None:
            raise ValueError("ID transfer wajib diisi saat memperbarui.")
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE account_transfers
                SET from_account_id = ?, to_account_id = ?, date = ?,
                    amount = ?, fee_amount = ?, fee_transaction_id = ?, notes = ?
                WHERE id = ?;
                """,
                (
                    transfer.from_account_id,
                    transfer.to_account_id,
                    transfer.transfer_date.isoformat(),
                    to_money_number(transfer.amount),
                    to_money_number(transfer.fee_amount),
                    transfer.fee_transaction_id,
                    transfer.notes,
                    transfer.id,
                ),
            )
            if cursor.rowcount == 0:
                raise LookupError("Catatan transfer tidak ditemukan.")
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE tr.id = ?;",
                (transfer.id,),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def delete(self, transfer_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute(
                "DELETE FROM account_transfers WHERE id = ?;",
                (transfer_id,),
            )
            return cursor.rowcount > 0


class SQLiteReconciliationRepository(ReconciliationRepository):
    """Implementasi SQLite untuk `balance_reconciliations`."""

    _BASE_SELECT = """
        SELECT r.*, a.name AS account_name
        FROM balance_reconciliations r
        LEFT JOIN accounts a ON a.id = r.account_id
    """

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> BalanceReconciliation:
        return BalanceReconciliation(
            id=int(row["id"]),
            account_id=int(row["account_id"]),
            reconciliation_date=date.fromisoformat(str(row["date"])),
            system_balance=to_money_number(row["system_balance"]),
            actual_balance=to_money_number(row["actual_balance"]),
            discrepancy_amount=to_money_number(row["discrepancy_amount"]),
            notes=str(row["notes"]),
            created_at=_parse_dt(row["created_at"]),
            account_name=str(row["account_name"]) if row["account_name"] is not None else None,
        )

    def create(self, reconciliation: BalanceReconciliation) -> BalanceReconciliation:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO balance_reconciliations (
                    account_id, date, system_balance, actual_balance,
                    discrepancy_amount, notes, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    reconciliation.account_id,
                    reconciliation.reconciliation_date.isoformat(),
                    to_money_number(reconciliation.system_balance),
                    to_money_number(reconciliation.actual_balance),
                    to_money_number(reconciliation.discrepancy_amount),
                    reconciliation.notes,
                    now_iso,
                ),
            )
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE r.id = ?;",
                (cursor.lastrowid,),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def get_by_id(self, reconciliation_id: int) -> BalanceReconciliation | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE r.id = ?;",
                (reconciliation_id,),
            ).fetchone()
        return self._row_to_model(row) if row is not None else None

    def list_all(self, *, account_id: int | None = None) -> list[BalanceReconciliation]:
        sql = self._BASE_SELECT
        params: tuple[int, ...] = ()
        if account_id is not None:
            sql += " WHERE r.account_id = ?"
            params = (account_id,)
        sql += " ORDER BY r.date DESC, r.id DESC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_model(r) for r in rows]

    def delete(self, reconciliation_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute(
                "DELETE FROM balance_reconciliations WHERE id = ?;",
                (reconciliation_id,),
            )
            return cursor.rowcount > 0


class SQLiteBudgetPlannerRepository(BudgetPlannerRepository):
    """Implementasi SQLite untuk `budget_allocations` dan `budget_funding_sources`."""

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_alloc(row: sqlite3.Row) -> BudgetAllocation:
        return BudgetAllocation(
            id=int(row["id"]),
            year=int(row["year"]),
            month=int(row["month"]),
            category_id=int(row["category_id"]),
            percentage=int(row["percentage"]),
            allocated_amount=to_money_number(row["allocated_amount"]),
            category_name=str(row["category_name"]) if row["category_name"] is not None else None,
            updated_at=_parse_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_source(row: sqlite3.Row) -> BudgetFundingSource:
        return BudgetFundingSource(
            id=int(row["id"]),
            year=int(row["year"]),
            month=int(row["month"]),
            account_id=int(row["account_id"]),
            percentage=int(row["percentage"]),
            drawn_amount=to_money_number(row["drawn_amount"]),
            account_name=str(row["account_name"]) if row["account_name"] is not None else None,
            updated_at=_parse_dt(row["updated_at"]),
        )

    def list_allocations(self, year: int, month: int) -> list[BudgetAllocation]:
        with self._cm.connection() as conn:
            rows = conn.execute(
                """
                SELECT ba.*, c.name AS category_name
                FROM budget_allocations ba
                LEFT JOIN categories c ON c.id = ba.category_id
                WHERE ba.year = ? AND ba.month = ?
                ORDER BY ba.percentage DESC, c.name ASC;
                """,
                (year, month),
            ).fetchall()
        return [self._row_to_alloc(r) for r in rows]

    def list_all_allocations(self) -> list[BudgetAllocation]:
        with self._cm.connection() as conn:
            rows = conn.execute(
                """
                SELECT ba.*, c.name AS category_name
                FROM budget_allocations ba
                LEFT JOIN categories c ON c.id = ba.category_id
                ORDER BY ba.year ASC, ba.month ASC, ba.percentage DESC, c.name ASC;
                """
            ).fetchall()
        return [self._row_to_alloc(r) for r in rows]

    def replace_allocations(
        self,
        year: int,
        month: int,
        allocations: list[BudgetAllocation],
    ) -> list[BudgetAllocation]:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            conn.execute(
                "DELETE FROM budget_allocations WHERE year = ? AND month = ?;",
                (year, month),
            )
            for item in allocations:
                if item.percentage <= 0 and item.allocated_amount <= 0:
                    continue
                conn.execute(
                    """
                    INSERT INTO budget_allocations (
                        year, month, category_id, percentage, allocated_amount, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(year, month, category_id) DO UPDATE SET
                        percentage = excluded.percentage,
                        allocated_amount = excluded.allocated_amount,
                        updated_at = excluded.updated_at;
                    """,
                    (
                        year,
                        month,
                        int(item.category_id),
                        int(item.percentage),
                        to_money_number(item.allocated_amount),
                        now_iso,
                    ),
                )
        return self.list_allocations(year, month)

    def list_funding_sources(self, year: int, month: int) -> list[BudgetFundingSource]:
        with self._cm.connection() as conn:
            rows = conn.execute(
                """
                SELECT bf.*, a.name AS account_name
                FROM budget_funding_sources bf
                LEFT JOIN accounts a ON a.id = bf.account_id
                WHERE bf.year = ? AND bf.month = ?
                ORDER BY a.id ASC;
                """,
                (year, month),
            ).fetchall()
        return [self._row_to_source(r) for r in rows]

    def list_all_funding_sources(self) -> list[BudgetFundingSource]:
        with self._cm.connection() as conn:
            rows = conn.execute(
                """
                SELECT bf.*, a.name AS account_name
                FROM budget_funding_sources bf
                LEFT JOIN accounts a ON a.id = bf.account_id
                ORDER BY bf.year ASC, bf.month ASC, a.id ASC;
                """
            ).fetchall()
        return [self._row_to_source(r) for r in rows]

    def replace_funding_sources(
        self,
        year: int,
        month: int,
        sources: list[BudgetFundingSource],
    ) -> list[BudgetFundingSource]:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            conn.execute(
                "DELETE FROM budget_funding_sources WHERE year = ? AND month = ?;",
                (year, month),
            )
            for item in sources:
                if item.percentage <= 0 and item.drawn_amount <= 0:
                    continue
                conn.execute(
                    """
                    INSERT INTO budget_funding_sources (
                        year, month, account_id, percentage, drawn_amount, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(year, month, account_id) DO UPDATE SET
                        percentage = excluded.percentage,
                        drawn_amount = excluded.drawn_amount,
                        updated_at = excluded.updated_at;
                    """,
                    (
                        year,
                        month,
                        int(item.account_id),
                        int(item.percentage),
                        to_money_number(item.drawn_amount),
                        now_iso,
                    ),
                )
        return self.list_funding_sources(year, month)

    @staticmethod
    def _row_to_override(row: sqlite3.Row) -> DailyBudgetOverride:
        return DailyBudgetOverride(
            id=int(row["id"]),
            year=int(row["year"]),
            month=int(row["month"]),
            target_date=date.fromisoformat(str(row["target_date"])),
            custom_amount=to_money_number(row["custom_amount"]),
            notes=str(row["notes"] or ""),
            updated_at=_parse_dt(row["updated_at"]),
        )

    def list_daily_overrides(self, year: int, month: int) -> list[DailyBudgetOverride]:
        with self._cm.connection() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM daily_budget_overrides
                WHERE year = ? AND month = ?
                ORDER BY target_date ASC;
                """,
                (year, month),
            ).fetchall()
        return [self._row_to_override(r) for r in rows]

    def list_all_daily_overrides(self) -> list[DailyBudgetOverride]:
        with self._cm.connection() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM daily_budget_overrides
                ORDER BY year ASC, month ASC, target_date ASC;
                """
            ).fetchall()
        return [self._row_to_override(r) for r in rows]

    def upsert_daily_overrides(
        self,
        year: int,
        month: int,
        overrides: list[DailyBudgetOverride],
    ) -> list[DailyBudgetOverride]:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            for item in overrides:
                conn.execute(
                    """
                    INSERT INTO daily_budget_overrides (
                        year, month, target_date, custom_amount, notes, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(year, month, target_date) DO UPDATE SET
                        custom_amount = excluded.custom_amount,
                        notes = excluded.notes,
                        updated_at = excluded.updated_at;
                    """,
                    (
                        year,
                        month,
                        item.target_date.isoformat(),
                        to_money_number(item.custom_amount),
                        item.notes or "",
                        now_iso,
                    ),
                )
        return self.list_daily_overrides(year, month)

    def delete_daily_overrides(
        self,
        year: int,
        month: int,
        target_dates: list[date] | None = None,
    ) -> int:
        with self._cm.connection() as conn:
            if not target_dates:
                cur = conn.execute(
                    "DELETE FROM daily_budget_overrides WHERE year = ? AND month = ?;",
                    (year, month),
                )
                return int(cur.rowcount)
            placeholders = ",".join("?" for _ in target_dates)
            cur = conn.execute(
                f"DELETE FROM daily_budget_overrides WHERE year = ? AND month = ? AND target_date IN ({placeholders});",
                (year, month, *[d.isoformat() for d in target_dates]),
            )
            return int(cur.rowcount)


def _parse_json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


class SQLiteReimbursementRepository(ReimbursementRepository):
    """Implementasi SQLite untuk tabel `reimbursements` dan `reimbursement_payments`."""

    _BASE_SELECT = """
        SELECT
            r.*,
            c.name AS category_name,
            a.name AS account_name,
            sa.name AS settlement_account_name
        FROM reimbursements r
        LEFT JOIN categories c ON c.id = r.category_id
        LEFT JOIN accounts a ON a.id = r.account_id
        LEFT JOIN accounts sa ON sa.id = r.settlement_account_id
    """

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _payment_row_to_model(row: sqlite3.Row) -> ReimbursementPayment:
        return ReimbursementPayment(
            id=int(row["id"]),
            reimbursement_id=int(row["reimbursement_id"]),
            account_id=int(row["account_id"]) if row["account_id"] is not None else None,
            payment_date=date.fromisoformat(str(row["payment_date"])),
            amount=to_money_number(row["amount"]),
            notes=str(row["notes"]),
            account_name=str(row["account_name"]) if row["account_name"] is not None else None,
            created_at=_parse_dt(row["created_at"]),
        )

    @classmethod
    def _fetch_payments_map(
        cls,
        conn: sqlite3.Connection,
        reimb_ids: list[int],
    ) -> dict[int, list[ReimbursementPayment]]:
        if not reimb_ids:
            return {}
        payments_map: dict[int, list[ReimbursementPayment]] = {rid: [] for rid in reimb_ids}
        chunk_size = 500
        for idx in range(0, len(reimb_ids), chunk_size):
            chunk = reimb_ids[idx : idx + chunk_size]
            placeholders = ", ".join("?" for _ in chunk)
            rows = conn.execute(
                f"""
                SELECT rp.*, a.name AS account_name
                FROM reimbursement_payments rp
                LEFT JOIN accounts a ON a.id = rp.account_id
                WHERE rp.reimbursement_id IN ({placeholders})
                ORDER BY rp.payment_date ASC, rp.id ASC;
                """,
                tuple(chunk),
            ).fetchall()
            for r in rows:
                p = cls._payment_row_to_model(r)
                payments_map.setdefault(p.reimbursement_id, []).append(p)
        return payments_map

    @staticmethod
    def _row_to_model(
        row: sqlite3.Row,
        payments: list[ReimbursementPayment] | None = None,
    ) -> ReimbursementEntry:
        keys = row.keys()
        return ReimbursementEntry(
            id=int(row["id"]),
            direction=str(row["direction"]),
            transaction_date=date.fromisoformat(str(row["transaction_date"])),
            counterparty=str(row["counterparty"]),
            description=str(row["description"]),
            category_id=int(row["category_id"]) if row["category_id"] is not None else None,
            total_amount=to_money_number(row["total_amount"]),
            personal_share=to_money_number(row["personal_share"]),
            reimbursable_amount=to_money_number(row["reimbursable_amount"]),
            split_count=int(row["split_count"]),
            account_id=int(row["account_id"]) if row["account_id"] is not None else None,
            linked_transaction_id=(
                int(row["linked_transaction_id"]) if row["linked_transaction_id"] is not None else None
            ),
            status=str(row["status"]),
            settlement_account_id=(
                int(row["settlement_account_id"]) if row["settlement_account_id"] is not None else None
            ),
            settlement_date=(
                date.fromisoformat(str(row["settlement_date"]))
                if row["settlement_date"]
                else None
            ),
            settled_at=_parse_dt(row["settled_at"]),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
            deleted_at=_parse_dt(row["deleted_at"]),
            category_name=str(row["category_name"]) if row["category_name"] is not None else None,
            account_name=str(row["account_name"]) if row["account_name"] is not None else None,
            settlement_account_name=(
                str(row["settlement_account_name"])
                if row["settlement_account_name"] is not None
                else None
            ),
            paid_amount=(
                to_money_number(row["paid_amount"])
                if "paid_amount" in keys and row["paid_amount"] is not None
                else 0
            ),
            due_date=(
                date.fromisoformat(str(row["due_date"]))
                if "due_date" in keys and row["due_date"]
                else None
            ),
            debt_category=(
                str(row["debt_category"])
                if "debt_category" in keys and row["debt_category"] is not None
                else ""
            ),
            split_bill_id=(
                int(row["split_bill_id"])
                if "split_bill_id" in keys and row["split_bill_id"] is not None
                else None
            ),
            payments=list(payments) if payments is not None else [],
        )

    def list_all(
        self,
        *,
        status: str | None = None,
        direction: str | None = None,
        include_deleted: bool = False,
    ) -> list[ReimbursementEntry]:
        clauses: list[str] = []
        params: list[str] = []
        if not include_deleted:
            clauses.append("r.deleted_at IS NULL")
        if status in ("open", "partial", "settled"):
            clauses.append("r.status = ?")
            params.append(status)
        if direction in ("receivable", "payable"):
            clauses.append("r.direction = ?")
            params.append(direction)
        sql = self._BASE_SELECT
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY CASE WHEN r.status IN ('open', 'partial') THEN 0 ELSE 1 END ASC, r.transaction_date DESC, r.id DESC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
            reimb_ids = [int(r["id"]) for r in rows]
            payments_map = self._fetch_payments_map(conn, reimb_ids)
        return [self._row_to_model(r, payments_map.get(int(r["id"]), [])) for r in rows]

    def get_by_id(self, reimb_id: int, *, include_deleted: bool = False) -> ReimbursementEntry | None:
        sql = f"{self._BASE_SELECT} WHERE r.id = ?"
        if not include_deleted:
            sql += " AND r.deleted_at IS NULL"
        sql += ";"
        with self._cm.connection() as conn:
            row = conn.execute(sql, (reimb_id,)).fetchone()
            if row is None:
                return None
            payments_map = self._fetch_payments_map(conn, [int(row["id"])])
        return self._row_to_model(row, payments_map.get(int(row["id"]), []))

    def list_payments(self, reimb_id: int) -> list[ReimbursementPayment]:
        with self._cm.connection() as conn:
            rows = conn.execute(
                """
                SELECT rp.*, a.name AS account_name
                FROM reimbursement_payments rp
                LEFT JOIN accounts a ON a.id = rp.account_id
                WHERE rp.reimbursement_id = ?
                ORDER BY rp.payment_date ASC, rp.id ASC;
                """,
                (reimb_id,),
            ).fetchall()
        return [self._payment_row_to_model(r) for r in rows]

    def delete_payment(
        self,
        reimb_id: int,
        payment_id: int,
        *,
        settled_at: datetime | None = None,
    ) -> tuple[ReimbursementEntry, ReimbursementPayment]:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            existing_reimb = conn.execute(
                """
                SELECT id, reimbursable_amount, settled_at
                FROM reimbursements
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (reimb_id,),
            ).fetchone()
            if existing_reimb is None:
                raise LookupError(f"Catatan utang/piutang ID {reimb_id} tidak ditemukan.")

            pay_row = conn.execute(
                """
                SELECT rp.*, a.name AS account_name
                FROM reimbursement_payments rp
                LEFT JOIN accounts a ON a.id = rp.account_id
                WHERE rp.id = ? AND rp.reimbursement_id = ?;
                """,
                (payment_id, reimb_id),
            ).fetchone()
            if pay_row is None:
                raise LookupError(f"Riwayat pembayaran ID {payment_id} tidak ditemukan.")
            deleted_payment = self._payment_row_to_model(pay_row)

            conn.execute(
                "DELETE FROM reimbursement_payments WHERE id = ? AND reimbursement_id = ?;",
                (payment_id, reimb_id),
            )
            agg_row = conn.execute(
                """
                SELECT COALESCE(SUM(amount), 0) AS total_paid
                FROM reimbursement_payments
                WHERE reimbursement_id = ?;
                """,
                (reimb_id,),
            ).fetchone()
            latest_row = conn.execute(
                """
                SELECT account_id, payment_date
                FROM reimbursement_payments
                WHERE reimbursement_id = ?
                ORDER BY payment_date DESC, id DESC
                LIMIT 1;
                """,
                (reimb_id,),
            ).fetchone()

            reimb_d = to_money_decimal(existing_reimb["reimbursable_amount"])
            paid_d = to_money_decimal(agg_row["total_paid"] if agg_row else 0)
            if paid_d <= Decimal("0.00"):
                next_status = "open"
                next_paid_d = Decimal("0.00")
                next_settled_at = None
            elif paid_d >= reimb_d - Decimal("0.005"):
                next_status = "settled"
                next_paid_d = reimb_d
                next_settled_at = (
                    str(existing_reimb["settled_at"])
                    if existing_reimb["settled_at"]
                    else (settled_at.isoformat(timespec="seconds") if settled_at else now_iso)
                )
            else:
                next_status = "partial"
                next_paid_d = paid_d
                next_settled_at = None

            next_settle_acc = (
                int(latest_row["account_id"])
                if latest_row is not None and latest_row["account_id"] is not None
                else None
            )
            next_settle_date = str(latest_row["payment_date"]) if latest_row is not None else None

            conn.execute(
                """
                UPDATE reimbursements
                SET paid_amount = ?,
                    status = ?,
                    settlement_account_id = ?,
                    settlement_date = ?,
                    settled_at = ?,
                    updated_at = ?
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (
                    to_money_number(next_paid_d),
                    next_status,
                    next_settle_acc,
                    next_settle_date,
                    next_settled_at,
                    now_iso,
                    reimb_id,
                ),
            )
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE r.id = ?;",
                (reimb_id,),
            ).fetchone()
            payments_map = self._fetch_payments_map(conn, [reimb_id])
        assert row is not None
        return self._row_to_model(row, payments_map.get(reimb_id, [])), deleted_payment

    def create(self, entry: ReimbursementEntry) -> ReimbursementEntry:
        now_iso = _utc_now_iso()
        settled_at_iso = (
            entry.settled_at.isoformat(timespec="seconds") if entry.settled_at is not None else None
        )
        settlement_date_iso = (
            entry.settlement_date.isoformat() if entry.settlement_date is not None else None
        )
        due_date_iso = entry.due_date.isoformat() if entry.due_date is not None else None

        reimb_amt_d = to_money_decimal(entry.reimbursable_amount)
        entry_paid_d = to_money_decimal(entry.paid_amount)
        if entry.status == "settled":
            paid_d = reimb_amt_d if entry_paid_d <= Decimal("0.00") else min(entry_paid_d, reimb_amt_d)
        else:
            paid_d = max(Decimal("0.00"), min(entry_paid_d, reimb_amt_d))
        paid_val = to_money_number(paid_d)

        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO reimbursements (
                    direction, transaction_date, counterparty, description, category_id,
                    total_amount, personal_share, reimbursable_amount, split_count,
                    account_id, linked_transaction_id, status,
                    settlement_account_id, settlement_date, settled_at,
                    paid_amount, due_date, debt_category, split_bill_id,
                    created_at, updated_at, deleted_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL);
                """,
                (
                    entry.direction,
                    entry.transaction_date.isoformat(),
                    entry.counterparty,
                    entry.description,
                    entry.category_id,
                    to_money_number(entry.total_amount),
                    to_money_number(entry.personal_share),
                    to_money_number(reimb_amt_d),
                    int(entry.split_count),
                    entry.account_id,
                    entry.linked_transaction_id,
                    entry.status,
                    entry.settlement_account_id,
                    settlement_date_iso,
                    settled_at_iso,
                    paid_val,
                    due_date_iso,
                    entry.debt_category,
                    entry.split_bill_id,
                    now_iso,
                    now_iso,
                ),
            )
            assert cursor.lastrowid is not None
            new_id = int(cursor.lastrowid)
            if entry.status == "settled" and paid_d > Decimal("0.00"):
                pay_date = (entry.settlement_date or entry.transaction_date).isoformat()
                conn.execute(
                    """
                    INSERT INTO reimbursement_payments (
                        reimbursement_id, account_id, payment_date, amount, notes, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (
                        new_id,
                        entry.settlement_account_id,
                        pay_date,
                        paid_val,
                        "Pelunasan",
                        settled_at_iso or now_iso,
                    ),
                )
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE r.id = ?;",
                (new_id,),
            ).fetchone()
            payments_map = self._fetch_payments_map(conn, [new_id])
        assert row is not None
        return self._row_to_model(row, payments_map.get(new_id, []))

    def update(self, entry: ReimbursementEntry) -> ReimbursementEntry:
        if entry.id is None:
            raise ValueError("ID talangan wajib tersedia untuk pembaruan.")
        now_iso = _utc_now_iso()
        due_date_iso = entry.due_date.isoformat() if entry.due_date is not None else None
        new_reimb_d = to_money_decimal(entry.reimbursable_amount)
        with self._cm.connection() as conn:
            existing = conn.execute(
                """
                SELECT paid_amount, status, settled_at
                FROM reimbursements
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (entry.id,),
            ).fetchone()
            if existing is None:
                raise LookupError(f"Catatan talangan ID {entry.id} tidak ditemukan.")

            paid_d = to_money_decimal(existing["paid_amount"])
            if paid_d > Decimal("0.00"):
                if new_reimb_d < paid_d - Decimal("0.005"):
                    raise ValueError(
                        "Nominal tagihan tidak boleh lebih kecil daripada total yang sudah dibayar."
                    )
                if paid_d >= new_reimb_d - Decimal("0.005"):
                    next_status = "settled"
                    next_settled_at = existing["settled_at"] or now_iso
                else:
                    next_status = "partial"
                    next_settled_at = None
            else:
                next_status = str(existing["status"])
                next_settled_at = existing["settled_at"]

            conn.execute(
                """
                UPDATE reimbursements
                SET direction = ?,
                    transaction_date = ?,
                    counterparty = ?,
                    description = ?,
                    category_id = ?,
                    total_amount = ?,
                    personal_share = ?,
                    reimbursable_amount = ?,
                    split_count = ?,
                    account_id = ?,
                    linked_transaction_id = ?,
                    due_date = ?,
                    debt_category = ?,
                    split_bill_id = ?,
                    status = ?,
                    settled_at = ?,
                    updated_at = ?
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (
                    entry.direction,
                    entry.transaction_date.isoformat(),
                    entry.counterparty,
                    entry.description,
                    entry.category_id,
                    to_money_number(entry.total_amount),
                    to_money_number(entry.personal_share),
                    to_money_number(new_reimb_d),
                    int(entry.split_count),
                    entry.account_id,
                    entry.linked_transaction_id,
                    due_date_iso,
                    entry.debt_category,
                    entry.split_bill_id,
                    next_status,
                    next_settled_at,
                    now_iso,
                    entry.id,
                ),
            )
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE r.id = ?;",
                (entry.id,),
            ).fetchone()
            payments_map = self._fetch_payments_map(conn, [entry.id])
        assert row is not None
        return self._row_to_model(row, payments_map.get(entry.id, []))

    def add_payment(
        self,
        reimb_id: int,
        *,
        account_id: int | None,
        payment_date: date,
        amount: MoneyAmount,
        notes: str = "",
        settled_at: datetime,
    ) -> ReimbursementEntry:
        amount_d = to_money_decimal(amount)
        if amount_d <= Decimal("0.00"):
            raise ValueError("Nominal pembayaran harus lebih besar dari Rp0.")
        now_iso = _utc_now_iso()
        pay_date_iso = payment_date.isoformat()
        with self._cm.connection() as conn:
            existing = conn.execute(
                """
                SELECT reimbursable_amount, paid_amount, status
                FROM reimbursements
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (reimb_id,),
            ).fetchone()
            if existing is None:
                raise LookupError(f"Catatan talangan ID {reimb_id} tidak ditemukan.")

            reimb_d = to_money_decimal(existing["reimbursable_amount"])
            paid_d = to_money_decimal(existing["paid_amount"])
            if str(existing["status"]) == "settled" or paid_d >= reimb_d - Decimal("0.005"):
                raise ValueError("Catatan utang/piutang ini sudah berstatus Lunas.")
            new_paid_d = paid_d + amount_d
            if new_paid_d > reimb_d + Decimal("0.005"):
                raise ValueError("Nominal pembayaran melebihi sisa tagihan yang belum lunas.")

            is_settled = new_paid_d >= reimb_d - Decimal("0.005")
            final_paid_d = reimb_d if is_settled else new_paid_d
            next_status = "settled" if is_settled else "partial"
            settled_at_iso = settled_at.isoformat(timespec="seconds") if is_settled else None

            conn.execute(
                """
                INSERT INTO reimbursement_payments (
                    reimbursement_id, account_id, payment_date, amount, notes, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    reimb_id,
                    account_id,
                    pay_date_iso,
                    to_money_number(amount_d),
                    notes,
                    now_iso,
                ),
            )
            conn.execute(
                """
                UPDATE reimbursements
                SET paid_amount = ?,
                    status = ?,
                    settlement_account_id = COALESCE(?, settlement_account_id),
                    settlement_date = ?,
                    settled_at = ?,
                    updated_at = ?
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (
                    to_money_number(final_paid_d),
                    next_status,
                    account_id,
                    pay_date_iso,
                    settled_at_iso,
                    now_iso,
                    reimb_id,
                ),
            )
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE r.id = ?;",
                (reimb_id,),
            ).fetchone()
            payments_map = self._fetch_payments_map(conn, [reimb_id])
        assert row is not None
        return self._row_to_model(row, payments_map.get(reimb_id, []))

    def mark_settled(
        self,
        reimb_id: int,
        *,
        settlement_account_id: int | None,
        settlement_date: date,
        settled_at: datetime,
        notes: str = "Pelunasan",
    ) -> ReimbursementEntry:
        now_iso = _utc_now_iso()
        settle_date_iso = settlement_date.isoformat()
        settled_at_iso = settled_at.isoformat(timespec="seconds")
        clean_notes = notes.strip() or "Pelunasan"
        with self._cm.connection() as conn:
            existing = conn.execute(
                """
                SELECT reimbursable_amount, paid_amount
                FROM reimbursements
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (reimb_id,),
            ).fetchone()
            if existing is None:
                raise LookupError(f"Catatan talangan ID {reimb_id} tidak ditemukan.")

            reimb_d = to_money_decimal(existing["reimbursable_amount"])
            paid_d = to_money_decimal(existing["paid_amount"])
            remaining_d = reimb_d - paid_d
            if remaining_d > Decimal("0.00"):
                conn.execute(
                    """
                    INSERT INTO reimbursement_payments (
                        reimbursement_id, account_id, payment_date, amount, notes, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (
                        reimb_id,
                        settlement_account_id,
                        settle_date_iso,
                        to_money_number(remaining_d),
                        clean_notes,
                        now_iso,
                    ),
                )

            conn.execute(
                """
                UPDATE reimbursements
                SET status = 'settled',
                    paid_amount = ?,
                    settlement_account_id = COALESCE(?, settlement_account_id),
                    settlement_date = ?,
                    settled_at = ?,
                    updated_at = ?
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (
                    to_money_number(reimb_d),
                    settlement_account_id,
                    settle_date_iso,
                    settled_at_iso,
                    now_iso,
                    reimb_id,
                ),
            )
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE r.id = ?;",
                (reimb_id,),
            ).fetchone()
            payments_map = self._fetch_payments_map(conn, [reimb_id])
        assert row is not None
        return self._row_to_model(row, payments_map.get(reimb_id, []))

    def mark_open(self, reimb_id: int) -> ReimbursementEntry:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE reimbursements
                SET status = 'open',
                    paid_amount = 0,
                    settlement_account_id = NULL,
                    settlement_date = NULL,
                    settled_at = NULL,
                    updated_at = ?
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (now_iso, reimb_id),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Catatan talangan ID {reimb_id} tidak ditemukan.")
            conn.execute(
                "DELETE FROM reimbursement_payments WHERE reimbursement_id = ?;",
                (reimb_id,),
            )
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE r.id = ?;",
                (reimb_id,),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row, [])

    def soft_delete(self, reimb_id: int) -> bool:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE reimbursements
                SET deleted_at = ?, updated_at = ?
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (now_iso, now_iso, reimb_id),
            )
        return cursor.rowcount > 0

    def restore(self, reimb_id: int) -> bool:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE reimbursements
                SET deleted_at = NULL, updated_at = ?
                WHERE id = ? AND deleted_at IS NOT NULL;
                """,
                (now_iso, reimb_id),
            )
        return cursor.rowcount > 0

    def rename_counterparties(self, source_keys: list[str], target_name: str) -> int:
        key_set = {normalize_person_key(k) for k in source_keys if normalize_person_key(k)}
        clean_target = clean_person_label(target_name)
        if not key_set or not clean_target:
            return 0
        key_set.add(normalize_person_key(clean_target))
        now_iso = _utc_now_iso()
        updated = 0
        with self._cm.connection() as conn:
            rows = conn.execute(
                "SELECT id, counterparty FROM reimbursements WHERE deleted_at IS NULL;"
            ).fetchall()
            for row in rows:
                current = str(row["counterparty"] or "")
                if normalize_person_key(current) in key_set and clean_person_label(current) != clean_target:
                    conn.execute(
                        "UPDATE reimbursements SET counterparty = ?, updated_at = ? WHERE id = ?;",
                        (clean_target, now_iso, int(row["id"])),
                    )
                    updated += 1
        return updated


class SQLiteSplitBillRepository(SplitBillRepository):
    """Implementasi SQLite untuk `split_bills` dan `split_bill_items`."""

    _BASE_SELECT = """
        SELECT
            sb.*,
            c.name AS category_name,
            a.name AS account_name
        FROM split_bills sb
        LEFT JOIN categories c ON c.id = sb.category_id
        LEFT JOIN accounts a ON a.id = sb.account_id
    """

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _item_row_to_model(row: sqlite3.Row) -> SplitBillItem:
        raw_assignments = _parse_json_list(row["assignments_json"])
        assignments = [item for item in raw_assignments if isinstance(item, dict)]
        return SplitBillItem(
            id=int(row["id"]),
            split_bill_id=int(row["split_bill_id"]),
            item_name=str(row["item_name"]),
            qty=float(row["qty"]),
            unit_price=to_money_number(row["unit_price"]),
            subtotal=to_money_number(row["subtotal"]),
            assignments=assignments,
        )

    @classmethod
    def _fetch_items_map(
        cls,
        conn: sqlite3.Connection,
        split_bill_ids: list[int],
    ) -> dict[int, list[SplitBillItem]]:
        if not split_bill_ids:
            return {}
        items_map: dict[int, list[SplitBillItem]] = {sid: [] for sid in split_bill_ids}
        chunk_size = 500
        for idx in range(0, len(split_bill_ids), chunk_size):
            chunk = split_bill_ids[idx : idx + chunk_size]
            placeholders = ", ".join("?" for _ in chunk)
            rows = conn.execute(
                f"""
                SELECT *
                FROM split_bill_items
                WHERE split_bill_id IN ({placeholders})
                ORDER BY id ASC;
                """,
                tuple(chunk),
            ).fetchall()
            for r in rows:
                item = cls._item_row_to_model(r)
                if item.split_bill_id is not None:
                    items_map.setdefault(item.split_bill_id, []).append(item)
        return items_map

    @staticmethod
    def _row_to_model(
        row: sqlite3.Row,
        items: list[SplitBillItem] | None = None,
    ) -> SplitBill:
        participants = [
            str(p).strip()
            for p in _parse_json_list(row["participants_json"])
            if str(p).strip()
        ]
        shares = [
            s for s in _parse_json_list(row["shares_json"]) if isinstance(s, dict)
        ]
        return SplitBill(
            id=int(row["id"]),
            transaction_date=date.fromisoformat(str(row["transaction_date"])),
            merchant=str(row["merchant"]),
            category_id=int(row["category_id"]) if row["category_id"] is not None else None,
            payer_type=str(row["payer_type"]),
            payer_name=str(row["payer_name"]),
            account_id=int(row["account_id"]) if row["account_id"] is not None else None,
            subtotal=to_money_number(row["subtotal"]),
            tax_amount=to_money_number(row["tax_amount"]),
            service_amount=to_money_number(row["service_amount"]),
            fee_amount=to_money_number(row["fee_amount"]),
            discount_amount=to_money_number(row["discount_amount"]),
            grand_total=to_money_number(row["grand_total"]),
            personal_share=to_money_number(row["personal_share"]),
            distribution_mode=str(row["distribution_mode"]),
            participants=participants,
            shares=shares,
            linked_transaction_id=(
                int(row["linked_transaction_id"])
                if row["linked_transaction_id"] is not None
                else None
            ),
            destination_account_info=str(row["destination_account_info"]),
            notes=str(row["notes"]),
            category_name=str(row["category_name"]) if row["category_name"] is not None else None,
            account_name=str(row["account_name"]) if row["account_name"] is not None else None,
            items=list(items) if items is not None else [],
            deleted_at=_parse_dt(row["deleted_at"]),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    def list_all(self, *, include_deleted: bool = False) -> list[SplitBill]:
        sql = self._BASE_SELECT
        if not include_deleted:
            sql += " WHERE sb.deleted_at IS NULL"
        sql += " ORDER BY sb.transaction_date DESC, sb.id DESC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql).fetchall()
            ids = [int(r["id"]) for r in rows]
            items_map = self._fetch_items_map(conn, ids)
        return [self._row_to_model(r, items_map.get(int(r["id"]), [])) for r in rows]

    def get_by_id(self, split_bill_id: int, *, include_deleted: bool = False) -> SplitBill | None:
        sql = f"{self._BASE_SELECT} WHERE sb.id = ?"
        if not include_deleted:
            sql += " AND sb.deleted_at IS NULL"
        sql += ";"
        with self._cm.connection() as conn:
            row = conn.execute(sql, (split_bill_id,)).fetchone()
            if row is None:
                return None
            items_map = self._fetch_items_map(conn, [int(row["id"])])
        return self._row_to_model(row, items_map.get(int(row["id"]), []))

    def create(self, split_bill: SplitBill) -> SplitBill:
        now_iso = _utc_now_iso()
        participants_json = json.dumps(list(split_bill.participants), ensure_ascii=False)
        shares_json = json.dumps(list(split_bill.shares), ensure_ascii=False)
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO split_bills (
                    transaction_date, merchant, category_id, payer_type, payer_name,
                    account_id, subtotal, tax_amount, service_amount, fee_amount,
                    discount_amount, grand_total, personal_share, distribution_mode,
                    participants_json, shares_json, linked_transaction_id,
                    destination_account_info, notes, deleted_at, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?);
                """,
                (
                    split_bill.transaction_date.isoformat(),
                    split_bill.merchant,
                    split_bill.category_id,
                    split_bill.payer_type,
                    split_bill.payer_name,
                    split_bill.account_id,
                    to_money_number(split_bill.subtotal),
                    to_money_number(split_bill.tax_amount),
                    to_money_number(split_bill.service_amount),
                    to_money_number(split_bill.fee_amount),
                    to_money_number(split_bill.discount_amount),
                    to_money_number(split_bill.grand_total),
                    to_money_number(split_bill.personal_share),
                    split_bill.distribution_mode,
                    participants_json,
                    shares_json,
                    split_bill.linked_transaction_id,
                    split_bill.destination_account_info,
                    split_bill.notes,
                    now_iso,
                    now_iso,
                ),
            )
            assert cursor.lastrowid is not None
            new_id = int(cursor.lastrowid)
            for item in split_bill.items:
                assignments_json = json.dumps(list(item.assignments), ensure_ascii=False)
                conn.execute(
                    """
                    INSERT INTO split_bill_items (
                        split_bill_id, item_name, qty, unit_price, subtotal, assignments_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (
                        new_id,
                        item.item_name,
                        float(item.qty),
                        to_money_number(item.unit_price),
                        to_money_number(item.subtotal),
                        assignments_json,
                    ),
                )
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE sb.id = ?;",
                (new_id,),
            ).fetchone()
            items_map = self._fetch_items_map(conn, [new_id])
        assert row is not None
        return self._row_to_model(row, items_map.get(new_id, []))

    def update(self, split_bill: SplitBill) -> SplitBill:
        if split_bill.id is None:
            raise ValueError("ID Split Bill wajib tersedia untuk pembaruan.")
        now_iso = _utc_now_iso()
        participants_json = json.dumps(list(split_bill.participants), ensure_ascii=False)
        shares_json = json.dumps(list(split_bill.shares), ensure_ascii=False)
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE split_bills
                SET transaction_date = ?,
                    merchant = ?,
                    category_id = ?,
                    payer_type = ?,
                    payer_name = ?,
                    account_id = ?,
                    subtotal = ?,
                    tax_amount = ?,
                    service_amount = ?,
                    fee_amount = ?,
                    discount_amount = ?,
                    grand_total = ?,
                    personal_share = ?,
                    distribution_mode = ?,
                    participants_json = ?,
                    shares_json = ?,
                    linked_transaction_id = ?,
                    destination_account_info = ?,
                    notes = ?,
                    updated_at = ?
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (
                    split_bill.transaction_date.isoformat(),
                    split_bill.merchant,
                    split_bill.category_id,
                    split_bill.payer_type,
                    split_bill.payer_name,
                    split_bill.account_id,
                    to_money_number(split_bill.subtotal),
                    to_money_number(split_bill.tax_amount),
                    to_money_number(split_bill.service_amount),
                    to_money_number(split_bill.fee_amount),
                    to_money_number(split_bill.discount_amount),
                    to_money_number(split_bill.grand_total),
                    to_money_number(split_bill.personal_share),
                    split_bill.distribution_mode,
                    participants_json,
                    shares_json,
                    split_bill.linked_transaction_id,
                    split_bill.destination_account_info,
                    split_bill.notes,
                    now_iso,
                    split_bill.id,
                ),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Split Bill ID {split_bill.id} tidak ditemukan atau sudah dihapus.")
            conn.execute("DELETE FROM split_bill_items WHERE split_bill_id = ?;", (split_bill.id,))
            for item in split_bill.items:
                assignments_json = json.dumps(list(item.assignments), ensure_ascii=False)
                conn.execute(
                    """
                    INSERT INTO split_bill_items (
                        split_bill_id, item_name, qty, unit_price, subtotal, assignments_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (
                        split_bill.id,
                        item.item_name,
                        float(item.qty),
                        to_money_number(item.unit_price),
                        to_money_number(item.subtotal),
                        assignments_json,
                    ),
                )
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE sb.id = ?;",
                (split_bill.id,),
            ).fetchone()
            items_map = self._fetch_items_map(conn, [split_bill.id])
        assert row is not None
        return self._row_to_model(row, items_map.get(split_bill.id, []))

    def soft_delete(self, split_bill_id: int) -> bool:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE split_bills
                SET deleted_at = ?, updated_at = ?
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (now_iso, now_iso, split_bill_id),
            )
        return cursor.rowcount > 0

    def restore(self, split_bill_id: int) -> bool:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE split_bills
                SET deleted_at = NULL, updated_at = ?
                WHERE id = ? AND deleted_at IS NOT NULL;
                """,
                (now_iso, split_bill_id),
            )
        return cursor.rowcount > 0

    def list_known_participants(self) -> list[str]:
        seen: dict[str, str] = {}
        with self._cm.connection() as conn:
            profile_rows = conn.execute(
                "SELECT canonical_name FROM person_profiles;"
            ).fetchall()
            sb_rows = conn.execute(
                "SELECT participants_json FROM split_bills WHERE deleted_at IS NULL;"
            ).fetchall()
            reimb_rows = conn.execute(
                """
                SELECT DISTINCT counterparty
                FROM reimbursements
                WHERE deleted_at IS NULL AND trim(counterparty) != '';
                """
            ).fetchall()

        for row in profile_rows:
            clean = clean_person_label(str(row["canonical_name"]))
            key = normalize_person_key(clean)
            if clean and key != "saya":
                seen[key] = clean

        for row in sb_rows:
            for raw_name in _parse_json_list(row["participants_json"]):
                clean = clean_person_label(str(raw_name))
                key = normalize_person_key(clean)
                if clean and key != "saya":
                    seen.setdefault(key, clean)

        for row in reimb_rows:
            clean = clean_person_label(str(row["counterparty"]))
            key = normalize_person_key(clean)
            if clean and key != "saya":
                seen.setdefault(key, clean)

        return sorted(seen.values(), key=lambda s: s.lower())

    def rename_participants(self, source_keys: list[str], target_name: str) -> int:
        clean_target = clean_person_label(target_name)
        if not clean_target or not source_keys:
            return 0
        now_iso = _utc_now_iso()
        updated = 0
        with self._cm.connection() as conn:
            sb_rows = conn.execute(
                """
                SELECT id, payer_type, payer_name, participants_json, shares_json
                FROM split_bills
                WHERE deleted_at IS NULL;
                """
            ).fetchall()
            if not sb_rows:
                return 0
            sb_ids = [int(r["id"]) for r in sb_rows]
            items_map = self._fetch_items_map(conn, sb_ids)
            for sb_row in sb_rows:
                sb_id = int(sb_row["id"])
                sb_items = items_map.get(sb_id, [])
                changed, new_payer, new_parts, new_shares, new_assigns = rewrite_split_bill_person_names(
                    payer_type=str(sb_row["payer_type"]),
                    payer_name=str(sb_row["payer_name"]),
                    participants=_parse_json_list(sb_row["participants_json"]),
                    shares=_parse_json_list(sb_row["shares_json"]),
                    item_assignments=[list(it.assignments) for it in sb_items],
                    source_keys=source_keys,
                    target_name=clean_target,
                )
                if not changed:
                    continue
                conn.execute(
                    """
                    UPDATE split_bills
                    SET payer_name = ?,
                        participants_json = ?,
                        shares_json = ?,
                        updated_at = ?
                    WHERE id = ?;
                    """,
                    (
                        new_payer,
                        json.dumps(new_parts, ensure_ascii=False),
                        json.dumps(new_shares, ensure_ascii=False),
                        now_iso,
                        sb_id,
                    ),
                )
                for it, assign_list in zip(sb_items, new_assigns):
                    if it.id is not None:
                        conn.execute(
                            "UPDATE split_bill_items SET assignments_json = ? WHERE id = ?;",
                            (json.dumps(assign_list, ensure_ascii=False), int(it.id)),
                        )
                updated += 1
        return updated


class SQLitePersonProfileRepository(PersonProfileRepository):
    """Implementasi SQLite untuk `person_profiles` (kontak orang dan alias panggilan custom)."""

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> PersonProfile:
        aliases = [
            clean_person_label(str(a))
            for a in _parse_json_list(row["aliases_json"])
            if clean_person_label(str(a))
        ]
        return PersonProfile(
            id=int(row["id"]),
            canonical_name=str(row["canonical_name"]),
            normalized_key=str(row["normalized_key"]),
            aliases=aliases,
            notes=str(row["notes"] or ""),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    def create(self, profile: PersonProfile) -> PersonProfile:
        canonical = clean_person_label(profile.canonical_name)
        norm_key = normalize_person_key(profile.normalized_key or canonical)
        if not canonical or not norm_key:
            raise ValueError("Nama utama profil orang wajib diisi.")
        aliases_clean: list[str] = []
        seen_alias: set[str] = {norm_key}
        for alias in profile.aliases:
            label = clean_person_label(alias)
            akey = normalize_person_key(label)
            if label and akey and akey not in seen_alias:
                seen_alias.add(akey)
                aliases_clean.append(label)
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            dup = conn.execute(
                "SELECT id FROM person_profiles WHERE normalized_key = ?;",
                (norm_key,),
            ).fetchone()
            if dup is not None:
                raise ValueError(f"Profil orang dengan nama '{canonical}' sudah ada.")
            cursor = conn.execute(
                """
                INSERT INTO person_profiles (
                    canonical_name, normalized_key, aliases_json, notes, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    canonical,
                    norm_key,
                    json.dumps(aliases_clean, ensure_ascii=False),
                    str(profile.notes or ""),
                    now_iso,
                    now_iso,
                ),
            )
            new_id = int(cursor.lastrowid)
            row = conn.execute(
                "SELECT * FROM person_profiles WHERE id = ?;",
                (new_id,),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def get_by_id(self, profile_id: int) -> PersonProfile | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                "SELECT * FROM person_profiles WHERE id = ?;",
                (profile_id,),
            ).fetchone()
        return self._row_to_model(row) if row is not None else None

    def get_by_key(self, normalized_key: str) -> PersonProfile | None:
        key = normalize_person_key(normalized_key)
        if not key:
            return None
        with self._cm.connection() as conn:
            row = conn.execute(
                "SELECT * FROM person_profiles WHERE normalized_key = ?;",
                (key,),
            ).fetchone()
            if row is not None:
                return self._row_to_model(row)
            rows = conn.execute("SELECT * FROM person_profiles;").fetchall()
        for candidate_row in rows:
            model = self._row_to_model(candidate_row)
            if any(normalize_person_key(a) == key for a in model.aliases):
                return model
        return None

    def list_all(self) -> list[PersonProfile]:
        with self._cm.connection() as conn:
            rows = conn.execute("SELECT * FROM person_profiles ORDER BY id ASC;").fetchall()
        models = [self._row_to_model(r) for r in rows]
        models.sort(key=lambda p: p.canonical_name.lower())
        return models

    def update(self, profile: PersonProfile) -> PersonProfile:
        if profile.id is None:
            raise ValueError("ID profil orang wajib tersedia.")
        canonical = clean_person_label(profile.canonical_name)
        norm_key = normalize_person_key(profile.normalized_key or canonical)
        if not canonical or not norm_key:
            raise ValueError("Nama utama profil orang wajib diisi.")
        aliases_clean: list[str] = []
        seen_alias: set[str] = {norm_key}
        for alias in profile.aliases:
            label = clean_person_label(alias)
            akey = normalize_person_key(label)
            if label and akey and akey not in seen_alias:
                seen_alias.add(akey)
                aliases_clean.append(label)
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            existing = conn.execute(
                "SELECT id FROM person_profiles WHERE id = ?;",
                (profile.id,),
            ).fetchone()
            if existing is None:
                raise LookupError(f"Profil orang ID {profile.id} tidak ditemukan.")
            dup = conn.execute(
                "SELECT id FROM person_profiles WHERE normalized_key = ? AND id != ?;",
                (norm_key, profile.id),
            ).fetchone()
            if dup is not None:
                raise ValueError(f"Profil orang dengan nama '{canonical}' sudah ada.")
            conn.execute(
                """
                UPDATE person_profiles
                SET canonical_name = ?,
                    normalized_key = ?,
                    aliases_json = ?,
                    notes = ?,
                    updated_at = ?
                WHERE id = ?;
                """,
                (
                    canonical,
                    norm_key,
                    json.dumps(aliases_clean, ensure_ascii=False),
                    str(profile.notes or ""),
                    now_iso,
                    profile.id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM person_profiles WHERE id = ?;",
                (profile.id,),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def delete(self, profile_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute(
                "DELETE FROM person_profiles WHERE id = ?;",
                (profile_id,),
            )
        return cursor.rowcount > 0


class SQLiteWealthRepository(WealthRepository):
    """Implementasi SQLite untuk `wealth_assets`, `wealth_liabilities`, `net_worth_snapshots`, dan `financial_goals`."""

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_asset(row: sqlite3.Row) -> WealthAsset:
        return WealthAsset(
            id=int(row["id"]),
            asset_group=str(row["asset_group"]),
            category=str(row["category"]),
            name=str(row["name"]),
            current_value=to_money_number(row["current_value"]),
            acquisition_value=to_money_number(row["acquisition_value"]),
            updated_date=date.fromisoformat(str(row["updated_date"])),
            notes=str(row["notes"]),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_liability(row: sqlite3.Row) -> WealthLiability:
        return WealthLiability(
            id=int(row["id"]),
            liability_group=str(row["liability_group"]),
            category=str(row["category"]),
            name=str(row["name"]),
            remaining_amount=to_money_number(row["remaining_amount"]),
            monthly_installment=to_money_number(row["monthly_installment"]),
            due_date=date.fromisoformat(str(row["due_date"])) if row["due_date"] else None,
            notes=str(row["notes"]),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_snapshot(row: sqlite3.Row) -> NetWorthSnapshot:
        return NetWorthSnapshot(
            id=int(row["id"]),
            year=int(row["year"]),
            month=int(row["month"]),
            snapshot_date=date.fromisoformat(str(row["snapshot_date"])),
            cash_assets=to_money_number(row["cash_assets"]),
            investment_assets=to_money_number(row["investment_assets"]),
            fixed_assets=to_money_number(row["fixed_assets"]),
            total_assets=to_money_number(row["total_assets"]),
            short_term_liabilities=to_money_number(row["short_term_liabilities"]),
            long_term_liabilities=to_money_number(row["long_term_liabilities"]),
            total_liabilities=to_money_number(row["total_liabilities"]),
            net_worth=to_money_number(row["net_worth"]),
            notes=str(row["notes"]),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_goal(row: sqlite3.Row) -> FinancialGoal:
        keys = row.keys()
        return FinancialGoal(
            id=int(row["id"]),
            name=str(row["name"]),
            category=str(row["category"]),
            target_amount=to_money_number(row["target_amount"]),
            current_amount=to_money_number(row["current_amount"]),
            monthly_contribution=to_money_number(row["monthly_contribution"]),
            target_date=date.fromisoformat(str(row["target_date"])) if row["target_date"] else None,
            notes=str(row["notes"]),
            linked_account_id=(
                int(row["linked_account_id"])
                if "linked_account_id" in keys and row["linked_account_id"] is not None
                else None
            ),
            linked_pocket_id=(
                int(row["linked_pocket_id"])
                if "linked_pocket_id" in keys and row["linked_pocket_id"] is not None
                else None
            ),
            linked_asset_id=(
                int(row["linked_asset_id"])
                if "linked_asset_id" in keys and row["linked_asset_id"] is not None
                else None
            ),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_asset_movement(row: sqlite3.Row) -> WealthAssetMovement:
        keys = row.keys()
        return WealthAssetMovement(
            id=int(row["id"]),
            asset_id=int(row["asset_id"]),
            movement_type=str(row["movement_type"]),
            amount=to_money_number(row["amount"]),
            previous_value=to_money_number(row["previous_value"]),
            new_value=to_money_number(row["new_value"]),
            delta_value=to_money_number(row["delta_value"]),
            account_id=int(row["account_id"]) if row["account_id"] is not None else None,
            account_name=str(row["account_name"]) if "account_name" in keys and row["account_name"] is not None else None,
            movement_date=date.fromisoformat(str(row["movement_date"])) if row["movement_date"] else None,
            notes=str(row["notes"]),
            created_at=_parse_dt(row["created_at"]),
        )

    @staticmethod
    def _row_to_custom_category(row: sqlite3.Row) -> WealthCustomCategory:
        return WealthCustomCategory(
            id=int(row["id"]),
            entity_type=str(row["entity_type"]),
            name=str(row["name"]),
            parent_group=str(row["parent_group"]),
            is_active=bool(row["is_active"]),
            created_at=_parse_dt(row["created_at"]),
        )

    @staticmethod
    def _row_to_goal_contribution(row: sqlite3.Row) -> FinancialGoalContribution:
        keys = row.keys()
        return FinancialGoalContribution(
            id=int(row["id"]),
            goal_id=int(row["goal_id"]),
            amount=to_money_number(row["amount"]),
            account_id=int(row["account_id"]) if row["account_id"] is not None else None,
            account_name=str(row["account_name"]) if "account_name" in keys and row["account_name"] is not None else None,
            contribution_date=date.fromisoformat(str(row["contribution_date"])) if row["contribution_date"] else None,
            notes=str(row["notes"]),
            created_at=_parse_dt(row["created_at"]),
        )

    @staticmethod
    def _row_to_liability_payment(row: sqlite3.Row) -> WealthLiabilityPayment:
        keys = row.keys()
        return WealthLiabilityPayment(
            id=int(row["id"]),
            liability_id=int(row["liability_id"]),
            amount=to_money_number(row["amount"]),
            account_id=int(row["account_id"]) if row["account_id"] is not None else None,
            account_name=str(row["account_name"]) if "account_name" in keys and row["account_name"] is not None else None,
            liability_name=str(row["liability_name"]) if "liability_name" in keys and row["liability_name"] is not None else None,
            payment_date=date.fromisoformat(str(row["payment_date"])) if row["payment_date"] else None,
            notes=str(row["notes"]),
            created_at=_parse_dt(row["created_at"]),
        )

    def list_assets(self, *, asset_group: str | None = None) -> list[WealthAsset]:
        sql = "SELECT * FROM wealth_assets"
        params: tuple[str, ...] = ()
        if asset_group in ("liquid", "investment", "fixed"):
            sql += " WHERE asset_group = ?"
            params = (asset_group,)
        sql += " ORDER BY asset_group ASC, current_value DESC, id ASC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_asset(r) for r in rows]

    def get_asset(self, asset_id: int) -> WealthAsset | None:
        with self._cm.connection() as conn:
            row = conn.execute("SELECT * FROM wealth_assets WHERE id = ?;", (asset_id,)).fetchone()
        return self._row_to_asset(row) if row else None

    def create_asset(self, asset: WealthAsset) -> WealthAsset:
        now_iso = _utc_now_iso()
        upd_dt = (asset.updated_date or get_today_wib()).isoformat()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO wealth_assets (
                    asset_group, category, name, current_value, acquisition_value,
                    updated_date, notes, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    asset.asset_group,
                    asset.category,
                    asset.name,
                    to_money_number(asset.current_value),
                    to_money_number(asset.acquisition_value),
                    upd_dt,
                    asset.notes,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute("SELECT * FROM wealth_assets WHERE id = ?;", (cursor.lastrowid,)).fetchone()
        assert row is not None
        return self._row_to_asset(row)

    def update_asset(self, asset: WealthAsset) -> WealthAsset:
        if asset.id is None:
            raise ValueError("ID aset wajib tersedia untuk pembaruan.")
        now_iso = _utc_now_iso()
        upd_dt = (asset.updated_date or get_today_wib()).isoformat()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE wealth_assets
                SET asset_group = ?, category = ?, name = ?, current_value = ?,
                    acquisition_value = ?, updated_date = ?, notes = ?, updated_at = ?
                WHERE id = ?;
                """,
                (
                    asset.asset_group,
                    asset.category,
                    asset.name,
                    to_money_number(asset.current_value),
                    to_money_number(asset.acquisition_value),
                    upd_dt,
                    asset.notes,
                    now_iso,
                    asset.id,
                ),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Aset ID {asset.id} tidak ditemukan.")
            row = conn.execute("SELECT * FROM wealth_assets WHERE id = ?;", (asset.id,)).fetchone()
        assert row is not None
        return self._row_to_asset(row)

    def delete_asset(self, asset_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute("DELETE FROM wealth_assets WHERE id = ?;", (asset_id,))
        return cursor.rowcount > 0

    def record_asset_movement(self, movement: WealthAssetMovement) -> WealthAssetMovement:
        now_iso = _utc_now_iso()
        mv_dt = (movement.movement_date or get_today_wib()).isoformat()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO wealth_asset_movements (
                    asset_id, movement_type, amount, previous_value, new_value,
                    delta_value, account_id, movement_date, notes, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    movement.asset_id,
                    movement.movement_type,
                    to_money_number(movement.amount),
                    to_money_number(movement.previous_value),
                    to_money_number(movement.new_value),
                    to_money_number(movement.delta_value),
                    movement.account_id,
                    mv_dt,
                    movement.notes,
                    now_iso,
                ),
            )
            row = conn.execute(
                """
                SELECT m.*, a.name AS account_name
                FROM wealth_asset_movements m
                LEFT JOIN accounts a ON a.id = m.account_id
                WHERE m.id = ?;
                """,
                (cursor.lastrowid,),
            ).fetchone()
        assert row is not None
        return self._row_to_asset_movement(row)

    def list_asset_movements(self, *, asset_id: int | None = None) -> list[WealthAssetMovement]:
        sql = """
            SELECT m.*, a.name AS account_name
            FROM wealth_asset_movements m
            LEFT JOIN accounts a ON a.id = m.account_id
        """
        params: tuple[int, ...] = ()
        if asset_id is not None:
            sql += " WHERE m.asset_id = ?"
            params = (asset_id,)
        sql += " ORDER BY m.movement_date DESC, m.id DESC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_asset_movement(r) for r in rows]

    def get_asset_movement(self, movement_id: int) -> WealthAssetMovement | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                """
                SELECT m.*, a.name AS account_name
                FROM wealth_asset_movements m
                LEFT JOIN accounts a ON a.id = m.account_id
                WHERE m.id = ?;
                """,
                (movement_id,),
            ).fetchone()
        return self._row_to_asset_movement(row) if row is not None else None

    def delete_asset_movement(self, movement_id: int) -> WealthAssetMovement | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                """
                SELECT m.*, a.name AS account_name
                FROM wealth_asset_movements m
                LEFT JOIN accounts a ON a.id = m.account_id
                WHERE m.id = ?;
                """,
                (movement_id,),
            ).fetchone()
            if row is None:
                return None
            mv = self._row_to_asset_movement(row)
            conn.execute("DELETE FROM wealth_asset_movements WHERE id = ?;", (movement_id,))
        return mv

    def list_custom_categories(self, *, entity_type: str | None = None) -> list[WealthCustomCategory]:
        sql = "SELECT * FROM wealth_custom_categories"
        params: tuple[str, ...] = ()
        if entity_type in ("asset", "liability", "goal"):
            sql += " WHERE entity_type = ? AND is_active = 1"
            params = (entity_type,)
        else:
            sql += " WHERE is_active = 1"
        sql += " ORDER BY entity_type ASC, name ASC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_custom_category(r) for r in rows]

    def create_custom_category(self, category: WealthCustomCategory) -> WealthCustomCategory:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO wealth_custom_categories (
                    entity_type, name, parent_group, is_active, created_at
                )
                VALUES (?, ?, ?, ?, ?);
                """,
                (
                    category.entity_type,
                    category.name.strip(),
                    category.parent_group,
                    1 if category.is_active else 0,
                    now_iso,
                ),
            )
            row = conn.execute(
                "SELECT * FROM wealth_custom_categories WHERE id = ?;", (cursor.lastrowid,)
            ).fetchone()
        assert row is not None
        return self._row_to_custom_category(row)

    def update_custom_category(
        self, category_id: int, *, name: str, parent_group: str
    ) -> WealthCustomCategory:
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE wealth_custom_categories
                SET name = ?, parent_group = ?
                WHERE id = ?;
                """,
                (name.strip(), parent_group, category_id),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Kategori custom ID {category_id} tidak ditemukan.")
            row = conn.execute(
                "SELECT * FROM wealth_custom_categories WHERE id = ?;", (category_id,)
            ).fetchone()
        assert row is not None
        return self._row_to_custom_category(row)

    def delete_custom_category(self, category_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute(
                "DELETE FROM wealth_custom_categories WHERE id = ?;", (category_id,)
            )
        return cursor.rowcount > 0

    def list_liabilities(self, *, liability_group: str | None = None) -> list[WealthLiability]:
        sql = "SELECT * FROM wealth_liabilities"
        params: tuple[str, ...] = ()
        if liability_group in ("short_term", "long_term"):
            sql += " WHERE liability_group = ?"
            params = (liability_group,)
        sql += " ORDER BY liability_group ASC, remaining_amount DESC, id ASC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_liability(r) for r in rows]

    def get_liability(self, liability_id: int) -> WealthLiability | None:
        with self._cm.connection() as conn:
            row = conn.execute("SELECT * FROM wealth_liabilities WHERE id = ?;", (liability_id,)).fetchone()
        return self._row_to_liability(row) if row else None

    def create_liability(self, liability: WealthLiability) -> WealthLiability:
        now_iso = _utc_now_iso()
        due_iso = liability.due_date.isoformat() if liability.due_date is not None else None
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO wealth_liabilities (
                    liability_group, category, name, remaining_amount, monthly_installment,
                    due_date, notes, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    liability.liability_group,
                    liability.category,
                    liability.name,
                    to_money_number(liability.remaining_amount),
                    to_money_number(liability.monthly_installment),
                    due_iso,
                    liability.notes,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute("SELECT * FROM wealth_liabilities WHERE id = ?;", (cursor.lastrowid,)).fetchone()
        assert row is not None
        return self._row_to_liability(row)

    def update_liability(self, liability: WealthLiability) -> WealthLiability:
        if liability.id is None:
            raise ValueError("ID utang wajib tersedia untuk pembaruan.")
        now_iso = _utc_now_iso()
        due_iso = liability.due_date.isoformat() if liability.due_date is not None else None
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE wealth_liabilities
                SET liability_group = ?, category = ?, name = ?, remaining_amount = ?,
                    monthly_installment = ?, due_date = ?, notes = ?, updated_at = ?
                WHERE id = ?;
                """,
                (
                    liability.liability_group,
                    liability.category,
                    liability.name,
                    to_money_number(liability.remaining_amount),
                    to_money_number(liability.monthly_installment),
                    due_iso,
                    liability.notes,
                    now_iso,
                    liability.id,
                ),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Utang ID {liability.id} tidak ditemukan.")
            row = conn.execute("SELECT * FROM wealth_liabilities WHERE id = ?;", (liability.id,)).fetchone()
        assert row is not None
        return self._row_to_liability(row)

    def delete_liability(self, liability_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute("DELETE FROM wealth_liabilities WHERE id = ?;", (liability_id,))
        return cursor.rowcount > 0

    def add_liability_payment(
        self, payment: WealthLiabilityPayment
    ) -> WealthLiabilityPayment:
        now_iso = _utc_now_iso()
        pay_dt = (payment.payment_date or get_today_wib()).isoformat()
        amt_d = to_money_decimal(payment.amount)
        if amt_d <= Decimal("0.00"):
            raise ValueError("Nominal pembayaran utang wajib lebih besar dari Rp0.")
        with self._cm.connection() as conn:
            liab_row = conn.execute(
                "SELECT id FROM wealth_liabilities WHERE id = ?;",
                (payment.liability_id,),
            ).fetchone()
            if liab_row is None:
                raise LookupError(f"Utang ID {payment.liability_id} tidak ditemukan.")
            cursor = conn.execute(
                """
                INSERT INTO wealth_liability_payments (
                    liability_id, amount, account_id, payment_date, notes, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    payment.liability_id,
                    to_money_number(amt_d),
                    payment.account_id,
                    pay_dt,
                    payment.notes,
                    now_iso,
                ),
            )
            row = conn.execute(
                """
                SELECT p.*, a.name AS account_name, l.name AS liability_name
                FROM wealth_liability_payments p
                LEFT JOIN accounts a ON a.id = p.account_id
                LEFT JOIN wealth_liabilities l ON l.id = p.liability_id
                WHERE p.id = ?;
                """,
                (cursor.lastrowid,),
            ).fetchone()
        assert row is not None
        return self._row_to_liability_payment(row)

    def list_liability_payments(
        self, *, liability_id: int | None = None
    ) -> list[WealthLiabilityPayment]:
        sql = """
            SELECT p.*, a.name AS account_name, l.name AS liability_name
            FROM wealth_liability_payments p
            LEFT JOIN accounts a ON a.id = p.account_id
            LEFT JOIN wealth_liabilities l ON l.id = p.liability_id
        """
        params: tuple[int, ...] = ()
        if liability_id is not None:
            sql += " WHERE p.liability_id = ?"
            params = (liability_id,)
        sql += " ORDER BY p.payment_date DESC, p.id DESC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_liability_payment(r) for r in rows]

    def get_liability_payment(self, payment_id: int) -> WealthLiabilityPayment | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                """
                SELECT p.*, a.name AS account_name, l.name AS liability_name
                FROM wealth_liability_payments p
                LEFT JOIN accounts a ON a.id = p.account_id
                LEFT JOIN wealth_liabilities l ON l.id = p.liability_id
                WHERE p.id = ?;
                """,
                (payment_id,),
            ).fetchone()
        return self._row_to_liability_payment(row) if row else None

    def delete_liability_payment(
        self, payment_id: int
    ) -> WealthLiabilityPayment | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                """
                SELECT p.*, a.name AS account_name, l.name AS liability_name
                FROM wealth_liability_payments p
                LEFT JOIN accounts a ON a.id = p.account_id
                LEFT JOIN wealth_liabilities l ON l.id = p.liability_id
                WHERE p.id = ?;
                """,
                (payment_id,),
            ).fetchone()
            if row is None:
                return None
            payment = self._row_to_liability_payment(row)
            conn.execute(
                "DELETE FROM wealth_liability_payments WHERE id = ?;",
                (payment_id,),
            )
        return payment

    def list_snapshots(self) -> list[NetWorthSnapshot]:
        with self._cm.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM net_worth_snapshots ORDER BY year ASC, month ASC;"
            ).fetchall()
        return [self._row_to_snapshot(r) for r in rows]

    def get_snapshot(self, year: int, month: int) -> NetWorthSnapshot | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                "SELECT * FROM net_worth_snapshots WHERE year = ? AND month = ?;",
                (year, month),
            ).fetchone()
        return self._row_to_snapshot(row) if row else None

    def upsert_snapshot(self, snapshot: NetWorthSnapshot) -> NetWorthSnapshot:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            conn.execute(
                """
                INSERT INTO net_worth_snapshots (
                    year, month, snapshot_date,
                    cash_assets, investment_assets, fixed_assets, total_assets,
                    short_term_liabilities, long_term_liabilities, total_liabilities,
                    net_worth, notes, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(year, month) DO UPDATE SET
                    snapshot_date = excluded.snapshot_date,
                    cash_assets = excluded.cash_assets,
                    investment_assets = excluded.investment_assets,
                    fixed_assets = excluded.fixed_assets,
                    total_assets = excluded.total_assets,
                    short_term_liabilities = excluded.short_term_liabilities,
                    long_term_liabilities = excluded.long_term_liabilities,
                    total_liabilities = excluded.total_liabilities,
                    net_worth = excluded.net_worth,
                    notes = excluded.notes,
                    updated_at = excluded.updated_at;
                """,
                (
                    snapshot.year,
                    snapshot.month,
                    snapshot.snapshot_date.isoformat(),
                    to_money_number(snapshot.cash_assets),
                    to_money_number(snapshot.investment_assets),
                    to_money_number(snapshot.fixed_assets),
                    to_money_number(snapshot.total_assets),
                    to_money_number(snapshot.short_term_liabilities),
                    to_money_number(snapshot.long_term_liabilities),
                    to_money_number(snapshot.total_liabilities),
                    to_money_number(snapshot.net_worth),
                    snapshot.notes,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute(
                "SELECT * FROM net_worth_snapshots WHERE year = ? AND month = ?;",
                (snapshot.year, snapshot.month),
            ).fetchone()
        assert row is not None
        return self._row_to_snapshot(row)

    def delete_snapshot(self, year: int, month: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute(
                "DELETE FROM net_worth_snapshots WHERE year = ? AND month = ?;",
                (year, month),
            )
        return cursor.rowcount > 0

    def list_goals(self) -> list[FinancialGoal]:
        with self._cm.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM financial_goals ORDER BY id ASC;"
            ).fetchall()
        return [self._row_to_goal(r) for r in rows]

    def get_goal(self, goal_id: int) -> FinancialGoal | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                "SELECT * FROM financial_goals WHERE id = ?;", (goal_id,)
            ).fetchone()
        return self._row_to_goal(row) if row else None

    def create_goal(self, goal: FinancialGoal) -> FinancialGoal:
        now_iso = _utc_now_iso()
        target_dt_iso = goal.target_date.isoformat() if goal.target_date is not None else None
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO financial_goals (
                    name, category, target_amount, current_amount, monthly_contribution,
                    target_date, notes, linked_account_id, linked_pocket_id, linked_asset_id,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    goal.name,
                    goal.category,
                    to_money_number(goal.target_amount),
                    to_money_number(goal.current_amount),
                    to_money_number(goal.monthly_contribution),
                    target_dt_iso,
                    goal.notes,
                    goal.linked_account_id,
                    goal.linked_pocket_id,
                    goal.linked_asset_id,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute(
                "SELECT * FROM financial_goals WHERE id = ?;", (cursor.lastrowid,)
            ).fetchone()
        assert row is not None
        return self._row_to_goal(row)

    def update_goal(self, goal: FinancialGoal) -> FinancialGoal:
        if goal.id is None:
            raise ValueError("ID target finansial wajib tersedia untuk pembaruan.")
        now_iso = _utc_now_iso()
        target_dt_iso = goal.target_date.isoformat() if goal.target_date is not None else None
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE financial_goals
                SET name = ?, category = ?, target_amount = ?, current_amount = ?,
                    monthly_contribution = ?, target_date = ?, notes = ?,
                    linked_account_id = ?, linked_pocket_id = ?, linked_asset_id = ?,
                    updated_at = ?
                WHERE id = ?;
                """,
                (
                    goal.name,
                    goal.category,
                    to_money_number(goal.target_amount),
                    to_money_number(goal.current_amount),
                    to_money_number(goal.monthly_contribution),
                    target_dt_iso,
                    goal.notes,
                    goal.linked_account_id,
                    goal.linked_pocket_id,
                    goal.linked_asset_id,
                    now_iso,
                    goal.id,
                ),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Target finansial ID {goal.id} tidak ditemukan.")
            row = conn.execute(
                "SELECT * FROM financial_goals WHERE id = ?;", (goal.id,)
            ).fetchone()
        assert row is not None
        return self._row_to_goal(row)

    def delete_goal(self, goal_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute("DELETE FROM financial_goals WHERE id = ?;", (goal_id,))
        return cursor.rowcount > 0

    def add_goal_contribution(
        self, contribution: FinancialGoalContribution
    ) -> FinancialGoalContribution:
        now_iso = _utc_now_iso()
        contrib_dt = (contribution.contribution_date or get_today_wib()).isoformat()
        amt_d = to_money_decimal(contribution.amount)
        if amt_d <= Decimal("0.00"):
            raise ValueError("Nominal tambah dana target wajib lebih besar dari Rp0.")
        with self._cm.connection() as conn:
            goal_row = conn.execute(
                "SELECT id, current_amount FROM financial_goals WHERE id = ?;",
                (contribution.goal_id,),
            ).fetchone()
            if goal_row is None:
                raise LookupError(f"Target finansial ID {contribution.goal_id} tidak ditemukan.")
            new_current = to_money_number(to_money_decimal(goal_row["current_amount"]) + amt_d)
            cursor = conn.execute(
                """
                INSERT INTO financial_goal_contributions (
                    goal_id, amount, account_id, contribution_date, notes, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    contribution.goal_id,
                    to_money_number(amt_d),
                    contribution.account_id,
                    contrib_dt,
                    contribution.notes,
                    now_iso,
                ),
            )
            conn.execute(
                """
                UPDATE financial_goals
                SET current_amount = ?, updated_at = ?
                WHERE id = ?;
                """,
                (new_current, now_iso, contribution.goal_id),
            )
            row = conn.execute(
                """
                SELECT c.*, a.name AS account_name
                FROM financial_goal_contributions c
                LEFT JOIN accounts a ON a.id = c.account_id
                WHERE c.id = ?;
                """,
                (cursor.lastrowid,),
            ).fetchone()
        assert row is not None
        return self._row_to_goal_contribution(row)

    def list_goal_contributions(self, *, goal_id: int | None = None) -> list[FinancialGoalContribution]:
        sql = """
            SELECT c.*, a.name AS account_name
            FROM financial_goal_contributions c
            LEFT JOIN accounts a ON a.id = c.account_id
        """
        params: tuple[int, ...] = ()
        if goal_id is not None:
            sql += " WHERE c.goal_id = ?"
            params = (goal_id,)
        sql += " ORDER BY c.contribution_date DESC, c.id DESC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_goal_contribution(r) for r in rows]

    def delete_goal_contribution(self, contribution_id: int) -> FinancialGoalContribution | None:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            row = conn.execute(
                """
                SELECT c.*, a.name AS account_name
                FROM financial_goal_contributions c
                LEFT JOIN accounts a ON a.id = c.account_id
                WHERE c.id = ?;
                """,
                (contribution_id,),
            ).fetchone()
            if row is None:
                return None
            contrib = self._row_to_goal_contribution(row)
            goal_row = conn.execute(
                "SELECT id, current_amount FROM financial_goals WHERE id = ?;",
                (contrib.goal_id,),
            ).fetchone()
            conn.execute(
                "DELETE FROM financial_goal_contributions WHERE id = ?;",
                (contribution_id,),
            )
            if goal_row is not None:
                new_curr = max(
                    Decimal("0.00"),
                    to_money_decimal(goal_row["current_amount"]) - to_money_decimal(contrib.amount),
                )
                conn.execute(
                    """
                    UPDATE financial_goals
                    SET current_amount = ?, updated_at = ?
                    WHERE id = ?;
                    """,
                    (to_money_number(new_curr), now_iso, contrib.goal_id),
                )
        return contrib


class SQLiteAccountAutomationRepository(AccountAutomationRepository):
    """Implementasi SQLite untuk `account_automation_logs`."""

    _BASE_SELECT = """
        SELECT l.*, a.name AS account_name
        FROM account_automation_logs l
        LEFT JOIN accounts a ON a.id = l.account_id
    """

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> AccountAutomationLog:
        return AccountAutomationLog(
            id=int(row["id"]),
            account_id=int(row["account_id"]),
            rule_type=str(row["rule_type"]),
            effective_date=date.fromisoformat(str(row["effective_date"])),
            status=str(row["status"]),
            base_balance=to_money_number(row["base_balance"]),
            gross_amount=to_money_number(row["gross_amount"]),
            tax_amount=to_money_number(row["tax_amount"]),
            net_amount=to_money_number(row["net_amount"]),
            affects_budget=bool(row["affects_budget"]),
            linked_transaction_id=(
                int(row["linked_transaction_id"]) if row["linked_transaction_id"] is not None else None
            ),
            notes=str(row["notes"] or ""),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
            account_name=str(row["account_name"]) if row["account_name"] is not None else None,
        )

    def list_logs(
        self,
        *,
        account_id: int | None = None,
        rule_type: str | None = None,
        include_skipped: bool = False,
    ) -> list[AccountAutomationLog]:
        clauses: list[str] = []
        params: list[Any] = []
        if account_id is not None:
            clauses.append("l.account_id = ?")
            params.append(account_id)
        if rule_type is not None:
            clauses.append("l.rule_type = ?")
            params.append(rule_type)
        if not include_skipped:
            clauses.append("l.status = 'applied'")
        sql = self._BASE_SELECT
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY l.effective_date DESC, l.id DESC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._row_to_model(r) for r in rows]

    def get_log(self, log_id: int) -> AccountAutomationLog | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE l.id = ?;",
                (log_id,),
            ).fetchone()
        return self._row_to_model(row) if row is not None else None

    def get_by_key(
        self,
        account_id: int,
        rule_type: str,
        effective_date: date,
    ) -> AccountAutomationLog | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE l.account_id = ? AND l.rule_type = ? AND l.effective_date = ?;",
                (account_id, rule_type, effective_date.isoformat()),
            ).fetchone()
        return self._row_to_model(row) if row is not None else None

    def upsert_log(self, log: AccountAutomationLog) -> AccountAutomationLog:
        now_iso = _utc_now_iso()
        eff_iso = log.effective_date.isoformat()
        with self._cm.connection() as conn:
            conn.execute(
                """
                INSERT INTO account_automation_logs (
                    account_id, rule_type, effective_date, status,
                    base_balance, gross_amount, tax_amount, net_amount,
                    affects_budget, linked_transaction_id, notes, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_id, rule_type, effective_date)
                DO UPDATE SET
                    status = excluded.status,
                    base_balance = excluded.base_balance,
                    gross_amount = excluded.gross_amount,
                    tax_amount = excluded.tax_amount,
                    net_amount = excluded.net_amount,
                    affects_budget = excluded.affects_budget,
                    linked_transaction_id = excluded.linked_transaction_id,
                    notes = excluded.notes,
                    updated_at = excluded.updated_at;
                """,
                (
                    log.account_id,
                    log.rule_type,
                    eff_iso,
                    log.status,
                    to_money_number(log.base_balance),
                    to_money_number(log.gross_amount),
                    to_money_number(log.tax_amount),
                    to_money_number(log.net_amount),
                    1 if log.affects_budget else 0,
                    log.linked_transaction_id,
                    log.notes,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute(
                f"{self._BASE_SELECT} WHERE l.account_id = ? AND l.rule_type = ? AND l.effective_date = ?;",
                (log.account_id, log.rule_type, eff_iso),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def update_log(
        self,
        log_id: int,
        *,
        gross_amount: MoneyAmount,
        tax_amount: MoneyAmount,
        net_amount: MoneyAmount,
        notes: str,
        status: str = "applied",
    ) -> AccountAutomationLog:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE account_automation_logs
                SET gross_amount = ?, tax_amount = ?, net_amount = ?,
                    notes = ?, status = ?, updated_at = ?
                WHERE id = ?;
                """,
                (
                    to_money_number(gross_amount),
                    to_money_number(tax_amount),
                    to_money_number(net_amount),
                    notes,
                    status,
                    now_iso,
                    log_id,
                ),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Log otomatisasi ID {log_id} tidak ditemukan.")
            row = conn.execute(f"{self._BASE_SELECT} WHERE l.id = ?;", (log_id,)).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def mark_skipped(self, log_id: int) -> AccountAutomationLog | None:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE account_automation_logs
                SET status = 'skipped',
                    gross_amount = 0,
                    tax_amount = 0,
                    net_amount = 0,
                    linked_transaction_id = NULL,
                    updated_at = ?
                WHERE id = ?;
                """,
                (now_iso, log_id),
            )
            if cursor.rowcount == 0:
                return None
            row = conn.execute(f"{self._BASE_SELECT} WHERE l.id = ?;", (log_id,)).fetchone()
        return self._row_to_model(row) if row is not None else None

    def delete_log(self, log_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute("DELETE FROM account_automation_logs WHERE id = ?;", (log_id,))
            return cursor.rowcount > 0


class SQLiteRecurringTransactionRepository(RecurringTransactionRepository):
    """Implementasi SQLite untuk `recurring_transactions` dan `recurring_occurrences`."""

    _BASE_TEMPLATE_SELECT = """
        SELECT
            rt.*,
            c.name AS category_name,
            a.name AS account_name,
            lp.name AS locked_pocket_name
        FROM recurring_transactions rt
        LEFT JOIN categories c ON c.id = rt.category_id
        LEFT JOIN accounts a ON a.id = rt.account_id
        LEFT JOIN locked_pockets lp ON lp.id = rt.locked_pocket_id
    """

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_template(row: sqlite3.Row) -> RecurringTransaction:
        return RecurringTransaction(
            id=int(row["id"]),
            name=str(row["name"]),
            tx_type=str(row["tx_type"]),
            amount=to_money_number(row["amount"]),
            category_id=int(row["category_id"]) if row["category_id"] is not None else None,
            account_id=int(row["account_id"]) if row["account_id"] is not None else None,
            locked_pocket_id=(
                int(row["locked_pocket_id"]) if row["locked_pocket_id"] is not None else None
            ),
            due_day=int(row["due_day"]),
            income_source=str(row["income_source"] or "Lainnya"),
            notes=str(row["notes"] or ""),
            is_active=bool(row["is_active"]),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
            category_name=str(row["category_name"]) if row["category_name"] is not None else None,
            account_name=str(row["account_name"]) if row["account_name"] is not None else None,
            locked_pocket_name=(
                str(row["locked_pocket_name"]) if row["locked_pocket_name"] is not None else None
            ),
        )

    @staticmethod
    def _row_to_occurrence(row: sqlite3.Row) -> RecurringOccurrence:
        return RecurringOccurrence(
            id=int(row["id"]),
            template_id=int(row["template_id"]),
            year=int(row["year"]),
            month=int(row["month"]),
            status=str(row["status"]),
            action_date=date.fromisoformat(str(row["action_date"])) if row["action_date"] else None,
            linked_transaction_id=(
                int(row["linked_transaction_id"]) if row["linked_transaction_id"] is not None else None
            ),
            linked_income_id=(
                int(row["linked_income_id"]) if row["linked_income_id"] is not None else None
            ),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    def list_templates(self, *, active_only: bool = False) -> list[RecurringTransaction]:
        sql = self._BASE_TEMPLATE_SELECT
        if active_only:
            sql += " WHERE rt.is_active = 1"
        sql += " ORDER BY rt.due_day ASC, rt.id ASC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql).fetchall()
        return [self._row_to_template(r) for r in rows]

    def get_template(self, template_id: int) -> RecurringTransaction | None:
        with self._cm.connection() as conn:
            row = conn.execute(
                f"{self._BASE_TEMPLATE_SELECT} WHERE rt.id = ?;",
                (template_id,),
            ).fetchone()
        return self._row_to_template(row) if row is not None else None

    def create_template(self, template: RecurringTransaction) -> RecurringTransaction:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO recurring_transactions (
                    name, tx_type, amount, category_id, account_id, locked_pocket_id,
                    due_day, income_source, notes, is_active, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    template.name,
                    template.tx_type,
                    to_money_number(template.amount),
                    template.category_id,
                    template.account_id,
                    template.locked_pocket_id,
                    int(template.due_day),
                    template.income_source or "Lainnya",
                    template.notes,
                    1 if template.is_active else 0,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute(
                f"{self._BASE_TEMPLATE_SELECT} WHERE rt.id = ?;",
                (cursor.lastrowid,),
            ).fetchone()
        assert row is not None
        return self._row_to_template(row)

    def update_template(self, template: RecurringTransaction) -> RecurringTransaction:
        if template.id is None:
            raise ValueError("ID transaksi rutin wajib diisi.")
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE recurring_transactions
                SET name = ?, tx_type = ?, amount = ?, category_id = ?, account_id = ?,
                    locked_pocket_id = ?, due_day = ?, income_source = ?, notes = ?,
                    is_active = ?, updated_at = ?
                WHERE id = ?;
                """,
                (
                    template.name,
                    template.tx_type,
                    to_money_number(template.amount),
                    template.category_id,
                    template.account_id,
                    template.locked_pocket_id,
                    int(template.due_day),
                    template.income_source or "Lainnya",
                    template.notes,
                    1 if template.is_active else 0,
                    now_iso,
                    template.id,
                ),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Template transaksi rutin ID {template.id} tidak ditemukan.")
            row = conn.execute(
                f"{self._BASE_TEMPLATE_SELECT} WHERE rt.id = ?;",
                (template.id,),
            ).fetchone()
        assert row is not None
        return self._row_to_template(row)

    def delete_template(self, template_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute("DELETE FROM recurring_transactions WHERE id = ?;", (template_id,))
            return cursor.rowcount > 0

    def list_occurrences(
        self,
        *,
        year: int | None = None,
        month: int | None = None,
        template_id: int | None = None,
    ) -> list[RecurringOccurrence]:
        clauses: list[str] = []
        params: list[int] = []
        if year is not None:
            clauses.append("year = ?")
            params.append(int(year))
        if month is not None:
            clauses.append("month = ?")
            params.append(int(month))
        if template_id is not None:
            clauses.append("template_id = ?")
            params.append(int(template_id))
        sql = "SELECT * FROM recurring_occurrences"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY year DESC, month DESC, id DESC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._row_to_occurrence(r) for r in rows]

    def upsert_occurrence(self, occ: RecurringOccurrence) -> RecurringOccurrence:
        now_iso = _utc_now_iso()
        act_iso = occ.action_date.isoformat() if occ.action_date else None
        with self._cm.connection() as conn:
            conn.execute(
                """
                INSERT INTO recurring_occurrences (
                    template_id, year, month, status, action_date,
                    linked_transaction_id, linked_income_id, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(template_id, year, month)
                DO UPDATE SET
                    status = excluded.status,
                    action_date = excluded.action_date,
                    linked_transaction_id = excluded.linked_transaction_id,
                    linked_income_id = excluded.linked_income_id,
                    updated_at = excluded.updated_at;
                """,
                (
                    occ.template_id,
                    int(occ.year),
                    int(occ.month),
                    occ.status,
                    act_iso,
                    occ.linked_transaction_id,
                    occ.linked_income_id,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute(
                """
                SELECT * FROM recurring_occurrences
                WHERE template_id = ? AND year = ? AND month = ?;
                """,
                (occ.template_id, int(occ.year), int(occ.month)),
            ).fetchone()
        assert row is not None
        return self._row_to_occurrence(row)

    def delete_occurrence(self, occurrence_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute("DELETE FROM recurring_occurrences WHERE id = ?;", (occurrence_id,))
            return cursor.rowcount > 0


class SQLiteCategoryKeywordRepository(CategoryKeywordRepository):
    """Implementasi SQLite untuk `category_keywords`."""

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> CategoryKeyword:
        keys = row.keys()
        return CategoryKeyword(
            id=int(row["id"]),
            keyword=str(row["keyword"]),
            category_id=int(row["category_id"]),
            category_name=str(row["category_name"]) if "category_name" in keys and row["category_name"] is not None else None,
            created_at=_parse_dt(row["created_at"]) if "created_at" in keys else None,
            updated_at=_parse_dt(row["updated_at"]) if "updated_at" in keys else None,
        )

    def list_all(self) -> list[CategoryKeyword]:
        with self._cm.connection() as conn:
            rows = conn.execute(
                """
                SELECT ck.id, ck.keyword, ck.category_id, c.name AS category_name,
                       ck.created_at, ck.updated_at
                FROM category_keywords ck
                LEFT JOIN categories c ON c.id = ck.category_id
                ORDER BY ck.keyword ASC;
                """
            ).fetchall()
        return [self._row_to_model(r) for r in rows]

    def get_by_keyword(self, keyword: str) -> CategoryKeyword | None:
        clean_kw = str(keyword or "").strip().lower()
        if not clean_kw:
            return None
        with self._cm.connection() as conn:
            row = conn.execute(
                """
                SELECT ck.id, ck.keyword, ck.category_id, c.name AS category_name,
                       ck.created_at, ck.updated_at
                FROM category_keywords ck
                LEFT JOIN categories c ON c.id = ck.category_id
                WHERE LOWER(ck.keyword) = LOWER(?);
                """,
                (clean_kw,),
            ).fetchone()
        return self._row_to_model(row) if row else None

    def upsert(self, keyword: str, category_id: int) -> CategoryKeyword:
        clean_kw = str(keyword or "").strip().lower()
        if not clean_kw:
            raise ValueError("Kata kunci tidak boleh kosong.")
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            conn.execute(
                """
                INSERT INTO category_keywords (keyword, category_id, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(keyword) DO UPDATE SET
                    category_id = excluded.category_id,
                    updated_at = excluded.updated_at;
                """,
                (clean_kw, int(category_id), now_iso, now_iso),
            )
            row = conn.execute(
                """
                SELECT ck.id, ck.keyword, ck.category_id, c.name AS category_name,
                       ck.created_at, ck.updated_at
                FROM category_keywords ck
                LEFT JOIN categories c ON c.id = ck.category_id
                WHERE ck.keyword = ?;
                """,
                (clean_kw,),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def delete(self, keyword_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute("DELETE FROM category_keywords WHERE id = ?;", (int(keyword_id),))
            return cursor.rowcount > 0




