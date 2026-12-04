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
    BudgetAllocation,
    BudgetFundingSource,
    BudgetPeriod,
    Category,
    FinancialGoal,
    IncomeEntry,
    MoneyAmount,
    NetWorthSnapshot,
    ReimbursementEntry,
    Transaction,
    WealthAsset,
    WealthLiability,
)
from repositories.interfaces import (
    AccountRepository,
    BudgetPeriodRepository,
    BudgetPlannerRepository,
    CategoryRepository,
    IncomeRepository,
    ReconciliationRepository,
    ReimbursementRepository,
    SettingsRepository,
    TransactionRepository,
    TransferRepository,
    WealthRepository,
)
from utils.formatting import to_money_number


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
            monthly_budget=to_money_number(row["monthly_budget"]),
            default_daily_budget=to_money_number(row["default_daily_budget"]),
            savings_percentage=int(row["savings_percentage"]),
            reward_percentage=int(row["reward_percentage"]),
            next_month_buffer_percentage=int(row["next_month_buffer_percentage"]),
            maximum_reward=to_money_number(row["maximum_reward"]),
            period_closed=bool(row.get("period_closed", False)),
            closed_at=_as_dt(row.get("closed_at")),
            rollover_release_percentage=int(row.get("rollover_release_percentage", 100)),
            max_daily_rollover_cap=to_money_number(raw_cap) if raw_cap is not None else None,
            protected_savings_buffer=to_money_number(row.get("protected_savings_buffer", 0)),
            reward_disbursed_at=_as_dt(row.get("reward_disbursed_at")),
            funding_mode=(
                str(row["funding_mode"])
                if row.get("funding_mode") in ("manual", "accounts")
                else "manual"
            ),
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
        clean_mode = period.funding_mode if period.funding_mode in ("manual", "accounts") else "manual"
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
                    funding_mode,
                    created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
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
                    funding_mode = EXCLUDED.funding_mode,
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
                    clean_mode,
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
            amount=to_money_number(row["amount"]),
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
                    to_money_number(transaction.amount),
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
                    to_money_number(transaction.amount),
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
            initial_balance=to_money_number(row["initial_balance"]),
            current_balance=to_money_number(row["current_balance"]),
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
        init_bal = to_money_number(account.initial_balance)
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
                    init_bal,
                    init_bal,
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
        initial_balance: MoneyAmount,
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
                (name.strip(), account_type, to_money_number(initial_balance), is_active, _utc_now(), account_id),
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
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM public.reimbursements WHERE deleted_at IS NULL AND (account_id = %s OR settlement_account_id = %s);",
                (account_id, account_id),
            )
            reimb_cnt = int(cur.fetchone()["cnt"])
        return {
            "transactions": tx_cnt,
            "incomes": inc_cnt,
            "transfers": tr_cnt,
            "reconciliations": rec_cnt,
            "reimbursements": reimb_cnt,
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
                SET current_balance = ROUND((
                    a.initial_balance
                    + COALESCE((SELECT SUM(amount) FROM public.income_entries WHERE account_id = a.id AND is_deleted = FALSE), 0)
                    - COALESCE((SELECT SUM(amount) FROM public.transactions WHERE account_id = a.id AND deleted_at IS NULL AND transaction_type = 'expense'), 0)
                    - COALESCE((SELECT SUM(amount) FROM public.account_transfers WHERE from_account_id = a.id), 0)
                    + COALESCE((SELECT SUM(amount) FROM public.account_transfers WHERE to_account_id = a.id), 0)
                    + COALESCE((SELECT SUM(discrepancy_amount) FROM public.balance_reconciliations WHERE account_id = a.id), 0)
                    - COALESCE((SELECT SUM(reimbursable_amount) FROM public.reimbursements WHERE account_id = a.id AND direction = 'receivable' AND deleted_at IS NULL), 0)
                    + COALESCE((SELECT SUM(reimbursable_amount) FROM public.reimbursements WHERE settlement_account_id = a.id AND direction = 'receivable' AND status = 'settled' AND deleted_at IS NULL), 0)
                    - COALESCE((SELECT SUM(reimbursable_amount) FROM public.reimbursements WHERE settlement_account_id = a.id AND direction = 'payable' AND status = 'settled' AND deleted_at IS NULL), 0)
                )::NUMERIC, 2),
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
            amount=to_money_number(row["amount"]),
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
                    to_money_number(income.amount),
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
            amount=to_money_number(row["amount"]),
            fee_amount=to_money_number(row["fee_amount"]),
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
                    to_money_number(transfer.amount),
                    to_money_number(transfer.fee_amount),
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
            system_balance=to_money_number(row["system_balance"]),
            actual_balance=to_money_number(row["actual_balance"]),
            discrepancy_amount=to_money_number(row["discrepancy_amount"]),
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
                    to_money_number(reconciliation.system_balance),
                    to_money_number(reconciliation.actual_balance),
                    to_money_number(reconciliation.discrepancy_amount),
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


class PostgresBudgetPlannerRepository(BudgetPlannerRepository):
    """Implementasi PostgreSQL untuk `budget_allocations` dan `budget_funding_sources`."""

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_alloc(row: dict[str, Any]) -> BudgetAllocation:
        return BudgetAllocation(
            id=int(row["id"]),
            year=int(row["year"]),
            month=int(row["month"]),
            category_id=int(row["category_id"]),
            percentage=int(row["percentage"]),
            allocated_amount=to_money_number(row["allocated_amount"]),
            category_name=str(row["category_name"]) if row.get("category_name") is not None else None,
            updated_at=_as_dt(row.get("updated_at")),
        )

    @staticmethod
    def _row_to_source(row: dict[str, Any]) -> BudgetFundingSource:
        return BudgetFundingSource(
            id=int(row["id"]),
            year=int(row["year"]),
            month=int(row["month"]),
            account_id=int(row["account_id"]),
            percentage=int(row["percentage"]),
            drawn_amount=to_money_number(row["drawn_amount"]),
            account_name=str(row["account_name"]) if row.get("account_name") is not None else None,
            updated_at=_as_dt(row.get("updated_at")),
        )

    def list_allocations(self, year: int, month: int) -> list[BudgetAllocation]:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT ba.*, c.name AS category_name
                FROM public.budget_allocations ba
                LEFT JOIN public.categories c ON c.id = ba.category_id
                WHERE ba.year = %s AND ba.month = %s
                ORDER BY ba.percentage DESC, c.name ASC;
                """,
                (year, month),
            )
            rows = cur.fetchall()
        return [self._row_to_alloc(r) for r in rows]

    def list_all_allocations(self) -> list[BudgetAllocation]:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT ba.*, c.name AS category_name
                FROM public.budget_allocations ba
                LEFT JOIN public.categories c ON c.id = ba.category_id
                ORDER BY ba.year ASC, ba.month ASC, ba.percentage DESC, c.name ASC;
                """
            )
            rows = cur.fetchall()
        return [self._row_to_alloc(r) for r in rows]

    def replace_allocations(
        self,
        year: int,
        month: int,
        allocations: list[BudgetAllocation],
    ) -> list[BudgetAllocation]:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.budget_allocations WHERE year = %s AND month = %s;", (year, month))
            for item in allocations:
                if item.percentage <= 0 and item.allocated_amount <= 0:
                    continue
                cur.execute(
                    """
                    INSERT INTO public.budget_allocations (year, month, category_id, percentage, allocated_amount, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (user_id, year, month, category_id) DO UPDATE SET
                        percentage = EXCLUDED.percentage,
                        allocated_amount = EXCLUDED.allocated_amount,
                        updated_at = EXCLUDED.updated_at;
                    """,
                    (year, month, int(item.category_id), int(item.percentage), to_money_number(item.allocated_amount), now),
                )
        return self.list_allocations(year, month)

    def list_funding_sources(self, year: int, month: int) -> list[BudgetFundingSource]:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT bf.*, a.name AS account_name
                FROM public.budget_funding_sources bf
                LEFT JOIN public.accounts a ON a.id = bf.account_id
                WHERE bf.year = %s AND bf.month = %s
                ORDER BY a.id ASC;
                """,
                (year, month),
            )
            rows = cur.fetchall()
        return [self._row_to_source(r) for r in rows]

    def list_all_funding_sources(self) -> list[BudgetFundingSource]:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT bf.*, a.name AS account_name
                FROM public.budget_funding_sources bf
                LEFT JOIN public.accounts a ON a.id = bf.account_id
                ORDER BY bf.year ASC, bf.month ASC, a.id ASC;
                """
            )
            rows = cur.fetchall()
        return [self._row_to_source(r) for r in rows]

    def replace_funding_sources(
        self,
        year: int,
        month: int,
        sources: list[BudgetFundingSource],
    ) -> list[BudgetFundingSource]:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.budget_funding_sources WHERE year = %s AND month = %s;", (year, month))
            for item in sources:
                if item.percentage <= 0 and item.drawn_amount <= 0:
                    continue
                cur.execute(
                    """
                    INSERT INTO public.budget_funding_sources (year, month, account_id, percentage, drawn_amount, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (user_id, year, month, account_id) DO UPDATE SET
                        percentage = EXCLUDED.percentage,
                        drawn_amount = EXCLUDED.drawn_amount,
                        updated_at = EXCLUDED.updated_at;
                    """,
                    (year, month, int(item.account_id), int(item.percentage), to_money_number(item.drawn_amount), now),
                )
        return self.list_funding_sources(year, month)


