"""Adapter repository PostgreSQL / Supabase untuk Personal Auto-Finance (Phase 2).

Desain Lazy-Driver:
- Driver `psycopg` (v3) atau `psycopg2` (v2) hanya di-import saat koneksi
  PostgreSQL benar-benar digunakan melalui `DATABASE_URL`.
- Penggunaan lokal SQLite tetap berjalan 100% tanpa perlu menginstal driver Postgres.
- Seluruh kelas di modul ini mengimplementasikan kontrak `repositories/interfaces.py`.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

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


def _parse_json_list(raw: Any) -> list[Any]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return raw
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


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
        raw_eff = row.get("effective_start_date")
        raw_eff_end = row.get("effective_end_date")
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
            effective_start_date=(
                _as_date(raw_eff) if raw_eff is not None and str(raw_eff).strip() else None
            ),
            effective_end_date=(
                _as_date(raw_eff_end) if raw_eff_end is not None and str(raw_eff_end).strip() else None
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
        clean_cap = (
            to_money_number(period.max_daily_rollover_cap)
            if period.max_daily_rollover_cap is not None
            else None
        )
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
                    funding_mode, effective_start_date, effective_end_date,
                    created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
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
                    effective_start_date = EXCLUDED.effective_start_date,
                    effective_end_date = EXCLUDED.effective_end_date,
                    updated_at = EXCLUDED.updated_at
                RETURNING *;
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
                    period.period_closed,
                    period.closed_at,
                    period.rollover_release_percentage,
                    clean_cap,
                    to_money_number(period.protected_savings_buffer),
                    period.reward_disbursed_at,
                    clean_mode,
                    period.effective_start_date,
                    period.effective_end_date,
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
        raw_scope = str(row.get("budget_scope") or "daily").strip().lower()
        scope = "special" if raw_scope == "special" else "daily"
        return Category(
            id=int(row["id"]),
            name=str(row["name"]),
            transaction_type=str(row["transaction_type"]),
            is_active=bool(row["is_active"]),
            budget_scope=scope,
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

    def create(
        self,
        name: str,
        transaction_type: str = "expense",
        *,
        budget_scope: str = "daily",
    ) -> Category:
        now = _utc_now()
        clean_scope = "special" if str(budget_scope or "").strip().lower() == "special" else "daily"
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.categories (name, transaction_type, budget_scope, is_active, created_at, updated_at)
                VALUES (%s, %s, %s, TRUE, %s, %s)
                RETURNING *;
                """,
                (name.strip(), transaction_type, clean_scope, now, now),
            )
            row = cur.fetchone()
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
        with self._cm.cursor() as cur:
            if budget_scope is not None:
                clean_scope = "special" if str(budget_scope).strip().lower() == "special" else "daily"
                cur.execute(
                    """
                    UPDATE public.categories
                    SET name = %s, is_active = %s, budget_scope = %s, updated_at = %s
                    WHERE id = %s
                    RETURNING *;
                    """,
                    (name.strip(), is_active, clean_scope, _utc_now(), category_id),
                )
            else:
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
                "SELECT COUNT(*) AS cnt FROM public.transactions WHERE category_id = %s AND deleted_at IS NULL;",
                (category_id,),
            )
            row = cur.fetchone()
        return int(row["cnt"]) if row else 0

    def delete(self, category_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute(
                "UPDATE public.transactions SET category_id = NULL WHERE category_id = %s AND deleted_at IS NOT NULL;",
                (category_id,),
            )
            cur.execute(
                "DELETE FROM public.budget_allocations WHERE category_id = %s;",
                (category_id,),
            )
            cur.execute("DELETE FROM public.categories WHERE id = %s;", (category_id,))
            return cur.rowcount > 0


class PostgresLockedPocketRepository(LockedPocketRepository):
    """Implementasi PostgreSQL / Supabase untuk `locked_pockets`."""

    _BASE_SELECT = """
        SELECT
            lp.*,
            a.name AS account_name,
            COALESCE((
                SELECT SUM(t.amount)
                FROM public.transactions t
                WHERE t.locked_pocket_id = lp.id
                  AND t.transaction_type = 'expense'
                  AND t.deleted_at IS NULL
            ), 0) AS spent_amount
        FROM public.locked_pockets lp
        LEFT JOIN public.accounts a ON a.id = lp.account_id
    """

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_model(row: dict[str, Any]) -> LockedPocket:
        allocated = to_money_number(row["allocated_amount"])
        spent = to_money_number(row.get("spent_amount", 0) or 0)
        rem_d = max(Decimal("0.00"), to_money_decimal(allocated) - to_money_decimal(spent))
        return LockedPocket(
            id=int(row["id"]),
            name=str(row["name"]),
            pocket_type=str(row["pocket_type"]),
            allocated_amount=allocated,
            account_id=int(row["account_id"]) if row.get("account_id") is not None else None,
            notes=str(row.get("notes", "") or ""),
            is_active=bool(row.get("is_active", True)),
            spent_amount=spent,
            remaining_amount=to_money_number(rem_d),
            account_name=str(row["account_name"]) if row.get("account_name") is not None else None,
            created_at=_as_dt(row.get("created_at")),
            updated_at=_as_dt(row.get("updated_at")),
        )

    def list_all(self, *, active_only: bool = False) -> list[LockedPocket]:
        sql = self._BASE_SELECT
        if active_only:
            sql += " WHERE lp.is_active = TRUE"
        sql += " ORDER BY lp.is_active DESC, lp.name ASC, lp.id ASC;"
        with self._cm.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
        return [self._row_to_model(r) for r in rows]

    def get_by_id(self, pocket_id: int) -> LockedPocket | None:
        with self._cm.cursor() as cur:
            cur.execute(f"{self._BASE_SELECT} WHERE lp.id = %s;", (pocket_id,))
            row = cur.fetchone()
        return self._row_to_model(row) if row else None

    def create(self, pocket: LockedPocket) -> LockedPocket:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.locked_pockets (
                    name, pocket_type, allocated_amount, account_id,
                    notes, is_active, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id;
                """,
                (
                    pocket.name.strip(),
                    pocket.pocket_type,
                    to_money_number(pocket.allocated_amount),
                    pocket.account_id,
                    pocket.notes,
                    bool(pocket.is_active),
                    now,
                    now,
                ),
            )
            new_id = int(cur.fetchone()["id"])
            cur.execute(f"{self._BASE_SELECT} WHERE lp.id = %s;", (new_id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def update(self, pocket: LockedPocket) -> LockedPocket:
        if pocket.id is None:
            raise ValueError("ID Pos Terkunci wajib tersedia untuk pembaruan.")
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.locked_pockets
                SET name = %s,
                    pocket_type = %s,
                    allocated_amount = %s,
                    account_id = %s,
                    notes = %s,
                    is_active = %s,
                    updated_at = %s
                WHERE id = %s
                RETURNING id;
                """,
                (
                    pocket.name.strip(),
                    pocket.pocket_type,
                    to_money_number(pocket.allocated_amount),
                    pocket.account_id,
                    pocket.notes,
                    bool(pocket.is_active),
                    _utc_now(),
                    pocket.id,
                ),
            )
            if cur.fetchone() is None:
                raise LookupError(f"Pos Terkunci ID {pocket.id} tidak ditemukan.")
            cur.execute(f"{self._BASE_SELECT} WHERE lp.id = %s;", (pocket.id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def delete(self, pocket_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.locked_pockets WHERE id = %s;", (pocket_id,))
            return bool(cur.rowcount > 0)


class PostgresTransactionRepository(TransactionRepository):
    """Implementasi PostgreSQL / Supabase untuk `transactions`."""

    _BASE_SELECT = """
        SELECT t.*, c.name AS category_name, COALESCE(c.budget_scope, 'daily') AS category_budget_scope, a.name AS account_name, lp.name AS locked_pocket_name
        FROM public.transactions t
        LEFT JOIN public.categories c ON c.id = t.category_id
        LEFT JOIN public.accounts a ON a.id = t.account_id
        LEFT JOIN public.locked_pockets lp ON lp.id = t.locked_pocket_id
    """

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_model(row: dict[str, Any]) -> Transaction:
        raw_cat_scope = str(row.get("category_budget_scope") or "daily").strip().lower()
        cat_scope = "special" if raw_cat_scope == "special" else "daily"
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
            locked_pocket_id=(
                int(row["locked_pocket_id"]) if row.get("locked_pocket_id") is not None else None
            ),
            locked_pocket_name=(
                str(row["locked_pocket_name"]) if row.get("locked_pocket_name") is not None else None
            ),
            split_bill_id=(
                int(row["split_bill_id"]) if row.get("split_bill_id") is not None else None
            ),
            category_budget_scope=cat_scope,
        )

    def create(self, transaction: Transaction) -> Transaction:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.transactions (
                    transaction_date, transaction_type, amount, category_id,
                    account_id, description, is_reward, is_complete,
                    idempotency_hash, locked_pocket_id, split_bill_id,
                    created_at, updated_at, deleted_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL)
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
                    transaction.locked_pocket_id,
                    transaction.split_bill_id,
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

    def list_recent(self, *, limit: int = 20) -> list[Transaction]:
        safe_limit = max(1, int(limit))
        sql = (
            f"{self._BASE_SELECT} WHERE t.deleted_at IS NULL "
            "ORDER BY t.transaction_date DESC, t.id DESC LIMIT %s;"
        )
        with self._cm.cursor() as cur:
            cur.execute(sql, (safe_limit,))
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
                    locked_pocket_id = %s,
                    split_bill_id = %s,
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
                    transaction.locked_pocket_id,
                    transaction.split_bill_id,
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
        raw_start = row.get("interest_start_date")
        return Account(
            id=int(row["id"]),
            name=str(row["name"]),
            account_type=str(row["account_type"]),
            initial_balance=to_money_number(row["initial_balance"]),
            current_balance=to_money_number(row["current_balance"]),
            is_active=bool(row["is_active"]),
            interest_enabled=bool(row.get("interest_enabled", False)),
            interest_rate_pa=float(row.get("interest_rate_pa") or 0),
            interest_frequency=str(row.get("interest_frequency") or "daily"),
            interest_day=int(row.get("interest_day") or 1),
            interest_day_count=int(row.get("interest_day_count") or 365),
            interest_rounding=str(row.get("interest_rounding") or "floor_rupiah"),
            interest_start_date=_as_date(raw_start) if raw_start is not None else None,
            interest_tax_mode=str(row.get("interest_tax_mode") or "auto_id_7_5m"),
            interest_tax_rate=float(row.get("interest_tax_rate") or 0),
            admin_fee_enabled=bool(row.get("admin_fee_enabled", False)),
            monthly_admin_fee=to_money_number(row.get("monthly_admin_fee") or 0),
            admin_fee_day=int(row.get("admin_fee_day") or 1),
            admin_fee_affects_budget=bool(row.get("admin_fee_affects_budget", False)),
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
                    name, account_type, initial_balance, current_balance, is_active,
                    interest_enabled, interest_rate_pa, interest_frequency, interest_day,
                    interest_day_count, interest_rounding, interest_start_date,
                    interest_tax_mode, interest_tax_rate,
                    admin_fee_enabled, monthly_admin_fee, admin_fee_day, admin_fee_affects_budget,
                    created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *;
                """,
                (
                    account.name.strip(),
                    account.account_type,
                    init_bal,
                    init_bal,
                    account.is_active,
                    bool(account.interest_enabled),
                    float(account.interest_rate_pa or 0),
                    account.interest_frequency or "daily",
                    int(account.interest_day or 1),
                    int(account.interest_day_count or 365),
                    account.interest_rounding or "floor_rupiah",
                    account.interest_start_date,
                    account.interest_tax_mode or "auto_id_7_5m",
                    float(account.interest_tax_rate or 0),
                    bool(account.admin_fee_enabled),
                    to_money_number(account.monthly_admin_fee or 0),
                    int(account.admin_fee_day or 1),
                    bool(account.admin_fee_affects_budget),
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
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.accounts
                SET interest_enabled = %s,
                    interest_rate_pa = %s,
                    interest_frequency = %s,
                    interest_day = %s,
                    interest_day_count = %s,
                    interest_rounding = %s,
                    interest_start_date = %s,
                    interest_tax_mode = %s,
                    interest_tax_rate = %s,
                    admin_fee_enabled = %s,
                    monthly_admin_fee = %s,
                    admin_fee_day = %s,
                    admin_fee_affects_budget = %s,
                    updated_at = %s
                WHERE id = %s
                RETURNING *;
                """,
                (
                    bool(interest_enabled),
                    float(interest_rate_pa or 0),
                    interest_frequency,
                    int(interest_day),
                    int(interest_day_count),
                    interest_rounding,
                    interest_start_date,
                    interest_tax_mode,
                    float(interest_tax_rate or 0),
                    bool(admin_fee_enabled),
                    to_money_number(monthly_admin_fee or 0),
                    int(admin_fee_day),
                    bool(admin_fee_affects_budget),
                    _utc_now(),
                    account_id,
                ),
            )
            row = cur.fetchone()
        if row is None:
            raise LookupError(f"Akun ID {account_id} tidak ditemukan.")
        return self._row_to_model(row)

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
            cur.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM public.reimbursement_payments rp
                JOIN public.reimbursements r ON r.id = rp.reimbursement_id
                WHERE rp.account_id = %s AND r.deleted_at IS NULL;
                """,
                (account_id,),
            )
            reimb_pay_cnt = int(cur.fetchone()["cnt"])
            cur.execute("SELECT COUNT(*) AS cnt FROM public.locked_pockets WHERE account_id = %s;", (account_id,))
            pocket_cnt = int(cur.fetchone()["cnt"])
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM public.split_bills WHERE deleted_at IS NULL AND account_id = %s;",
                (account_id,),
            )
            split_cnt = int(cur.fetchone()["cnt"])
            cur.execute("SELECT COUNT(*) AS cnt FROM public.wealth_asset_movements WHERE account_id = %s;", (account_id,))
            mov_cnt = int(cur.fetchone()["cnt"])
            cur.execute("SELECT COUNT(*) AS cnt FROM public.financial_goal_contributions WHERE account_id = %s;", (account_id,))
            goal_cnt = int(cur.fetchone()["cnt"])
            cur.execute("SELECT COUNT(*) AS cnt FROM public.wealth_liability_payments WHERE account_id = %s;", (account_id,))
            liab_pay_cnt = int(cur.fetchone()["cnt"])
            cur.execute("SELECT COUNT(*) AS cnt FROM public.account_automation_logs WHERE account_id = %s;", (account_id,))
            auto_log_cnt = int(cur.fetchone()["cnt"])
        return {
            "transactions": tx_cnt,
            "incomes": inc_cnt,
            "transfers": tr_cnt,
            "reconciliations": rec_cnt,
            "reimbursements": reimb_cnt,
            "reimbursement_payments": reimb_pay_cnt,
            "locked_pockets": pocket_cnt,
            "split_bills": split_cnt,
            "wealth_asset_movements": mov_cnt,
            "financial_goal_contributions": goal_cnt,
            "wealth_liability_payments": liab_pay_cnt,
            "account_automation_logs": auto_log_cnt,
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
                    - COALESCE((SELECT SUM(fee_amount) FROM public.account_transfers WHERE from_account_id = a.id AND fee_transaction_id IS NULL), 0)
                    + COALESCE((SELECT SUM(discrepancy_amount) FROM public.balance_reconciliations WHERE account_id = a.id), 0)
                    + COALESCE((SELECT SUM(net_amount) FROM public.account_automation_logs WHERE account_id = a.id AND status = 'applied' AND linked_transaction_id IS NULL), 0)
                    - COALESCE((SELECT SUM(reimbursable_amount) FROM public.reimbursements WHERE account_id = a.id AND direction = 'receivable' AND deleted_at IS NULL), 0)
                    + COALESCE((SELECT SUM(reimbursable_amount) FROM public.reimbursements WHERE account_id = a.id AND direction = 'payable' AND split_bill_id IS NULL AND deleted_at IS NULL), 0)
                    + COALESCE((
                        SELECT SUM(rp.amount)
                        FROM public.reimbursement_payments rp
                        JOIN public.reimbursements r ON r.id = rp.reimbursement_id
                        WHERE rp.account_id = a.id
                          AND r.direction = 'receivable'
                          AND r.deleted_at IS NULL
                    ), 0)
                    - COALESCE((
                        SELECT SUM(rp.amount)
                        FROM public.reimbursement_payments rp
                        JOIN public.reimbursements r ON r.id = rp.reimbursement_id
                        WHERE rp.account_id = a.id
                          AND r.direction = 'payable'
                          AND r.deleted_at IS NULL
                    ), 0)
                    - COALESCE((SELECT SUM(amount) FROM public.wealth_asset_movements WHERE account_id = a.id AND movement_type = 'topup'), 0)
                    + COALESCE((SELECT SUM(amount) FROM public.wealth_asset_movements WHERE account_id = a.id AND movement_type = 'withdraw'), 0)
                    - COALESCE((SELECT SUM(amount) FROM public.financial_goal_contributions WHERE account_id = a.id), 0)
                    - COALESCE((SELECT SUM(amount) FROM public.wealth_liability_payments WHERE account_id = a.id), 0)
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

    def update(self, income: IncomeEntry) -> IncomeEntry:
        if income.id is None:
            raise ValueError("ID pemasukan wajib tersedia untuk pembaruan.")
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.income_entries
                SET period_id = %s,
                    account_id = %s,
                    date = %s,
                    amount = %s,
                    source = %s,
                    notes = %s
                WHERE id = %s AND is_deleted = FALSE;
                """,
                (
                    income.period_id,
                    income.account_id,
                    income.entry_date,
                    to_money_number(income.amount),
                    income.source,
                    income.notes,
                    income.id,
                ),
            )
            if cur.rowcount == 0:
                raise LookupError(f"Catatan pemasukan ID {income.id} tidak ditemukan atau sudah dihapus.")
            cur.execute(f"{self._BASE_SELECT} WHERE i.id = %s;", (income.id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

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

    def get_by_id(self, transfer_id: int) -> AccountTransfer | None:
        with self._cm.cursor() as cur:
            cur.execute(f"{self._BASE_SELECT} WHERE tr.id = %s;", (transfer_id,))
            row = cur.fetchone()
        return self._row_to_model(row) if row is not None else None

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

    def update(self, transfer: AccountTransfer) -> AccountTransfer:
        if transfer.id is None:
            raise ValueError("ID transfer wajib diisi saat memperbarui.")
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.account_transfers
                SET from_account_id = %s, to_account_id = %s, date = %s,
                    amount = %s, fee_amount = %s, fee_transaction_id = %s, notes = %s
                WHERE id = %s;
                """,
                (
                    transfer.from_account_id,
                    transfer.to_account_id,
                    transfer.transfer_date,
                    to_money_number(transfer.amount),
                    to_money_number(transfer.fee_amount),
                    transfer.fee_transaction_id,
                    transfer.notes,
                    transfer.id,
                ),
            )
            if cur.rowcount == 0:
                raise LookupError("Catatan transfer tidak ditemukan.")
            cur.execute(f"{self._BASE_SELECT} WHERE tr.id = %s;", (transfer.id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def delete(self, transfer_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.account_transfers WHERE id = %s;", (transfer_id,))
            return bool(cur.rowcount > 0)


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

    def get_by_id(self, reconciliation_id: int) -> BalanceReconciliation | None:
        with self._cm.cursor() as cur:
            cur.execute(f"{self._BASE_SELECT} WHERE r.id = %s;", (reconciliation_id,))
            row = cur.fetchone()
        return self._row_to_model(row) if row is not None else None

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

    def delete(self, reconciliation_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.balance_reconciliations WHERE id = %s;", (reconciliation_id,))
            return bool(cur.rowcount > 0)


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

    @staticmethod
    def _row_to_override(row: dict[str, Any]) -> DailyBudgetOverride:
        return DailyBudgetOverride(
            id=int(row["id"]),
            year=int(row["year"]),
            month=int(row["month"]),
            target_date=_as_date(row["target_date"]),
            custom_amount=to_money_number(row["custom_amount"]),
            notes=str(row.get("notes") or ""),
            updated_at=_as_dt(row.get("updated_at")),
        )

    def list_daily_overrides(self, year: int, month: int) -> list[DailyBudgetOverride]:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT *
                FROM public.daily_budget_overrides
                WHERE year = %s AND month = %s
                ORDER BY target_date ASC;
                """,
                (year, month),
            )
            rows = cur.fetchall()
        return [self._row_to_override(r) for r in rows]

    def list_all_daily_overrides(self) -> list[DailyBudgetOverride]:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT *
                FROM public.daily_budget_overrides
                ORDER BY year ASC, month ASC, target_date ASC;
                """
            )
            rows = cur.fetchall()
        return [self._row_to_override(r) for r in rows]

    def upsert_daily_overrides(
        self,
        year: int,
        month: int,
        overrides: list[DailyBudgetOverride],
    ) -> list[DailyBudgetOverride]:
        now = _utc_now()
        with self._cm.cursor() as cur:
            for item in overrides:
                cur.execute(
                    """
                    INSERT INTO public.daily_budget_overrides (
                        year, month, target_date, custom_amount, notes, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (user_id, year, month, target_date) DO UPDATE SET
                        custom_amount = EXCLUDED.custom_amount,
                        notes = EXCLUDED.notes,
                        updated_at = EXCLUDED.updated_at;
                    """,
                    (
                        year,
                        month,
                        item.target_date,
                        to_money_number(item.custom_amount),
                        item.notes or "",
                        now,
                    ),
                )
        return self.list_daily_overrides(year, month)

    def delete_daily_overrides(
        self,
        year: int,
        month: int,
        target_dates: list[date] | None = None,
    ) -> int:
        with self._cm.cursor() as cur:
            if not target_dates:
                cur.execute(
                    "DELETE FROM public.daily_budget_overrides WHERE year = %s AND month = %s;",
                    (year, month),
                )
                return int(cur.rowcount)
            cur.execute(
                "DELETE FROM public.daily_budget_overrides WHERE year = %s AND month = %s AND target_date = ANY(%s);",
                (year, month, list(target_dates)),
            )
            return int(cur.rowcount)


class PostgresReimbursementRepository(ReimbursementRepository):
    """Implementasi PostgreSQL untuk `reimbursements` dan `reimbursement_payments`."""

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
    def _row_to_payment(row: dict[str, Any]) -> ReimbursementPayment:
        return ReimbursementPayment(
            id=int(row["id"]),
            reimbursement_id=int(row["reimbursement_id"]),
            account_id=int(row["account_id"]) if row.get("account_id") is not None else None,
            payment_date=_as_date(row["payment_date"]),
            amount=to_money_number(row["amount"]),
            notes=str(row.get("notes", "") or ""),
            account_name=str(row["account_name"]) if row.get("account_name") is not None else None,
            created_at=_as_dt(row.get("created_at")),
        )

    @staticmethod
    def _row_to_model(
        row: dict[str, Any],
        payments: list[ReimbursementPayment] | None = None,
    ) -> ReimbursementEntry:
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
            paid_amount=to_money_number(row.get("paid_amount", 0) or 0),
            due_date=_as_date(row["due_date"]) if row.get("due_date") is not None else None,
            debt_category=str(row.get("debt_category", "") or ""),
            split_bill_id=int(row["split_bill_id"]) if row.get("split_bill_id") is not None else None,
            payments=list(payments) if payments is not None else [],
        )

    def _fetch_payments_map(
        self,
        cur: Any,
        reimb_ids: list[int],
    ) -> dict[int, list[ReimbursementPayment]]:
        payments_map: dict[int, list[ReimbursementPayment]] = {}
        if not reimb_ids:
            return payments_map
        placeholders = ", ".join(["%s"] * len(reimb_ids))
        cur.execute(
            f"""
            SELECT rp.*, a.name AS account_name
            FROM public.reimbursement_payments rp
            LEFT JOIN public.accounts a ON a.id = rp.account_id
            WHERE rp.reimbursement_id IN ({placeholders})
            ORDER BY rp.payment_date ASC, rp.id ASC;
            """,
            tuple(reimb_ids),
        )
        for p_row in cur.fetchall():
            payment = self._row_to_payment(p_row)
            payments_map.setdefault(payment.reimbursement_id, []).append(payment)
        return payments_map

    def list_all(
        self,
        *,
        status: str | None = None,
        direction: str | None = None,
        include_deleted: bool = False,
    ) -> list[ReimbursementEntry]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_deleted:
            clauses.append("r.deleted_at IS NULL")
        if status in ("open", "partial", "settled"):
            clauses.append("r.status = %s")
            params.append(status)
        if direction in ("receivable", "payable"):
            clauses.append("r.direction = %s")
            params.append(direction)
        sql = self._BASE_SELECT + (" WHERE " + " AND ".join(clauses) if clauses else "")
        sql += " ORDER BY CASE WHEN r.status IN ('open', 'partial') THEN 0 ELSE 1 END ASC, r.transaction_date DESC, r.id DESC;"
        with self._cm.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
            reimb_ids = [int(r["id"]) for r in rows]
            payments_map = self._fetch_payments_map(cur, reimb_ids)
        return [self._row_to_model(r, payments_map.get(int(r["id"]), [])) for r in rows]

    def get_by_id(self, reimb_id: int, *, include_deleted: bool = False) -> ReimbursementEntry | None:
        sql = f"{self._BASE_SELECT} WHERE r.id = %s" + ("" if include_deleted else " AND r.deleted_at IS NULL") + ";"
        with self._cm.cursor() as cur:
            cur.execute(sql, (reimb_id,))
            row = cur.fetchone()
            if row is None:
                return None
            payments_map = self._fetch_payments_map(cur, [reimb_id])
        return self._row_to_model(row, payments_map.get(reimb_id, []))

    def create(self, entry: ReimbursementEntry) -> ReimbursementEntry:
        now = _utc_now()
        reimb_amt_d = to_money_decimal(entry.reimbursable_amount)
        paid_amt_d = to_money_decimal(entry.paid_amount)
        if entry.status == "settled" and paid_amt_d <= Decimal("0.00"):
            paid_amt_d = reimb_amt_d
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.reimbursements (
                    direction, transaction_date, counterparty, description, category_id,
                    total_amount, personal_share, reimbursable_amount, split_count,
                    account_id, linked_transaction_id, status,
                    settlement_account_id, settlement_date, settled_at,
                    paid_amount, due_date, debt_category, split_bill_id,
                    created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id;
                """,
                (
                    entry.direction,
                    entry.transaction_date,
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
                    entry.settlement_date,
                    entry.settled_at,
                    to_money_number(paid_amt_d),
                    entry.due_date,
                    entry.debt_category,
                    entry.split_bill_id,
                    now,
                    now,
                ),
            )
            new_id = int(cur.fetchone()["id"])
            if entry.payments:
                for payment in entry.payments:
                    cur.execute(
                        """
                        INSERT INTO public.reimbursement_payments (
                            reimbursement_id, account_id, payment_date, amount, notes, created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s);
                        """,
                        (
                            new_id,
                            payment.account_id,
                            payment.payment_date,
                            to_money_number(payment.amount),
                            payment.notes,
                            now,
                        ),
                    )
            elif entry.status == "settled" and paid_amt_d > Decimal("0.00") and entry.settlement_account_id is not None:
                # Account balance recalculation reads inflows/outflows from reimbursement_payments.
                cur.execute(
                    """
                    INSERT INTO public.reimbursement_payments (
                        reimbursement_id, account_id, payment_date, amount, notes, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s);
                    """,
                    (
                        new_id,
                        entry.settlement_account_id,
                        entry.settlement_date or entry.transaction_date,
                        to_money_number(paid_amt_d),
                        "Pelunasan langsung",
                        now,
                    ),
                )
            cur.execute(f"{self._BASE_SELECT} WHERE r.id = %s;", (new_id,))
            row = cur.fetchone()
            payments_map = self._fetch_payments_map(cur, [new_id])
        assert row is not None
        return self._row_to_model(row, payments_map.get(new_id, []))

    def update(self, entry: ReimbursementEntry) -> ReimbursementEntry:
        if entry.id is None:
            raise ValueError("ID talangan wajib tersedia.")
        now = _utc_now()
        new_reimb_d = to_money_decimal(entry.reimbursable_amount)
        with self._cm.cursor() as cur:
            cur.execute(
                "SELECT paid_amount, status, settled_at FROM public.reimbursements WHERE id = %s AND deleted_at IS NULL FOR UPDATE;",
                (entry.id,),
            )
            existing = cur.fetchone()
            if existing is None:
                raise LookupError(f"Catatan talangan ID {entry.id} tidak ditemukan.")

            paid_d = to_money_decimal(existing.get("paid_amount", 0) or 0)
            if paid_d > Decimal("0.00"):
                if new_reimb_d < paid_d - Decimal("0.005"):
                    raise ValueError(
                        "Nominal tagihan tidak boleh lebih kecil daripada total yang sudah dibayar."
                    )
                if paid_d >= new_reimb_d - Decimal("0.005"):
                    next_status = "settled"
                    next_settled_at = existing.get("settled_at") or now
                else:
                    next_status = "partial"
                    next_settled_at = None
            else:
                next_status = str(existing["status"])
                next_settled_at = existing.get("settled_at")

            cur.execute(
                """
                UPDATE public.reimbursements
                SET direction = %s,
                    transaction_date = %s,
                    counterparty = %s,
                    description = %s,
                    category_id = %s,
                    total_amount = %s,
                    personal_share = %s,
                    reimbursable_amount = %s,
                    split_count = %s,
                    account_id = %s,
                    linked_transaction_id = %s,
                    due_date = %s,
                    debt_category = %s,
                    split_bill_id = %s,
                    status = %s,
                    settled_at = %s,
                    updated_at = %s
                WHERE id = %s AND deleted_at IS NULL
                RETURNING id;
                """,
                (
                    entry.direction,
                    entry.transaction_date,
                    entry.counterparty,
                    entry.description,
                    entry.category_id,
                    to_money_number(entry.total_amount),
                    to_money_number(entry.personal_share),
                    to_money_number(new_reimb_d),
                    int(entry.split_count),
                    entry.account_id,
                    entry.linked_transaction_id,
                    entry.due_date,
                    entry.debt_category,
                    entry.split_bill_id,
                    next_status,
                    next_settled_at,
                    now,
                    entry.id,
                ),
            )
            cur.execute(f"{self._BASE_SELECT} WHERE r.id = %s;", (entry.id,))
            row = cur.fetchone()
            payments_map = self._fetch_payments_map(cur, [entry.id])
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
        amt_d = to_money_decimal(amount)
        if amt_d <= Decimal("0.00"):
            raise ValueError("Nominal pembayaran harus lebih besar dari Rp0.")
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                "SELECT * FROM public.reimbursements WHERE id = %s AND deleted_at IS NULL FOR UPDATE;",
                (reimb_id,),
            )
            existing = cur.fetchone()
            if existing is None:
                raise LookupError(f"Catatan talangan ID {reimb_id} tidak ditemukan.")

            reimb_d = to_money_decimal(existing["reimbursable_amount"])
            paid_d = to_money_decimal(existing.get("paid_amount", 0) or 0)
            if str(existing["status"]) == "settled" or paid_d >= reimb_d - Decimal("0.005"):
                raise ValueError("Catatan utang/piutang ini sudah berstatus Lunas.")
            if paid_d + amt_d > reimb_d + Decimal("0.005"):
                remaining_d = max(Decimal("0.00"), reimb_d - paid_d)
                raise ValueError(
                    f"Nominal pembayaran melebihi sisa tagihan ({to_money_number(remaining_d)})."
                )

            new_paid_d = paid_d + amt_d
            if new_paid_d >= reimb_d - Decimal("0.005"):
                # Clamp tiny rounding delta so settled paid_amount matches reimbursable_amount exactly.
                new_paid_d = reimb_d
                new_status = "settled"
                new_settled_at: datetime | None = settled_at
            else:
                new_status = "partial"
                new_settled_at = None

            cur.execute(
                """
                INSERT INTO public.reimbursement_payments (
                    reimbursement_id, account_id, payment_date, amount, notes, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s);
                """,
                (reimb_id, account_id, payment_date, to_money_number(amt_d), notes, now),
            )
            cur.execute(
                """
                UPDATE public.reimbursements
                SET paid_amount = %s,
                    status = %s,
                    settlement_account_id = COALESCE(%s, settlement_account_id),
                    settlement_date = %s,
                    settled_at = %s,
                    updated_at = %s
                WHERE id = %s AND deleted_at IS NULL;
                """,
                (
                    to_money_number(new_paid_d),
                    new_status,
                    account_id,
                    payment_date,
                    new_settled_at,
                    now,
                    reimb_id,
                ),
            )
            cur.execute(f"{self._BASE_SELECT} WHERE r.id = %s;", (reimb_id,))
            row = cur.fetchone()
            payments_map = self._fetch_payments_map(cur, [reimb_id])
        assert row is not None
        return self._row_to_model(row, payments_map.get(reimb_id, []))

    def list_payments(self, reimb_id: int) -> list[ReimbursementPayment]:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT rp.*, a.name AS account_name
                FROM public.reimbursement_payments rp
                LEFT JOIN public.accounts a ON a.id = rp.account_id
                WHERE rp.reimbursement_id = %s
                ORDER BY rp.payment_date ASC, rp.id ASC;
                """,
                (reimb_id,),
            )
            rows = cur.fetchall()
        return [self._row_to_payment(r) for r in rows]

    def delete_payment(
        self,
        reimb_id: int,
        payment_id: int,
        *,
        settled_at: datetime | None = None,
    ) -> tuple[ReimbursementEntry, ReimbursementPayment]:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                "SELECT id, reimbursable_amount, settled_at FROM public.reimbursements WHERE id = %s AND deleted_at IS NULL FOR UPDATE;",
                (reimb_id,),
            )
            existing_reimb = cur.fetchone()
            if existing_reimb is None:
                raise LookupError(f"Catatan utang/piutang ID {reimb_id} tidak ditemukan.")

            cur.execute(
                """
                SELECT rp.*, a.name AS account_name
                FROM public.reimbursement_payments rp
                LEFT JOIN public.accounts a ON a.id = rp.account_id
                WHERE rp.id = %s AND rp.reimbursement_id = %s;
                """,
                (payment_id, reimb_id),
            )
            pay_row = cur.fetchone()
            if pay_row is None:
                raise LookupError(f"Riwayat pembayaran ID {payment_id} tidak ditemukan.")
            deleted_payment = self._row_to_payment(pay_row)

            cur.execute(
                "DELETE FROM public.reimbursement_payments WHERE id = %s AND reimbursement_id = %s;",
                (payment_id, reimb_id),
            )
            cur.execute(
                "SELECT COALESCE(SUM(amount), 0) AS total_paid FROM public.reimbursement_payments WHERE reimbursement_id = %s;",
                (reimb_id,),
            )
            agg_row = cur.fetchone()
            cur.execute(
                """
                SELECT account_id, payment_date
                FROM public.reimbursement_payments
                WHERE reimbursement_id = %s
                ORDER BY payment_date DESC, id DESC
                LIMIT 1;
                """,
                (reimb_id,),
            )
            latest_row = cur.fetchone()

            reimb_d = to_money_decimal(existing_reimb["reimbursable_amount"])
            paid_d = to_money_decimal(agg_row["total_paid"] if agg_row else 0)
            if paid_d <= Decimal("0.00"):
                next_status = "open"
                next_paid_d = Decimal("0.00")
                next_settled_at = None
            elif paid_d >= reimb_d - Decimal("0.005"):
                next_status = "settled"
                next_paid_d = reimb_d
                next_settled_at = existing_reimb.get("settled_at") or settled_at or now
            else:
                next_status = "partial"
                next_paid_d = paid_d
                next_settled_at = None

            next_settle_acc = (
                int(latest_row["account_id"])
                if latest_row is not None and latest_row.get("account_id") is not None
                else None
            )
            next_settle_date = latest_row["payment_date"] if latest_row is not None else None

            cur.execute(
                """
                UPDATE public.reimbursements
                SET paid_amount = %s,
                    status = %s,
                    settlement_account_id = %s,
                    settlement_date = %s,
                    settled_at = %s,
                    updated_at = %s
                WHERE id = %s AND deleted_at IS NULL;
                """,
                (
                    to_money_number(next_paid_d),
                    next_status,
                    next_settle_acc,
                    next_settle_date,
                    next_settled_at,
                    now,
                    reimb_id,
                ),
            )
            cur.execute(f"{self._BASE_SELECT} WHERE r.id = %s;", (reimb_id,))
            row = cur.fetchone()
            payments_map = self._fetch_payments_map(cur, [reimb_id])
        assert row is not None
        return self._row_to_model(row, payments_map.get(reimb_id, [])), deleted_payment

    def mark_settled(
        self,
        reimb_id: int,
        *,
        settlement_account_id: int | None,
        settlement_date: date,
        settled_at: datetime,
        notes: str = "Pelunasan",
    ) -> ReimbursementEntry:
        now = _utc_now()
        clean_notes = notes.strip() or "Pelunasan"
        with self._cm.cursor() as cur:
            cur.execute(
                "SELECT * FROM public.reimbursements WHERE id = %s AND deleted_at IS NULL FOR UPDATE;",
                (reimb_id,),
            )
            existing = cur.fetchone()
            if existing is None:
                raise LookupError(f"Catatan talangan ID {reimb_id} tidak ditemukan.")

            reimb_d = to_money_decimal(existing["reimbursable_amount"])
            paid_d = to_money_decimal(existing.get("paid_amount", 0) or 0)
            remaining_d = reimb_d - paid_d
            if remaining_d > Decimal("0.00"):
                if clean_notes == "Pelunasan":
                    pay_note = "Pelunasan penuh" if paid_d == Decimal("0.00") else "Pelunasan sisa"
                else:
                    pay_note = clean_notes
                cur.execute(
                    """
                    INSERT INTO public.reimbursement_payments (
                        reimbursement_id, account_id, payment_date, amount, notes, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s);
                    """,
                    (
                        reimb_id,
                        settlement_account_id,
                        settlement_date,
                        to_money_number(remaining_d),
                        pay_note,
                        now,
                    ),
                )

            cur.execute(
                """
                UPDATE public.reimbursements
                SET status = 'settled',
                    paid_amount = %s,
                    settlement_account_id = COALESCE(%s, settlement_account_id),
                    settlement_date = %s,
                    settled_at = %s,
                    updated_at = %s
                WHERE id = %s AND deleted_at IS NULL;
                """,
                (
                    to_money_number(reimb_d),
                    settlement_account_id,
                    settlement_date,
                    settled_at,
                    now,
                    reimb_id,
                ),
            )
            cur.execute(f"{self._BASE_SELECT} WHERE r.id = %s;", (reimb_id,))
            row = cur.fetchone()
            payments_map = self._fetch_payments_map(cur, [reimb_id])
        assert row is not None
        return self._row_to_model(row, payments_map.get(reimb_id, []))

    def mark_open(self, reimb_id: int) -> ReimbursementEntry:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.reimbursements
                SET status = 'open',
                    paid_amount = 0,
                    settlement_account_id = NULL,
                    settlement_date = NULL,
                    settled_at = NULL,
                    updated_at = %s
                WHERE id = %s AND deleted_at IS NULL
                RETURNING id;
                """,
                (_utc_now(), reimb_id),
            )
            if cur.fetchone() is None:
                raise LookupError(f"Catatan talangan ID {reimb_id} tidak ditemukan.")
            cur.execute(
                "DELETE FROM public.reimbursement_payments WHERE reimbursement_id = %s;",
                (reimb_id,),
            )
            cur.execute(f"{self._BASE_SELECT} WHERE r.id = %s;", (reimb_id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row, [])

    def soft_delete(self, reimb_id: int) -> bool:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                "UPDATE public.reimbursements SET deleted_at = %s, updated_at = %s WHERE id = %s AND deleted_at IS NULL;",
                (now, now, reimb_id),
            )
            return bool(cur.rowcount > 0)

    def restore(self, reimb_id: int) -> bool:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                "UPDATE public.reimbursements SET deleted_at = NULL, updated_at = %s WHERE id = %s AND deleted_at IS NOT NULL;",
                (now, reimb_id),
            )
            return bool(cur.rowcount > 0)

    def rename_counterparties(self, source_keys: list[str], target_name: str) -> int:
        key_set = {normalize_person_key(k) for k in source_keys if normalize_person_key(k)}
        clean_target = clean_person_label(target_name)
        if not key_set or not clean_target:
            return 0
        key_set.add(normalize_person_key(clean_target))
        now = _utc_now()
        updated = 0
        with self._cm.cursor() as cur:
            cur.execute("SELECT id, counterparty FROM public.reimbursements WHERE deleted_at IS NULL;")
            rows = cur.fetchall()
            for row in rows:
                current = str(row.get("counterparty") or "")
                if normalize_person_key(current) in key_set and clean_person_label(current) != clean_target:
                    cur.execute(
                        "UPDATE public.reimbursements SET counterparty = %s, updated_at = %s WHERE id = %s;",
                        (clean_target, now, int(row["id"])),
                    )
                    updated += 1
        return updated


