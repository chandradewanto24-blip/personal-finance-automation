"""Implementasi SQLite untuk seluruh kontrak repository Phase 1."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone

from database.connection import SQLiteConnectionManager
from models.domain import ApplicationSetting, BudgetPeriod, Category, Transaction
from repositories.interfaces import (
    BudgetPeriodRepository,
    CategoryRepository,
    SettingsRepository,
    TransactionRepository,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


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
        return BudgetPeriod(
            id=int(row["id"]),
            year=int(row["year"]),
            month=int(row["month"]),
            monthly_budget=int(row["monthly_budget"]),
            default_daily_budget=int(row["default_daily_budget"]),
            savings_percentage=int(row["savings_percentage"]),
            reward_percentage=int(row["reward_percentage"]),
            next_month_buffer_percentage=int(row["next_month_buffer_percentage"]),
            maximum_reward=int(row["maximum_reward"]),
            period_closed=bool(row["period_closed"]) if "period_closed" in keys else False,
            closed_at=_parse_dt(row["closed_at"]) if "closed_at" in keys else None,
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
        with self._cm.connection() as conn:
            conn.execute(
                """
                INSERT INTO budget_periods (
                    year, month, monthly_budget, default_daily_budget,
                    savings_percentage, reward_percentage,
                    next_month_buffer_percentage, maximum_reward,
                    period_closed, closed_at,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(year, month) DO UPDATE SET
                    monthly_budget = excluded.monthly_budget,
                    default_daily_budget = excluded.default_daily_budget,
                    savings_percentage = excluded.savings_percentage,
                    reward_percentage = excluded.reward_percentage,
                    next_month_buffer_percentage = excluded.next_month_buffer_percentage,
                    maximum_reward = excluded.maximum_reward,
                    updated_at = excluded.updated_at;
                """,
                (
                    period.year,
                    period.month,
                    period.monthly_budget,
                    period.default_daily_budget,
                    period.savings_percentage,
                    period.reward_percentage,
                    period.next_month_buffer_percentage,
                    period.maximum_reward,
                    1 if period.period_closed else 0,
                    closed_at_iso,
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


class SQLiteCategoryRepository(CategoryRepository):
    """Implementasi SQLite untuk `categories`."""

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> Category:
        return Category(
            id=int(row["id"]),
            name=str(row["name"]),
            transaction_type=str(row["transaction_type"]),
            is_active=bool(row["is_active"]),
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

    def create(self, name: str, transaction_type: str = "expense") -> Category:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO categories (name, transaction_type, is_active, created_at, updated_at)
                VALUES (?, ?, 1, ?, ?);
                """,
                (name.strip(), transaction_type, now_iso, now_iso),
            )
            row = conn.execute(
                "SELECT * FROM categories WHERE id = ?;", (cursor.lastrowid,)
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)


class SQLiteTransactionRepository(TransactionRepository):
    """Implementasi SQLite untuk `transactions` dengan dukungan soft delete."""

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> Transaction:
        return Transaction(
            id=int(row["id"]),
            transaction_date=date.fromisoformat(str(row["transaction_date"])),
            transaction_type=str(row["transaction_type"]),
            amount=int(row["amount"]),
            category_id=int(row["category_id"]) if row["category_id"] is not None else None,
            description=str(row["description"]),
            is_reward=bool(row["is_reward"]),
            is_complete=bool(row["is_complete"]),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
            deleted_at=_parse_dt(row["deleted_at"]),
            category_name=str(row["category_name"]) if row["category_name"] is not None else None,
        )

    def create(self, transaction: Transaction) -> Transaction:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO transactions (
                    transaction_date, transaction_type, amount, category_id,
                    description, is_reward, is_complete,
                    created_at, updated_at, deleted_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL);
                """,
                (
                    transaction.transaction_date.isoformat(),
                    transaction.transaction_type,
                    transaction.amount,
                    transaction.category_id,
                    transaction.description,
                    1 if transaction.is_reward else 0,
                    1 if transaction.is_complete else 0,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute(
                """
                SELECT t.*, c.name AS category_name
                FROM transactions t
                LEFT JOIN categories c ON c.id = t.category_id
                WHERE t.id = ?;
                """,
                (cursor.lastrowid,),
            ).fetchone()
        assert row is not None
        return self._row_to_model(row)

    def get_by_id(self, transaction_id: int, *, include_deleted: bool = False) -> Transaction | None:
        sql = """
            SELECT t.*, c.name AS category_name
            FROM transactions t
            LEFT JOIN categories c ON c.id = t.category_id
            WHERE t.id = ?
        """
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
        sql = """
            SELECT t.*, c.name AS category_name
            FROM transactions t
            LEFT JOIN categories c ON c.id = t.category_id
            WHERE t.transaction_date >= ? AND t.transaction_date <= ?
        """
        if not include_deleted:
            sql += " AND t.deleted_at IS NULL"
        sql += " ORDER BY t.transaction_date ASC, t.id ASC;"
        with self._cm.connection() as conn:
            rows = conn.execute(sql, (start_date.isoformat(), end_date.isoformat())).fetchall()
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
                    updated_at = ?
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (
                    transaction.transaction_date.isoformat(),
                    transaction.transaction_type,
                    transaction.amount,
                    transaction.category_id,
                    transaction.description,
                    1 if transaction.is_reward else 0,
                    1 if transaction.is_complete else 0,
                    now_iso,
                    transaction.id,
                ),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Transaksi ID {transaction.id} tidak ditemukan atau sudah dihapus.")
            row = conn.execute(
                """
                SELECT t.*, c.name AS category_name
                FROM transactions t
                LEFT JOIN categories c ON c.id = t.category_id
                WHERE t.id = ?;
                """,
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
