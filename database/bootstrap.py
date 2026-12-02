"""Bootstrap cold-boot: inisialisasi schema + auto-seed dummy data saat database masih kosong.

Dipakai oleh `app.py` agar aplikasi (misalnya saat cold-boot di Streamlit Cloud, ketika file
SQLite baru dibuat) langsung siap dipakai tanpa menampilkan pesan
"Belum ada periode budget tersimpan".

Aturan keamanan:
- Seed hanya dijalankan jika `budget_periods` DAN `transactions` sama-sama kosong.
- Tidak pernah menghapus atau menimpa data yang sudah ada (`replace_existing=False`).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from database.connection import SQLiteConnectionManager
from database.migrations import initialize_database


def count_core_rows(db_path: str | Path) -> tuple[int, int]:
    """Mengembalikan (jumlah budget_periods, jumlah transactions) pada database SQLite."""
    cm = SQLiteConnectionManager(Path(db_path))
    with cm.connection() as conn:
        periods = int(conn.execute("SELECT COUNT(*) AS cnt FROM budget_periods;").fetchone()["cnt"])
        txs = int(conn.execute("SELECT COUNT(*) AS cnt FROM transactions;").fetchone()["cnt"])
    return periods, txs


def ensure_database_ready(
    db_path: str | Path | None = None,
    *,
    reference_date: date | None = None,
) -> dict[str, int | bool]:
    """Menjamin schema siap dan memuat dummy data secara diam-diam bila database kosong.

    Returns:
        dict berisi `seeded` (bool) serta jumlah periode/transaksi setelah bootstrap.
    """
    resolved = initialize_database(db_path, seed_defaults=True)
    periods, txs = count_core_rows(resolved)
    seeded = False
    if periods == 0 and txs == 0:
        from database.seed import load_dummy_data

        load_dummy_data(resolved, reference_date=reference_date, replace_existing=False)
        seeded = True
        periods, txs = count_core_rows(resolved)
    return {"seeded": seeded, "periods": periods, "transactions": txs}
