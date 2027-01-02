"""Kontrak interface repository agar business logic bebas dari ketergantungan SQLite.

Implementasi SQLite lokal maupun PostgreSQL / Supabase cukup mengimplementasikan
kontrak-kontrak di modul ini tanpa menulis ulang lapisan `services/` maupun UI.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, datetime

from models.domain import (
    Account,
    AccountAutomationLog,
    AccountTransfer,
    ApplicationSetting,
    BalanceReconciliation,
    BudgetAllocation,
    BudgetFundingSource,
    BudgetPeriod,
    Category,
    DailyBudgetOverride,
    FinancialGoal,
    FinancialGoalContribution,
    IncomeEntry,
    LockedPocket,
    MoneyAmount,
    NetWorthSnapshot,
    PersonProfile,
    RecurringOccurrence,
    RecurringTransaction,
    ReimbursementEntry,
    ReimbursementPayment,
    SplitBill,
    CategoryKeyword,
    Transaction,
    WealthAsset,
    WealthAssetMovement,
    WealthCustomCategory,
    WealthLiability,
    WealthLiabilityPayment,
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
    def create(
        self,
        name: str,
        transaction_type: str = "expense",
        *,
        budget_scope: str = "daily",
    ) -> Category:
        """Membuat kategori baru."""

    @abstractmethod
    def update(
        self,
        category_id: int,
        *,
        name: str,
        is_active: bool,
        budget_scope: str | None = None,
    ) -> Category:
        """Memperbarui nama, status aktif, dan tipe budget kategori."""

    @abstractmethod
    def count_usage(self, category_id: int) -> int:
        """Menghitung jumlah transaksi yang masih merujuk pada kategori ini."""

    @abstractmethod
    def delete(self, category_id: int) -> bool:
        """Menghapus kategori permanen berdasarkan ID."""


class LockedPocketRepository(ABC):
    """Kontrak akses data untuk tabel `locked_pockets` (Pos Terkunci Non-Operasional)."""

    @abstractmethod
    def list_all(self, *, active_only: bool = False) -> list[LockedPocket]:
        """Mengembalikan seluruh pos terkunci beserta total terpakai dan sisa alokasi."""

    @abstractmethod
    def get_by_id(self, pocket_id: int) -> LockedPocket | None:
        """Mengambil satu Pos Terkunci berdasarkan ID."""

    @abstractmethod
    def create(self, pocket: LockedPocket) -> LockedPocket:
        """Membuat Pos Terkunci baru."""

    @abstractmethod
    def update(self, pocket: LockedPocket) -> LockedPocket:
        """Memperbarui data Pos Terkunci yang ada."""

    @abstractmethod
    def delete(self, pocket_id: int) -> bool:
        """Menghapus Pos Terkunci berdasarkan ID."""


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
    def list_recent(self, *, limit: int = 20) -> list[Transaction]:
        """Mengambil transaksi aktif terbaru untuk konteks kebiasaan kategorisasi AI."""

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
    def update_automation_rules(
        self,
        account_id: int,
        *,
        interest_enabled: bool,
        interest_rate_pa: float,
        interest_frequency: str,
        interest_day: int,
        interest_day_count: int,
        interest_rounding: str,
        interest_start_date: date | None,
        interest_tax_mode: str,
        interest_tax_rate: float,
        admin_fee_enabled: bool,
        monthly_admin_fee: MoneyAmount,
        admin_fee_day: int,
        admin_fee_affects_budget: bool,
    ) -> Account:
        """Memperbarui aturan bunga otomatis & biaya admin bulanan per akun."""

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
    def update(self, income: IncomeEntry) -> IncomeEntry:
        """Memperbarui catatan pemasukan aktif (tanggal, nominal, sumber, akun, catatan)."""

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
    def get_by_id(self, transfer_id: int) -> AccountTransfer | None:
        """Mengambil satu catatan transfer berdasarkan ID."""

    @abstractmethod
    def list_all(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[AccountTransfer]:
        """Mengambil daftar transfer antar-akun dengan filter rentang tanggal opsional."""

    @abstractmethod
    def update(self, transfer: AccountTransfer) -> AccountTransfer:
        """Memperbarui catatan transfer antar-akun berdasarkan ID."""

    @abstractmethod
    def delete(self, transfer_id: int) -> bool:
        """Menghapus catatan transfer antar-akun permanen berdasarkan ID."""


class ReconciliationRepository(ABC):
    """Kontrak akses data untuk tabel `balance_reconciliations`."""

    @abstractmethod
    def create(self, reconciliation: BalanceReconciliation) -> BalanceReconciliation:
        """Menyimpan catatan rekonsiliasi saldo akun."""

    @abstractmethod
    def get_by_id(self, reconciliation_id: int) -> BalanceReconciliation | None:
        """Mengambil satu catatan rekonsiliasi saldo berdasarkan ID."""

    @abstractmethod
    def list_all(self, *, account_id: int | None = None) -> list[BalanceReconciliation]:
        """Mengambil daftar riwayat rekonsiliasi saldo."""

    @abstractmethod
    def delete(self, reconciliation_id: int) -> bool:
        """Menghapus entri riwayat rekonsiliasi saldo berdasarkan ID."""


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

    @abstractmethod
    def list_daily_overrides(self, year: int, month: int) -> list[DailyBudgetOverride]:
        """Mengembalikan daftar override jatah harian custom untuk periode tertentu."""

    @abstractmethod
    def list_all_daily_overrides(self) -> list[DailyBudgetOverride]:
        """Mengembalikan seluruh override jatah harian custom lintas periode."""

    @abstractmethod
    def upsert_daily_overrides(
        self,
        year: int,
        month: int,
        overrides: list[DailyBudgetOverride],
    ) -> list[DailyBudgetOverride]:
        """Menyimpan atau memperbarui override jatah harian custom untuk tanggal terpilih."""

    @abstractmethod
    def delete_daily_overrides(
        self,
        year: int,
        month: int,
        target_dates: list[date] | None = None,
    ) -> int:
        """Menghapus override tanggal tertentu (atau seluruh override periode jika target_dates=None)."""


class ReimbursementRepository(ABC):
    """Kontrak akses data untuk tabel `reimbursements` dan `reimbursement_payments`."""

    @abstractmethod
    def list_all(
        self,
        *,
        status: str | None = None,
        direction: str | None = None,
        include_deleted: bool = False,
    ) -> list[ReimbursementEntry]:
        """Mengambil daftar utang/piutang beserta riwayat cicilan dengan filter opsional."""

    @abstractmethod
    def get_by_id(self, reimb_id: int, *, include_deleted: bool = False) -> ReimbursementEntry | None:
        """Mengambil satu catatan utang/piutang berdasarkan ID beserta riwayat pembayarannya."""

    @abstractmethod
    def create(self, entry: ReimbursementEntry) -> ReimbursementEntry:
        """Menyimpan catatan utang/piutang baru."""

    @abstractmethod
    def update(self, entry: ReimbursementEntry) -> ReimbursementEntry:
        """Memperbarui catatan utang/piutang yang ada."""

    @abstractmethod
    def add_payment(
        self,
        reimb_id: int,
        *,
        account_id: int | None,
        payment_date: date,
        amount: MoneyAmount,
        notes: str = "",
        settled_at: datetime,
    ) -> ReimbursementEntry:
        """Mencatat pembayaran sebagian, penuh, atau kompensasi impas dan memperbarui status ('partial' / 'settled')."""

    @abstractmethod
    def list_payments(self, reimb_id: int) -> list[ReimbursementPayment]:
        """Mengambil riwayat cicilan untuk satu item utang/piutang."""

    @abstractmethod
    def delete_payment(self, reimb_id: int, payment_id: int, *, settled_at: datetime | None = None) -> tuple[ReimbursementEntry, ReimbursementPayment]:
        """Menghapus satu riwayat pembayaran/cicilan dan menghitung ulang paid_amount/status item."""

    @abstractmethod
    def mark_settled(
        self,
        reimb_id: int,
        *,
        settlement_account_id: int | None,
        settlement_date: date,
        settled_at: datetime,
        notes: str = "Pelunasan",
    ) -> ReimbursementEntry:
        """Menandai utang/piutang Lunas 100% beserta pembayaran sisa otomatis."""

    @abstractmethod
    def mark_open(self, reimb_id: int) -> ReimbursementEntry:
        """Mengembalikan status catatan menjadi Belum Lunas dan menghapus riwayat pembayaran."""

    @abstractmethod
    def soft_delete(self, reimb_id: int) -> bool:
        """Menghapus catatan secara lembut (`deleted_at`)."""

    @abstractmethod
    def restore(self, reimb_id: int) -> bool:
        """Memulihkan catatan utang/piutang yang sebelumnya dihapus lembut."""

    @abstractmethod
    def rename_counterparties(self, source_keys: list[str], target_name: str) -> int:
        """Mengganti nama counterparty secara konsisten saat penggabungan atau edit profil orang."""


class SplitBillRepository(ABC):
    """Kontrak akses data untuk tabel `split_bills` dan `split_bill_items`."""

    @abstractmethod
    def list_all(self, *, include_deleted: bool = False) -> list[SplitBill]:
        """Mengembalikan seluruh riwayat Split Bill beserta item-itemnya."""

    @abstractmethod
    def get_by_id(self, split_bill_id: int, *, include_deleted: bool = False) -> SplitBill | None:
        """Mengambil satu Split Bill lengkap berdasarkan ID."""

    @abstractmethod
    def create(self, split_bill: SplitBill) -> SplitBill:
        """Menyimpan Split Bill baru beserta daftar item struk secara atomik."""

    @abstractmethod
    def update(self, split_bill: SplitBill) -> SplitBill:
        """Memperbarui Split Bill beserta daftar item struk secara atomik."""

    @abstractmethod
    def soft_delete(self, split_bill_id: int) -> bool:
        """Menandai Split Bill terhapus secara lembut."""

    @abstractmethod
    def restore(self, split_bill_id: int) -> bool:
        """Memulihkan Split Bill yang sebelumnya dihapus lembut."""

    @abstractmethod
    def list_known_participants(self) -> list[str]:
        """Mengambil saran nama partisipan dari riwayat Split Bill dan Utang/Piutang."""

    @abstractmethod
    def rename_participants(self, source_keys: list[str], target_name: str) -> int:
        """Memperbarui nama partisipan pada riwayat Split Bill saat nama digabung atau diubah."""


class PersonProfileRepository(ABC):
    """Kontrak penyimpanan profil kontak orang beserta daftar alias custom."""

    @abstractmethod
    def create(self, profile: PersonProfile) -> PersonProfile:
        """Menyimpan profil orang baru."""

    @abstractmethod
    def get_by_id(self, profile_id: int) -> PersonProfile | None:
        """Mengambil satu profil orang berdasarkan ID."""

    @abstractmethod
    def get_by_key(self, normalized_key: str) -> PersonProfile | None:
        """Mencari profil orang berdasarkan kunci normalisasi atau alias."""

    @abstractmethod
    def list_all(self) -> list[PersonProfile]:
        """Mengambil seluruh profil orang."""

    @abstractmethod
    def update(self, profile: PersonProfile) -> PersonProfile:
        """Memperbarui profil orang dan aliasnya."""

    @abstractmethod
    def delete(self, profile_id: int) -> bool:
        """Menghapus profil orang."""


class WealthRepository(ABC):
    """Kontrak akses data untuk Mode Kekayaan: Aset, Utang, Kategori Custom, Pergerakan, Snapshot & Target."""

    @abstractmethod
    def list_assets(self, *, asset_group: str | None = None) -> list[WealthAsset]:
        """Mengambil daftar aset kas likuid, investasi, atau aset tetap."""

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
    def record_asset_movement(self, movement: WealthAssetMovement) -> WealthAssetMovement:
        """Menyimpan riwayat aksi Top-Up, Tarik, atau Update Nilai Pasar aset."""

    @abstractmethod
    def list_asset_movements(self, *, asset_id: int | None = None) -> list[WealthAssetMovement]:
        """Mengambil riwayat pergerakan aset."""

    @abstractmethod
    def get_asset_movement(self, movement_id: int) -> WealthAssetMovement | None:
        """Mengambil satu entri riwayat pergerakan aset."""

    @abstractmethod
    def delete_asset_movement(self, movement_id: int) -> WealthAssetMovement | None:
        """Menghapus riwayat pergerakan aset dan mengembalikan nilainya untuk rollback."""

    @abstractmethod
    def list_custom_categories(self, *, entity_type: str | None = None) -> list[WealthCustomCategory]:
        """Mengambil daftar kategori custom untuk aset, utang, atau target finansial."""

    @abstractmethod
    def create_custom_category(self, category: WealthCustomCategory) -> WealthCustomCategory:
        """Membuat kategori custom baru dengan grup induk tervalidasi."""

    @abstractmethod
    def update_custom_category(self, category_id: int, *, name: str, parent_group: str) -> WealthCustomCategory:
        """Memperbarui nama atau grup induk kategori custom."""

    @abstractmethod
    def delete_custom_category(self, category_id: int) -> bool:
        """Menghapus kategori custom."""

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
    def add_liability_payment(self, payment: WealthLiabilityPayment) -> WealthLiabilityPayment:
        """Menyimpan riwayat pembayaran utang manual tanpa mengubah remaining_amount secara implisit."""

    @abstractmethod
    def list_liability_payments(
        self, *, liability_id: int | None = None
    ) -> list[WealthLiabilityPayment]:
        """Mengambil riwayat pembayaran utang manual kekayaan."""

    @abstractmethod
    def get_liability_payment(self, payment_id: int) -> WealthLiabilityPayment | None:
        """Mengambil satu riwayat pembayaran utang manual berdasarkan ID."""

    @abstractmethod
    def delete_liability_payment(self, payment_id: int) -> WealthLiabilityPayment | None:
        """Menghapus satu riwayat pembayaran utang manual dan mengembalikannya untuk rollback."""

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

    @abstractmethod
    def add_goal_contribution(self, contribution: FinancialGoalContribution) -> FinancialGoalContribution:
        """Mencatat penambahan dana langsung untuk Target Finansial."""

    @abstractmethod
    def list_goal_contributions(self, *, goal_id: int | None = None) -> list[FinancialGoalContribution]:
        """Mengambil riwayat setoran Target Finansial."""

    @abstractmethod
    def delete_goal_contribution(self, contribution_id: int) -> FinancialGoalContribution | None:
        """Menghapus riwayat setoran Target Finansial serta mengurangi dana terkumpul target."""


class AccountAutomationRepository(ABC):
    """Kontrak akses data untuk riwayat bunga otomatis dan biaya admin bulanan per rekening."""

    @abstractmethod
    def list_logs(
        self,
        *,
        account_id: int | None = None,
        rule_type: str | None = None,
        include_skipped: bool = False,
    ) -> list[AccountAutomationLog]:
        """Mengambil daftar log otomatisasi akun terurut dari tanggal terbaru."""

    @abstractmethod
    def get_log(self, log_id: int) -> AccountAutomationLog | None:
        """Mengambil satu log otomatisasi berdasarkan ID."""

    @abstractmethod
    def get_by_key(
        self,
        account_id: int,
        rule_type: str,
        effective_date: date,
    ) -> AccountAutomationLog | None:
        """Mengambil log berdasarkan kunci unik (account_id, rule_type, effective_date)."""

    @abstractmethod
    def upsert_log(self, log: AccountAutomationLog) -> AccountAutomationLog:
        """Menyimpan atau memperbarui log otomatisasi akun secara idempoten."""

    @abstractmethod
    def update_log(
        self,
        log_id: int,
        *,
        gross_amount: MoneyAmount,
        tax_amount: MoneyAmount,
        net_amount: MoneyAmount,
        notes: str,
        status: str = "applied",
    ) -> AccountAutomationLog:
        """Memperbarui nominal atau status entri log otomatisasi."""

    @abstractmethod
    def mark_skipped(self, log_id: int) -> AccountAutomationLog | None:
        """Menandai entri log sebagai skipped agar tidak digenerate ulang pada tanggal tersebut."""

    @abstractmethod
    def delete_log(self, log_id: int) -> bool:
        """Menghapus entri log secara fisik (mis. saat rollback/sync bersih)."""


class RecurringTransactionRepository(ABC):
    """Kontrak akses data untuk template & log bulanan transaksi rutin."""

    @abstractmethod
    def list_templates(self, *, active_only: bool = False) -> list[RecurringTransaction]:
        """Mengambil daftar seluruh template transaksi rutin."""

    @abstractmethod
    def get_template(self, template_id: int) -> RecurringTransaction | None:
        """Mengambil satu template transaksi rutin berdasarkan ID."""

    @abstractmethod
    def create_template(self, template: RecurringTransaction) -> RecurringTransaction:
        """Menyimpan template transaksi rutin baru."""

    @abstractmethod
    def update_template(self, template: RecurringTransaction) -> RecurringTransaction:
        """Memperbarui template transaksi rutin."""

    @abstractmethod
    def delete_template(self, template_id: int) -> bool:
        """Menghapus template transaksi rutin beserta log bulannya."""

    @abstractmethod
    def list_occurrences(
        self,
        *,
        year: int | None = None,
        month: int | None = None,
        template_id: int | None = None,
    ) -> list[RecurringOccurrence]:
        """Mengambil status pencatatan/skip transaksi rutin per bulan."""

    @abstractmethod
    def upsert_occurrence(self, occ: RecurringOccurrence) -> RecurringOccurrence:
        """Mencatat atau melewati transaksi rutin untuk (template_id, year, month)."""

    @abstractmethod
    def delete_occurrence(self, occurrence_id: int) -> bool:
        """Menghapus log status bulan tertentu."""


class CategoryKeywordRepository(ABC):
    """Kontrak penyimpanan kamus keyword auto-kategorisasi transaksi."""

    @abstractmethod
    def list_all(self) -> list[CategoryKeyword]:
        """Mengambil seluruh aturan kamus keyword terurut."""

    @abstractmethod
    def get_by_keyword(self, keyword: str) -> CategoryKeyword | None:
        """Mencari aturan kamus berdasarkan kata kunci (case-insensitive)."""

    @abstractmethod
    def upsert(self, keyword: str, category_id: int) -> CategoryKeyword:
        """Menyimpan atau memperbarui aturan kata kunci -> kategori."""

    @abstractmethod
    def delete(self, keyword_id: int) -> bool:
        """Menghapus aturan kata kunci berdasarkan ID."""

