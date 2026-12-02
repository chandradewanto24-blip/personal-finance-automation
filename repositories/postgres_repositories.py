"""Adapter repository PostgreSQL / Supabase untuk Personal Auto-Finance (Phase 2).

Desain Lazy-Driver:
- Driver `psycopg` (v3) atau `psycopg2` (v2) hanya di-import saat koneksi
  PostgreSQL benar-benar digunakan melalui `DATABASE_URL`.
- Penggunaan lokal SQLite tetap berjalan 100% tanpa perlu menginstal driver Postgres.
- Seluruh kelas di modul ini mengimplementasikan kontrak `repositories/interfaces.py`.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any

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


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _as_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


class PostgresConnectionManager:
    """Manajer koneksi PostgreSQL / Supabase berbasis `DATABASE_URL` dengan lazy driver import."""

    def __init__(self, database_url: str) -> None:
        if not database_url or not database_url.lower().startswith(("postgres://", "postgresql://")):
            raise ValueError(
                "DATABASE_URL harus menggunakan skema 'postgresql://' atau 'postgres://'."
            )
        self.database_url = database_url

    @staticmethod
    def _load_driver() -> tuple[str, Any]:
        try:
            import psycopg  # type: ignore[import-not-found]
            from psycopg.rows import dict_row  # type: ignore[import-not-found]

            return "psycopg3", (psycopg, dict_row)
        except ImportError:
            pass
        try:
            import psycopg2  # type: ignore[import-not-found]
            from psycopg2.extras import RealDictCursor  # type: ignore[import-not-found]

            return "psycopg2", (psycopg2, RealDictCursor)
        except ImportError as exc:
            raise RuntimeError(
                "Driver PostgreSQL belum terpasang. Instal 'psycopg[binary]' atau 'psycopg2-binary' "
                "untuk mengaktifkan backend DATABASE_URL PostgreSQL / Supabase."
            ) from exc

    @contextmanager
    def cursor(self) -> Iterator[Any]:
        driver_kind, driver_bundle = self._load_driver()
        if driver_kind == "psycopg3":
            psycopg, dict_row = driver_bundle
            conn = psycopg.connect(self.database_url, row_factory=dict_row)
            try:
                with conn.cursor() as cur:
                    yield cur
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
        else:
            psycopg2, RealDictCursor = driver_bundle
            conn = psycopg2.connect(self.database_url)
            try:
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    yield cur
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()


class PostgresBudgetPeriodRepository(BudgetPeriodRepository):
    """Implementasi PostgreSQL / Supabase untuk `budget_periods`."""

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_model(row: dict[str, Any]) -> BudgetPeriod:
        raw_cap = row.get("max_daily_rollover_cap")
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
            period_closed=bool(row.get("period_closed", False)),
            closed_at=_as_dt(row.get("closed_at")),
            rollover_release_percentage=int(row.get("rollover_release_percentage", 100)),
            max_daily_rollover_cap=int(raw_cap) if raw_cap is not None else None,
            protected_savings_buffer=int(row.get("protected_savings_buffer", 0)),
            reward_disbursed_at=_as_dt(row.get("reward_disbursed_at")),
            created_at=_as_dt(row.get("created_at")),
            updated_at=_as_dt(row.get("updated_at")),
        )

    def get_by_year_month(self, year: int, month: int) -> BudgetPeriod | None:
        with self._cm.cursor() as cur:
            cur.execute(
                "SELECT * FROM public.budget_periods WHERE year = %s AND month = %s;",
                (year, month),
            )
            row = cur.fetchone()
        return self._row_to_model(row) if row else None

    def list_all(self) -> list[BudgetPeriod]:
        with self._cm.cursor() as cur:
            cur.execute("SELECT * FROM public.budget_periods ORDER BY year DESC, month DESC;")
            rows = cur.fetchall()
        return [self._row_to_model(r) for r in rows]

    def upsert(self, period: BudgetPeriod) -> BudgetPeriod:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.budget_periods (
                    year, month, monthly_budget, default_daily_budget,
                    savings_percentage, reward_percentage,
                    next_month_buffer_percentage, maximum_reward,
                    period_closed, closed_at,
                    rollover_release_percentage, max_daily_rollover_cap,
                    protected_savings_buffer, reward_disbursed_at,
                    created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (user_id, year, month) DO UPDATE SET
                    monthly_budget = EXCLUDED.monthly_budget,
                    default_daily_budget = EXCLUDED.default_daily_budget,
                    savings_percentage = EXCLUDED.savings_percentage,
                    reward_percentage = EXCLUDED.reward_percentage,
                    next_month_buffer_percentage = EXCLUDED.next_month_buffer_percentage,
                    maximum_reward = EXCLUDED.maximum_reward,
                    rollover_release_percentage = EXCLUDED.rollover_release_percentage,
                    max_daily_rollover_cap = EXCLUDED.max_daily_rollover_cap,
                    protected_savings_buffer = EXCLUDED.protected_savings_buffer,
                    updated_at = EXCLUDED.updated_at
                RETURNING *;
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
                    period.period_closed,
                    period.closed_at,
                    period.rollover_release_percentage,
                    period.max_daily_rollover_cap,
                    period.protected_savings_buffer,
                    period.reward_disbursed_at,
                    now,
                    now,
                ),
            )
            row = cur.fetchone()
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
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.budget_periods
                SET period_closed = %s, closed_at = %s, updated_at = %s
                WHERE year = %s AND month = %s
                RETURNING *;
                """,
                (period_closed, closed_at, _utc_now(), year, month),
            )
            row = cur.fetchone()
        if row is None:
            raise LookupError(f"Periode budget {year}-{month:02d} tidak ditemukan.")
        return self._row_to_model(row)

    def set_reward_disbursed(
        self,
        year: int,
        month: int,
        *,
        disbursed_at: datetime | None,
    ) -> BudgetPeriod:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.budget_periods
                SET reward_disbursed_at = %s, updated_at = %s
                WHERE year = %s AND month = %s
                RETURNING *;
                """,
                (disbursed_at, _utc_now(), year, month),
            )
            row = cur.fetchone()
        if row is None:
            raise LookupError(f"Periode budget {year}-{month:02d} tidak ditemukan.")
        return self._row_to_model(row)

    def delete(self, year: int, month: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute(
                "DELETE FROM public.budget_periods WHERE year = %s AND month = %s;",
                (year, month),
            )
            return cur.rowcount > 0


class PostgresCategoryRepository(CategoryRepository):
    """Implementasi PostgreSQL / Supabase untuk `categories`."""

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_model(row: dict[str, Any]) -> Category:
        return Category(
            id=int(row["id"]),
            name=str(row["name"]),
            transaction_type=str(row["transaction_type"]),
            is_active=bool(row["is_active"]),
            created_at=_as_dt(row.get("created_at")),
            updated_at=_as_dt(row.get("updated_at")),
        )

    def list_all(self, *, active_only: bool = True) -> list[Category]:
        sql = "SELECT * FROM public.categories"
        if active_only:
            sql += " WHERE is_active = TRUE"
        sql += " ORDER BY name ASC;"
        with self._cm.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
        return [self._row_to_model(r) for r in rows]

    def get_by_id(self, category_id: int) -> Category | None:
        with self._cm.cursor() as cur:
            cur.execute("SELECT * FROM public.categories WHERE id = %s;", (category_id,))
            row = cur.fetchone()
        return self._row_to_model(row) if row else None

    def get_by_name(self, name: str) -> Category | None:
        with self._cm.cursor() as cur:
            cur.execute(
                "SELECT * FROM public.categories WHERE LOWER(name) = LOWER(%s);",
                (name.strip(),),
            )
            row = cur.fetchone()
        return self._row_to_model(row) if row else None

    def create(self, name: str, transaction_type: str = "expense") -> Category:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.categories (name, transaction_type, is_active, created_at, updated_at)
                VALUES (%s, %s, TRUE, %s, %s)
                RETURNING *;
                """,
                (name.strip(), transaction_type, now, now),
            )
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def update(self, category_id: int, *, name: str, is_active: bool) -> Category:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.categories
                SET name = %s, is_active = %s, updated_at = %s
                WHERE id = %s
                RETURNING *;
                """,
                (name.strip(), is_active, _utc_now(), category_id),
            )
            row = cur.fetchone()
        if row is None:
            raise LookupError(f"Kategori ID {category_id} tidak ditemukan.")
        return self._row_to_model(row)

    def count_usage(self, category_id: int) -> int:
        with self._cm.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM public.transactions WHERE category_id = %s;",
                (category_id,),
            )
            row = cur.fetchone()
        return int(row["cnt"]) if row else 0

    def delete(self, category_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.categories WHERE id = %s;", (category_id,))
            return cur.rowcount > 0


class PostgresTransactionRepository(TransactionRepository):
    """Implementasi PostgreSQL / Supabase untuk `transactions`."""

    _BASE_SELECT = """
        SELECT t.*, c.name AS category_name, a.name AS account_name
        FROM public.transactions t
        LEFT JOIN public.categories c ON c.id = t.category_id
        LEFT JOIN public.accounts a ON a.id = t.account_id
    """

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_model(row: dict[str, Any]) -> Transaction:
        return Transaction(
            id=int(row["id"]),
            transaction_date=_as_date(row["transaction_date"]),
            transaction_type=str(row["transaction_type"]),
            amount=int(row["amount"]),
            category_id=int(row["category_id"]) if row.get("category_id") is not None else None,
            description=str(row["description"]),
            is_reward=bool(row["is_reward"]),
            is_complete=bool(row["is_complete"]),
            created_at=_as_dt(row.get("created_at")),
            updated_at=_as_dt(row.get("updated_at")),
            deleted_at=_as_dt(row.get("deleted_at")),
            category_name=str(row["category_name"]) if row.get("category_name") is not None else None,
            account_id=int(row["account_id"]) if row.get("account_id") is not None else None,
            account_name=str(row["account_name"]) if row.get("account_name") is not None else None,
            idempotency_hash=(
                str(row["idempotency_hash"]) if row.get("idempotency_hash") is not None else None
            ),
        )

    def create(self, transaction: Transaction) -> Transaction:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.transactions (
                    transaction_date, transaction_type, amount, category_id,
                    account_id, description, is_reward, is_complete,
                    idempotency_hash, created_at, updated_at, deleted_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL)
                RETURNING id;
                """,
                (
                    transaction.transaction_date,
                    transaction.transaction_type,
                    transaction.amount,
                    transaction.category_id,
                    transaction.account_id,
                    transaction.description,
                    transaction.is_reward,
                    transaction.is_complete,
                    transaction.idempotency_hash,
                    now,
                    now,
                ),
            )
            new_id = int(cur.fetchone()["id"])
            cur.execute(f"{self._BASE_SELECT} WHERE t.id = %s;", (new_id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def get_by_id(self, transaction_id: int, *, include_deleted: bool = False) -> Transaction | None:
        sql = f"{self._BASE_SELECT} WHERE t.id = %s"
        if not include_deleted:
            sql += " AND t.deleted_at IS NULL"
        sql += ";"
        with self._cm.cursor() as cur:
            cur.execute(sql, (transaction_id,))
            row = cur.fetchone()
        return self._row_to_model(row) if row else None

    def list_by_date_range(
        self,
        start_date: date,
        end_date: date,
        *,
        include_deleted: bool = False,
    ) -> list[Transaction]:
        sql = f"{self._BASE_SELECT} WHERE t.transaction_date >= %s AND t.transaction_date <= %s"
        if not include_deleted:
            sql += " AND t.deleted_at IS NULL"
        sql += " ORDER BY t.transaction_date ASC, t.id ASC;"
        with self._cm.cursor() as cur:
            cur.execute(sql, (start_date, end_date))
            rows = cur.fetchall()
        return [self._row_to_model(r) for r in rows]

    def update(self, transaction: Transaction) -> Transaction:
        if transaction.id is None:
            raise ValueError("ID transaksi wajib tersedia untuk pembaruan.")
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.transactions
                SET transaction_date = %s,
                    transaction_type = %s,
                    amount = %s,
                    category_id = %s,
                    account_id = %s,
                    description = %s,
                    is_reward = %s,
                    is_complete = %s,
                    updated_at = %s
                WHERE id = %s AND deleted_at IS NULL;
                """,
                (
                    transaction.transaction_date,
                    transaction.transaction_type,
                    transaction.amount,
                    transaction.category_id,
                    transaction.account_id,
                    transaction.description,
                    transaction.is_reward,
                    transaction.is_complete,
                    _utc_now(),
                    transaction.id,
                ),
            )
            if cur.rowcount == 0:
                raise LookupError(f"Transaksi ID {transaction.id} tidak ditemukan atau sudah dihapus.")
            cur.execute(f"{self._BASE_SELECT} WHERE t.id = %s;", (transaction.id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def soft_delete(self, transaction_id: int) -> bool:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                "UPDATE public.transactions SET deleted_at = %s, updated_at = %s WHERE id = %s AND deleted_at IS NULL;",
                (now, now, transaction_id),
            )
            return bool(cur.rowcount > 0)

    def restore(self, transaction_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute(
                "UPDATE public.transactions SET deleted_at = NULL, updated_at = %s WHERE id = %s AND deleted_at IS NOT NULL;",
                (_utc_now(), transaction_id),
            )
            return bool(cur.rowcount > 0)

    def exists_by_idempotency_hash(self, idempotency_hash: str) -> bool:
        with self._cm.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM public.transactions WHERE idempotency_hash = %s AND deleted_at IS NULL LIMIT 1;",
                (idempotency_hash,),
            )
            return cur.fetchone() is not None


class PostgresSettingsRepository(SettingsRepository):
    """Implementasi PostgreSQL / Supabase untuk `application_settings`."""

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_model(row: dict[str, Any]) -> ApplicationSetting:
        return ApplicationSetting(
            key=str(row["key"]),
            value=str(row["value"]),
            description=str(row["description"]),
            updated_at=_as_dt(row.get("updated_at")),
        )

    def get(self, key: str) -> ApplicationSetting | None:
        with self._cm.cursor() as cur:
            cur.execute("SELECT * FROM public.application_settings WHERE key = %s;", (key,))
            row = cur.fetchone()
        return self._row_to_model(row) if row else None

    def list_all(self) -> list[ApplicationSetting]:
        with self._cm.cursor() as cur:
            cur.execute("SELECT * FROM public.application_settings ORDER BY key ASC;")
            rows = cur.fetchall()
        return [self._row_to_model(r) for r in rows]

    def upsert(self, key: str, value: str, description: str = "") -> ApplicationSetting:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.application_settings (key, value, description, updated_at)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (user_id, key) DO UPDATE SET
                    value = EXCLUDED.value,
                    description = CASE
                        WHEN EXCLUDED.description <> '' THEN EXCLUDED.description
                        ELSE public.application_settings.description
                    END,
                    updated_at = EXCLUDED.updated_at
                RETURNING *;
                """,
                (key, value, description, _utc_now()),
            )
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)


