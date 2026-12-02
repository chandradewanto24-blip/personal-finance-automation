"""Implementasi SQLite untuk seluruh kontrak repository (Phase 1 & Phase 2)."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone

from database.connection import SQLiteConnectionManager
from models.domain import (
    Account,
    AccountTransfer,
    ApplicationSetting,
    BalanceReconciliation,
    BudgetPeriod,
    Category,
    IncomeEntry,
    Transaction,
)
from repositories.interfaces import (
    AccountRepository,
    BudgetPeriodRepository,
    CategoryRepository,
    IncomeRepository,
    ReconciliationRepository,
    SettingsRepository,
    TransactionRepository,
    TransferRepository,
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
        raw_cap = row["max_daily_rollover_cap"] if "max_daily_rollover_cap" in keys else None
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
            rollover_release_percentage=(
                int(row["rollover_release_percentage"])
                if "rollover_release_percentage" in keys and row["rollover_release_percentage"] is not None
                else 100
            ),
            max_daily_rollover_cap=int(raw_cap) if raw_cap is not None else None,
            protected_savings_buffer=(
                int(row["protected_savings_buffer"])
                if "protected_savings_buffer" in keys and row["protected_savings_buffer"] is not None
                else 0
            ),
            reward_disbursed_at=(
                _parse_dt(row["reward_disbursed_at"]) if "reward_disbursed_at" in keys else None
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
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    period.rollover_release_percentage,
                    period.max_daily_rollover_cap,
                    period.protected_savings_buffer,
                    disbursed_at_iso,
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

    def update(self, category_id: int, *, name: str, is_active: bool) -> Category:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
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
                "SELECT COUNT(*) AS cnt FROM transactions WHERE category_id = ?;",
                (category_id,),
            ).fetchone()
        return int(row["cnt"]) if row else 0

    def delete(self, category_id: int) -> bool:
        with self._cm.connection() as conn:
            cursor = conn.execute(
                "DELETE FROM categories WHERE id = ?;", (category_id,)
            )
            return cursor.rowcount > 0


class SQLiteTransactionRepository(TransactionRepository):
    """Implementasi SQLite untuk `transactions` dengan dukungan soft delete, account link, dan idempotency."""

    _BASE_SELECT = """
        SELECT t.*, c.name AS category_name, a.name AS account_name
        FROM transactions t
        LEFT JOIN categories c ON c.id = t.category_id
        LEFT JOIN accounts a ON a.id = t.account_id
    """

    def __init__(self, conn_manager: SQLiteConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> Transaction:
        keys = row.keys()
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
                    created_at, updated_at, deleted_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL);
                """,
                (
                    transaction.transaction_date.isoformat(),
                    transaction.transaction_type,
                    transaction.amount,
                    transaction.category_id,
                    transaction.description,
                    1 if transaction.is_reward else 0,
                    1 if transaction.is_complete else 0,
                    transaction.account_id,
                    transaction.idempotency_hash,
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
                    transaction.account_id,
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
        return Account(
            id=int(row["id"]),
            name=str(row["name"]),
            account_type=str(row["account_type"]),
            initial_balance=int(row["initial_balance"]),
            current_balance=int(row["current_balance"]),
            is_active=bool(row["is_active"]),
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
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO accounts (
                    name, account_type, initial_balance, current_balance,
                    is_active, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    account.name.strip(),
                    account.account_type,
                    account.initial_balance,
                    account.initial_balance,
                    1 if account.is_active else 0,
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
        initial_balance: int,
        is_active: bool,
    ) -> Account:
        now_iso = _utc_now_iso()
        with self._cm.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE accounts
                SET name = ?, account_type = ?, initial_balance = ?, is_active = ?, updated_at = ?
                WHERE id = ?;
                """,
                (name.strip(), account_type, int(initial_balance), 1 if is_active else 0, now_iso, account_id),
            )
            if cursor.rowcount == 0:
                raise LookupError(f"Akun ID {account_id} tidak ditemukan.")
            return self._recalculate_in_conn(conn, account_id)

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
        return {
            "transactions": tx_cnt,
            "incomes": inc_cnt,
            "transfers": tr_cnt,
            "reconciliations": rec_cnt,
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
                + COALESCE((
                    SELECT SUM(discrepancy_amount) FROM balance_reconciliations
                    WHERE account_id = a.id
                ), 0) AS computed_balance
            FROM accounts a
            WHERE a.id = ?;
            """,
            (account_id,),
        ).fetchone()
        if calc_row is None:
            raise LookupError(f"Akun ID {account_id} tidak ditemukan.")
        computed = int(calc_row["computed_balance"])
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
            amount=int(row["amount"]),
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
                    income.amount,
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
            amount=int(row["amount"]),
            fee_amount=int(row["fee_amount"]),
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
                    transfer.amount,
                    transfer.fee_amount,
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
            system_balance=int(row["system_balance"]),
            actual_balance=int(row["actual_balance"]),
            discrepancy_amount=int(row["discrepancy_amount"]),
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
                    reconciliation.system_balance,
                    reconciliation.actual_balance,
                    reconciliation.discrepancy_amount,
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
