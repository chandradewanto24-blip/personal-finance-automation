"""Inisialisasi dan migrasi skema SQLite yang idempotent (aman dijalankan ulang).

Source of Truth:
- `budget_periods`: konfigurasi target bulanan, harian, dan aturan reward per bulan.
- `categories`: daftar kategori pengeluaran.
- `transactions`: catatan transaksi sumber (mendukung soft delete via `deleted_at`).
- `application_settings`: konfigurasi threshold KPI dan default sistem.

Catatan arsitektur:
Tabel `daily_budget_snapshots` sengaja TIDAK dibuat pada Phase 1. Seluruh
rollover harian, agregasi mingguan, bulanan, forecast, KPI, dan reward dihitung
secara deterministik langsung dari `transactions` dan `budget_periods` untuk
menghindari ketidakkonsistenan data turunan saat transaksi masa lalu diubah.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from config.settings import DEFAULT_CATEGORIES, DEFAULT_SETTINGS_RECORDS
from database.connection import SQLiteConnectionManager

MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    (
        "001",
        "create_phase1_core_tables",
        """
        CREATE TABLE IF NOT EXISTS budget_periods (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            year INTEGER NOT NULL CHECK (year >= 2000 AND year <= 2100),
            month INTEGER NOT NULL CHECK (month >= 1 AND month <= 12),
            monthly_budget INTEGER NOT NULL CHECK (monthly_budget > 0),
            default_daily_budget INTEGER NOT NULL CHECK (default_daily_budget > 0),
            savings_percentage INTEGER NOT NULL DEFAULT 80
                CHECK (savings_percentage >= 0 AND savings_percentage <= 100),
            reward_percentage INTEGER NOT NULL DEFAULT 10
                CHECK (reward_percentage >= 0 AND reward_percentage <= 100),
            next_month_buffer_percentage INTEGER NOT NULL DEFAULT 10
                CHECK (next_month_buffer_percentage >= 0 AND next_month_buffer_percentage <= 100),
            maximum_reward INTEGER NOT NULL DEFAULT 100000 CHECK (maximum_reward >= 0),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            CHECK (savings_percentage + reward_percentage + next_month_buffer_percentage = 100),
            UNIQUE (year, month)
        );

        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            transaction_type TEXT NOT NULL DEFAULT 'expense'
                CHECK (transaction_type IN ('expense')),
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            transaction_date TEXT NOT NULL CHECK (length(transaction_date) = 10),
            transaction_type TEXT NOT NULL DEFAULT 'expense'
                CHECK (transaction_type IN ('expense')),
            amount INTEGER NOT NULL CHECK (amount > 0),
            category_id INTEGER NULL REFERENCES categories(id) ON DELETE RESTRICT,
            description TEXT NOT NULL DEFAULT '',
            is_reward INTEGER NOT NULL DEFAULT 0 CHECK (is_reward IN (0, 1)),
            is_complete INTEGER NOT NULL DEFAULT 1 CHECK (is_complete IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT NULL
        );

        CREATE TABLE IF NOT EXISTS application_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_categories_active_type
            ON categories (is_active, transaction_type);

        CREATE INDEX IF NOT EXISTS idx_transactions_date
            ON transactions (transaction_date);

        CREATE INDEX IF NOT EXISTS idx_transactions_active_date
            ON transactions (deleted_at, transaction_date);

        CREATE INDEX IF NOT EXISTS idx_transactions_category
            ON transactions (category_id);
        """,
    ),
)


def _apply_migration_002_period_closing(conn) -> None:
    """Menambahkan kolom `period_closed` dan `closed_at` ke `budget_periods` secara idempotent."""
    existing_cols = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(budget_periods);").fetchall()
    }
    if "period_closed" not in existing_cols:
        conn.execute(
            """
            ALTER TABLE budget_periods
            ADD COLUMN period_closed INTEGER NOT NULL DEFAULT 0
                CHECK (period_closed IN (0, 1));
            """
        )
    if "closed_at" not in existing_cols:
        conn.execute(
            """
            ALTER TABLE budget_periods
            ADD COLUMN closed_at TEXT NULL;
            """
        )


def _apply_migration_003_phase2_ledger(conn) -> None:
    """Menambahkan tabel personal ledger Phase 2 dan kolom rollover/automation secara idempotent."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            account_type TEXT NOT NULL
                CHECK (account_type IN ('bank', 'ewallet', 'cash', 'savings', 'reward_wallet')),
            initial_balance INTEGER NOT NULL DEFAULT 0 CHECK (initial_balance >= 0),
            current_balance INTEGER NOT NULL DEFAULT 0,
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS income_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            period_id INTEGER NULL REFERENCES budget_periods(id) ON DELETE SET NULL,
            account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
            date TEXT NOT NULL CHECK (length(date) = 10),
            amount INTEGER NOT NULL CHECK (amount > 0),
            source TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            is_deleted INTEGER NOT NULL DEFAULT 0 CHECK (is_deleted IN (0, 1)),
            idempotency_hash TEXT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS account_transfers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            from_account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
            to_account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
            date TEXT NOT NULL CHECK (length(date) = 10),
            amount INTEGER NOT NULL CHECK (amount > 0),
            fee_amount INTEGER NOT NULL DEFAULT 0 CHECK (fee_amount >= 0),
            fee_transaction_id INTEGER NULL REFERENCES transactions(id) ON DELETE SET NULL,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            CHECK (from_account_id != to_account_id)
        );

        CREATE TABLE IF NOT EXISTS balance_reconciliations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
            date TEXT NOT NULL CHECK (length(date) = 10),
            system_balance INTEGER NOT NULL,
            actual_balance INTEGER NOT NULL CHECK (actual_balance >= 0),
            discrepancy_amount INTEGER NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        """
    )

    period_cols = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(budget_periods);").fetchall()
    }
    if "rollover_release_percentage" not in period_cols:
        conn.execute(
            """
            ALTER TABLE budget_periods
            ADD COLUMN rollover_release_percentage INTEGER NOT NULL DEFAULT 100
                CHECK (rollover_release_percentage >= 0 AND rollover_release_percentage <= 100);
            """
        )
    if "max_daily_rollover_cap" not in period_cols:
        conn.execute(
            """
            ALTER TABLE budget_periods
            ADD COLUMN max_daily_rollover_cap INTEGER NULL
                CHECK (max_daily_rollover_cap IS NULL OR max_daily_rollover_cap > 0);
            """
        )
    if "protected_savings_buffer" not in period_cols:
        conn.execute(
            """
            ALTER TABLE budget_periods
            ADD COLUMN protected_savings_buffer INTEGER NOT NULL DEFAULT 0
                CHECK (protected_savings_buffer >= 0);
            """
        )
    if "reward_disbursed_at" not in period_cols:
        conn.execute(
            """
            ALTER TABLE budget_periods
            ADD COLUMN reward_disbursed_at TEXT NULL;
            """
        )

    tx_cols = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(transactions);").fetchall()
    }
    if "account_id" not in tx_cols:
        conn.execute(
            """
            ALTER TABLE transactions
            ADD COLUMN account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL;
            """
        )
    if "idempotency_hash" not in tx_cols:
        conn.execute(
            """
            ALTER TABLE transactions
            ADD COLUMN idempotency_hash TEXT NULL;
            """
        )

    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_accounts_active_type
            ON accounts (is_active, account_type);

        CREATE INDEX IF NOT EXISTS idx_income_entries_date
            ON income_entries (date);

        CREATE INDEX IF NOT EXISTS idx_income_entries_account
            ON income_entries (account_id, is_deleted);

        CREATE UNIQUE INDEX IF NOT EXISTS idx_income_entries_idempotency_hash
            ON income_entries (idempotency_hash)
            WHERE idempotency_hash IS NOT NULL AND is_deleted = 0;

        CREATE INDEX IF NOT EXISTS idx_transfers_date
            ON account_transfers (date);

        CREATE INDEX IF NOT EXISTS idx_transfers_accounts
            ON account_transfers (from_account_id, to_account_id);

        CREATE INDEX IF NOT EXISTS idx_reconciliations_account_date
            ON balance_reconciliations (account_id, date);

        CREATE INDEX IF NOT EXISTS idx_transactions_account
            ON transactions (account_id);

        CREATE UNIQUE INDEX IF NOT EXISTS idx_transactions_idempotency_hash
            ON transactions (idempotency_hash)
            WHERE idempotency_hash IS NOT NULL AND deleted_at IS NULL;
        """
    )


