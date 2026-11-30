"""Kontrak interface repository agar business logic bebas dari ketergantungan SQLite.

Pada Phase 2, implementasi baru untuk PostgreSQL / Supabase cukup mengimplementasikan
kontrak-kontrak di modul ini tanpa menulis ulang lapisan `services/` maupun UI.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, datetime

from models.domain import ApplicationSetting, BudgetPeriod, Category, Transaction


class BudgetPeriodRepository(ABC):
    """Kontrak akses data untuk tabel `budget_periods`."""

    @abstractmethod
    def get_by_year_month(self, year: int, month: int) -> BudgetPeriod | None:
        """Mengambil konfigurasi budget berdasarkan tahun dan bulan."""

    @abstractmethod
    def list_all(self) -> list[BudgetPeriod]:
        """Mengembalikan seluruh periode budget terurut terbaru terlebih dahulu."""

    @abstractmethod
    def upsert(self, period: BudgetPeriod) -> BudgetPeriod:
        """Menyimpan periode budget baru atau memperbarui periode (year, month) yang ada."""

    @abstractmethod
    def set_period_closed(
        self,
        year: int,
        month: int,
        *,
        period_closed: bool,
        closed_at: datetime | None,
    ) -> BudgetPeriod:
        """Memperbarui status penutupan periode (`period_closed` dan `closed_at`)."""


class CategoryRepository(ABC):
    """Kontrak akses data untuk tabel `categories`."""

    @abstractmethod
    def list_all(self, *, active_only: bool = True) -> list[Category]:
        """Mengembalikan daftar kategori pengeluaran."""

    @abstractmethod
    def get_by_id(self, category_id: int) -> Category | None:
        """Mengambil kategori berdasarkan ID."""

    @abstractmethod
    def get_by_name(self, name: str) -> Category | None:
        """Mengambil kategori berdasarkan nama."""

    @abstractmethod
    def create(self, name: str, transaction_type: str = "expense") -> Category:
        """Membuat kategori baru."""


class TransactionRepository(ABC):
    """Kontrak akses data untuk tabel `transactions`."""

    @abstractmethod
    def create(self, transaction: Transaction) -> Transaction:
        """Menyimpan transaksi baru dan mengembalikan entitas dengan ID."""

    @abstractmethod
    def get_by_id(self, transaction_id: int, *, include_deleted: bool = False) -> Transaction | None:
        """Mengambil transaksi berdasarkan ID."""

    @abstractmethod
    def list_by_date_range(
        self,
        start_date: date,
        end_date: date,
        *,
        include_deleted: bool = False,
    ) -> list[Transaction]:
        """Mengambil daftar transaksi dalam rentang tanggal inklusif."""

    @abstractmethod
    def update(self, transaction: Transaction) -> Transaction:
        """Memperbarui data transaksi yang sudah ada."""

    @abstractmethod
    def soft_delete(self, transaction_id: int) -> bool:
        """Menandai transaksi sebagai terhapus (soft delete) melalui `deleted_at`."""

    @abstractmethod
    def restore(self, transaction_id: int) -> bool:
        """Memulihkan transaksi yang sebelumnya di-soft-delete."""


class SettingsRepository(ABC):
    """Kontrak akses data untuk tabel `application_settings`."""

    @abstractmethod
    def get(self, key: str) -> ApplicationSetting | None:
        """Mengambil satu konfigurasi berdasarkan key."""

    @abstractmethod
    def list_all(self) -> list[ApplicationSetting]:
        """Mengambil seluruh konfigurasi aplikasi."""

    @abstractmethod
    def upsert(self, key: str, value: str, description: str = "") -> ApplicationSetting:
        """Menyimpan atau memperbarui satu nilai konfigurasi."""