class PostgresSplitBillRepository(SplitBillRepository):
    """Implementasi PostgreSQL untuk `split_bills` dan `split_bill_items`."""

    _BASE_SELECT = """
        SELECT sb.*, c.name AS category_name, a.name AS account_name
        FROM public.split_bills sb
        LEFT JOIN public.categories c ON c.id = sb.category_id
        LEFT JOIN public.accounts a ON a.id = sb.account_id
    """

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_item(row: dict[str, Any]) -> SplitBillItem:
        raw_qty = row.get("qty", 1)
        qty_val = float(raw_qty) if raw_qty is not None else 1.0
        return SplitBillItem(
            id=int(row["id"]),
            split_bill_id=int(row["split_bill_id"]),
            item_name=str(row["item_name"]),
            qty=qty_val,
            unit_price=to_money_number(row["unit_price"]),
            subtotal=to_money_number(row["subtotal"]),
            assignments=_parse_json_list(row.get("assignments_json")),
        )

    @staticmethod
    def _row_to_model(
        row: dict[str, Any],
        items: list[SplitBillItem] | None = None,
    ) -> SplitBill:
        participants = [
            str(p).strip()
            for p in _parse_json_list(row.get("participants_json"))
            if str(p).strip()
        ]
        return SplitBill(
            id=int(row["id"]),
            transaction_date=_as_date(row["transaction_date"]),
            merchant=str(row.get("merchant", "") or ""),
            category_id=int(row["category_id"]) if row.get("category_id") is not None else None,
            payer_type=str(row.get("payer_type", "self")),
            payer_name=str(row.get("payer_name", "Saya") or "Saya"),
            account_id=int(row["account_id"]) if row.get("account_id") is not None else None,
            subtotal=to_money_number(row.get("subtotal", 0) or 0),
            tax_amount=to_money_number(row.get("tax_amount", 0) or 0),
            service_amount=to_money_number(row.get("service_amount", 0) or 0),
            fee_amount=to_money_number(row.get("fee_amount", 0) or 0),
            discount_amount=to_money_number(row.get("discount_amount", 0) or 0),
            grand_total=to_money_number(row.get("grand_total", 0) or 0),
            personal_share=to_money_number(row.get("personal_share", 0) or 0),
            distribution_mode=str(row.get("distribution_mode", "proportional")),
            participants=participants,
            shares=_parse_json_list(row.get("shares_json")),
            linked_transaction_id=(
                int(row["linked_transaction_id"]) if row.get("linked_transaction_id") is not None else None
            ),
            destination_account_info=str(row.get("destination_account_info", "") or ""),
            notes=str(row.get("notes", "") or ""),
            category_name=str(row["category_name"]) if row.get("category_name") is not None else None,
            account_name=str(row["account_name"]) if row.get("account_name") is not None else None,
            items=list(items) if items is not None else [],
            deleted_at=_as_dt(row.get("deleted_at")),
            created_at=_as_dt(row.get("created_at")),
            updated_at=_as_dt(row.get("updated_at")),
        )

    def _fetch_items_map(
        self,
        cur: Any,
        sb_ids: list[int],
    ) -> dict[int, list[SplitBillItem]]:
        items_map: dict[int, list[SplitBillItem]] = {}
        if not sb_ids:
            return items_map
        placeholders = ", ".join(["%s"] * len(sb_ids))
        cur.execute(
            f"""
            SELECT * FROM public.split_bill_items
            WHERE split_bill_id IN ({placeholders})
            ORDER BY id ASC;
            """,
            tuple(sb_ids),
        )
        for item_row in cur.fetchall():
            item = self._row_to_item(item_row)
            if item.split_bill_id is not None:
                items_map.setdefault(item.split_bill_id, []).append(item)
        return items_map

    def list_all(self, *, include_deleted: bool = False) -> list[SplitBill]:
        sql = self._BASE_SELECT
        if not include_deleted:
            sql += " WHERE sb.deleted_at IS NULL"
        sql += " ORDER BY sb.transaction_date DESC, sb.id DESC;"
        with self._cm.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
            items_map = self._fetch_items_map(cur, [int(r["id"]) for r in rows])
        return [self._row_to_model(r, items_map.get(int(r["id"]), [])) for r in rows]

    def get_by_id(self, split_bill_id: int, *, include_deleted: bool = False) -> SplitBill | None:
        sql = f"{self._BASE_SELECT} WHERE sb.id = %s"
        if not include_deleted:
            sql += " AND sb.deleted_at IS NULL"
        sql += ";"
        with self._cm.cursor() as cur:
            cur.execute(sql, (split_bill_id,))
            row = cur.fetchone()
            if row is None:
                return None
            items_map = self._fetch_items_map(cur, [split_bill_id])
        return self._row_to_model(row, items_map.get(split_bill_id, []))

    def create(self, split_bill: SplitBill) -> SplitBill:
        now = _utc_now()
        participants_json = json.dumps(split_bill.participants, ensure_ascii=False)
        shares_json = json.dumps(split_bill.shares, ensure_ascii=False)
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.split_bills (
                    transaction_date, merchant, category_id, payer_type, payer_name,
                    account_id, subtotal, tax_amount, service_amount, fee_amount,
                    discount_amount, grand_total, personal_share, distribution_mode,
                    participants_json, shares_json, linked_transaction_id,
                    destination_account_info, notes, deleted_at, created_at, updated_at
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, NULL, %s, %s
                )
                RETURNING id;
                """,
                (
                    split_bill.transaction_date,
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
                    now,
                    now,
                ),
            )
            new_id = int(cur.fetchone()["id"])
            for item in split_bill.items:
                cur.execute(
                    """
                    INSERT INTO public.split_bill_items (
                        split_bill_id, item_name, qty, unit_price, subtotal, assignments_json
                    )
                    VALUES (%s, %s, %s, %s, %s, %s);
                    """,
                    (
                        new_id,
                        item.item_name,
                        float(item.qty),
                        to_money_number(item.unit_price),
                        to_money_number(item.subtotal),
                        json.dumps(item.assignments, ensure_ascii=False),
                    ),
                )
            cur.execute(f"{self._BASE_SELECT} WHERE sb.id = %s;", (new_id,))
            row = cur.fetchone()
            items_map = self._fetch_items_map(cur, [new_id])
        assert row is not None
        return self._row_to_model(row, items_map.get(new_id, []))

    def update(self, split_bill: SplitBill) -> SplitBill:
        if split_bill.id is None:
            raise ValueError("ID Split Bill wajib tersedia untuk pembaruan.")
        now = _utc_now()
        participants_json = json.dumps(list(split_bill.participants), ensure_ascii=False)
        shares_json = json.dumps(list(split_bill.shares), ensure_ascii=False)
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.split_bills
                SET transaction_date = %s,
                    merchant = %s,
                    category_id = %s,
                    payer_type = %s,
                    payer_name = %s,
                    account_id = %s,
                    subtotal = %s,
                    tax_amount = %s,
                    service_amount = %s,
                    fee_amount = %s,
                    discount_amount = %s,
                    grand_total = %s,
                    personal_share = %s,
                    distribution_mode = %s,
                    participants_json = %s,
                    shares_json = %s,
                    linked_transaction_id = %s,
                    destination_account_info = %s,
                    notes = %s,
                    updated_at = %s
                WHERE id = %s AND deleted_at IS NULL;
                """,
                (
                    split_bill.transaction_date,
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
                    now,
                    split_bill.id,
                ),
            )
            if cur.rowcount == 0:
                raise LookupError(f"Split Bill ID {split_bill.id} tidak ditemukan atau sudah dihapus.")
            cur.execute("DELETE FROM public.split_bill_items WHERE split_bill_id = %s;", (split_bill.id,))
            for item in split_bill.items:
                cur.execute(
                    """
                    INSERT INTO public.split_bill_items (
                        split_bill_id, item_name, qty, unit_price, subtotal, assignments_json
                    )
                    VALUES (%s, %s, %s, %s, %s, %s);
                    """,
                    (
                        split_bill.id,
                        item.item_name,
                        float(item.qty),
                        to_money_number(item.unit_price),
                        to_money_number(item.subtotal),
                        json.dumps(item.assignments, ensure_ascii=False),
                    ),
                )
            cur.execute(f"{self._BASE_SELECT} WHERE sb.id = %s;", (split_bill.id,))
            row = cur.fetchone()
            items_map = self._fetch_items_map(cur, [split_bill.id])
        assert row is not None
        return self._row_to_model(row, items_map.get(split_bill.id, []))

    def soft_delete(self, split_bill_id: int) -> bool:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                "UPDATE public.split_bills SET deleted_at = %s, updated_at = %s WHERE id = %s AND deleted_at IS NULL;",
                (now, now, split_bill_id),
            )
            return bool(cur.rowcount > 0)

    def restore(self, split_bill_id: int) -> bool:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                "UPDATE public.split_bills SET deleted_at = NULL, updated_at = %s WHERE id = %s AND deleted_at IS NOT NULL;",
                (now, split_bill_id),
            )
            return bool(cur.rowcount > 0)

    def list_known_participants(self) -> list[str]:
        names_by_lower: dict[str, str] = {}
        with self._cm.cursor() as cur:
            cur.execute("SELECT canonical_name FROM public.person_profiles;")
            profile_rows = cur.fetchall()
            cur.execute("SELECT participants_json FROM public.split_bills WHERE deleted_at IS NULL;")
            sb_rows = cur.fetchall()
            cur.execute(
                "SELECT DISTINCT counterparty FROM public.reimbursements WHERE deleted_at IS NULL AND counterparty <> '';"
            )
            reimb_rows = cur.fetchall()

        for row in profile_rows:
            clean = clean_person_label(str(row.get("canonical_name", "") or ""))
            key = normalize_person_key(clean)
            if clean and key != "saya":
                names_by_lower[key] = clean

        for row in sb_rows:
            for raw_name in _parse_json_list(row.get("participants_json")):
                clean = clean_person_label(str(raw_name))
                key = normalize_person_key(clean)
                if clean and key != "saya":
                    names_by_lower.setdefault(key, clean)

        for row in reimb_rows:
            clean = clean_person_label(str(row.get("counterparty", "") or ""))
            key = normalize_person_key(clean)
            if clean and key != "saya":
                names_by_lower.setdefault(key, clean)

        return sorted(names_by_lower.values(), key=lambda s: s.lower())

    def rename_participants(self, source_keys: list[str], target_name: str) -> int:
        clean_target = clean_person_label(target_name)
        if not clean_target or not source_keys:
            return 0
        now = _utc_now()
        updated = 0
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT id, payer_type, payer_name, participants_json, shares_json
                FROM public.split_bills
                WHERE deleted_at IS NULL;
                """
            )
            sb_rows = cur.fetchall()
            if not sb_rows:
                return 0
            sb_ids = [int(r["id"]) for r in sb_rows]
            items_map = self._fetch_items_map(cur, sb_ids)
            for sb_row in sb_rows:
                sb_id = int(sb_row["id"])
                sb_items = items_map.get(sb_id, [])
                changed, new_payer, new_parts, new_shares, new_assigns = rewrite_split_bill_person_names(
                    payer_type=str(sb_row["payer_type"]),
                    payer_name=str(sb_row["payer_name"]),
                    participants=_parse_json_list(sb_row.get("participants_json")),
                    shares=_parse_json_list(sb_row.get("shares_json")),
                    item_assignments=[list(it.assignments) for it in sb_items],
                    source_keys=source_keys,
                    target_name=clean_target,
                )
                if not changed:
                    continue
                cur.execute(
                    """
                    UPDATE public.split_bills
                    SET payer_name = %s,
                        participants_json = %s,
                        shares_json = %s,
                        updated_at = %s
                    WHERE id = %s;
                    """,
                    (
                        new_payer,
                        json.dumps(new_parts, ensure_ascii=False),
                        json.dumps(new_shares, ensure_ascii=False),
                        now,
                        sb_id,
                    ),
                )
                for it, assign_list in zip(sb_items, new_assigns):
                    if it.id is not None:
                        cur.execute(
                            "UPDATE public.split_bill_items SET assignments_json = %s WHERE id = %s;",
                            (json.dumps(assign_list, ensure_ascii=False), int(it.id)),
                        )
                updated += 1
        return updated


class PostgresPersonProfileRepository(PersonProfileRepository):
    """Implementasi PostgreSQL untuk `public.person_profiles`."""

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_model(row: dict[str, Any]) -> PersonProfile:
        aliases = [
            clean_person_label(str(a))
            for a in _parse_json_list(row.get("aliases_json"))
            if clean_person_label(str(a))
        ]
        return PersonProfile(
            id=int(row["id"]),
            canonical_name=str(row["canonical_name"]),
            normalized_key=str(row["normalized_key"]),
            aliases=aliases,
            notes=str(row.get("notes", "") or ""),
            created_at=_as_dt(row.get("created_at")),
            updated_at=_as_dt(row.get("updated_at")),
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
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                "SELECT id FROM public.person_profiles WHERE normalized_key = %s;",
                (norm_key,),
            )
            if cur.fetchone() is not None:
                raise ValueError(f"Profil orang dengan nama '{canonical}' sudah ada.")
            cur.execute(
                """
                INSERT INTO public.person_profiles (
                    canonical_name, normalized_key, aliases_json, notes, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING *;
                """,
                (
                    canonical,
                    norm_key,
                    json.dumps(aliases_clean, ensure_ascii=False),
                    str(profile.notes or ""),
                    now,
                    now,
                ),
            )
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def get_by_id(self, profile_id: int) -> PersonProfile | None:
        with self._cm.cursor() as cur:
            cur.execute("SELECT * FROM public.person_profiles WHERE id = %s;", (profile_id,))
            row = cur.fetchone()
        return self._row_to_model(row) if row is not None else None

    def get_by_key(self, normalized_key: str) -> PersonProfile | None:
        key = normalize_person_key(normalized_key)
        if not key:
            return None
        with self._cm.cursor() as cur:
            cur.execute("SELECT * FROM public.person_profiles WHERE normalized_key = %s;", (key,))
            row = cur.fetchone()
            if row is not None:
                return self._row_to_model(row)
            cur.execute("SELECT * FROM public.person_profiles;")
            rows = cur.fetchall()
        for candidate_row in rows:
            model = self._row_to_model(candidate_row)
            if any(normalize_person_key(a) == key for a in model.aliases):
                return model
        return None

    def list_all(self) -> list[PersonProfile]:
        with self._cm.cursor() as cur:
            cur.execute("SELECT * FROM public.person_profiles ORDER BY id ASC;")
            rows = cur.fetchall()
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
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute("SELECT id FROM public.person_profiles WHERE id = %s FOR UPDATE;", (profile.id,))
            if cur.fetchone() is None:
                raise LookupError(f"Profil orang ID {profile.id} tidak ditemukan.")
            cur.execute(
                "SELECT id FROM public.person_profiles WHERE normalized_key = %s AND id <> %s;",
                (norm_key, profile.id),
            )
            if cur.fetchone() is not None:
                raise ValueError(f"Profil orang dengan nama '{canonical}' sudah ada.")
            cur.execute(
                """
                UPDATE public.person_profiles
                SET canonical_name = %s,
                    normalized_key = %s,
                    aliases_json = %s,
                    notes = %s,
                    updated_at = %s
                WHERE id = %s
                RETURNING *;
                """,
                (
                    canonical,
                    norm_key,
                    json.dumps(aliases_clean, ensure_ascii=False),
                    str(profile.notes or ""),
                    now,
                    profile.id,
                ),
            )
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def delete(self, profile_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.person_profiles WHERE id = %s;", (profile_id,))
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
            linked_account_id=(
                int(row["linked_account_id"]) if row.get("linked_account_id") is not None else None
            ),
            linked_pocket_id=(
                int(row["linked_pocket_id"]) if row.get("linked_pocket_id") is not None else None
            ),
            linked_asset_id=(
                int(row["linked_asset_id"]) if row.get("linked_asset_id") is not None else None
            ),
            created_at=_as_dt(row.get("created_at")),
            updated_at=_as_dt(row.get("updated_at")),
        )

    @staticmethod
    def _row_to_asset_movement(row: dict[str, Any]) -> WealthAssetMovement:
        return WealthAssetMovement(
            id=int(row["id"]),
            asset_id=int(row["asset_id"]),
            movement_type=str(row["movement_type"]),
            amount=to_money_number(row["amount"]),
            previous_value=to_money_number(row["previous_value"]),
            new_value=to_money_number(row["new_value"]),
            delta_value=to_money_number(row["delta_value"]),
            account_id=int(row["account_id"]) if row.get("account_id") is not None else None,
            account_name=str(row["account_name"]) if row.get("account_name") is not None else None,
            movement_date=_as_date(row["movement_date"]) if row.get("movement_date") is not None else None,
            notes=str(row["notes"]),
            created_at=_as_dt(row.get("created_at")),
        )

    @staticmethod
    def _row_to_custom_category(row: dict[str, Any]) -> WealthCustomCategory:
        return WealthCustomCategory(
            id=int(row["id"]),
            entity_type=str(row["entity_type"]),
            name=str(row["name"]),
            parent_group=str(row["parent_group"]),
            is_active=bool(row["is_active"]),
            created_at=_as_dt(row.get("created_at")),
        )

    @staticmethod
    def _row_to_goal_contribution(row: dict[str, Any]) -> FinancialGoalContribution:
        return FinancialGoalContribution(
            id=int(row["id"]),
            goal_id=int(row["goal_id"]),
            amount=to_money_number(row["amount"]),
            account_id=int(row["account_id"]) if row.get("account_id") is not None else None,
            account_name=str(row["account_name"]) if row.get("account_name") is not None else None,
            contribution_date=_as_date(row["contribution_date"]) if row.get("contribution_date") is not None else None,
            notes=str(row["notes"]),
            created_at=_as_dt(row.get("created_at")),
        )

    @staticmethod
    def _row_to_liability_payment(row: dict[str, Any]) -> WealthLiabilityPayment:
        return WealthLiabilityPayment(
            id=int(row["id"]),
            liability_id=int(row["liability_id"]),
            amount=to_money_number(row["amount"]),
            account_id=int(row["account_id"]) if row.get("account_id") is not None else None,
            account_name=str(row["account_name"]) if row.get("account_name") is not None else None,
            liability_name=str(row["liability_name"]) if row.get("liability_name") is not None else None,
            payment_date=_as_date(row["payment_date"]) if row.get("payment_date") is not None else None,
            notes=str(row["notes"]),
            created_at=_as_dt(row.get("created_at")),
        )

    def list_assets(self, *, asset_group: str | None = None) -> list[WealthAsset]:
        sql = "SELECT * FROM public.wealth_assets"
        params: tuple[Any, ...] = ()
        if asset_group in ("liquid", "investment", "fixed"):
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
                (asset.asset_group, asset.category, asset.name, to_money_number(asset.current_value), to_money_number(asset.acquisition_value), asset.updated_date or get_today_wib(), asset.notes, now, now),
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
                (asset.asset_group, asset.category, asset.name, to_money_number(asset.current_value), to_money_number(asset.acquisition_value), asset.updated_date or get_today_wib(), asset.notes, _utc_now(), asset.id),
            )
            row = cur.fetchone()
        if row is None:
            raise LookupError(f"Aset ID {asset.id} tidak ditemukan.")
        return self._row_to_asset(row)

    def delete_asset(self, asset_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.wealth_assets WHERE id = %s;", (asset_id,))
            return bool(cur.rowcount > 0)

    def record_asset_movement(self, movement: WealthAssetMovement) -> WealthAssetMovement:
        now = _utc_now()
        mv_dt = movement.movement_date or get_today_wib()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                WITH inserted AS (
                    INSERT INTO public.wealth_asset_movements (
                        asset_id, movement_type, amount, previous_value, new_value,
                        delta_value, account_id, movement_date, notes, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING *
                )
                SELECT i.*, a.name AS account_name
                FROM inserted i
                LEFT JOIN public.accounts a ON a.id = i.account_id;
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
                    now,
                ),
            )
            row = cur.fetchone()
        assert row is not None
        return self._row_to_asset_movement(row)

    def list_asset_movements(self, *, asset_id: int | None = None) -> list[WealthAssetMovement]:
        sql = """
            SELECT m.*, a.name AS account_name
            FROM public.wealth_asset_movements m
            LEFT JOIN public.accounts a ON a.id = m.account_id
        """
        params: tuple[Any, ...] = ()
        if asset_id is not None:
            sql += " WHERE m.asset_id = %s"
            params = (asset_id,)
        sql += " ORDER BY m.movement_date DESC, m.id DESC;"
        with self._cm.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
        return [self._row_to_asset_movement(r) for r in rows]

    def get_asset_movement(self, movement_id: int) -> WealthAssetMovement | None:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT m.*, a.name AS account_name
                FROM public.wealth_asset_movements m
                LEFT JOIN public.accounts a ON a.id = m.account_id
                WHERE m.id = %s;
                """,
                (movement_id,),
            )
            row = cur.fetchone()
        return self._row_to_asset_movement(row) if row is not None else None

    def delete_asset_movement(self, movement_id: int) -> WealthAssetMovement | None:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT m.*, a.name AS account_name
                FROM public.wealth_asset_movements m
                LEFT JOIN public.accounts a ON a.id = m.account_id
                WHERE m.id = %s;
                """,
                (movement_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            mv = self._row_to_asset_movement(row)
            cur.execute("DELETE FROM public.wealth_asset_movements WHERE id = %s;", (movement_id,))
        return mv

    def list_custom_categories(self, *, entity_type: str | None = None) -> list[WealthCustomCategory]:
        sql = "SELECT * FROM public.wealth_custom_categories"
        params: tuple[Any, ...] = ()
        if entity_type in ("asset", "liability", "goal"):
            sql += " WHERE entity_type = %s AND is_active = TRUE"
            params = (entity_type,)
        else:
            sql += " WHERE is_active = TRUE"
        sql += " ORDER BY entity_type ASC, name ASC;"
        with self._cm.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
        return [self._row_to_custom_category(r) for r in rows]

    def create_custom_category(self, category: WealthCustomCategory) -> WealthCustomCategory:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.wealth_custom_categories (
                    entity_type, name, parent_group, is_active, created_at
                )
                VALUES (%s, %s, %s, %s, %s) RETURNING *;
                """,
                (category.entity_type, category.name.strip(), category.parent_group, bool(category.is_active), now),
            )
            row = cur.fetchone()
        assert row is not None
        return self._row_to_custom_category(row)

    def update_custom_category(
        self, category_id: int, *, name: str, parent_group: str
    ) -> WealthCustomCategory:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.wealth_custom_categories
                SET name = %s, parent_group = %s
                WHERE id = %s RETURNING *;
                """,
                (name.strip(), parent_group, category_id),
            )
            row = cur.fetchone()
        if row is None:
            raise LookupError(f"Kategori custom ID {category_id} tidak ditemukan.")
        return self._row_to_custom_category(row)

    def delete_custom_category(self, category_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.wealth_custom_categories WHERE id = %s;", (category_id,))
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

    def add_liability_payment(
        self, payment: WealthLiabilityPayment
    ) -> WealthLiabilityPayment:
        now = _utc_now()
        pay_dt = payment.payment_date or get_today_wib()
        amt_d = to_money_decimal(payment.amount)
        if amt_d <= Decimal("0.00"):
            raise ValueError("Nominal pembayaran utang wajib lebih besar dari Rp0.")
        with self._cm.cursor() as cur:
            cur.execute(
                "SELECT id, name FROM public.wealth_liabilities WHERE id = %s;",
                (payment.liability_id,),
            )
            liab_row = cur.fetchone()
            if liab_row is None:
                raise LookupError(f"Utang ID {payment.liability_id} tidak ditemukan.")
            cur.execute(
                """
                WITH inserted AS (
                    INSERT INTO public.wealth_liability_payments (
                        liability_id, amount, account_id, payment_date, notes, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING *
                )
                SELECT i.*, a.name AS account_name, l.name AS liability_name
                FROM inserted i
                LEFT JOIN public.accounts a ON a.id = i.account_id
                LEFT JOIN public.wealth_liabilities l ON l.id = i.liability_id;
                """,
                (
                    payment.liability_id,
                    to_money_number(amt_d),
                    payment.account_id,
                    pay_dt,
                    payment.notes,
                    now,
                ),
            )
            row = cur.fetchone()
        assert row is not None
        return self._row_to_liability_payment(row)

    def list_liability_payments(
        self, *, liability_id: int | None = None
    ) -> list[WealthLiabilityPayment]:
        sql = """
            SELECT p.*, a.name AS account_name, l.name AS liability_name
            FROM public.wealth_liability_payments p
            LEFT JOIN public.accounts a ON a.id = p.account_id
            LEFT JOIN public.wealth_liabilities l ON l.id = p.liability_id
        """
        params: tuple[Any, ...] = ()
        if liability_id is not None:
            sql += " WHERE p.liability_id = %s"
            params = (liability_id,)
        sql += " ORDER BY p.payment_date DESC, p.id DESC;"
        with self._cm.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
        return [self._row_to_liability_payment(r) for r in rows]

    def get_liability_payment(self, payment_id: int) -> WealthLiabilityPayment | None:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT p.*, a.name AS account_name, l.name AS liability_name
                FROM public.wealth_liability_payments p
                LEFT JOIN public.accounts a ON a.id = p.account_id
                LEFT JOIN public.wealth_liabilities l ON l.id = p.liability_id
                WHERE p.id = %s;
                """,
                (payment_id,),
            )
            row = cur.fetchone()
        return self._row_to_liability_payment(row) if row else None

    def delete_liability_payment(
        self, payment_id: int
    ) -> WealthLiabilityPayment | None:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT p.*, a.name AS account_name, l.name AS liability_name
                FROM public.wealth_liability_payments p
                LEFT JOIN public.accounts a ON a.id = p.account_id
                LEFT JOIN public.wealth_liabilities l ON l.id = p.liability_id
                WHERE p.id = %s;
                """,
                (payment_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            payment = self._row_to_liability_payment(row)
            cur.execute(
                "DELETE FROM public.wealth_liability_payments WHERE id = %s;",
                (payment_id,),
            )
        return payment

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
                    target_date, notes, linked_account_id, linked_pocket_id, linked_asset_id,
                    created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *;
                """,
                (
                    goal.name,
                    goal.category,
                    to_money_number(goal.target_amount),
                    to_money_number(goal.current_amount),
                    to_money_number(goal.monthly_contribution),
                    goal.target_date,
                    goal.notes,
                    goal.linked_account_id,
                    goal.linked_pocket_id,
                    goal.linked_asset_id,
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
                    monthly_contribution = %s, target_date = %s, notes = %s,
                    linked_account_id = %s, linked_pocket_id = %s, linked_asset_id = %s,
                    updated_at = %s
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
                    goal.linked_account_id,
                    goal.linked_pocket_id,
                    goal.linked_asset_id,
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

    def add_goal_contribution(
        self, contribution: FinancialGoalContribution
    ) -> FinancialGoalContribution:
        now = _utc_now()
        contrib_dt = contribution.contribution_date or get_today_wib()
        amt_d = to_money_decimal(contribution.amount)
        if amt_d <= Decimal("0.00"):
            raise ValueError("Nominal tambah dana target wajib lebih besar dari Rp0.")
        with self._cm.cursor() as cur:
            cur.execute(
                "SELECT id, current_amount FROM public.financial_goals WHERE id = %s;",
                (contribution.goal_id,),
            )
            goal_row = cur.fetchone()
            if goal_row is None:
                raise LookupError(f"Target finansial ID {contribution.goal_id} tidak ditemukan.")
            new_current = to_money_number(to_money_decimal(goal_row["current_amount"]) + amt_d)
            cur.execute(
                """
                WITH inserted AS (
                    INSERT INTO public.financial_goal_contributions (
                        goal_id, amount, account_id, contribution_date, notes, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING *
                )
                SELECT i.*, a.name AS account_name
                FROM inserted i
                LEFT JOIN public.accounts a ON a.id = i.account_id;
                """,
                (
                    contribution.goal_id,
                    to_money_number(amt_d),
                    contribution.account_id,
                    contrib_dt,
                    contribution.notes,
                    now,
                ),
            )
            row = cur.fetchone()
            cur.execute(
                """
                UPDATE public.financial_goals
                SET current_amount = %s, updated_at = %s
                WHERE id = %s;
                """,
                (new_current, now, contribution.goal_id),
            )
        assert row is not None
        return self._row_to_goal_contribution(row)

    def list_goal_contributions(self, *, goal_id: int | None = None) -> list[FinancialGoalContribution]:
        sql = """
            SELECT c.*, a.name AS account_name
            FROM public.financial_goal_contributions c
            LEFT JOIN public.accounts a ON a.id = c.account_id
        """
        params: tuple[Any, ...] = ()
        if goal_id is not None:
            sql += " WHERE c.goal_id = %s"
            params = (goal_id,)
        sql += " ORDER BY c.contribution_date DESC, c.id DESC;"
        with self._cm.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
        return [self._row_to_goal_contribution(r) for r in rows]

    def delete_goal_contribution(self, contribution_id: int) -> FinancialGoalContribution | None:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT c.*, a.name AS account_name
                FROM public.financial_goal_contributions c
                LEFT JOIN public.accounts a ON a.id = c.account_id
                WHERE c.id = %s;
                """,
                (contribution_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            contrib = self._row_to_goal_contribution(row)
            cur.execute(
                "SELECT id, current_amount FROM public.financial_goals WHERE id = %s;",
                (contrib.goal_id,),
            )
            goal_row = cur.fetchone()
            cur.execute("DELETE FROM public.financial_goal_contributions WHERE id = %s;", (contribution_id,))
            if goal_row is not None:
                new_curr = max(
                    Decimal("0.00"),
                    to_money_decimal(goal_row["current_amount"]) - to_money_decimal(contrib.amount),
                )
                cur.execute(
                    """
                    UPDATE public.financial_goals
                    SET current_amount = %s, updated_at = %s
                    WHERE id = %s;
                    """,
                    (to_money_number(new_curr), now, contrib.goal_id),
                )
        return contrib


class PostgresAccountAutomationRepository(AccountAutomationRepository):
    """Implementasi PostgreSQL / Supabase untuk `public.account_automation_logs`."""

    _BASE_SELECT = """
        SELECT l.*, a.name AS account_name
        FROM public.account_automation_logs l
        LEFT JOIN public.accounts a ON a.id = l.account_id
    """

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_model(row: dict[str, Any]) -> AccountAutomationLog:
        return AccountAutomationLog(
            id=int(row["id"]),
            account_id=int(row["account_id"]),
            rule_type=str(row["rule_type"]),
            effective_date=_as_date(row["effective_date"]),
            status=str(row["status"]),
            base_balance=to_money_number(row["base_balance"]),
            gross_amount=to_money_number(row["gross_amount"]),
            tax_amount=to_money_number(row["tax_amount"]),
            net_amount=to_money_number(row["net_amount"]),
            affects_budget=bool(row.get("affects_budget", False)),
            linked_transaction_id=(
                int(row["linked_transaction_id"]) if row.get("linked_transaction_id") is not None else None
            ),
            notes=str(row.get("notes") or ""),
            created_at=_as_dt(row.get("created_at")),
            updated_at=_as_dt(row.get("updated_at")),
            account_name=str(row["account_name"]) if row.get("account_name") is not None else None,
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
            clauses.append("l.account_id = %s")
            params.append(account_id)
        if rule_type is not None:
            clauses.append("l.rule_type = %s")
            params.append(rule_type)
        if not include_skipped:
            clauses.append("l.status = 'applied'")
        sql = self._BASE_SELECT
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY l.effective_date DESC, l.id DESC;"
        with self._cm.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
        return [self._row_to_model(r) for r in rows]

    def get_log(self, log_id: int) -> AccountAutomationLog | None:
        with self._cm.cursor() as cur:
            cur.execute(f"{self._BASE_SELECT} WHERE l.id = %s;", (log_id,))
            row = cur.fetchone()
        return self._row_to_model(row) if row is not None else None

    def get_by_key(
        self,
        account_id: int,
        rule_type: str,
        effective_date: date,
    ) -> AccountAutomationLog | None:
        with self._cm.cursor() as cur:
            cur.execute(
                f"{self._BASE_SELECT} WHERE l.account_id = %s AND l.rule_type = %s AND l.effective_date = %s;",
                (account_id, rule_type, effective_date),
            )
            row = cur.fetchone()
        return self._row_to_model(row) if row is not None else None

    def upsert_log(self, log: AccountAutomationLog) -> AccountAutomationLog:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.account_automation_logs (
                    account_id, rule_type, effective_date, status,
                    base_balance, gross_amount, tax_amount, net_amount,
                    affects_budget, linked_transaction_id, notes, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (user_id, account_id, rule_type, effective_date)
                DO UPDATE SET
                    status = EXCLUDED.status,
                    base_balance = EXCLUDED.base_balance,
                    gross_amount = EXCLUDED.gross_amount,
                    tax_amount = EXCLUDED.tax_amount,
                    net_amount = EXCLUDED.net_amount,
                    affects_budget = EXCLUDED.affects_budget,
                    linked_transaction_id = EXCLUDED.linked_transaction_id,
                    notes = EXCLUDED.notes,
                    updated_at = EXCLUDED.updated_at;
                """,
                (
                    log.account_id,
                    log.rule_type,
                    log.effective_date,
                    log.status,
                    to_money_number(log.base_balance),
                    to_money_number(log.gross_amount),
                    to_money_number(log.tax_amount),
                    to_money_number(log.net_amount),
                    bool(log.affects_budget),
                    log.linked_transaction_id,
                    log.notes,
                    now,
                    now,
                ),
            )
            cur.execute(
                f"{self._BASE_SELECT} WHERE l.account_id = %s AND l.rule_type = %s AND l.effective_date = %s;",
                (log.account_id, log.rule_type, log.effective_date),
            )
            row = cur.fetchone()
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
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.account_automation_logs
                SET gross_amount = %s, tax_amount = %s, net_amount = %s,
                    notes = %s, status = %s, updated_at = %s
                WHERE id = %s
                RETURNING id;
                """,
                (
                    to_money_number(gross_amount),
                    to_money_number(tax_amount),
                    to_money_number(net_amount),
                    notes,
                    status,
                    now,
                    log_id,
                ),
            )
            res = cur.fetchone()
            if res is None:
                raise LookupError(f"Log otomatisasi ID {log_id} tidak ditemukan.")
            cur.execute(f"{self._BASE_SELECT} WHERE l.id = %s;", (log_id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def mark_skipped(self, log_id: int) -> AccountAutomationLog | None:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.account_automation_logs
                SET status = 'skipped',
                    gross_amount = 0,
                    tax_amount = 0,
                    net_amount = 0,
                    linked_transaction_id = NULL,
                    updated_at = %s
                WHERE id = %s
                RETURNING id;
                """,
                (now, log_id),
            )
            res = cur.fetchone()
            if res is None:
                return None
            cur.execute(f"{self._BASE_SELECT} WHERE l.id = %s;", (log_id,))
            row = cur.fetchone()
        return self._row_to_model(row) if row is not None else None

    def delete_log(self, log_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.account_automation_logs WHERE id = %s;", (log_id,))
            return bool(cur.rowcount > 0)


class PostgresRecurringTransactionRepository(RecurringTransactionRepository):
    """Implementasi PostgreSQL / Supabase untuk `recurring_transactions` dan `recurring_occurrences`."""

    _BASE_TEMPLATE_SELECT = """
        SELECT
            rt.*,
            c.name AS category_name,
            a.name AS account_name,
            lp.name AS locked_pocket_name
        FROM public.recurring_transactions rt
        LEFT JOIN public.categories c ON c.id = rt.category_id
        LEFT JOIN public.accounts a ON a.id = rt.account_id
        LEFT JOIN public.locked_pockets lp ON lp.id = rt.locked_pocket_id
    """

    def __init__(self, cm: PostgresConnectionManager) -> None:
        self._cm = cm

    @staticmethod
    def _row_to_template(row: dict[str, Any]) -> RecurringTransaction:
        return RecurringTransaction(
            id=int(row["id"]),
            name=str(row["name"]),
            tx_type=str(row["tx_type"]),
            amount=to_money_number(row["amount"]),
            category_id=int(row["category_id"]) if row.get("category_id") is not None else None,
            account_id=int(row["account_id"]) if row.get("account_id") is not None else None,
            locked_pocket_id=(
                int(row["locked_pocket_id"]) if row.get("locked_pocket_id") is not None else None
            ),
            due_day=int(row["due_day"]),
            income_source=str(row.get("income_source") or "Lainnya"),
            notes=str(row.get("notes") or ""),
            is_active=bool(row.get("is_active", True)),
            created_at=_as_dt(row.get("created_at")),
            updated_at=_as_dt(row.get("updated_at")),
            category_name=str(row["category_name"]) if row.get("category_name") is not None else None,
            account_name=str(row["account_name"]) if row.get("account_name") is not None else None,
            locked_pocket_name=(
                str(row["locked_pocket_name"]) if row.get("locked_pocket_name") is not None else None
            ),
        )

    @staticmethod
    def _row_to_occurrence(row: dict[str, Any]) -> RecurringOccurrence:
        raw_dt = row.get("action_date")
        return RecurringOccurrence(
            id=int(row["id"]),
            template_id=int(row["template_id"]),
            year=int(row["year"]),
            month=int(row["month"]),
            status=str(row["status"]),
            action_date=_as_date(raw_dt) if raw_dt is not None else None,
            linked_transaction_id=(
                int(row["linked_transaction_id"]) if row.get("linked_transaction_id") is not None else None
            ),
            linked_income_id=(
                int(row["linked_income_id"]) if row.get("linked_income_id") is not None else None
            ),
            created_at=_as_dt(row.get("created_at")),
            updated_at=_as_dt(row.get("updated_at")),
        )

    def list_templates(self, *, active_only: bool = False) -> list[RecurringTransaction]:
        sql = self._BASE_TEMPLATE_SELECT
        if active_only:
            sql += " WHERE rt.is_active = TRUE"
        sql += " ORDER BY rt.due_day ASC, rt.id ASC;"
        with self._cm.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
        return [self._row_to_template(r) for r in rows]

    def get_template(self, template_id: int) -> RecurringTransaction | None:
        with self._cm.cursor() as cur:
            cur.execute(f"{self._BASE_TEMPLATE_SELECT} WHERE rt.id = %s;", (template_id,))
            row = cur.fetchone()
        return self._row_to_template(row) if row is not None else None

    def create_template(self, template: RecurringTransaction) -> RecurringTransaction:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.recurring_transactions (
                    name, tx_type, amount, category_id, account_id, locked_pocket_id,
                    due_day, income_source, notes, is_active, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id;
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
                    bool(template.is_active),
                    now,
                    now,
                ),
            )
            new_id = int(cur.fetchone()["id"])
            cur.execute(f"{self._BASE_TEMPLATE_SELECT} WHERE rt.id = %s;", (new_id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_template(row)

    def update_template(self, template: RecurringTransaction) -> RecurringTransaction:
        if template.id is None:
            raise ValueError("ID transaksi rutin wajib diisi.")
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                UPDATE public.recurring_transactions
                SET name = %s, tx_type = %s, amount = %s, category_id = %s, account_id = %s,
                    locked_pocket_id = %s, due_day = %s, income_source = %s, notes = %s,
                    is_active = %s, updated_at = %s
                WHERE id = %s
                RETURNING id;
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
                    bool(template.is_active),
                    now,
                    template.id,
                ),
            )
            res = cur.fetchone()
            if res is None:
                raise LookupError(f"Template transaksi rutin ID {template.id} tidak ditemukan.")
            cur.execute(f"{self._BASE_TEMPLATE_SELECT} WHERE rt.id = %s;", (template.id,))
            row = cur.fetchone()
        assert row is not None
        return self._row_to_template(row)

    def delete_template(self, template_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.recurring_transactions WHERE id = %s;", (template_id,))
            return bool(cur.rowcount > 0)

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
            clauses.append("year = %s")
            params.append(int(year))
        if month is not None:
            clauses.append("month = %s")
            params.append(int(month))
        if template_id is not None:
            clauses.append("template_id = %s")
            params.append(int(template_id))
        sql = "SELECT * FROM public.recurring_occurrences"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY year DESC, month DESC, id DESC;"
        with self._cm.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
        return [self._row_to_occurrence(r) for r in rows]

    def upsert_occurrence(self, occ: RecurringOccurrence) -> RecurringOccurrence:
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.recurring_occurrences (
                    template_id, year, month, status, action_date,
                    linked_transaction_id, linked_income_id, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (user_id, template_id, year, month)
                DO UPDATE SET
                    status = EXCLUDED.status,
                    action_date = EXCLUDED.action_date,
                    linked_transaction_id = EXCLUDED.linked_transaction_id,
                    linked_income_id = EXCLUDED.linked_income_id,
                    updated_at = EXCLUDED.updated_at
                RETURNING *;
                """,
                (
                    occ.template_id,
                    int(occ.year),
                    int(occ.month),
                    occ.status,
                    occ.action_date,
                    occ.linked_transaction_id,
                    occ.linked_income_id,
                    now,
                    now,
                ),
            )
            row = cur.fetchone()
        assert row is not None
        return self._row_to_occurrence(row)

    def delete_occurrence(self, occurrence_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.recurring_occurrences WHERE id = %s;", (occurrence_id,))
            return bool(cur.rowcount > 0)


class PostgresCategoryKeywordRepository(CategoryKeywordRepository):
    """Implementasi PostgreSQL / Supabase untuk `public.category_keywords`."""

    def __init__(self, conn_manager: PostgresConnectionManager) -> None:
        self._cm = conn_manager

    @staticmethod
    def _row_to_model(row: dict[str, Any]) -> CategoryKeyword:
        return CategoryKeyword(
            id=int(row["id"]),
            keyword=str(row["keyword"]),
            category_id=int(row["category_id"]),
            category_name=str(row["category_name"]) if row.get("category_name") is not None else None,
            created_at=_as_dt(row.get("created_at")),
            updated_at=_as_dt(row.get("updated_at")),
        )

    def list_all(self) -> list[CategoryKeyword]:
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT ck.id, ck.keyword, ck.category_id, c.name AS category_name,
                       ck.created_at, ck.updated_at
                FROM public.category_keywords ck
                LEFT JOIN public.categories c ON c.id = ck.category_id
                ORDER BY ck.keyword ASC;
                """
            )
            rows = cur.fetchall()
        return [self._row_to_model(r) for r in rows]

    def get_by_keyword(self, keyword: str) -> CategoryKeyword | None:
        clean_kw = str(keyword or "").strip().lower()
        if not clean_kw:
            return None
        with self._cm.cursor() as cur:
            cur.execute(
                """
                SELECT ck.id, ck.keyword, ck.category_id, c.name AS category_name,
                       ck.created_at, ck.updated_at
                FROM public.category_keywords ck
                LEFT JOIN public.categories c ON c.id = ck.category_id
                WHERE LOWER(ck.keyword) = LOWER(%s)
                LIMIT 1;
                """,
                (clean_kw,),
            )
            row = cur.fetchone()
        return self._row_to_model(row) if row else None

    def upsert(self, keyword: str, category_id: int) -> CategoryKeyword:
        clean_kw = str(keyword or "").strip().lower()
        if not clean_kw:
            raise ValueError("Kata kunci tidak boleh kosong.")
        now = _utc_now()
        with self._cm.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.category_keywords (keyword, category_id, created_at, updated_at)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (user_id, keyword)
                DO UPDATE SET
                    category_id = EXCLUDED.category_id,
                    updated_at = EXCLUDED.updated_at
                RETURNING id;
                """,
                (clean_kw, int(category_id), now, now),
            )
            inserted = cur.fetchone()
            assert inserted is not None
            cur.execute(
                """
                SELECT ck.id, ck.keyword, ck.category_id, c.name AS category_name,
                       ck.created_at, ck.updated_at
                FROM public.category_keywords ck
                LEFT JOIN public.categories c ON c.id = ck.category_id
                WHERE ck.id = %s;
                """,
                (int(inserted["id"]),),
            )
            row = cur.fetchone()
        assert row is not None
        return self._row_to_model(row)

    def delete(self, keyword_id: int) -> bool:
        with self._cm.cursor() as cur:
            cur.execute("DELETE FROM public.category_keywords WHERE id = %s;", (int(keyword_id),))
            return bool(cur.rowcount > 0)