class PostgresAccountRepository(AccountRepository):
    """Implementasi PostgreSQL / Supabase untuk `accounts`."""

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_model(row: dict[str, Any]) -> Account:
        return Account(
            id=int(row["id"]),
            name=str(row["name"]),
            account_type=str(row["account_type"]),
            initial_balance=int(row["initial_balance"]),
            current_balance=int(row["current_balance"]),
            is_active=bool(row["is_active"]),
            created_at=_as_dt(row.get("created_at")),
            updated_at=_as_dt(row.get("updated_at")),
        )

    def list_all(self, *, active_only: bool = True) -> list[Account]:
        sql = "SELECT * FROM public.accounts"
        if active_only:
            sql += " WHERE is_active = TRUE"
        sql += " ORDER BY id ASC;"
        with self._cm.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
        return [self._row_to_model(r) for r in rows]

    def get_by_id(self, account_id: int) -> Account | None:
        with self._cm.cursor() as cur:
            cur.execute("SELECT * FROM public.accounts WHERE id = %s;", (account_id,))
            row = cur.fetchone()
        return self._row_to_model(row) if row else None

    def get_by_name(self, name: str) -> Account | None:
        with self._cm.cursor() as cur:
            cur.execute(
                "SELECT * FROM public.accounts WHERE LOWER(name) = LOWER(%s);",
                (name.strip(),),
            )
            row = cur.fetchone()
        return self._row_to_model(row) if row else None

    def create(self, account: Account) -> Account:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.accounts (
                    name, account_type, initial_balance, current_balance,
                    is_active, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING *;
                """,
                (
                    account.name.strip(),
                    account.account_type,
                    account.initial_balance,
                    account.initial_balance,
                    account.is_active,
                    now,
                    now,
                ),
            )
            row = cur.fetchone()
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
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.accounts
                SET name = %s, account_type = %s, initial_balance = %s, is_active = %s, updated_at = %s
                WHERE id = %s
                RETURNING id;
                """,
                (name.strip(), account_type, int(initial_balance), is_active, _utc_now(), account_id),
            )
            row = cur.fetchone()
        if row is None:
            raise LookupError(f"Akun ID {account_id} tidak ditemukan.")
        return self.recalculate_balance(account_id)

    def count_references(self, account_id: int) -> dict[str, int]:
        with self._cm.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM public.transactions WHERE account_id = %s;", (account_id,))
            tx_cnt = int(cur.fetchone()["cnt"])
            cur.execute("SELECT COUNT(*) AS cnt FROM public.income_entries WHERE account_id = %s;", (account_id,))
            inc_cnt = int(cur.fetchone()["cnt"])
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM public.account_transfers WHERE from_account_id = %s OR to_account_id = %s;",
                (account_id, account_id),
            )
            tr_cnt = int(cur.fetchone()["cnt"])
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM public.balance_reconciliations WHERE account_id = %s;",
                (account_id,),
            )
            rec_cnt = int(cur.fetchone()["cnt"])
        return {
            "transactions": tx_cnt,
            "incomes": inc_cnt,
            "transfers": tr_cnt,
            "reconciliations": rec_cnt,
        }

    def delete(self, account_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.accounts WHERE id = %s;", (account_id,))
            return cur.rowcount > 0

    def set_active(self, account_id: int, *, is_active: bool) -> Account:
        with self._cm.cursor() as cur:
            cur.execute(
                "UPDATE public.accounts SET is_active = %s, updated_at = %s WHERE id = %s RETURNING *;",
                (is_active, _utc_now(), account_id),
            )
            row = cur.fetchone()
        if row is None:
            raise LookupError(f"Akun ID {account_id} tidak ditemukan.")
        return self._row_to_model(row)

    def recalculate_balance(self, account_id: int) -> Account:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.accounts a
                SET current_balance = (
                    a.initial_balance
                    + COALESCE((SELECT SUM(amount) FROM public.income_entries WHERE account_id = a.id AND is_deleted = FALSE), 0)
                    - COALESCE((SELECT SUM(amount) FROM public.transactions WHERE account_id = a.id AND deleted_at IS NULL AND transaction_type = 'expense'), 0)
                    - COALESCE((SELECT SUM(amount) FROM public.account_transfers WHERE from_account_id = a.id), 0)
                    + COALESCE((SELECT SUM(amount) FROM public.account_transfers WHERE to_account_id = a.id), 0)
                    + COALESCE((SELECT SUM(discrepancy_amount) FROM public.balance_reconciliations WHERE account_id = a.id), 0)
                ),
                updated_at = %s
                WHERE a.id = %s
                RETURNING *;
                """,
                (_utc_now(), account_id),
            )
            row = cur.fetchone()
        if row is None:
            raise LookupError(f"Akun ID {account_id} tidak ditemukan.")
        return self._row_to_model(row)

    def recalculate_all_balances(self) -> list[Account]:
        accounts = self.list_all(active_only=False)
        return [self.recalculate_balance(int(a.id)) for a in accounts if a.id is not None]


class PostgresIncomeRepository(IncomeRepository):
    """Implementasi PostgreSQL / Supabase untuk `income_entries`."""

    _BASE_SELECT = """
        SELECT i.*, a.name AS account_name
        FROM public.income_entries i
        LEFT JOIN public.accounts a ON a.id = i.account_id
    """

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_model(row: dict[str, Any]) -> IncomeEntry:
        return IncomeEntry(
            id=int(row["id"]),
            period_id=int(row["period_id"]) if row.get("period_id") is not None else None,
            account_id=int(row["account_id"]),
            entry_date=_as_date(row["date"]),
            amount=int(row["amount"]),
            source=str(row["source"]),
            notes=str(row["notes"]),
            is_deleted=bool(row["is_deleted"]),
            created_at=_as_dt(row.get("created_at")),
            account_name=str(row["account_name"]) if row.get("account_name") is not None else None,
            idempotency_hash=(
                str(row["idempotency_hash"]) if row.get("idempotency_hash") is not None else None
            ),
        )

    def create(self, income: IncomeEntry) -> IncomeEntry:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.income_entries (
                    period_id, account_id, date, amount, source,
                    notes, is_deleted, idempotency_hash, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, FALSE, %s, %s)
                RETURNING id;
                """,
                (
                    income.period_id,
                    income.account_id,
                    income.entry_date,
                    income.amount,
                    income.source,
                    income.notes,
                    income.idempotency_hash,
                    _utc_now(),
                ),
            )
            new_id = int(cur.fetchone()["id"])
            cur.execute(f"{self._BASE_SELECT} WHERE i.id = %s;", (new_id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def get_by_id(self, income_id: int, *, include_deleted: bool = False) -> IncomeEntry | None:
        sql = f"{self._BASE_SELECT} WHERE i.id = %s"
        if not include_deleted:
            sql += " AND i.is_deleted = FALSE"
        sql += ";"
        with self._cm.cursor() as cur:
            cur.execute(sql, (income_id,))
            row = cur.fetchone()
        return self._row_to_model(row) if row else None

    def list_by_date_range(
        self,
        start_date: date,
        end_date: date,
        *,
        include_deleted: bool = False,
    ) -> list[IncomeEntry]:
        sql = f"{self._BASE_SELECT} WHERE i.date >= %s AND i.date <= %s"
        if not include_deleted:
            sql += " AND i.is_deleted = FALSE"
        sql += " ORDER BY i.date ASC, i.id ASC;"
        with self._cm.cursor() as cur:
            cur.execute(sql, (start_date, end_date))
            rows = cur.fetchall()
        return [self._row_to_model(r) for r in rows]

    def soft_delete(self, income_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute(
                "UPDATE public.income_entries SET is_deleted = TRUE WHERE id = %s AND is_deleted = FALSE;",
                (income_id,),
            )
            return bool(cur.rowcount > 0)

    def restore(self, income_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute(
                "UPDATE public.income_entries SET is_deleted = FALSE WHERE id = %s AND is_deleted = TRUE;",
                (income_id,),
            )
            return bool(cur.rowcount > 0)

    def exists_by_idempotency_hash(self, idempotency_hash: str) -> bool:
        with self._cm.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM public.income_entries WHERE idempotency_hash = %s AND is_deleted = FALSE LIMIT 1;",
                (idempotency_hash,),
            )
            return cur.fetchone() is not None


class PostgresTransferRepository(TransferRepository):
    """Implementasi PostgreSQL / Supabase untuk `account_transfers`."""

    _BASE_SELECT = """
        SELECT tr.*, fa.name AS from_account_name, ta.name AS to_account_name
        FROM public.account_transfers tr
        LEFT JOIN public.accounts fa ON fa.id = tr.from_account_id
        LEFT JOIN public.accounts ta ON ta.id = tr.to_account_id
    """

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_model(row: dict[str, Any]) -> AccountTransfer:
        return AccountTransfer(
            id=int(row["id"]),
            from_account_id=int(row["from_account_id"]),
            to_account_id=int(row["to_account_id"]),
            transfer_date=_as_date(row["date"]),
            amount=int(row["amount"]),
            fee_amount=int(row["fee_amount"]),
            notes=str(row["notes"]),
            fee_transaction_id=(
                int(row["fee_transaction_id"]) if row.get("fee_transaction_id") is not None else None
            ),
            created_at=_as_dt(row.get("created_at")),
            from_account_name=(
                str(row["from_account_name"]) if row.get("from_account_name") is not None else None
            ),
            to_account_name=(
                str(row["to_account_name"]) if row.get("to_account_name") is not None else None
            ),
        )

    def create(self, transfer: AccountTransfer) -> AccountTransfer:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.account_transfers (
                    from_account_id, to_account_id, date, amount,
                    fee_amount, fee_transaction_id, notes, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id;
                """,
                (
                    transfer.from_account_id,
                    transfer.to_account_id,
                    transfer.transfer_date,
                    transfer.amount,
                    transfer.fee_amount,
                    transfer.fee_transaction_id,
                    transfer.notes,
                    _utc_now(),
                ),
            )
            new_id = int(cur.fetchone()["id"])
            cur.execute(f"{self._BASE_SELECT} WHERE tr.id = %s;", (new_id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def list_all(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[AccountTransfer]:
        clauses: list[str] = []
        params: list[Any] = []
        if start_date is not None:
            clauses.append("tr.date >= %s")
            params.append(start_date)
        if end_date is not None:
            clauses.append("tr.date <= %s")
            params.append(end_date)
        sql = self._BASE_SELECT
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY tr.date DESC, tr.id DESC;"
        with self._cm.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
        return [self._row_to_model(r) for r in rows]


class PostgresReconciliationRepository(ReconciliationRepository):
    """Implementasi PostgreSQL / Supabase untuk `balance_reconciliations`."""

    _BASE_SELECT = """
        SELECT r.*, a.name AS account_name
        FROM public.balance_reconciliations r
        LEFT JOIN public.accounts a ON a.id = r.account_id
    """

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_model(row: dict[str, Any]) -> BalanceReconciliation:
        return BalanceReconciliation(
            id=int(row["id"]),
            account_id=int(row["account_id"]),
            reconciliation_date=_as_date(row["date"]),
            system_balance=int(row["system_balance"]),
            actual_balance=int(row["actual_balance"]),
            discrepancy_amount=int(row["discrepancy_amount"]),
            notes=str(row["notes"]),
            created_at=_as_dt(row.get("created_at")),
            account_name=str(row["account_name"]) if row.get("account_name") is not None else None,
        )

    def create(self, reconciliation: BalanceReconciliation) -> BalanceReconciliation:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.balance_reconciliations (
                    account_id, date, system_balance, actual_balance,
                    discrepancy_amount, notes, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id;
                """,
                (
                    reconciliation.account_id,
                    reconciliation.reconciliation_date,
                    reconciliation.system_balance,
                    reconciliation.actual_balance,
                    reconciliation.discrepancy_amount,
                    reconciliation.notes,
                    _utc_now(),
                ),
            )
            new_id = int(cur.fetchone()["id"])
            cur.execute(f"{self._BASE_SELECT} WHERE r.id = %s;", (new_id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def list_all(self, *, account_id: int | None = None) -> list[BalanceReconciliation]:
        sql = self._BASE_SELECT
        params: tuple[Any, ...] = ()
        if account_id is not None:
            sql += " WHERE r.account_id = %s"
            params = (account_id,)
        sql += " ORDER BY r.date DESC, r.id DESC;"
        with self._cm.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
        return [self._row_to_model(r) for r in rows]
