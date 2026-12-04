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
    BudgetAllocation,
    BudgetFundingSource,
    BudgetPeriod,
    Category,
    FinancialGoal,
    IncomeEntry,
    MoneyAmount,
    NetWorthSnapshot,
    ReimbursementEntry,
    Transaction,
    WealthAsset,
    WealthLiability,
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
        initial_balance: MoneyAmount,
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


class BudgetPlannerRepository(ABC):
    """Kontrak akses data untuk alokasi kategori dan sumber dana akun Visual Budget Planner."""

    @abstractmethod
    def list_allocations(self, year: int, month: int) -> list[BudgetAllocation]:
        """Mengembalikan alokasi kategori untuk periode bulan tertentu."""

    @abstractmethod
    def list_all_allocations(self) -> list[BudgetAllocation]:
        """Mengembalikan seluruh alokasi kategori lintas periode (untuk sinkronisasi)."""

    @abstractmethod
    def replace_allocations(
        self,
        year: int,
        month: int,
        allocations: list[BudgetAllocation],
    ) -> list[BudgetAllocation]:
        """Mengganti seluruh alokasi kategori untuk periode (year, month) secara atomik."""

    @abstractmethod
    def list_funding_sources(self, year: int, month: int) -> list[BudgetFundingSource]:
        """Mengembalikan sumber dana akun untuk periode bulan tertentu."""

    @abstractmethod
    def list_all_funding_sources(self) -> list[BudgetFundingSource]:
        """Mengembalikan seluruh sumber dana akun lintas periode (untuk sinkronisasi)."""

    @abstractmethod
    def replace_funding_sources(
        self,
        year: int,
        month: int,
        sources: list[BudgetFundingSource],
    ) -> list[BudgetFundingSource]:
        """Mengganti seluruh sumber dana akun untuk periode (year, month) secara atomik."""


class ReimbursementRepository(ABC):
    """Kontrak akses data untuk tabel `reimbursements` (talangan, reimburse, split bill)."""

    @abstractmethod
    def list_all(
        self,
        *,
        status: str | None = None,
        direction: str | None = None,
        include_deleted: bool = False,
    ) -> list[ReimbursementEntry]:
        """Mengambil daftar talangan / split bill dengan filter opsional."""

    @abstractmethod
    def get_by_id(self, reimb_id: int, *, include_deleted: bool = False) -> ReimbursementEntry | None:
        """Mengambil satu catatan talangan berdasarkan ID."""

    @abstractmethod
    def create(self, entry: ReimbursementEntry) -> ReimbursementEntry:
        """Menyimpan catatan talangan baru."""

    @abstractmethod
    def update(self, entry: ReimbursementEntry) -> ReimbursementEntry:
        """Memperbarui catatan talangan yang ada."""

    @abstractmethod
    def mark_settled(
        self,
        reimb_id: int,
        *,
        settlement_account_id: int,
        settlement_date: date,
        settled_at: datetime,
    ) -> ReimbursementEntry:
        """Menandai talangan sebagai Lunas beserta akun dan tanggal pelunasan."""

    @abstractmethod
    def mark_open(self, reimb_id: int) -> ReimbursementEntry:
        """Mengembalikan status talangan menjadi Belum Lunas."""

    @abstractmethod
    def soft_delete(self, reimb_id: int) -> bool:
        """Menghapus catatan talangan secara lembut (`deleted_at`)."""


class WealthRepository(ABC):
    """Kontrak akses data untuk Mode Kekayaan: Aset, Utang, dan Snapshot Net Worth."""

    @abstractmethod
    def list_assets(self, *, asset_group: str | None = None) -> list[WealthAsset]:
        """Mengambil daftar aset investasi / aset tetap."""

    @abstractmethod
    def get_asset(self, asset_id: int) -> WealthAsset | None:
        """Mengambil satu item aset berdasarkan ID."""

    @abstractmethod
    def create_asset(self, asset: WealthAsset) -> WealthAsset:
        """Menambahkan item aset baru."""

    @abstractmethod
    def update_asset(self, asset: WealthAsset) -> WealthAsset:
        """Memperbarui item aset yang ada."""

    @abstractmethod
    def delete_asset(self, asset_id: int) -> bool:
        """Menghapus item aset berdasarkan ID."""

    @abstractmethod
    def list_liabilities(self, *, liability_group: str | None = None) -> list[WealthLiability]:
        """Mengambil daftar utang jangka pendek / panjang."""

    @abstractmethod
    def get_liability(self, liability_id: int) -> WealthLiability | None:
        """Mengambil satu item utang berdasarkan ID."""

    @abstractmethod
    def create_liability(self, liability: WealthLiability) -> WealthLiability:
        """Menambahkan item utang baru."""

    @abstractmethod
    def update_liability(self, liability: WealthLiability) -> WealthLiability:
        """Memperbarui item utang yang ada."""

    @abstractmethod
    def delete_liability(self, liability_id: int) -> bool:
        """Menghapus item utang berdasarkan ID."""

    @abstractmethod
    def list_snapshots(self) -> list[NetWorthSnapshot]:
        """Mengambil seluruh snapshot net worth bulanan terurut kronologis."""

    @abstractmethod
    def get_snapshot(self, year: int, month: int) -> NetWorthSnapshot | None:
        """Mengambil snapshot net worth untuk bulan dan tahun tertentu."""

    @abstractmethod
    def upsert_snapshot(self, snapshot: NetWorthSnapshot) -> NetWorthSnapshot:
        """Menyimpan atau memperbarui snapshot net worth bulanan."""

    @abstractmethod
    def delete_snapshot(self, year: int, month: int) -> bool:
        """Menghapus snapshot net worth untuk bulan dan tahun tertentu."""

    @abstractmethod
    def list_goals(self) -> list[FinancialGoal]:
        """Mengambil seluruh daftar Target Finansial."""

    @abstractmethod
    def get_goal(self, goal_id: int) -> FinancialGoal | None:
        """Mengambil satu Target Finansial berdasarkan ID."""

    @abstractmethod
    def create_goal(self, goal: FinancialGoal) -> FinancialGoal:
        """Menambahkan Target Finansial baru."""

    @abstractmethod
    def update_goal(self, goal: FinancialGoal) -> FinancialGoal:
        """Memperbarui Target Finansial yang ada."""

    @abstractmethod
    def delete_goal(self, goal_id: int) -> bool:
        """Menghapus Target Finansial berdasarkan ID."""

