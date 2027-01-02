"""Bootstrap cold-boot, mode Mulai dari 0 (clean), dan pemuatan ulang data contoh (demo).

Aturan keamanan:
- Saat cold-boot pertama kali (database masih kosong dan `sandbox_mode` bukan `'clean'`),
  data contoh diisi otomatis secara diam-diam agar tampilan awal langsung hidup.
- Saat pengguna memilih "Mulai dari 0", semua data demo dihapus dan `sandbox_mode = 'clean'`
  disimpan di `application_settings` agar halaman tidak mengisi ulang data contoh saat di-refresh.
- Jika pengguna ingin mencoba simulasi lagi, "Isi Data Contoh" memuat ulang data contoh
  dan mengembalikan `sandbox_mode = 'demo'`.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

from config.settings import get_database_path, is_safe_dummy_db_path
from database.connection import SQLiteConnectionManager
from database.migrations import initialize_database

SANDBOX_MODE_KEY = "sandbox_mode"
SANDBOX_MODE_CLEAN = "clean"
SANDBOX_MODE_DEMO = "demo"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def count_core_rows(db_path: str | Path) -> tuple[int, int]:
    """Mengembalikan (jumlah budget_periods, jumlah transactions) pada database SQLite."""
    cm = SQLiteConnectionManager(Path(db_path))
    with cm.connection() as conn:
        periods = int(conn.execute("SELECT COUNT(*) AS cnt FROM budget_periods;").fetchone()["cnt"])
        txs = int(conn.execute("SELECT COUNT(*) AS cnt FROM transactions;").fetchone()["cnt"])
    return periods, txs


def count_all_operational_rows(db_path: str | Path) -> dict[str, int]:
    """Mengembalikan jumlah baris periode, transaksi, akun, pemasukan, dan transfer."""
    cm = SQLiteConnectionManager(Path(db_path))
    with cm.connection() as conn:
        return {
            "periods": int(conn.execute("SELECT COUNT(*) AS cnt FROM budget_periods;").fetchone()["cnt"]),
            "transactions": int(conn.execute("SELECT COUNT(*) AS cnt FROM transactions;").fetchone()["cnt"]),
            "accounts": int(conn.execute("SELECT COUNT(*) AS cnt FROM accounts;").fetchone()["cnt"]),
            "incomes": int(conn.execute("SELECT COUNT(*) AS cnt FROM income_entries;").fetchone()["cnt"]),
            "transfers": int(conn.execute("SELECT COUNT(*) AS cnt FROM account_transfers;").fetchone()["cnt"]),
        }


def get_sandbox_mode(db_path: str | Path) -> str | None:
    """Membaca nilai `sandbox_mode` dari `application_settings` ('clean', 'demo', atau None)."""
    cm = SQLiteConnectionManager(Path(db_path))
    with cm.connection() as conn:
        row = conn.execute(
            "SELECT value FROM application_settings WHERE key = ?;",
            (SANDBOX_MODE_KEY,),
        ).fetchone()
    return str(row["value"]) if row else None


def set_sandbox_mode(db_path: str | Path, mode: str) -> None:
    """Menyimpan nilai `sandbox_mode` ('clean' atau 'demo') ke `application_settings`."""
    if mode not in (SANDBOX_MODE_CLEAN, SANDBOX_MODE_DEMO):
        raise ValueError("sandbox_mode harus 'clean' atau 'demo'.")
    cm = SQLiteConnectionManager(Path(db_path))
    with cm.connection() as conn:
        conn.execute(
            """
            INSERT INTO application_settings (key, value, description, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at;
            """,
            (
                SANDBOX_MODE_KEY,
                mode,
                "Status data awal: 'clean' (mulai dari 0) atau 'demo' (data contoh).",
                _utc_now_iso(),
            ),
        )


def ensure_database_ready(
    db_path: str | Path | None = None,
    *,
    reference_date: date | None = None,
) -> dict[str, int | bool | str]:
    """Menjamin skema siap dan mengisi data contoh hanya bila database baru dan bukan mode clean."""
    resolved = initialize_database(db_path, seed_defaults=True)
    mode = get_sandbox_mode(resolved)
    counts = count_all_operational_rows(resolved)

    if mode == SANDBOX_MODE_CLEAN:
        return {
            "seeded": False,
            "sandbox_mode": SANDBOX_MODE_CLEAN,
            "periods": counts["periods"],
            "transactions": counts["transactions"],
            "accounts": counts["accounts"],
        }

    seeded = False
    if counts["periods"] == 0 and counts["transactions"] == 0 and counts["accounts"] == 0:
        from database.seed import load_dummy_data

        load_dummy_data(resolved, reference_date=reference_date, replace_existing=False)
        set_sandbox_mode(resolved, SANDBOX_MODE_DEMO)
        seeded = True
        counts = count_all_operational_rows(resolved)
        mode = SANDBOX_MODE_DEMO

    return {
        "seeded": seeded,
        "sandbox_mode": mode or SANDBOX_MODE_DEMO,
        "periods": counts["periods"],
        "transactions": counts["transactions"],
        "accounts": counts["accounts"],
    }


def ensure_clean_database_ready(
    db_path: str | Path | None = None,
) -> dict[str, int | bool | str]:
    """Menyiapkan skema SQLite untuk aplikasi web FastAPI dalam kondisi awal bersih 0 ('clean').

    Database baru langsung memakai `sandbox_mode = 'clean'` (semua angka mulai dari Rp0
    dan tetap kosong saat refresh atau restart), tanpa menimpa data yang sudah ada.
    """
    resolved = initialize_database(db_path, seed_defaults=True)
    mode = get_sandbox_mode(resolved)
    counts = count_all_operational_rows(resolved)

    if (
        mode is None
        and counts["periods"] == 0
        and counts["transactions"] == 0
        and counts["accounts"] == 0
    ):
        set_sandbox_mode(resolved, SANDBOX_MODE_CLEAN)
        mode = SANDBOX_MODE_CLEAN

    return {
        "seeded": False,
        "sandbox_mode": mode or SANDBOX_MODE_CLEAN,
        "periods": counts["periods"],
        "transactions": counts["transactions"],
        "accounts": counts["accounts"],
    }


def reset_to_clean_zero(db_path: str | Path | None = None) -> dict[str, int | str]:
    """Menghapus semua data demo/operasional menjadi 0 bersih dan mengunci `sandbox_mode = 'clean'`."""
    resolved = get_database_path(db_path)
    if not is_safe_dummy_db_path(resolved):
        raise PermissionError(
            f"Reset dibatalkan demi keamanan: '{resolved}' bukan file penyimpanan lokal yang diizinkan."
        )

    initialize_database(resolved, seed_defaults=True)
    cm = SQLiteConnectionManager(resolved)
    with cm.connection() as conn:
        for tbl in (
            "financial_goal_contributions",
            "wealth_liability_payments",
            "wealth_asset_movements",
            "wealth_custom_categories",
            "financial_goals",
            "net_worth_snapshots",
            "wealth_liabilities",
            "wealth_assets",
            "recurring_occurrences",
            "recurring_transactions",
            "account_automation_logs",
            "reimbursement_payments",
            "reimbursements",
            "split_bill_items",
            "split_bills",
            "person_profiles",
            "locked_pockets",
            "budget_funding_sources",
            "budget_allocations",
            "daily_budget_overrides",
            "category_keywords",
            "balance_reconciliations",
            "account_transfers",
            "income_entries",
            "transactions",
            "accounts",
            "budget_periods",
        ):
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?;",
                (tbl,),
            ).fetchone()
            if exists:
                conn.execute(f"DELETE FROM {tbl};")
        conn.execute("DELETE FROM application_settings WHERE key LIKE 'checkup_%';")


    set_sandbox_mode(resolved, SANDBOX_MODE_CLEAN)
    return {
        "db_path": str(resolved),
        "sandbox_mode": SANDBOX_MODE_CLEAN,
        "periods": 0,
        "transactions": 0,
        "accounts": 0,
    }


def load_demo_sandbox(
    db_path: str | Path | None = None,
    *,
    reference_date: date | None = None,
) -> dict[str, int | str]:
    """Mengisi ulang data contoh simulasi dan mengatur `sandbox_mode = 'demo'`."""
    from database.seed import reset_dummy_database

    resolved = get_database_path(db_path)
    result = reset_dummy_database(resolved, reload_seed=True, reference_date=reference_date)
    set_sandbox_mode(resolved, SANDBOX_MODE_DEMO)
    return {**result, "sandbox_mode": SANDBOX_MODE_DEMO}
