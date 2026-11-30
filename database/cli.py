"""CLI manajemen database Phase 1 (init, seed, reset, status).

Contoh penggunaan:
    python -m database.cli init
    python -m database.cli seed
    python -m database.cli reset
    python -m database.cli status
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from config.settings import get_database_path
from database.connection import SQLiteConnectionManager
from database.migrations import initialize_database
from database.seed import load_dummy_data, reset_dummy_database


def _print_status(db_path: Path) -> None:
    if not db_path.exists():
        print(f"Database belum ada di: {db_path}")
        print("Jalankan `python -m database.cli init` untuk menginisialisasi database.")
        return

    cm = SQLiteConnectionManager(db_path)
    with cm.connection() as conn:
        periods = conn.execute("SELECT COUNT(*) FROM budget_periods;").fetchone()[0]
        categories = conn.execute("SELECT COUNT(*) FROM categories;").fetchone()[0]
        active_tx = conn.execute(
            "SELECT COUNT(*) FROM transactions WHERE deleted_at IS NULL;"
        ).fetchone()[0]
        deleted_tx = conn.execute(
            "SELECT COUNT(*) FROM transactions WHERE deleted_at IS NOT NULL;"
        ).fetchone()[0]
        settings = conn.execute("SELECT COUNT(*) FROM application_settings;").fetchone()[0]

    print(f"Path Database     : {db_path}")
    print(f"Periode Budget    : {periods}")
    print(f"Kategori          : {categories}")
    print(f"Transaksi Aktif   : {active_tx}")
    print(f"Transaksi Dihapus : {deleted_tx}")
    print(f"Konfigurasi       : {settings}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="CLI Pengelolaan Database Dummy Phase 1 (Personal Finance Automation)"
    )
    parser.add_argument(
        "command",
        choices=["init", "seed", "reset", "status"],
        help="Perintah database yang dijalankan.",
    )
    parser.add_argument(
        "--db-path",
        type=str,
        default=None,
        help="Path kustom file SQLite (opsional, default memakai PFA_DB_PATH atau database dummy).",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Untuk perintah `seed`: timpa data dummy yang sudah ada.",
    )
    parser.add_argument(
        "--empty",
        action="store_true",
        help="Untuk perintah `reset`: reset ke schema kosong tanpa memuat ulang dummy data.",
    )

    args = parser.parse_args(argv)
    target_path = get_database_path(args.db_path)

    try:
        if args.command == "init":
            created = initialize_database(target_path)
            print(f"Database berhasil diinisialisasi (idempotent): {created}")
        elif args.command == "seed":
            result = load_dummy_data(target_path, replace_existing=args.replace)
            if result["transactions_created"] == 0:
                print(
                    f"Database sudah berisi {result['existing_transactions']} transaksi "
                    f"pada {result['existing_periods']} periode. Gunakan --replace untuk memuat ulang."
                )
            else:
                print(
                    f"Dummy data berhasil dimuat: {result['periods_created']} periode budget, "
                    f"{result['transactions_created']} transaksi sintetis."
                )
        elif args.command == "reset":
            result = reset_dummy_database(target_path, reload_seed=not args.empty)
            print(
                f"Database dummy berhasil di-reset ({result['db_path']}): "
                f"{result['periods_created']} periode, {result['transactions_created']} transaksi."
            )
        elif args.command == "status":
            _print_status(target_path)
    except PermissionError as exc:
        print(f"ERROR KEAMANAN: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