def _apply_migration_004_planner_talangan_wealth(conn) -> None:
    """Menambahkan kolom funding_mode dan tabel Visual Budget Planner, Talangan/Split Bill, serta Kekayaan & Net Worth."""
    period_cols = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(budget_periods);").fetchall()
    }
    if "funding_mode" not in period_cols:
        conn.execute(
            """
            ALTER TABLE budget_periods
            ADD COLUMN funding_mode TEXT NOT NULL DEFAULT 'manual'
                CHECK (funding_mode IN ('manual', 'accounts'));
            """
        )

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS budget_allocations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            year INTEGER NOT NULL CHECK (year >= 2000 AND year <= 2100),
            month INTEGER NOT NULL CHECK (month >= 1 AND month <= 12),
            category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
            percentage INTEGER NOT NULL DEFAULT 0 CHECK (percentage >= 0 AND percentage <= 100),
            allocated_amount INTEGER NOT NULL DEFAULT 0 CHECK (allocated_amount >= 0),
            updated_at TEXT NOT NULL,
            UNIQUE (year, month, category_id)
        );

        CREATE TABLE IF NOT EXISTS budget_funding_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            year INTEGER NOT NULL CHECK (year >= 2000 AND year <= 2100),
            month INTEGER NOT NULL CHECK (month >= 1 AND month <= 12),
            account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            percentage INTEGER NOT NULL DEFAULT 0 CHECK (percentage >= 0 AND percentage <= 100),
            drawn_amount INTEGER NOT NULL DEFAULT 0 CHECK (drawn_amount >= 0),
            updated_at TEXT NOT NULL,
            UNIQUE (year, month, account_id)
        );

        CREATE TABLE IF NOT EXISTS reimbursements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            direction TEXT NOT NULL CHECK (direction IN ('receivable', 'payable')),
            transaction_date TEXT NOT NULL CHECK (length(transaction_date) = 10),
            counterparty TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            category_id INTEGER NULL REFERENCES categories(id) ON DELETE SET NULL,
            total_amount INTEGER NOT NULL CHECK (total_amount > 0),
            personal_share INTEGER NOT NULL DEFAULT 0 CHECK (personal_share >= 0),
            reimbursable_amount INTEGER NOT NULL CHECK (reimbursable_amount > 0),
            split_count INTEGER NOT NULL DEFAULT 1 CHECK (split_count >= 1),
            account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL,
            linked_transaction_id INTEGER NULL REFERENCES transactions(id) ON DELETE SET NULL,
            status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'settled')),
            settlement_account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL,
            settlement_date TEXT NULL,
            settled_at TEXT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT NULL
        );

        CREATE TABLE IF NOT EXISTS wealth_assets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_group TEXT NOT NULL CHECK (asset_group IN ('investment', 'fixed')),
            category TEXT NOT NULL,
            name TEXT NOT NULL,
            current_value INTEGER NOT NULL DEFAULT 0 CHECK (current_value >= 0),
            acquisition_value INTEGER NOT NULL DEFAULT 0 CHECK (acquisition_value >= 0),
            updated_date TEXT NOT NULL CHECK (length(updated_date) = 10),
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS wealth_liabilities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            liability_group TEXT NOT NULL CHECK (liability_group IN ('short_term', 'long_term')),
            category TEXT NOT NULL,
            name TEXT NOT NULL,
            remaining_amount INTEGER NOT NULL DEFAULT 0 CHECK (remaining_amount >= 0),
            monthly_installment INTEGER NOT NULL DEFAULT 0 CHECK (monthly_installment >= 0),
            due_date TEXT NULL,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS net_worth_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            year INTEGER NOT NULL CHECK (year >= 2000 AND year <= 2100),
            month INTEGER NOT NULL CHECK (month >= 1 AND month <= 12),
            snapshot_date TEXT NOT NULL CHECK (length(snapshot_date) = 10),
            cash_assets INTEGER NOT NULL DEFAULT 0,
            investment_assets INTEGER NOT NULL DEFAULT 0,
            fixed_assets INTEGER NOT NULL DEFAULT 0,
            total_assets INTEGER NOT NULL DEFAULT 0,
            short_term_liabilities INTEGER NOT NULL DEFAULT 0,
            long_term_liabilities INTEGER NOT NULL DEFAULT 0,
            total_liabilities INTEGER NOT NULL DEFAULT 0,
            net_worth INTEGER NOT NULL DEFAULT 0,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (year, month)
        );

        CREATE INDEX IF NOT EXISTS idx_budget_alloc_ym
            ON budget_allocations (year, month);

        CREATE INDEX IF NOT EXISTS idx_budget_funding_ym
            ON budget_funding_sources (year, month);

        CREATE INDEX IF NOT EXISTS idx_reimbursements_status
            ON reimbursements (deleted_at, status, direction);

        CREATE INDEX IF NOT EXISTS idx_reimbursements_accounts
            ON reimbursements (account_id, settlement_account_id);

        CREATE INDEX IF NOT EXISTS idx_wealth_assets_group
            ON wealth_assets (asset_group);

        CREATE INDEX IF NOT EXISTS idx_wealth_liabilities_group
            ON wealth_liabilities (liability_group);

        CREATE INDEX IF NOT EXISTS idx_nw_snapshots_ym
            ON net_worth_snapshots (year, month);
        """
    )


def _rebuild_sqlite_table(
    conn,
    table_name: str,
    create_new_sql: str,
    columns: tuple[str, ...],
) -> None:
    """Membangun ulang satu tabel SQLite ke tipe kolom baru sambil menjaga seluruh baris dan ID."""
    cols_csv = ", ".join(columns)
    tmp_name = f"{table_name}__mig005_new"
    conn.execute(f"DROP TABLE IF EXISTS {tmp_name};")
    conn.execute(create_new_sql.format(table=tmp_name))
    conn.execute(f"INSERT INTO {tmp_name} ({cols_csv}) SELECT {cols_csv} FROM {table_name};")
    conn.execute(f"DROP TABLE {table_name};")
    conn.execute(f"ALTER TABLE {tmp_name} RENAME TO {table_name};")


def _apply_migration_005_decimal_and_financial_goals(conn) -> None:
    """Migrasi aman ke presisi 2 desimal (REAL) untuk seluruh nominal uang dan tambah tabel financial_goals."""
    tx_cols = {
        str(row["name"]): str(row["type"]).upper()
        for row in conn.execute("PRAGMA table_info(transactions);").fetchall()
    }
    if tx_cols.get("amount") != "REAL":
        conn.commit()
        conn.execute("PRAGMA foreign_keys = OFF;")
        try:
            conn.execute("BEGIN TRANSACTION;")
            _rebuild_sqlite_table(
                conn,
                "budget_periods",
                """
                CREATE TABLE {table} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    year INTEGER NOT NULL CHECK (year >= 2000 AND year <= 2100),
                    month INTEGER NOT NULL CHECK (month >= 1 AND month <= 12),
                    monthly_budget REAL NOT NULL CHECK (monthly_budget > 0),
                    default_daily_budget REAL NOT NULL CHECK (default_daily_budget > 0),
                    savings_percentage INTEGER NOT NULL DEFAULT 80
                        CHECK (savings_percentage >= 0 AND savings_percentage <= 100),
                    reward_percentage INTEGER NOT NULL DEFAULT 10
                        CHECK (reward_percentage >= 0 AND reward_percentage <= 100),
                    next_month_buffer_percentage INTEGER NOT NULL DEFAULT 10
                        CHECK (next_month_buffer_percentage >= 0 AND next_month_buffer_percentage <= 100),
                    maximum_reward REAL NOT NULL DEFAULT 100000 CHECK (maximum_reward >= 0),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    period_closed INTEGER NOT NULL DEFAULT 0 CHECK (period_closed IN (0, 1)),
                    closed_at TEXT NULL,
                    rollover_release_percentage INTEGER NOT NULL DEFAULT 100
                        CHECK (rollover_release_percentage >= 0 AND rollover_release_percentage <= 100),
                    max_daily_rollover_cap REAL NULL
                        CHECK (max_daily_rollover_cap IS NULL OR max_daily_rollover_cap > 0),
                    protected_savings_buffer REAL NOT NULL DEFAULT 0 CHECK (protected_savings_buffer >= 0),
                    reward_disbursed_at TEXT NULL,
                    funding_mode TEXT NOT NULL DEFAULT 'manual' CHECK (funding_mode IN ('manual', 'accounts')),
                    CHECK (savings_percentage + reward_percentage + next_month_buffer_percentage = 100),
                    UNIQUE (year, month)
                );
                """,
                (
                    "id",
                    "year",
                    "month",
                    "monthly_budget",
                    "default_daily_budget",
                    "savings_percentage",
                    "reward_percentage",
                    "next_month_buffer_percentage",
                    "maximum_reward",
                    "created_at",
                    "updated_at",
                    "period_closed",
                    "closed_at",
                    "rollover_release_percentage",
                    "max_daily_rollover_cap",
                    "protected_savings_buffer",
                    "reward_disbursed_at",
                    "funding_mode",
                ),
            )

            _rebuild_sqlite_table(
                conn,
                "accounts",
                """
                CREATE TABLE {table} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    account_type TEXT NOT NULL
                        CHECK (account_type IN ('bank', 'ewallet', 'cash', 'savings', 'reward_wallet')),
                    initial_balance REAL NOT NULL DEFAULT 0 CHECK (initial_balance >= 0),
                    current_balance REAL NOT NULL DEFAULT 0,
                    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """,
                (
                    "id",
                    "name",
                    "account_type",
                    "initial_balance",
                    "current_balance",
                    "is_active",
                    "created_at",
                    "updated_at",
                ),
            )

            _rebuild_sqlite_table(
                conn,
                "transactions",
                """
                CREATE TABLE {table} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    transaction_date TEXT NOT NULL CHECK (length(transaction_date) = 10),
                    transaction_type TEXT NOT NULL DEFAULT 'expense'
                        CHECK (transaction_type IN ('expense')),
                    amount REAL NOT NULL CHECK (amount > 0),
                    category_id INTEGER NULL REFERENCES categories(id) ON DELETE RESTRICT,
                    description TEXT NOT NULL DEFAULT '',
                    is_reward INTEGER NOT NULL DEFAULT 0 CHECK (is_reward IN (0, 1)),
                    is_complete INTEGER NOT NULL DEFAULT 1 CHECK (is_complete IN (0, 1)),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    deleted_at TEXT NULL,
                    account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL,
                    idempotency_hash TEXT NULL
                );
                """,
                (
                    "id",
                    "transaction_date",
                    "transaction_type",
                    "amount",
                    "category_id",
                    "description",
                    "is_reward",
                    "is_complete",
                    "created_at",
                    "updated_at",
                    "deleted_at",
                    "account_id",
                    "idempotency_hash",
                ),
            )

            _rebuild_sqlite_table(
                conn,
                "income_entries",
                """
                CREATE TABLE {table} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    period_id INTEGER NULL REFERENCES budget_periods(id) ON DELETE SET NULL,
                    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
                    date TEXT NOT NULL CHECK (length(date) = 10),
                    amount REAL NOT NULL CHECK (amount > 0),
                    source TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    is_deleted INTEGER NOT NULL DEFAULT 0 CHECK (is_deleted IN (0, 1)),
                    idempotency_hash TEXT NULL,
                    created_at TEXT NOT NULL
                );
                """,
                (
                    "id",
                    "period_id",
                    "account_id",
                    "date",
                    "amount",
                    "source",
                    "notes",
                    "is_deleted",
                    "idempotency_hash",
                    "created_at",
                ),
            )

            _rebuild_sqlite_table(
                conn,
                "account_transfers",
                """
                CREATE TABLE {table} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    from_account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
                    to_account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
                    date TEXT NOT NULL CHECK (length(date) = 10),
                    amount REAL NOT NULL CHECK (amount > 0),
                    fee_amount REAL NOT NULL DEFAULT 0 CHECK (fee_amount >= 0),
                    fee_transaction_id INTEGER NULL REFERENCES transactions(id) ON DELETE SET NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    CHECK (from_account_id != to_account_id)
                );
                """,
                (
                    "id",
                    "from_account_id",
                    "to_account_id",
                    "date",
                    "amount",
                    "fee_amount",
                    "fee_transaction_id",
                    "notes",
                    "created_at",
                ),
            )

            _rebuild_sqlite_table(
                conn,
                "balance_reconciliations",
                """
                CREATE TABLE {table} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
                    date TEXT NOT NULL CHECK (length(date) = 10),
                    system_balance REAL NOT NULL,
                    actual_balance REAL NOT NULL CHECK (actual_balance >= 0),
                    discrepancy_amount REAL NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """,
                (
                    "id",
                    "account_id",
                    "date",
                    "system_balance",
                    "actual_balance",
                    "discrepancy_amount",
                    "notes",
                    "created_at",
                ),
            )

            _rebuild_sqlite_table(
                conn,
                "budget_allocations",
                """
                CREATE TABLE {table} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    year INTEGER NOT NULL CHECK (year >= 2000 AND year <= 2100),
                    month INTEGER NOT NULL CHECK (month >= 1 AND month <= 12),
                    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
                    percentage INTEGER NOT NULL DEFAULT 0 CHECK (percentage >= 0 AND percentage <= 100),
                    allocated_amount REAL NOT NULL DEFAULT 0 CHECK (allocated_amount >= 0),
                    updated_at TEXT NOT NULL,
                    UNIQUE (year, month, category_id)
                );
                """,
                ("id", "year", "month", "category_id", "percentage", "allocated_amount", "updated_at"),
            )

            _rebuild_sqlite_table(
                conn,
                "budget_funding_sources",
                """
                CREATE TABLE {table} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    year INTEGER NOT NULL CHECK (year >= 2000 AND year <= 2100),
                    month INTEGER NOT NULL CHECK (month >= 1 AND month <= 12),
                    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                    percentage INTEGER NOT NULL DEFAULT 0 CHECK (percentage >= 0 AND percentage <= 100),
                    drawn_amount REAL NOT NULL DEFAULT 0 CHECK (drawn_amount >= 0),
                    updated_at TEXT NOT NULL,
                    UNIQUE (year, month, account_id)
                );
                """,
                ("id", "year", "month", "account_id", "percentage", "drawn_amount", "updated_at"),
            )

            _rebuild_sqlite_table(
                conn,
                "reimbursements",
                """
                CREATE TABLE {table} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    direction TEXT NOT NULL CHECK (direction IN ('receivable', 'payable')),
                    transaction_date TEXT NOT NULL CHECK (length(transaction_date) = 10),
                    counterparty TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    category_id INTEGER NULL REFERENCES categories(id) ON DELETE SET NULL,
                    total_amount REAL NOT NULL CHECK (total_amount > 0),
                    personal_share REAL NOT NULL DEFAULT 0 CHECK (personal_share >= 0),
                    reimbursable_amount REAL NOT NULL CHECK (reimbursable_amount > 0),
                    split_count INTEGER NOT NULL DEFAULT 1 CHECK (split_count >= 1),
                    account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL,
                    linked_transaction_id INTEGER NULL REFERENCES transactions(id) ON DELETE SET NULL,
                    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'settled')),
                    settlement_account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL,
                    settlement_date TEXT NULL,
                    settled_at TEXT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    deleted_at TEXT NULL
                );
                """,
                (
                    "id",
                    "direction",
                    "transaction_date",
                    "counterparty",
                    "description",
                    "category_id",
                    "total_amount",
                    "personal_share",
                    "reimbursable_amount",
                    "split_count",
                    "account_id",
                    "linked_transaction_id",
                    "status",
                    "settlement_account_id",
                    "settlement_date",
                    "settled_at",
                    "created_at",
                    "updated_at",
                    "deleted_at",
                ),
            )

            _rebuild_sqlite_table(
                conn,
                "wealth_assets",
                """
                CREATE TABLE {table} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    asset_group TEXT NOT NULL CHECK (asset_group IN ('investment', 'fixed')),
                    category TEXT NOT NULL,
                    name TEXT NOT NULL,
                    current_value REAL NOT NULL DEFAULT 0 CHECK (current_value >= 0),
                    acquisition_value REAL NOT NULL DEFAULT 0 CHECK (acquisition_value >= 0),
                    updated_date TEXT NOT NULL CHECK (length(updated_date) = 10),
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """,
                (
                    "id",
                    "asset_group",
                    "category",
                    "name",
                    "current_value",
                    "acquisition_value",
                    "updated_date",
                    "notes",
                    "created_at",
                    "updated_at",
                ),
            )

            _rebuild_sqlite_table(
                conn,
                "wealth_liabilities",
                """
                CREATE TABLE {table} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    liability_group TEXT NOT NULL CHECK (liability_group IN ('short_term', 'long_term')),
                    category TEXT NOT NULL,
                    name TEXT NOT NULL,
                    remaining_amount REAL NOT NULL DEFAULT 0 CHECK (remaining_amount >= 0),
                    monthly_installment REAL NOT NULL DEFAULT 0 CHECK (monthly_installment >= 0),
                    due_date TEXT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """,
                (
                    "id",
                    "liability_group",
                    "category",
                    "name",
                    "remaining_amount",
                    "monthly_installment",
                    "due_date",
                    "notes",
                    "created_at",
                    "updated_at",
                ),
            )

            _rebuild_sqlite_table(
                conn,
                "net_worth_snapshots",
                """
                CREATE TABLE {table} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    year INTEGER NOT NULL CHECK (year >= 2000 AND year <= 2100),
                    month INTEGER NOT NULL CHECK (month >= 1 AND month <= 12),
                    snapshot_date TEXT NOT NULL CHECK (length(snapshot_date) = 10),
                    cash_assets REAL NOT NULL DEFAULT 0,
                    investment_assets REAL NOT NULL DEFAULT 0,
                    fixed_assets REAL NOT NULL DEFAULT 0,
                    total_assets REAL NOT NULL DEFAULT 0,
                    short_term_liabilities REAL NOT NULL DEFAULT 0,
                    long_term_liabilities REAL NOT NULL DEFAULT 0,
                    total_liabilities REAL NOT NULL DEFAULT 0,
                    net_worth REAL NOT NULL DEFAULT 0,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE (year, month)
                );
                """,
                (
                    "id",
                    "year",
                    "month",
                    "snapshot_date",
                    "cash_assets",
                    "investment_assets",
                    "fixed_assets",
                    "total_assets",
                    "short_term_liabilities",
                    "long_term_liabilities",
                    "total_liabilities",
                    "net_worth",
                    "notes",
                    "created_at",
                    "updated_at",
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.execute("PRAGMA foreign_keys = ON;")

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS financial_goals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'Target Lainnya',
            target_amount REAL NOT NULL CHECK (target_amount > 0),
            current_amount REAL NOT NULL DEFAULT 0 CHECK (current_amount >= 0),
            monthly_contribution REAL NOT NULL DEFAULT 0 CHECK (monthly_contribution >= 0),
            target_date TEXT NULL,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_transactions_date
            ON transactions (transaction_date);
        CREATE INDEX IF NOT EXISTS idx_transactions_active_date
            ON transactions (deleted_at, transaction_date);
        CREATE INDEX IF NOT EXISTS idx_transactions_category
            ON transactions (category_id);
        CREATE INDEX IF NOT EXISTS idx_transactions_account
            ON transactions (account_id);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_transactions_idempotency_hash
            ON transactions (idempotency_hash)
            WHERE idempotency_hash IS NOT NULL AND deleted_at IS NULL;

        CREATE INDEX IF NOT EXISTS idx_accounts_active_type
            ON accounts (is_active, account_type);
        CREATE INDEX IF NOT EXISTS idx_income_entries_date
            ON income_entries (date);
        CREATE INDEX IF NOT EXISTS idx_income_entries_account
            ON income_entries (account_id, is_deleted);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_income_entries_idempotency_hash
            ON income_entries (idempotency_hash)
            WHERE idempotency_hash IS NOT NULL AND is_deleted = 0;
        CREATE INDEX IF NOT EXISTS idx_transfers_date
            ON account_transfers (date);
        CREATE INDEX IF NOT EXISTS idx_transfers_accounts
            ON account_transfers (from_account_id, to_account_id);
        CREATE INDEX IF NOT EXISTS idx_reconciliations_account_date
            ON balance_reconciliations (account_id, date);
        CREATE INDEX IF NOT EXISTS idx_budget_alloc_ym
            ON budget_allocations (year, month);
        CREATE INDEX IF NOT EXISTS idx_budget_funding_ym
            ON budget_funding_sources (year, month);
        CREATE INDEX IF NOT EXISTS idx_reimbursements_status
            ON reimbursements (deleted_at, status, direction);
        CREATE INDEX IF NOT EXISTS idx_reimbursements_accounts
            ON reimbursements (account_id, settlement_account_id);
        CREATE INDEX IF NOT EXISTS idx_wealth_assets_group
            ON wealth_assets (asset_group);
        CREATE INDEX IF NOT EXISTS idx_wealth_liabilities_group
            ON wealth_liabilities (liability_group);
        CREATE INDEX IF NOT EXISTS idx_nw_snapshots_ym
            ON net_worth_snapshots (year, month);
        CREATE INDEX IF NOT EXISTS idx_financial_goals_category
            ON financial_goals (category);
        """
    )