class PostgresReimbursementRepository(ReimbursementRepository):
    """Implementasi PostgreSQL untuk `reimbursements`."""

    _BASE_SELECT = """
        SELECT r.*, c.name AS category_name, a.name AS account_name, sa.name AS settlement_account_name
        FROM public.reimbursements r
        LEFT JOIN public.categories c ON c.id = r.category_id
        LEFT JOIN public.accounts a ON a.id = r.account_id
        LEFT JOIN public.accounts sa ON sa.id = r.settlement_account_id
    """

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_model(row: dict[str, Any]) -> ReimbursementEntry:
        return ReimbursementEntry(
            id=int(row["id"]),
            direction=str(row["direction"]),
            transaction_date=_as_date(row["transaction_date"]),
            counterparty=str(row["counterparty"]),
            description=str(row["description"]),
            category_id=int(row["category_id"]) if row.get("category_id") is not None else None,
            total_amount=to_money_number(row["total_amount"]),
            personal_share=to_money_number(row["personal_share"]),
            reimbursable_amount=to_money_number(row["reimbursable_amount"]),
            split_count=int(row["split_count"]),
            account_id=int(row["account_id"]) if row.get("account_id") is not None else None,
            linked_transaction_id=int(row["linked_transaction_id"]) if row.get("linked_transaction_id") is not None else None,
            status=str(row["status"]),
            settlement_account_id=int(row["settlement_account_id"]) if row.get("settlement_account_id") is not None else None,
            settlement_date=_as_date(row["settlement_date"]) if row.get("settlement_date") is not None else None,
            settled_at=_as_dt(row.get("settled_at")),
            created_at=_as_dt(row.get("created_at")),
            updated_at=_as_dt(row.get("updated_at")),
            deleted_at=_as_dt(row.get("deleted_at")),
            category_name=str(row["category_name"]) if row.get("category_name") is not None else None,
            account_name=str(row["account_name"]) if row.get("account_name") is not None else None,
            settlement_account_name=str(row["settlement_account_name"]) if row.get("settlement_account_name") is not None else None,
        )

    def list_all(self, *, status: str | None = None, direction: str | None = None, include_deleted: bool = False) -> list[ReimbursementEntry]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_deleted:
            clauses.append("r.deleted_at IS NULL")
        if status in ("open", "settled"):
            clauses.append("r.status = %s")
            params.append(status)
        if direction in ("receivable", "payable"):
            clauses.append("r.direction = %s")
            params.append(direction)
        sql = self._BASE_SELECT + (" WHERE " + " AND ".join(clauses) if clauses else "")
        sql += " ORDER BY CASE WHEN r.status = 'open' THEN 0 ELSE 1 END ASC, r.transaction_date DESC, r.id DESC;"
        with self._cm.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
        return [self._row_to_model(r) for r in rows]

    def get_by_id(self, reimb_id: int, *, include_deleted: bool = False) -> ReimbursementEntry | None:
        sql = f"{self._BASE_SELECT} WHERE r.id = %s" + ("" if include_deleted else " AND r.deleted_at IS NULL") + ";"
        with self._cm.cursor() as cur:
            cur.execute(sql, (reimb_id,))
            row = cur.fetchone()
        return self._row_to_model(row) if row else None

    def create(self, entry: ReimbursementEntry) -> ReimbursementEntry:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.reimbursements (
                    direction, transaction_date, counterparty, description, category_id,
                    total_amount, personal_share, reimbursable_amount, split_count,
                    account_id, linked_transaction_id, status,
                    settlement_account_id, settlement_date, settled_at, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id;
                """,
                (
                    entry.direction, entry.transaction_date, entry.counterparty, entry.description, entry.category_id,
                    to_money_number(entry.total_amount), to_money_number(entry.personal_share), to_money_number(entry.reimbursable_amount), int(entry.split_count),
                    entry.account_id, entry.linked_transaction_id, entry.status,
                    entry.settlement_account_id, entry.settlement_date, entry.settled_at, now, now,
                ),
            )
            new_id = int(cur.fetchone()["id"])
            cur.execute(f"{self._BASE_SELECT} WHERE r.id = %s;", (new_id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def update(self, entry: ReimbursementEntry) -> ReimbursementEntry:
        if entry.id is None:
            raise ValueError("ID talangan wajib tersedia.")
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.reimbursements
                SET direction = %s, transaction_date = %s, counterparty = %s, description = %s,
                    category_id = %s, total_amount = %s, personal_share = %s, reimbursable_amount = %s,
                    split_count = %s, account_id = %s, linked_transaction_id = %s, updated_at = %s
                WHERE id = %s AND deleted_at IS NULL
                RETURNING id;
                """,
                (
                    entry.direction, entry.transaction_date, entry.counterparty, entry.description,
                    entry.category_id, to_money_number(entry.total_amount), to_money_number(entry.personal_share), to_money_number(entry.reimbursable_amount),
                    int(entry.split_count), entry.account_id, entry.linked_transaction_id, _utc_now(), entry.id,
                ),
            )
            if cur.fetchone() is None:
                raise LookupError(f"Catatan talangan ID {entry.id} tidak ditemukan.")
            cur.execute(f"{self._BASE_SELECT} WHERE r.id = %s;", (entry.id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def mark_settled(self, reimb_id: int, *, settlement_account_id: int, settlement_date: date, settled_at: datetime) -> ReimbursementEntry:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.reimbursements
                SET status = 'settled', settlement_account_id = %s, settlement_date = %s, settled_at = %s, updated_at = %s
                WHERE id = %s AND deleted_at IS NULL
                RETURNING id;
                """,
                (settlement_account_id, settlement_date, settled_at, _utc_now(), reimb_id),
            )
            if cur.fetchone() is None:
                raise LookupError(f"Catatan talangan ID {reimb_id} tidak ditemukan.")
            cur.execute(f"{self._BASE_SELECT} WHERE r.id = %s;", (reimb_id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def mark_open(self, reimb_id: int) -> ReimbursementEntry:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.reimbursements
                SET status = 'open', settlement_account_id = NULL, settlement_date = NULL, settled_at = NULL, updated_at = %s
                WHERE id = %s AND deleted_at IS NULL
                RETURNING id;
                """,
                (_utc_now(), reimb_id),
            )
            if cur.fetchone() is None:
                raise LookupError(f"Catatan talangan ID {reimb_id} tidak ditemukan.")
            cur.execute(f"{self._BASE_SELECT} WHERE r.id = %s;", (reimb_id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def soft_delete(self, reimb_id: int) -> bool:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                "UPDATE public.reimbursements SET deleted_at = %s, updated_at = %s WHERE id = %s AND deleted_at IS NULL;",
                (now, now, reimb_id),
            )
            return bool(cur.rowcount > 0)


class PostgresWealthRepository(WealthRepository):
    """Implementasi PostgreSQL untuk `wealth_assets`, `wealth_liabilities`, `net_worth_snapshots`, dan `financial_goals`."""

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_asset(row: dict[str, Any]) -> WealthAsset:
        return WealthAsset(
            id=int(row["id"]), asset_group=str(row["asset_group"]), category=str(row["category"]),
            name=str(row["name"]), current_value=to_money_number(row["current_value"]), acquisition_value=to_money_number(row["acquisition_value"]),
            updated_date=_as_date(row["updated_date"]), notes=str(row["notes"]),
            created_at=_as_dt(row.get("created_at")), updated_at=_as_dt(row.get("updated_at")),
        )

    @staticmethod
    def _row_to_liability(row: dict[str, Any]) -> WealthLiability:
        return WealthLiability(
            id=int(row["id"]), liability_group=str(row["liability_group"]), category=str(row["category"]),
            name=str(row["name"]), remaining_amount=to_money_number(row["remaining_amount"]), monthly_installment=to_money_number(row["monthly_installment"]),
            due_date=_as_date(row["due_date"]) if row.get("due_date") is not None else None, notes=str(row["notes"]),
            created_at=_as_dt(row.get("created_at")), updated_at=_as_dt(row.get("updated_at")),
        )

    @staticmethod
    def _row_to_snapshot(row: dict[str, Any]) -> NetWorthSnapshot:
        return NetWorthSnapshot(
            id=int(row["id"]), year=int(row["year"]), month=int(row["month"]), snapshot_date=_as_date(row["snapshot_date"]),
            cash_assets=to_money_number(row["cash_assets"]), investment_assets=to_money_number(row["investment_assets"]), fixed_assets=to_money_number(row["fixed_assets"]),
            total_assets=to_money_number(row["total_assets"]), short_term_liabilities=to_money_number(row["short_term_liabilities"]),
            long_term_liabilities=to_money_number(row["long_term_liabilities"]), total_liabilities=to_money_number(row["total_liabilities"]),
            net_worth=to_money_number(row["net_worth"]), notes=str(row["notes"]),
            created_at=_as_dt(row.get("created_at")), updated_at=_as_dt(row.get("updated_at")),
        )

    @staticmethod
    def _row_to_goal(row: dict[str, Any]) -> FinancialGoal:
        return FinancialGoal(
            id=int(row["id"]),
            name=str(row["name"]),
            category=str(row["category"]),
            target_amount=to_money_number(row["target_amount"]),
            current_amount=to_money_number(row["current_amount"]),
            monthly_contribution=to_money_number(row["monthly_contribution"]),
            target_date=_as_date(row["target_date"]) if row.get("target_date") is not None else None,
            notes=str(row["notes"]),
            created_at=_as_dt(row.get("created_at")),
            updated_at=_as_dt(row.get("updated_at")),
        )

    def list_assets(self, *, asset_group: str | None = None) -> list[WealthAsset]:
        sql = "SELECT * FROM public.wealth_assets"
        params: tuple[Any, ...] = ()
        if asset_group in ("investment", "fixed"):
            sql += " WHERE asset_group = %s"
            params = (asset_group,)
        sql += " ORDER BY asset_group ASC, current_value DESC, id ASC;"
        with self._cm.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
        return [self._row_to_asset(r) for r in rows]

    def get_asset(self, asset_id: int) -> WealthAsset | None:
        with self._cm.cursor() as cur:
            cur.execute("SELECT * FROM public.wealth_assets WHERE id = %s;", (asset_id,))
            row = cur.fetchone()
        return self._row_to_asset(row) if row else None

    def create_asset(self, asset: WealthAsset) -> WealthAsset:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.wealth_assets (asset_group, category, name, current_value, acquisition_value, updated_date, notes, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *;
                """,
                (asset.asset_group, asset.category, asset.name, to_money_number(asset.current_value), to_money_number(asset.acquisition_value), asset.updated_date or date.today(), asset.notes, now, now),
            )
            row = cur.fetchone()
        assert row is not None
        return self._row_to_asset(row)

    def update_asset(self, asset: WealthAsset) -> WealthAsset:
        if asset.id is None:
            raise ValueError("ID aset wajib tersedia.")
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.wealth_assets
                SET asset_group = %s, category = %s, name = %s, current_value = %s, acquisition_value = %s, updated_date = %s, notes = %s, updated_at = %s
                WHERE id = %s RETURNING *;
                """,
                (asset.asset_group, asset.category, asset.name, to_money_number(asset.current_value), to_money_number(asset.acquisition_value), asset.updated_date or date.today(), asset.notes, _utc_now(), asset.id),
            )
            row = cur.fetchone()
        if row is None:
            raise LookupError(f"Aset ID {asset.id} tidak ditemukan.")
        return self._row_to_asset(row)

    def delete_asset(self, asset_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.wealth_assets WHERE id = %s;", (asset_id,))
            return bool(cur.rowcount > 0)

    def list_liabilities(self, *, liability_group: str | None = None) -> list[WealthLiability]:
        sql = "SELECT * FROM public.wealth_liabilities"
        params: tuple[Any, ...] = ()
        if liability_group in ("short_term", "long_term"):
            sql += " WHERE liability_group = %s"
            params = (liability_group,)
        sql += " ORDER BY liability_group ASC, remaining_amount DESC, id ASC;"
        with self._cm.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
        return [self._row_to_liability(r) for r in rows]

    def get_liability(self, liability_id: int) -> WealthLiability | None:
        with self._cm.cursor() as cur:
            cur.execute("SELECT * FROM public.wealth_liabilities WHERE id = %s;", (liability_id,))
            row = cur.fetchone()
        return self._row_to_liability(row) if row else None

    def create_liability(self, liability: WealthLiability) -> WealthLiability:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.wealth_liabilities (liability_group, category, name, remaining_amount, monthly_installment, due_date, notes, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *;
                """,
                (liability.liability_group, liability.category, liability.name, to_money_number(liability.remaining_amount), to_money_number(liability.monthly_installment), liability.due_date, liability.notes, now, now),
            )
            row = cur.fetchone()
        assert row is not None
        return self._row_to_liability(row)

    def update_liability(self, liability: WealthLiability) -> WealthLiability:
        if liability.id is None:
            raise ValueError("ID utang wajib tersedia.")
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.wealth_liabilities
                SET liability_group = %s, category = %s, name = %s, remaining_amount = %s, monthly_installment = %s, due_date = %s, notes = %s, updated_at = %s
                WHERE id = %s RETURNING *;
                """,
                (liability.liability_group, liability.category, liability.name, to_money_number(liability.remaining_amount), to_money_number(liability.monthly_installment), liability.due_date, liability.notes, _utc_now(), liability.id),
            )
            row = cur.fetchone()
        if row is None:
            raise LookupError(f"Utang ID {liability.id} tidak ditemukan.")
        return self._row_to_liability(row)

    def delete_liability(self, liability_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.wealth_liabilities WHERE id = %s;", (liability_id,))
            return bool(cur.rowcount > 0)

    def list_snapshots(self) -> list[NetWorthSnapshot]:
        with self._cm.cursor() as cur:
            cur.execute("SELECT * FROM public.net_worth_snapshots ORDER BY year ASC, month ASC;")
            rows = cur.fetchall()
        return [self._row_to_snapshot(r) for r in rows]

    def get_snapshot(self, year: int, month: int) -> NetWorthSnapshot | None:
        with self._cm.cursor() as cur:
            cur.execute("SELECT * FROM public.net_worth_snapshots WHERE year = %s AND month = %s;", (year, month))
            row = cur.fetchone()
        return self._row_to_snapshot(row) if row else None

    def upsert_snapshot(self, snapshot: NetWorthSnapshot) -> NetWorthSnapshot:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.net_worth_snapshots (
                    year, month, snapshot_date, cash_assets, investment_assets, fixed_assets, total_assets,
                    short_term_liabilities, long_term_liabilities, total_liabilities, net_worth, notes, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (user_id, year, month) DO UPDATE SET
                    snapshot_date = EXCLUDED.snapshot_date, cash_assets = EXCLUDED.cash_assets,
                    investment_assets = EXCLUDED.investment_assets, fixed_assets = EXCLUDED.fixed_assets,
                    total_assets = EXCLUDED.total_assets, short_term_liabilities = EXCLUDED.short_term_liabilities,
                    long_term_liabilities = EXCLUDED.long_term_liabilities, total_liabilities = EXCLUDED.total_liabilities,
                    net_worth = EXCLUDED.net_worth, notes = EXCLUDED.notes, updated_at = EXCLUDED.updated_at
                RETURNING *;
                """,
                (
                    snapshot.year, snapshot.month, snapshot.snapshot_date, to_money_number(snapshot.cash_assets),
                    to_money_number(snapshot.investment_assets), to_money_number(snapshot.fixed_assets), to_money_number(snapshot.total_assets),
                    to_money_number(snapshot.short_term_liabilities), to_money_number(snapshot.long_term_liabilities),
                    to_money_number(snapshot.total_liabilities), to_money_number(snapshot.net_worth), snapshot.notes, now, now,
                ),
            )
            row = cur.fetchone()
        assert row is not None
        return self._row_to_snapshot(row)

    def delete_snapshot(self, year: int, month: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.net_worth_snapshots WHERE year = %s AND month = %s;", (year, month))
            return bool(cur.rowcount > 0)

    def list_goals(self) -> list[FinancialGoal]:
        with self._cm.cursor() as cur:
            cur.execute("SELECT * FROM public.financial_goals ORDER BY id ASC;")
            rows = cur.fetchall()
        return [self._row_to_goal(r) for r in rows]

    def get_goal(self, goal_id: int) -> FinancialGoal | None:
        with self._cm.cursor() as cur:
            cur.execute("SELECT * FROM public.financial_goals WHERE id = %s;", (goal_id,))
            row = cur.fetchone()
        return self._row_to_goal(row) if row else None

    def create_goal(self, goal: FinancialGoal) -> FinancialGoal:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.financial_goals (
                    name, category, target_amount, current_amount, monthly_contribution,
                    target_date, notes, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *;
                """,
                (
                    goal.name,
                    goal.category,
                    to_money_number(goal.target_amount),
                    to_money_number(goal.current_amount),
                    to_money_number(goal.monthly_contribution),
                    goal.target_date,
                    goal.notes,
                    now,
                    now,
                ),
            )
            row = cur.fetchone()
        assert row is not None
        return self._row_to_goal(row)

    def update_goal(self, goal: FinancialGoal) -> FinancialGoal:
        if goal.id is None:
            raise ValueError("ID target finansial wajib tersedia.")
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.financial_goals
                SET name = %s, category = %s, target_amount = %s, current_amount = %s,
                    monthly_contribution = %s, target_date = %s, notes = %s, updated_at = %s
                WHERE id = %s RETURNING *;
                """,
                (
                    goal.name,
                    goal.category,
                    to_money_number(goal.target_amount),
                    to_money_number(goal.current_amount),
                    to_money_number(goal.monthly_contribution),
                    goal.target_date,
                    goal.notes,
                    _utc_now(),
                    goal.id,
                ),
            )
            row = cur.fetchone()
        if row is None:
            raise LookupError(f"Target finansial ID {goal.id} tidak ditemukan.")
        return self._row_to_goal(row)

    def delete_goal(self, goal_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.financial_goals WHERE id = %s;", (goal_id,))
            return bool(cur.rowcount > 0)

