"""Kontrak interface repository agar business logic bebas dari ketergantungan SQLite.

Implementasi SQLite lokal maupun PostgreSQL / Supabase cukup mengimplementasikan
kontrak-kontrak di modul ini tanpa menulis ulang lapisan `services/` maupun UI.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, datetime

from models.domain import (
    Account,
    AccountTransfer,
    ApplicationSetting,
    BalanceReconciliation,
    BudgetPeriod,
    Category,
    IncomeEntry,
    Transaction,
)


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

    @abstractmethod
    def set_reward_disbursed(
        self,
        year: int,
        month: int,
        *,
        disbursed_at: datetime | None,
    ) -> BudgetPeriod:
        """Menandai waktu penyaluran alokasi tabungan & reward ke akun tujuan."""

    @abstractmethod
    def delete(self, year: int, month: int) -> bool:
        """Menghapus konfigurasi periode budget berdasarkan tahun dan bulan."""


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

    @abstractmethod
    def update(self, category_id: int, *, name: str, is_active: bool) -> Category:
        """Memperbarui nama dan status aktif kategori."""

    @abstractmethod
    def count_usage(self, category_id: int) -> int:
        """Menghitung jumlah transaksi yang masih merujuk pada kategori ini."""

    @abstractmethod
    def delete(self, category_id: int) -> bool:
        """Menghapus kategori permanen berdasarkan ID."""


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

    @abstractmethod
    def exists_by_idempotency_hash(self, idempotency_hash: str) -> bool:
        """Memeriksa apakah transaksi aktif dengan idempotency_hash tersebut sudah tersimpan."""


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


class AccountRepository(ABC):
    """Kontrak akses data untuk tabel `accounts` (Multi-Account Personal Ledger)."""

    @abstractmethod
    def list_all(self, *, active_only: bool = True) -> list[Account]:
        """Mengembalikan seluruh akun keuangan."""

    @abstractmethod
    def get_by_id(self, account_id: int) -> Account | None:
        """Mengambil satu akun berdasarkan ID."""

    @abstractmethod
    def get_by_name(self, name: str) -> Account | None:
        """Mengambil satu akun berdasarkan nama (case-insensitive)."""

    @abstractmethod
    def create(self, account: Account) -> Account:
        """Membuat akun keuangan baru."""

    @abstractmethod
    def update(
        self,
        account_id: int,
        *,
        name: str,
        account_type: str,
        initial_balance: int,
        is_active: bool,
    ) -> Account:
        """Memperbarui nama, tipe, saldo awal, dan status aktif akun lalu menghitung ulang saldo."""

    @abstractmethod
    def count_references(self, account_id: int) -> dict[str, int]:
        """Menghitung referensi akun pada transaksi, pemasukan, transfer, dan rekonsiliasi."""

    @abstractmethod
    def delete(self, account_id: int) -> bool:
        """Menghapus akun permanen berdasarkan ID."""

    @abstractmethod
    def set_active(self, account_id: int, *, is_active: bool) -> Account:
        """Mengaktifkan atau menonaktifkan akun keuangan."""

    @abstractmethod
    def recalculate_balance(self, account_id: int) -> Account:
        """Menghitung ulang dan menyimpan `current_balance` akun secara deterministik."""

    @abstractmethod
    def recalculate_all_balances(self) -> list[Account]:
        """Menghitung ulang seluruh saldo akun dari catatan sumber ledger."""


class IncomeRepository(ABC):
    """Kontrak akses data untuk tabel `income_entries`."""

    @abstractmethod
    def create(self, income: IncomeEntry) -> IncomeEntry:
        """Menyimpan catatan pemasukan baru."""

    @abstractmethod
    def get_by_id(self, income_id: int, *, include_deleted: bool = False) -> IncomeEntry | None:
        """Mengambil satu catatan pemasukan berdasarkan ID."""

    @abstractmethod
    def list_by_date_range(
        self,
        start_date: date,
        end_date: date,
        *,
        include_deleted: bool = False,
    ) -> list[IncomeEntry]:
        """Mengambil daftar pemasukan dalam rentang tanggal inklusif."""

    @abstractmethod
    def soft_delete(self, income_id: int) -> bool:
        """Menandai pemasukan sebagai terhapus (`is_deleted = 1`)."""

    @abstractmethod
    def restore(self, income_id: int) -> bool:
        """Memulihkan catatan pemasukan yang sebelumnya dihapus lembut."""

    @abstractmethod
    def exists_by_idempotency_hash(self, idempotency_hash: str) -> bool:
        """Memeriksa apakah pemasukan aktif dengan idempotency_hash tersebut sudah tersimpan."""


class TransferRepository(ABC):
    """Kontrak akses data untuk tabel `account_transfers`."""

    @abstractmethod
    def create(self, transfer: AccountTransfer) -> AccountTransfer:
        """Menyimpan catatan transfer antar-akun baru."""

    @abstractmethod
    def list_all(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[AccountTransfer]:
        """Mengambil daftar transfer antar-akun dengan filter rentang tanggal opsional."""


class ReconciliationRepository(ABC):
    """Kontrak akses data untuk tabel `balance_reconciliations`."""

    @abstractmethod
    def create(self, reconciliation: BalanceReconciliation) -> BalanceReconciliation:
        """Menyimpan catatan rekonsiliasi saldo akun."""

    @abstractmethod
    def list_all(self, *, account_id: int | None = None) -> list[BalanceReconciliation]:
        """Mengambil daftar riwayat rekonsiliasi saldo."""
