"""Pengujian Phase 2 Modul D — Cloud / PostgreSQL / Supabase Readiness, RLS, dan Hygiene Privasi."""

from __future__ import annotations

from pathlib import Path

import pytest

from config.settings import get_database_backend, get_database_url
from repositories.postgres_repositories import PostgresConnectionManager
from services.budget_service import BudgetControlService

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_database_backend_detection_defaults_to_sqlite_and_supports_database_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Default backend adalah sqlite; DATABASE_URL postgresql:// mengaktifkan backend postgres secara lazy."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert get_database_url() is None
    assert get_database_backend() == "sqlite"

    monkeypatch.setenv("DATABASE_URL", "postgresql://demo_user:demo_pass@localhost:5432/pfa_demo")
    assert get_database_backend() == "postgres"

    svc = BudgetControlService.from_database_url(
        "postgresql://demo_user:demo_pass@localhost:5432/pfa_demo"
    )
    assert svc.period_repo is not None
    assert svc.account_repo is not None
    assert svc.income_repo is not None
    assert svc.transfer_repo is not None
    assert svc.reconciliation_repo is not None

    with pytest.raises(ValueError, match="postgresql://"):
        PostgresConnectionManager("mysql://invalid-host/db")


def test_postgres_schema_contains_all_tables_bigint_money_and_rls_policies() -> None:
    """Memastikan database/postgres_schema.sql lengkap dengan 8 tabel, BIGINT rupiah, indeks unik, dan RLS."""
    schema_path = PROJECT_ROOT / "database" / "postgres_schema.sql"
    assert schema_path.exists()
    sql = schema_path.read_text(encoding="utf-8")

    expected_tables = (
        "budget_periods",
        "categories",
        "accounts",
        "transactions",
        "income_entries",
        "account_transfers",
        "balance_reconciliations",
        "application_settings",
    )
    for table in expected_tables:
        assert f"CREATE TABLE IF NOT EXISTS public.{table}" in sql
        assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;" in sql
        assert f"CREATE POLICY {table}_owner_policy ON public.{table}" in sql

    assert "auth.uid() = user_id" in sql
    assert "idx_pg_transactions_idempotency_hash" in sql
    assert "idx_pg_income_idempotency_hash" in sql
    # Pastikan tidak ada tipe floating-point pada definisi kolom SQL (abaikan baris komentar --)
    ddl_only = "\n".join(
        line for line in sql.splitlines() if not line.strip().startswith("--")
    ).upper()
    assert " DOUBLE PRECISION" not in ddl_only
    assert " FLOAT" not in ddl_only
    assert " REAL" not in ddl_only


def test_gitignore_protects_databases_secrets_and_private_imports() -> None:
    """Memastikan .gitignore mengecualikan database lokal, secret, dan folder berkas finansial pribadi."""
    gitignore_text = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in (
        ".env",
        "*.db",
        "*.sqlite",
        "*.sqlite3",
        ".streamlit/secrets.toml",
        "imports/",
        "exports/",
        "receipts/",
        "backups/",
    ):
        assert pattern in gitignore_text, f"Pola privasi '{pattern}' hilang dari .gitignore"