def _apply_migration_006_precision_fintech_upgrade(conn) -> None:
    """Migrasi 006: cutoff tanggal mulai efektif, Pos Terkunci, Split Bill, Utang/Piutang cicilan, dan ekstensi Kekayaan."""
    def _col_names(table: str) -> set[str]:
        return {str(r["name"]) for r in conn.execute(f"PRAGMA table_info({table});").fetchall()}

    bp_cols = _col_names("budget_periods")
    if "effective_start_date" not in bp_cols:
        conn.execute("ALTER TABLE budget_periods ADD COLUMN effective_start_date TEXT NULL;")

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS locked_pockets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            pocket_type TEXT NOT NULL DEFAULT 'savings_buffer'
                CHECK (pocket_type IN ('savings_buffer', 'routine_obligation', 'other')),
            allocated_amount REAL NOT NULL DEFAULT 0 CHECK (allocated_amount >= 0),
            account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL,
            notes TEXT NOT NULL DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS split_bills (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            transaction_date TEXT NOT NULL CHECK (length(transaction_date) = 10),
            merchant TEXT NOT NULL DEFAULT '',
            category_id INTEGER NULL REFERENCES categories(id) ON DELETE SET NULL,
            payer_type TEXT NOT NULL DEFAULT 'self' CHECK (payer_type IN ('self', 'other')),
            payer_name TEXT NOT NULL DEFAULT 'Saya',
            account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL,
            subtotal REAL NOT NULL DEFAULT 0 CHECK (subtotal >= 0),
            tax_amount REAL NOT NULL DEFAULT 0 CHECK (tax_amount >= 0),
            service_amount REAL NOT NULL DEFAULT 0 CHECK (service_amount >= 0),
            fee_amount REAL NOT NULL DEFAULT 0 CHECK (fee_amount >= 0),
            discount_amount REAL NOT NULL DEFAULT 0 CHECK (discount_amount >= 0),
            grand_total REAL NOT NULL DEFAULT 0 CHECK (grand_total >= 0),
            personal_share REAL NOT NULL DEFAULT 0 CHECK (personal_share >= 0),
            distribution_mode TEXT NOT NULL DEFAULT 'proportional' CHECK (distribution_mode IN ('proportional', 'equal')),
            participants_json TEXT NOT NULL DEFAULT '[]',
            shares_json TEXT NOT NULL DEFAULT '[]',
            linked_transaction_id INTEGER NULL REFERENCES transactions(id) ON DELETE SET NULL,
            destination_account_info TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            deleted_at TEXT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS split_bill_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            split_bill_id INTEGER NOT NULL REFERENCES split_bills(id) ON DELETE CASCADE,
            item_name TEXT NOT NULL,
            qty REAL NOT NULL DEFAULT 1 CHECK (qty > 0),
            unit_price REAL NOT NULL DEFAULT 0 CHECK (unit_price >= 0),
            subtotal REAL NOT NULL DEFAULT 0 CHECK (subtotal >= 0),
            assignments_json TEXT NOT NULL DEFAULT '[]'
        );

        CREATE TABLE IF NOT EXISTS wealth_custom_categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entity_type TEXT NOT NULL CHECK (entity_type IN ('asset', 'liability', 'goal')),
            name TEXT NOT NULL,
            parent_group TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL,
            UNIQUE (entity_type, name)
        );
        """
    )

    tx_cols = _col_names("transactions")
    if "locked_pocket_id" not in tx_cols:
        conn.execute(
            "ALTER TABLE transactions ADD COLUMN locked_pocket_id INTEGER NULL REFERENCES locked_pockets(id) ON DELETE SET NULL;"
        )
    if "split_bill_id" not in tx_cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN split_bill_id INTEGER NULL;")

    fg_cols = _col_names("financial_goals")
    if "linked_account_id" not in fg_cols:
        conn.execute(
            "ALTER TABLE financial_goals ADD COLUMN linked_account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL;"
        )
    if "linked_pocket_id" not in fg_cols:
        conn.execute(
            "ALTER TABLE financial_goals ADD COLUMN linked_pocket_id INTEGER NULL REFERENCES locked_pockets(id) ON DELETE SET NULL;"
        )
    if "linked_asset_id" not in fg_cols:
        conn.execute(
            "ALTER TABLE financial_goals ADD COLUMN linked_asset_id INTEGER NULL REFERENCES wealth_assets(id) ON DELETE SET NULL;"
        )

    reimb_cols = _col_names("reimbursements")
    if "paid_amount" not in reimb_cols:
        conn.commit()
        conn.execute("PRAGMA foreign_keys = OFF;")
        try:
            conn.execute("BEGIN TRANSACTION;")
            _rebuild_sqlite_table(
                conn,
                "reimbursements",
                """
                CREATE TABLE {table} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    direction TEXT NOT NULL CHECK (direction IN ('receivable', 'payable')),
                    transaction_date TEXT NOT NULL CHECK (length(transaction_date) = 10),
                    counterparty TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    category_id INTEGER NULL REFERENCES categories(id) ON DELETE SET NULL,
                    total_amount REAL NOT NULL CHECK (total_amount > 0),
                    personal_share REAL NOT NULL DEFAULT 0 CHECK (personal_share >= 0),
                    reimbursable_amount REAL NOT NULL CHECK (reimbursable_amount > 0),
                    split_count INTEGER NOT NULL DEFAULT 1 CHECK (split_count >= 1),
                    account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL,
                    linked_transaction_id INTEGER NULL REFERENCES transactions(id) ON DELETE SET NULL,
                    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'partial', 'settled')),
                    settlement_account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL,
                    settlement_date TEXT NULL,
                    settled_at TEXT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    deleted_at TEXT NULL,
                    paid_amount REAL NOT NULL DEFAULT 0 CHECK (paid_amount >= 0),
                    due_date TEXT NULL,
                    debt_category TEXT NOT NULL DEFAULT '',
                    split_bill_id INTEGER NULL
                );
                """,
                (
                    "id",
                    "direction",
                    "transaction_date",
                    "counterparty",
                    "description",
                    "category_id",
                    "total_amount",
                    "personal_share",
                    "reimbursable_amount",
                    "split_count",
                    "account_id",
                    "linked_transaction_id",
                    "status",
                    "settlement_account_id",
                    "settlement_date",
                    "settled_at",
                    "created_at",
                    "updated_at",
                    "deleted_at",
                ),
            )
            conn.execute(
                """
                UPDATE reimbursements
                SET paid_amount = reimbursable_amount
                WHERE status = 'settled' AND paid_amount = 0;
                """
            )
            _rebuild_sqlite_table(
                conn,
                "wealth_assets",
                """
                CREATE TABLE {table} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    asset_group TEXT NOT NULL CHECK (asset_group IN ('liquid', 'investment', 'fixed')),
                    category TEXT NOT NULL,
                    name TEXT NOT NULL,
                    current_value REAL NOT NULL DEFAULT 0 CHECK (current_value >= 0),
                    acquisition_value REAL NOT NULL DEFAULT 0 CHECK (acquisition_value >= 0),
                    updated_date TEXT NOT NULL CHECK (length(updated_date) = 10),
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """,
                (
                    "id",
                    "asset_group",
                    "category",
                    "name",
                    "current_value",
                    "acquisition_value",
                    "updated_date",
                    "notes",
                    "created_at",
                    "updated_at",
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.execute("PRAGMA foreign_keys = ON;")

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS reimbursement_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reimbursement_id INTEGER NOT NULL REFERENCES reimbursements(id) ON DELETE CASCADE,
            account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL,
            payment_date TEXT NOT NULL CHECK (length(payment_date) = 10),
            amount REAL NOT NULL CHECK (amount > 0),
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS wealth_asset_movements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id INTEGER NOT NULL REFERENCES wealth_assets(id) ON DELETE CASCADE,
            movement_type TEXT NOT NULL CHECK (movement_type IN ('topup', 'withdraw', 'revalue')),
            amount REAL NOT NULL DEFAULT 0 CHECK (amount >= 0),
            previous_value REAL NOT NULL DEFAULT 0 CHECK (previous_value >= 0),
            new_value REAL NOT NULL DEFAULT 0 CHECK (new_value >= 0),
            delta_value REAL NOT NULL DEFAULT 0,
            account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL,
            movement_date TEXT NOT NULL CHECK (length(movement_date) = 10),
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS financial_goal_contributions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            goal_id INTEGER NOT NULL REFERENCES financial_goals(id) ON DELETE CASCADE,
            amount REAL NOT NULL CHECK (amount > 0),
            account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL,
            contribution_date TEXT NOT NULL CHECK (length(contribution_date) = 10),
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_transactions_locked_pocket
            ON transactions (locked_pocket_id);
        CREATE INDEX IF NOT EXISTS idx_transactions_split_bill
            ON transactions (split_bill_id);
        CREATE INDEX IF NOT EXISTS idx_reimbursements_status
            ON reimbursements (deleted_at, status, direction);
        CREATE INDEX IF NOT EXISTS idx_reimbursements_accounts
            ON reimbursements (account_id, settlement_account_id);
        CREATE INDEX IF NOT EXISTS idx_reimb_payments_reimb
            ON reimbursement_payments (reimbursement_id);
        CREATE INDEX IF NOT EXISTS idx_split_bills_date
            ON split_bills (deleted_at, transaction_date);
        CREATE INDEX IF NOT EXISTS idx_split_bill_items_sb
            ON split_bill_items (split_bill_id);
        CREATE INDEX IF NOT EXISTS idx_wealth_asset_movements_asset
            ON wealth_asset_movements (asset_id, movement_date);
        CREATE INDEX IF NOT EXISTS idx_goal_contrib_goal
            ON financial_goal_contributions (goal_id, contribution_date);
        """
    )

    # Backfill 1 baris pembayaran bagi catatan lama berstatus 'settled' agar perhitungan saldo akun konsisten
    conn.execute(
        """
        INSERT INTO reimbursement_payments (reimbursement_id, account_id, payment_date, amount, notes, created_at)
        SELECT r.id, r.settlement_account_id, COALESCE(r.settlement_date, r.transaction_date),
               r.reimbursable_amount, 'Pelunasan sebelum migrasi', COALESCE(r.settled_at, r.updated_at)
        FROM reimbursements r
        WHERE r.status = 'settled'
          AND r.settlement_account_id IS NOT NULL
          AND r.deleted_at IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM reimbursement_payments rp WHERE rp.reimbursement_id = r.id
          );
        """
    )


