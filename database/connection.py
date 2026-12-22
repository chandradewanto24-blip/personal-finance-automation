"""Abstraksi koneksi SQLite untuk Phase 1.

Kelas ini mengisolasi pembuatan koneksi dan transaksi SQLite agar pada Phase 2
lapisan akses data dapat diganti ke PostgreSQL / Supabase tanpa mengubah
business logic di lapisan `services/`.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from config.settings import get_database_path

# Lock bersama lintas web & sinkronisasi Google Sheets (hirarki: SHEETS_SYNC_LOCK -> SQLITE_WRITE_LOCK -> _QUEUE_LOCK).
SQLITE_WRITE_LOCK = threading.RLock()


class SQLiteConnectionManager:
    """Pengelola koneksi SQLite dengan foreign key aktif dan transaksi aman."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = get_database_path(db_path)

    def ensure_parent_dir(self) -> None:
        """Memastikan direktori penyimpanan file SQLite tersedia."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        """Membuka koneksi SQLite baru dengan pragma integritas aktif."""
        self.ensure_parent_dir()
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Context manager untuk operasi baca/tulis dengan commit & rollback otomatis."""
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
