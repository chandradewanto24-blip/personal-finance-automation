"""Manajemen koneksi, migrasi, seed dummy, dan CLI database SQLite (Phase 1 & Phase 2)."""

from database.connection import SQLiteConnectionManager
from database.migrations import initialize_database

__all__ = [
    "SQLiteConnectionManager",
    "initialize_database",
    "load_dummy_data",
    "reset_dummy_database",
]


def __getattr__(name: str):
    if name in ("load_dummy_data", "reset_dummy_database"):
        from database import seed

        return getattr(seed, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