def _apply_migration_007_person_profiles_and_netting(conn: sqlite3.Connection) -> None:
    """Membuat tabel person_profiles untuk profil kontak, alias custom, dan indeks nama pihak."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS person_profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            canonical_name TEXT NOT NULL,
            normalized_key TEXT NOT NULL UNIQUE,
            aliases_json TEXT NOT NULL DEFAULT '[]',
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_person_profiles_key
            ON person_profiles (normalized_key);
        CREATE INDEX IF NOT EXISTS idx_reimbursements_counterparty
            ON reimbursements (deleted_at, counterparty);
        """
    )


def _apply_migration_008_automation_recurring_and_recon_fix(conn: sqlite3.Connection) -> None:
    """Migrasi 008: dukung saldo aktual negatif pada rekonsiliasi, aturan bunga/biaya rekening, dan transaksi rutin."""
    # 1. Pastikan balance_reconciliations menerima actual_balance negatif (-Rp...)
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='balance_reconciliations';"
    ).fetchone()
    if row is not None and "actual_balance >= 0" in str(row["sql"] or ""):
        _rebuild_sqlite_table(
            conn,
            "balance_reconciliations",
            """
            CREATE TABLE {table} (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
                date TEXT NOT NULL CHECK (length(date) = 10),
                system_balance REAL NOT NULL,
                actual_balance REAL NOT NULL,
                discrepancy_amount REAL NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            """,
            (
                "id",
                "account_id",
                "date",
                "system_balance",
                "actual_balance",
                "discrepancy_amount",
                "notes",
                "created_at",
            ),
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_reconciliations_account_date
            ON balance_reconciliations (account_id, date);
            """
        )

    # 2. Tambah kolom aturan dinamis bunga & biaya admin pada accounts secara idempoten
    existing_acc_cols = {
        str(r["name"]) for r in conn.execute("PRAGMA table_info(accounts);").fetchall()
    }
    account_new_cols = (
        ("interest_enabled", "INTEGER NOT NULL DEFAULT 0"),
        ("interest_rate_pa", "REAL NOT NULL DEFAULT 0"),
        ("interest_frequency", "TEXT NOT NULL DEFAULT 'daily'"),
        ("interest_day", "INTEGER NOT NULL DEFAULT 1"),
        ("interest_day_count", "INTEGER NOT NULL DEFAULT 365"),
        ("interest_rounding", "TEXT NOT NULL DEFAULT 'floor_rupiah'"),
        ("interest_start_date", "TEXT"),
        ("interest_tax_mode", "TEXT NOT NULL DEFAULT 'auto_id_7_5m'"),
        ("interest_tax_rate", "REAL NOT NULL DEFAULT 0"),
        ("admin_fee_enabled", "INTEGER NOT NULL DEFAULT 0"),
        ("monthly_admin_fee", "REAL NOT NULL DEFAULT 0"),
        ("admin_fee_day", "INTEGER NOT NULL DEFAULT 1"),
        ("admin_fee_affects_budget", "INTEGER NOT NULL DEFAULT 0"),
    )
    for col_name, col_def in account_new_cols:
        if col_name not in existing_acc_cols:
            conn.execute(f"ALTER TABLE accounts ADD COLUMN {col_name} {col_def};")

    # 3. Tabel riwayat eksekusi bunga & biaya admin rekening (idempoten + penanda skip saat dihapus)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS account_automation_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id INTEGER NOT NULL,
            rule_type TEXT NOT NULL CHECK (rule_type IN ('interest', 'admin_fee')),
            effective_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'applied' CHECK (status IN ('applied', 'skipped')),
            base_balance REAL NOT NULL DEFAULT 0,
            gross_amount REAL NOT NULL DEFAULT 0,
            tax_amount REAL NOT NULL DEFAULT 0,
            net_amount REAL NOT NULL DEFAULT 0,
            affects_budget INTEGER NOT NULL DEFAULT 0,
            linked_transaction_id INTEGER,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (account_id, rule_type, effective_date),
            FOREIGN KEY (account_id) REFERENCES accounts(id) ON DELETE CASCADE,
            FOREIGN KEY (linked_transaction_id) REFERENCES transactions(id) ON DELETE SET NULL
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_automation_logs_account_date
        ON account_automation_logs (account_id, effective_date);
        """
    )

    # 4. Tabel template transaksi rutin & log bulanan (1-klik catat / lewati)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS recurring_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            tx_type TEXT NOT NULL CHECK (tx_type IN ('pengeluaran', 'pemasukan', 'pos_terkunci')),
            amount REAL NOT NULL CHECK (amount > 0),
            category_id INTEGER,
            account_id INTEGER,
            locked_pocket_id INTEGER,
            due_day INTEGER NOT NULL CHECK (due_day BETWEEN 1 AND 31),
            income_source TEXT NOT NULL DEFAULT 'Lainnya',
            notes TEXT NOT NULL DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (category_id) REFERENCES categories(id) ON DELETE SET NULL,
            FOREIGN KEY (account_id) REFERENCES accounts(id) ON DELETE SET NULL,
            FOREIGN KEY (locked_pocket_id) REFERENCES locked_pockets(id) ON DELETE SET NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS recurring_occurrences (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            template_id INTEGER NOT NULL,
            year INTEGER NOT NULL,
            month INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
            status TEXT NOT NULL CHECK (status IN ('recorded', 'skipped')),
            action_date TEXT,
            linked_transaction_id INTEGER,
            linked_income_id INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (template_id, year, month),
            FOREIGN KEY (template_id) REFERENCES recurring_transactions(id) ON DELETE CASCADE,
            FOREIGN KEY (linked_transaction_id) REFERENCES transactions(id) ON DELETE SET NULL,
            FOREIGN KEY (linked_income_id) REFERENCES income_entries(id) ON DELETE SET NULL
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_recurring_occurrences_ym
        ON recurring_occurrences (year, month);
        """
    )


def _apply_migration_009_session2_features(conn: sqlite3.Connection) -> None:
    """Migrasi 009 (Sesi 2): Tabel override jatah harian custom per tanggal di Kalender."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS daily_budget_overrides (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            year INTEGER NOT NULL,
            month INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
            target_date TEXT NOT NULL,
            custom_amount NUMERIC NOT NULL CHECK (custom_amount >= 0),
            notes TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            UNIQUE (year, month, target_date)
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_daily_budget_overrides_ym
        ON daily_budget_overrides (year, month, target_date);
        """
    )


def _apply_migration_010_category_keywords(conn: sqlite3.Connection) -> None:
    """Migrasi 010 (Sesi 3): Tabel Kamus Keyword otomatis untuk auto-kategorisasi Catat Cepat."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS category_keywords (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            keyword TEXT NOT NULL UNIQUE,
            category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_category_keywords_cat
        ON category_keywords (category_id);
        """
    )


def _apply_migration_011_category_budget_scope(conn: sqlite3.Connection) -> None:
    """Migrasi 011: Tambah kolom budget_scope ('daily' | 'special') pada tabel categories secara idempotent."""
    existing_cols = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(categories);").fetchall()
    }
    if "budget_scope" not in existing_cols:
        conn.execute(
            """
            ALTER TABLE categories
            ADD COLUMN budget_scope TEXT NOT NULL DEFAULT 'daily'
                CHECK (budget_scope IN ('daily', 'special'));
            """
        )


def _apply_migration_012_period_effective_end_date(conn: sqlite3.Connection) -> None:
    """Migrasi 012: Tambah kolom effective_end_date TEXT NULL pada budget_periods secara idempotent."""
    existing_cols = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(budget_periods);").fetchall()
    }
    if "effective_end_date" not in existing_cols:
        conn.execute(
            """
            ALTER TABLE budget_periods
            ADD COLUMN effective_end_date TEXT NULL;
            """
        )


def _apply_migration_013_wealth_liability_payments(conn: sqlite3.Connection) -> None:
    """Migrasi 013: Tambah tabel wealth_liability_payments untuk pembayaran/cicilan utang manual Kekayaan."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS wealth_liability_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            liability_id INTEGER NOT NULL REFERENCES wealth_liabilities(id) ON DELETE CASCADE,
            amount REAL NOT NULL CHECK (amount > 0),
            account_id INTEGER NULL REFERENCES accounts(id) ON DELETE SET NULL,
            payment_date TEXT NOT NULL CHECK (length(payment_date) = 10),
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_wealth_liab_pay_liab
            ON wealth_liability_payments (liability_id, payment_date);
        CREATE INDEX IF NOT EXISTS idx_wealth_liab_pay_acc
            ON wealth_liability_payments (account_id, payment_date);
        """
    )


PYTHON_MIGRATIONS: tuple[tuple[str, str, object], ...] = (
    ("002", "add_period_closing_fields", _apply_migration_002_period_closing),
    ("003", "add_phase2_ledger_and_automation", _apply_migration_003_phase2_ledger),
    ("004", "add_planner_talangan_and_wealth_tables", _apply_migration_004_planner_talangan_wealth),
    ("005", "upgrade_decimal_precision_and_financial_goals", _apply_migration_005_decimal_and_financial_goals),
    ("006", "precision_fintech_upgrade", _apply_migration_006_precision_fintech_upgrade),
    ("007", "person_profiles_and_netting", _apply_migration_007_person_profiles_and_netting),
    ("008", "automation_recurring_and_recon_fix", _apply_migration_008_automation_recurring_and_recon_fix),
    ("009", "session2_dynamic_daily_overrides", _apply_migration_009_session2_features),
    ("010", "session3_category_keywords", _apply_migration_010_category_keywords),
    ("011", "add_category_budget_scope", _apply_migration_011_category_budget_scope),
    ("012", "add_period_effective_end_date", _apply_migration_012_period_effective_end_date),
    ("013", "add_wealth_liability_payments", _apply_migration_013_wealth_liability_payments),
)



def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def initialize_database(
    db_path: str | Path | None = None,
    *,
    seed_defaults: bool = True,
) -> Path:
    """Menginisialisasi database, menjalankan migrasi tertunda, dan mengisi default dasar.

    Fungsi ini 100% idempotent: aman dijalankan berulang kali tanpa menghapus data
    atau menimpa pengaturan yang sudah diubah pengguna.
    """
    manager = SQLiteConnectionManager(db_path)
    now_iso = _utc_now_iso()

    with manager.connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            );
            """
        )

        applied_rows = conn.execute("SELECT version FROM schema_migrations;").fetchall()
        applied_versions = {row["version"] for row in applied_rows}

        for version, name, sql_script in MIGRATIONS:
            if version not in applied_versions:
                conn.executescript(sql_script)
                conn.execute(
                    """
                    INSERT INTO schema_migrations (version, name, applied_at)
                    VALUES (?, ?, ?);
                    """,
                    (version, name, now_iso),
                )
                applied_versions.add(version)

        for version, name, migration_fn in PYTHON_MIGRATIONS:
            if version not in applied_versions:
                migration_fn(conn)
                conn.execute(
                    """
                    INSERT INTO schema_migrations (version, name, applied_at)
                    VALUES (?, ?, ?);
                    """,
                    (version, name, now_iso),
                )
                applied_versions.add(version)

        if seed_defaults:
            seed_flag_row = conn.execute(
                "SELECT value FROM application_settings WHERE key = 'categories_seeded';"
            ).fetchone()
            categories_seeded = (
                seed_flag_row is not None and str(seed_flag_row["value"]).strip() == "1"
            )
            cat_count_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM categories;"
            ).fetchone()
            cat_count = int(cat_count_row["cnt"]) if cat_count_row is not None else 0

            deleted_cats_row = conn.execute(
                "SELECT value FROM application_settings WHERE key = 'deleted_categories';"
            ).fetchone()
            deleted_cats: set[str] = set()
            if deleted_cats_row is not None and str(deleted_cats_row["value"] or "").strip():
                try:
                    parsed_del = json.loads(str(deleted_cats_row["value"]))
                    if isinstance(parsed_del, list):
                        deleted_cats = {
                            str(item).strip().lower() for item in parsed_del if str(item).strip()
                        }
                except (ValueError, TypeError):
                    deleted_cats = set()

            if cat_count == 0 and not categories_seeded:
                for category_name, tx_type in DEFAULT_CATEGORIES:
                    if category_name.strip().lower() in deleted_cats:
                        continue
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO categories (name, transaction_type, is_active, created_at, updated_at)
                        VALUES (?, ?, 1, ?, ?);
                        """,
                        (category_name, tx_type, now_iso, now_iso),
                    )

            conn.execute(
                """
                INSERT INTO application_settings (key, value, description, updated_at)
                VALUES ('categories_seeded', '1', 'Penanda bahwa kategori bawaan sudah pernah diinisialisasi.', ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at;
                """,
                (now_iso,),
            )

            for key, value, description in DEFAULT_SETTINGS_RECORDS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO application_settings (key, value, description, updated_at)
                    VALUES (?, ?, ?, ?);
                    """,
                    (key, value, description, now_iso),
                )

    return manager.db_path
