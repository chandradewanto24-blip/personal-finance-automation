"""Mixin buku besar: transaksi, dompet, pemasukan, transfer, rekonsiliasi, mutasi, dan otomatisasi."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from config.settings import DEFAULT_BUDGET_CONFIG, LOCKED_POCKET_TYPE_LABELS
from models.domain import (
    Account,
    AccountAutomationLog,
    AccountTransfer,
    BalanceReconciliation,
    IncomeEntry,
    LedgerSummary,
    MoneyAmount,
    ReimbursementEntry,
    RewardDisbursementResult,
    SplitBill,
    Transaction,
)
from models.validators import (
    ValidationError,
    validate_account_automation_rules,
    validate_account_input,
    validate_description,
    validate_income_input,
    validate_reconciliation_input,
    validate_rupiah_amount,
    validate_transaction_input,
    validate_transfer_input,
)
from repositories.interfaces import (
    AccountAutomationRepository,
    AccountRepository,
    IncomeRepository,
    ReconciliationRepository,
    TransferRepository,
)
from services.account_automation import process_account_automation
from services.mixins._shared import _KEEP_EXISTING
from utils.date_utils import (
    get_month_date_range,
    get_now_wib,
    get_today_wib,
    resolve_active_days_count,
    resolve_effective_end_date,
    resolve_effective_start_date,
    resolve_elapsed_days,
)
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_rupiah,
    format_signed_rupiah,
    sum_money,
    to_money_decimal,
    to_money_number,
)


class TransactionLedgerMixin:
    """Transaksi harian, akun/dompet, pemasukan, transfer, rekonsiliasi, mutasi, dan otomatisasi rekening."""

    # ------------------------------------------------------------------
    # Helpers Internal Personal Ledger
    # ------------------------------------------------------------------
    def _require_ledger_repos(self) -> tuple[
        AccountRepository,
        IncomeRepository,
        TransferRepository,
        ReconciliationRepository,
    ]:
        if (
            self.account_repo is None
            or self.income_repo is None
            or self.transfer_repo is None
            or self.reconciliation_repo is None
        ):
            raise RuntimeError(
                "Repository personal ledger belum dikonfigurasi pada BudgetControlService."
            )
        return (
            self.account_repo,
            self.income_repo,
            self.transfer_repo,
            self.reconciliation_repo,
        )

    def _recalculate_accounts(self, *account_ids: int | None) -> None:
        if self.account_repo is None:
            return
        seen: set[int] = set()
        for acc_id in account_ids:
            if acc_id is not None and acc_id not in seen:
                self.account_repo.recalculate_balance(acc_id)
                seen.add(acc_id)

    # ------------------------------------------------------------------
    # Transactions (Create, Read, Update, Soft Delete, Restore)
    # ------------------------------------------------------------------
    def record_expense(
        self,
        *,
        transaction_date: date | str,
        amount: MoneyAmount,
        category_id: int | None,
        description: str = "",
        is_reward: bool = False,
        is_complete: bool = True,
        require_category: bool = True,
        account_id: int | None = None,
        idempotency_hash: str | None = None,
        locked_pocket_id: int | None = None,
        split_bill_id: int | None = None,
    ) -> Transaction:
        """Memvalidasi dan mencatat transaksi pengeluaran baru serta memperbarui saldo akun terkait."""
        validated = validate_transaction_input(
            transaction_date=transaction_date,
            amount=amount,
            category_id=category_id,
            description=description,
            is_reward=is_reward,
            is_complete=is_complete,
            transaction_type="expense",
            require_category=require_category,
            account_id=account_id,
            idempotency_hash=idempotency_hash,
            locked_pocket_id=locked_pocket_id,
            split_bill_id=split_bill_id,
        )
        tx_date: date = validated["transaction_date"]
        self._assert_date_period_is_open(tx_date, "menambahkan transaksi baru")
        if validated["category_id"] is not None:
            cat = self.category_repo.get_by_id(validated["category_id"])
            if cat is None or not cat.is_active:
                raise ValidationError("Kategori yang dipilih tidak ditemukan atau tidak aktif.")

        if validated["account_id"] is not None:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia untuk menautkan akun sumber dana.")
            acc = self.account_repo.get_by_id(validated["account_id"])
            if acc is None or not acc.is_active:
                raise ValidationError("Akun sumber dana tidak ditemukan atau tidak aktif.")

        if validated["locked_pocket_id"] is not None:
            if self.locked_pocket_repo is None:
                raise ValidationError("Repository Pos Terkunci belum tersedia.")
            pocket = self.locked_pocket_repo.get_by_id(validated["locked_pocket_id"])
            if pocket is None or not pocket.is_active:
                raise ValidationError("Pos Terkunci yang dipilih tidak ditemukan atau tidak aktif.")

        if validated["idempotency_hash"] is not None:
            if self.transaction_repo.exists_by_idempotency_hash(validated["idempotency_hash"]):
                raise ValidationError(
                    "Transaksi duplikat terdeteksi berdasarkan idempotency_hash dan tidak disimpan ulang."
                )

        tx = Transaction(id=None, **validated)
        created = self.transaction_repo.create(tx)
        self._recalculate_accounts(created.account_id)
        return created

    def update_expense(
        self,
        transaction_id: int,
        *,
        transaction_date: date | str,
        amount: MoneyAmount,
        category_id: int | None,
        description: str = "",
        is_reward: bool = False,
        is_complete: bool = True,
        require_category: bool = True,
        account_id: int | None = _KEEP_EXISTING,
        locked_pocket_id: int | None = _KEEP_EXISTING,
        split_bill_id: int | None = _KEEP_EXISTING,
        clear_locked_pocket: bool = False,
    ) -> Transaction:
        """Memperbarui transaksi pengeluaran aktif.

        Perubahan pada transaksi masa lalu otomatis memicu perhitungan ulang
        deterministik untuk seluruh hari setelah tanggal transaksi tersebut dan
        memperbarui saldo akun sumber dana lama maupun baru.
        """
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=False)
        if existing is None:
            raise ValidationError("Transaksi tidak ditemukan atau sudah dihapus.")

        self._assert_date_period_is_open(existing.transaction_date, "mengubah transaksi")

        resolved_account_id = (
            existing.account_id if account_id is _KEEP_EXISTING else account_id
        )
        if clear_locked_pocket:
            resolved_pocket_id = None
        else:
            resolved_pocket_id = (
                existing.locked_pocket_id if locked_pocket_id is _KEEP_EXISTING else locked_pocket_id
            )
        resolved_split_id = (
            existing.split_bill_id if split_bill_id is _KEEP_EXISTING else split_bill_id
        )

        validated = validate_transaction_input(
            transaction_date=transaction_date,
            amount=amount,
            category_id=category_id,
            description=description,
            is_reward=is_reward,
            is_complete=is_complete,
            transaction_type="expense",
            require_category=require_category,
            account_id=resolved_account_id,
            idempotency_hash=existing.idempotency_hash,
            locked_pocket_id=resolved_pocket_id,
            split_bill_id=resolved_split_id,
        )
        new_date: date = validated["transaction_date"]
        if (new_date.year, new_date.month) != (
            existing.transaction_date.year,
            existing.transaction_date.month,
        ):
            self._assert_date_period_is_open(
                new_date, "memindahkan transaksi ke periode tersebut"
            )

        if validated["category_id"] is not None:
            cat = self.category_repo.get_by_id(validated["category_id"])
            if cat is None:
                raise ValidationError("Kategori yang dipilih tidak ditemukan.")

        if validated["account_id"] is not None:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(validated["account_id"])
            if acc is None:
                raise ValidationError("Akun sumber dana yang dipilih tidak ditemukan.")

        if validated["locked_pocket_id"] is not None:
            if self.locked_pocket_repo is None:
                raise ValidationError("Repository Pos Terkunci belum tersedia.")
            pocket = self.locked_pocket_repo.get_by_id(validated["locked_pocket_id"])
            if pocket is None:
                raise ValidationError("Pos Terkunci yang dipilih tidak ditemukan.")

        # Cek keterkaitan Split Bill sebelum menyimpan agar validasi pembayar wajib berdompet dijalankan lebih dulu
        linked_sb: SplitBill | None = None
        if self.split_bill_repo is not None:
            if existing.split_bill_id is not None:
                linked_sb = self.split_bill_repo.get_by_id(existing.split_bill_id)
            if linked_sb is None:
                for cand_sb in self.split_bill_repo.list_all(include_deleted=False):
                    if cand_sb.linked_transaction_id == transaction_id:
                        linked_sb = cand_sb
                        break
        if linked_sb is not None and linked_sb.payer_type == "self" and validated["account_id"] is None:
            raise ValidationError("Split Bill yang dibayar sendiri wajib memiliki dompet/rekening pembayar.")
        if linked_sb is not None and linked_sb.id is not None and validated["split_bill_id"] is None:
            validated["split_bill_id"] = linked_sb.id

        updated = Transaction(id=transaction_id, **validated)
        saved = self.transaction_repo.update(updated)
        touched_acc_ids: list[int | None] = [existing.account_id, saved.account_id]

        # 1. Propagasi atomik ke induk Split Bill & seluruh anak Talangan/Piutang/Utang
        if linked_sb is not None and linked_sb.id is not None and self.split_bill_repo is not None:
            amt_delta_d = to_money_decimal(saved.amount) - to_money_decimal(existing.amount)
            next_personal_d = to_money_decimal(saved.amount)
            next_grand_d = max(Decimal("0.00"), to_money_decimal(linked_sb.grand_total) + amt_delta_d)
            next_shares = []
            for sh in linked_sb.shares:
                sh_copy = dict(sh)
                if str(sh_copy.get("participant") or "").strip().lower() == "saya":
                    sh_copy["total"] = to_money_number(next_personal_d)
                    if "total_share" in sh_copy:
                        sh_copy["total_share"] = to_money_number(next_personal_d)
                next_shares.append(sh_copy)
            next_sb_acc = (
                saved.account_id if linked_sb.payer_type == "self" else linked_sb.account_id
            )
            touched_acc_ids.append(linked_sb.account_id)
            touched_acc_ids.append(next_sb_acc)
            self.split_bill_repo.update(
                SplitBill(
                    id=linked_sb.id,
                    transaction_date=saved.transaction_date,
                    merchant=linked_sb.merchant,
                    category_id=saved.category_id,
                    payer_type=linked_sb.payer_type,
                    payer_name=linked_sb.payer_name,
                    account_id=next_sb_acc,
                    subtotal=linked_sb.subtotal,
                    tax_amount=linked_sb.tax_amount,
                    service_amount=linked_sb.service_amount,
                    fee_amount=linked_sb.fee_amount,
                    discount_amount=linked_sb.discount_amount,
                    grand_total=to_money_number(next_grand_d),
                    personal_share=to_money_number(next_personal_d),
                    distribution_mode=linked_sb.distribution_mode,
                    participants=list(linked_sb.participants),
                    shares=next_shares,
                    linked_transaction_id=saved.id,
                    destination_account_info=linked_sb.destination_account_info,
                    notes=linked_sb.notes,
                    items=list(linked_sb.items),
                )
            )
            if self.reimbursement_repo is not None:
                for reimb in self.reimbursement_repo.list_all(include_deleted=False):
                    if reimb.id is None:
                        continue
                    is_child = reimb.split_bill_id == linked_sb.id or (
                        reimb.linked_transaction_id is not None
                        and reimb.linked_transaction_id == transaction_id
                    )
                    if not is_child:
                        continue
                    touched_acc_ids.append(reimb.account_id)
                    touched_acc_ids.append(reimb.settlement_account_id)
                    touched_acc_ids.extend(
                        p.account_id for p in getattr(reimb, "payments", []) if p.account_id is not None
                    )
                    next_reimb_acc = (
                        saved.account_id if reimb.direction == "receivable" and linked_sb.payer_type == "self" else reimb.account_id
                    )
                    touched_acc_ids.append(next_reimb_acc)
                    self.reimbursement_repo.update(
                        ReimbursementEntry(
                            id=reimb.id,
                            direction=reimb.direction,
                            transaction_date=saved.transaction_date,
                            counterparty=reimb.counterparty,
                            description=reimb.description,
                            category_id=saved.category_id,
                            total_amount=reimb.total_amount,
                            personal_share=reimb.personal_share,
                            reimbursable_amount=reimb.reimbursable_amount,
                            split_count=reimb.split_count,
                            account_id=next_reimb_acc,
                            linked_transaction_id=saved.id,
                            status=reimb.status,
                            settlement_account_id=reimb.settlement_account_id,
                            settlement_date=reimb.settlement_date,
                            settled_at=reimb.settled_at,
                            paid_amount=reimb.paid_amount,
                            due_date=reimb.due_date,
                            debt_category=reimb.debt_category,
                            split_bill_id=linked_sb.id,
                        )
                    )
        # 2. Propagasi ke Utang/Piutang mandiri (bukan Split Bill) yang tertaut ke transaksi ini
        elif self.reimbursement_repo is not None:
            for reimb in self.reimbursement_repo.list_all(include_deleted=False):
                if reimb.id is None or reimb.linked_transaction_id != transaction_id:
                    continue
                touched_acc_ids.append(reimb.account_id)
                touched_acc_ids.append(reimb.settlement_account_id)
                touched_acc_ids.extend(
                    p.account_id for p in getattr(reimb, "payments", []) if p.account_id is not None
                )
                next_reimb_acc = (
                    saved.account_id if reimb.direction == "receivable" else reimb.account_id
                )
                touched_acc_ids.append(next_reimb_acc)
                next_personal = (
                    to_money_number(saved.amount)
                    if reimb.split_bill_id is None
                    else reimb.personal_share
                )
                next_total = (
                    to_money_number(to_money_decimal(saved.amount) + to_money_decimal(reimb.reimbursable_amount))
                    if reimb.split_bill_id is None
                    else reimb.total_amount
                )
                self.reimbursement_repo.update(
                    ReimbursementEntry(
                        id=reimb.id,
                        direction=reimb.direction,
                        transaction_date=saved.transaction_date,
                        counterparty=reimb.counterparty,
                        description=reimb.description,
                        category_id=saved.category_id,
                        total_amount=next_total,
                        personal_share=next_personal,
                        reimbursable_amount=reimb.reimbursable_amount,
                        split_count=reimb.split_count,
                        account_id=next_reimb_acc,
                        linked_transaction_id=saved.id,
                        status=reimb.status,
                        settlement_account_id=reimb.settlement_account_id,
                        settlement_date=reimb.settlement_date,
                        settled_at=reimb.settled_at,
                        paid_amount=reimb.paid_amount,
                        due_date=reimb.due_date,
                        debt_category=reimb.debt_category,
                        split_bill_id=reimb.split_bill_id,
                    )
                )

        # 3. Propagasi jika transaksi ini adalah biaya admin transfer
        if self.transfer_repo is not None:
            for tr in self.transfer_repo.list_all():
                if tr.id is not None and tr.fee_transaction_id == transaction_id:
                    touched_acc_ids.extend([tr.from_account_id, tr.to_account_id])
                    self.transfer_repo.update(
                        AccountTransfer(
                            id=tr.id,
                            from_account_id=tr.from_account_id,
                            to_account_id=tr.to_account_id,
                            transfer_date=saved.transaction_date,
                            amount=tr.amount,
                            fee_amount=saved.amount,
                            notes=tr.notes,
                            fee_transaction_id=tr.fee_transaction_id,
                        )
                    )
                    break

        # 4. Propagasi jika transaksi ini adalah biaya admin otomatisasi rekening
        if self.automation_repo is not None:
            for lg in self.automation_repo.list_logs(include_skipped=False):
                if lg.id is not None and lg.linked_transaction_id == transaction_id:
                    touched_acc_ids.append(lg.account_id)
                    amt_d = to_money_decimal(saved.amount)
                    self.automation_repo.update_log(
                        lg.id,
                        gross_amount=to_money_number(amt_d),
                        tax_amount=0,
                        net_amount=to_money_number(-amt_d),
                        notes=saved.description or lg.notes,
                        status="applied",
                    )
                    break

        self._recalculate_accounts(*touched_acc_ids)
        return saved

    def mark_transaction_non_daily(self, transaction_id: int) -> Transaction:
        """Menandai transaksi pengeluaran aktif sebagai Non-Harian (is_reward=True)."""
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=False)
        if existing is None:
            raise LookupError("Transaksi tidak ditemukan atau sudah dihapus.")
        if existing.transaction_type != "expense":
            raise ValidationError("Hanya pengeluaran yang dapat dipindahkan ke Non-Harian.")
        return self.update_expense(
            transaction_id,
            transaction_date=existing.transaction_date,
            amount=existing.amount,
            category_id=existing.category_id,
            description=existing.description,
            is_reward=True,
            is_complete=existing.is_complete,
            require_category=False,
            account_id=_KEEP_EXISTING,
            locked_pocket_id=_KEEP_EXISTING,
            split_bill_id=_KEEP_EXISTING,
        )

    def soft_delete_transaction(self, transaction_id: int) -> bool:
        """Menghapus transaksi secara lembut beserta entitas tertaut (Split Bill/Talangan/Biaya Admin)."""
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=False)
        if existing is None:
            return False
        self._assert_date_period_is_open(existing.transaction_date, "menghapus transaksi")

        # 1. Jika terhubung ke Split Bill aktif -> hapus tuntas satu kesatuan Split Bill
        linked_sb: SplitBill | None = None
        if self.split_bill_repo is not None:
            if existing.split_bill_id is not None:
                linked_sb = self.split_bill_repo.get_by_id(existing.split_bill_id)
            if linked_sb is None:
                for cand_sb in self.split_bill_repo.list_all(include_deleted=False):
                    if cand_sb.linked_transaction_id == transaction_id:
                        linked_sb = cand_sb
                        break
        if linked_sb is not None and linked_sb.id is not None:
            return self.delete_split_bill(linked_sb.id)

        touched_acc_ids: list[int | None] = [existing.account_id]

        # 2. Hapus catatan Talangan/Piutang yang menunjuk transaksi ini (orphan maupun mandiri)
        if self.reimbursement_repo is not None:
            for reimb in self.reimbursement_repo.list_all(include_deleted=False):
                if reimb.id is None:
                    continue
                is_linked = (
                    (existing.split_bill_id is not None and reimb.split_bill_id == existing.split_bill_id)
                    or reimb.linked_transaction_id == transaction_id
                )
                if is_linked:
                    touched_acc_ids.append(reimb.account_id)
                    touched_acc_ids.append(reimb.settlement_account_id)
                    touched_acc_ids.extend(
                        p.account_id for p in getattr(reimb, "payments", []) if p.account_id is not None
                    )
                    self.reimbursement_repo.soft_delete(reimb.id)

        # 3. Jika transaksi adalah biaya admin transfer -> nolkan fee pada transfer induk
        if self.transfer_repo is not None:
            for tr in self.transfer_repo.list_all():
                if tr.id is not None and tr.fee_transaction_id == transaction_id:
                    touched_acc_ids.extend([tr.from_account_id, tr.to_account_id])
                    self.transfer_repo.update(
                        AccountTransfer(
                            id=tr.id,
                            from_account_id=tr.from_account_id,
                            to_account_id=tr.to_account_id,
                            transfer_date=tr.transfer_date,
                            amount=tr.amount,
                            fee_amount=0,
                            notes=tr.notes,
                            fee_transaction_id=None,
                        )
                    )
                    break

        # 4. Jika transaksi adalah biaya admin otomatisasi -> tandai log sebagai skipped
        if self.automation_repo is not None:
            for lg in self.automation_repo.list_logs(include_skipped=False):
                if lg.id is not None and lg.linked_transaction_id == transaction_id:
                    touched_acc_ids.append(lg.account_id)
                    self.automation_repo.mark_skipped(lg.id)
                    break

        deleted = self.transaction_repo.soft_delete(transaction_id)
        if deleted:
            self._recalculate_accounts(*touched_acc_ids)
        return deleted

    @staticmethod
    def _deleted_close_together(
        dt_a: datetime | None,
        dt_b: datetime | None,
        max_seconds: float = 10.0,
    ) -> bool:
        if dt_a is None or dt_b is None:
            return False
        a = dt_a if dt_a.tzinfo is not None else dt_a.replace(tzinfo=timezone.utc)
        b = dt_b if dt_b.tzinfo is not None else dt_b.replace(tzinfo=timezone.utc)
        return abs((a - b).total_seconds()) <= max_seconds

    def restore_transaction(self, transaction_id: int) -> bool:
        """Memulihkan transaksi (beserta Split Bill/Talangan yang dihapus bersamaan) dan menghitung ulang saldo."""
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=True)
        if existing is None or existing.deleted_at is None:
            return False
        self._assert_date_period_is_open(existing.transaction_date, "memulihkan transaksi")
        restored = self.transaction_repo.restore(transaction_id)
        if not restored:
            return False

        touched_acc_ids: list[int | None] = [existing.account_id]
        anchor_deleted_at = existing.deleted_at

        if existing.split_bill_id is not None and self.split_bill_repo is not None:
            sb = self.split_bill_repo.get_by_id(existing.split_bill_id, include_deleted=True)
            if sb is not None and sb.deleted_at is not None:
                anchor_deleted_at = sb.deleted_at
                self.split_bill_repo.restore(existing.split_bill_id)
                touched_acc_ids.append(sb.account_id)
            if self.reimbursement_repo is not None:
                for reimb in self.reimbursement_repo.list_all(include_deleted=True):
                    if reimb.id is None or reimb.deleted_at is None:
                        continue
                    if reimb.split_bill_id == existing.split_bill_id and self._deleted_close_together(
                        reimb.deleted_at, anchor_deleted_at
                    ):
                        self.reimbursement_repo.restore(reimb.id)
                        touched_acc_ids.append(reimb.account_id)
                        touched_acc_ids.append(reimb.settlement_account_id)
                        touched_acc_ids.extend(
                            p.account_id for p in getattr(reimb, "payments", []) if p.account_id is not None
                        )
        elif self.reimbursement_repo is not None:
            for reimb in self.reimbursement_repo.list_all(include_deleted=True):
                if reimb.id is None or reimb.deleted_at is None or reimb.split_bill_id is not None:
                    continue
                if reimb.linked_transaction_id == transaction_id and self._deleted_close_together(
                    reimb.deleted_at, anchor_deleted_at
                ):
                    self.reimbursement_repo.restore(reimb.id)
                    touched_acc_ids.append(reimb.account_id)
                    touched_acc_ids.append(reimb.settlement_account_id)
                    touched_acc_ids.extend(
                        p.account_id for p in getattr(reimb, "payments", []) if p.account_id is not None
                    )

        self._recalculate_accounts(*touched_acc_ids)
        return restored

    def list_month_transactions(
        self,
        year: int,
        month: int,
        *,
        include_deleted: bool = False,
    ) -> list[Transaction]:
        start_date, end_date = get_month_date_range(year, month)
        return self.transaction_repo.list_by_date_range(
            start_date, end_date, include_deleted=include_deleted
        )

    def list_period_transactions(
        self,
        year: int,
        month: int,
        *,
        include_deleted: bool = False,
    ) -> list[Transaction]:
        """Mengambil transaksi dalam rentang aktual [period_start, period_end] slot (year, month)."""
        start_date, end_date = self.get_period_date_range(year, month)
        return self.transaction_repo.list_by_date_range(
            start_date, end_date, include_deleted=include_deleted
        )

    def list_recent_transactions(self, *, limit: int = 20) -> list[Transaction]:
        """Mengambil transaksi aktif terbaru untuk konteks kebiasaan kategori AI."""
        return self.transaction_repo.list_recent(limit=limit)

    # ------------------------------------------------------------------
    # Phase 2 Personal Ledger: Accounts, Income, Transfers, Reconciliations, Reward Disbursement
    # ------------------------------------------------------------------
    def list_accounts(self, *, active_only: bool = True) -> list[Account]:
        if self.account_repo is None:
            return []
        return self.account_repo.list_all(active_only=active_only)

    def get_account(self, account_id: int) -> Account | None:
        if self.account_repo is None:
            return None
        return self.account_repo.get_by_id(account_id)

    def create_account(
        self,
        *,
        name: str,
        account_type: str,
        initial_balance: int = 0,
    ) -> Account:
        """Memvalidasi dan membuat akun keuangan baru pada personal ledger."""
        account_repo, _, _, _ = self._require_ledger_repos()
        validated = validate_account_input(
            name=name,
            account_type=account_type,
            initial_balance=initial_balance,
        )
        existing = account_repo.get_by_name(validated["name"])
        if existing is not None:
            raise ValidationError(f"Akun dengan nama '{validated['name']}' sudah terdaftar.")
        account = Account(
            id=None,
            name=validated["name"],
            account_type=validated["account_type"],
            initial_balance=validated["initial_balance"],
            current_balance=validated["initial_balance"],
            is_active=True,
        )
        return account_repo.create(account)

    def toggle_account_active(self, account_id: int, *, is_active: bool) -> Account:
        account_repo, _, _, _ = self._require_ledger_repos()
        existing = account_repo.get_by_id(account_id)
        if existing is None:
            raise ValidationError("Akun tidak ditemukan.")
        return account_repo.set_active(account_id, is_active=is_active)

    def update_account(
        self,
        account_id: int,
        *,
        name: str,
        account_type: str,
        initial_balance: int,
        is_active: bool = True,
    ) -> Account:
        """Memperbarui nama, tipe, saldo awal, dan status akun lalu menghitung ulang saldo saat ini."""
        account_repo, _, _, _ = self._require_ledger_repos()
        existing = account_repo.get_by_id(account_id)
        if existing is None:
            raise ValidationError("Akun tidak ditemukan.")
        validated = validate_account_input(
            name=name,
            account_type=account_type,
            initial_balance=initial_balance,
        )
        by_name = account_repo.get_by_name(validated["name"])
        if by_name is not None and by_name.id != account_id:
            raise ValidationError(f"Nama akun '{validated['name']}' sudah dipakai akun lain.")
        return account_repo.update(
            account_id,
            name=validated["name"],
            account_type=validated["account_type"],
            initial_balance=validated["initial_balance"],
            is_active=bool(is_active),
        )

    def delete_account(self, account_id: int) -> bool:
        """Menghapus akun permanen jika belum memiliki riwayat transaksi, pemasukan, transfer, atau rekonsiliasi."""
        account_repo, _, _, _ = self._require_ledger_repos()
        existing = account_repo.get_by_id(account_id)
        if existing is None:
            raise ValidationError("Akun tidak ditemukan.")
        refs = account_repo.count_references(account_id)
        total_refs = sum(refs.values())
        if total_refs > 0:
            raise ValidationError(
                f"Akun '{existing.name}' masih terhubung ke {total_refs} catatan keuangan. "
                "Nonaktifkan saja agar riwayat saldo tetap akurat."
            )
        return account_repo.delete(account_id)

    def get_ledger_summary(self) -> LedgerSummary:
        """Menghitung total kekayaan bersih, saldo likuid, dana bebas, pos terkunci, dan utang/piutang aktif."""
        pockets = self.list_locked_pockets(active_only=True)
        locked_sav_d = sum(
            (to_money_decimal(p.remaining_amount) for p in pockets if p.pocket_type == "savings_buffer"),
            Decimal("0.00"),
        )
        locked_obl_d = sum(
            (to_money_decimal(p.remaining_amount) for p in pockets if p.pocket_type == "routine_obligation"),
            Decimal("0.00"),
        )
        locked_oth_d = sum(
            (
                to_money_decimal(p.remaining_amount)
                for p in pockets
                if p.pocket_type not in ("savings_buffer", "routine_obligation")
            ),
            Decimal("0.00"),
        )
        locked_total_d = locked_sav_d + locked_obl_d + locked_oth_d

        reimbs = self.list_reimbursements()
        person_ledger = self.get_person_ledger(reimbursements=reimbs)
        active_rec_d = to_money_decimal(person_ledger["summary"]["receivable_open_total"])
        active_pay_d = to_money_decimal(person_ledger["summary"]["payable_open_total"])

        if self.account_repo is None:
            return LedgerSummary(
                total_net_worth=0,
                liquid_balance=0,
                savings_balance=0,
                reward_wallet_balance=0,
                active_account_count=0,
                accounts=[],
                locked_savings_buffer_total=to_money_number(locked_sav_d),
                locked_obligation_total=to_money_number(locked_obl_d),
                locked_other_total=to_money_number(locked_oth_d),
                locked_pocket_total=to_money_number(locked_total_d),
                free_liquid_balance=0,
                active_receivables_total=to_money_number(active_rec_d),
                active_payables_total=to_money_number(active_pay_d),
            )
        accounts = self.account_repo.list_all(active_only=True)
        total_net_worth = sum_money(a.current_balance for a in accounts)
        liquid_d = sum(
            (to_money_decimal(a.current_balance) for a in accounts if a.account_type in ("bank", "ewallet", "cash")),
            Decimal("0.00"),
        )
        savings_balance = sum_money(
            a.current_balance for a in accounts if a.account_type == "savings"
        )
        reward_wallet_balance = sum_money(
            a.current_balance for a in accounts if a.account_type == "reward_wallet"
        )
        free_liquid_d = max(Decimal("0.00"), liquid_d - locked_total_d)
        return LedgerSummary(
            total_net_worth=total_net_worth,
            liquid_balance=to_money_number(liquid_d),
            savings_balance=savings_balance,
            reward_wallet_balance=reward_wallet_balance,
            active_account_count=len(accounts),
            accounts=accounts,
            locked_savings_buffer_total=to_money_number(locked_sav_d),
            locked_obligation_total=to_money_number(locked_obl_d),
            locked_other_total=to_money_number(locked_oth_d),
            locked_pocket_total=to_money_number(locked_total_d),
            free_liquid_balance=to_money_number(free_liquid_d),
            active_receivables_total=to_money_number(active_rec_d),
            active_payables_total=to_money_number(active_pay_d),
        )

    def get_cash_three_layers_summary(
        self,
        year: int | None = None,
        month: int | None = None,
        as_of_date: date | None = None,
    ) -> dict[str, Any]:
        """Sumber kebenaran tunggal Kas 3 Lapis:
        total_saldo_kas = sisa_budget_operasional + sisa_pos_terkunci + dana_bebas_murni.
        """
        ref_date = as_of_date or get_today_wib()
        y = year if year is not None else ref_date.year
        m = month if month is not None else ref_date.month

        ledger = self.get_ledger_summary()
        active_pockets = self.list_locked_pockets(active_only=True)
        total_saldo_kas_d = to_money_decimal(ledger.total_net_worth)
        sisa_pos_terkunci_d = sum(
            (to_money_decimal(p.remaining_amount) for p in active_pockets),
            Decimal("0.00"),
        )

        period_obj = self.get_budget_period(y, m)
        period_exists = period_obj is not None
        if period_obj is not None:
            cutoff = resolve_effective_start_date(y, m, period_obj.effective_start_date)
            cutoff_end = resolve_effective_end_date(
                y, m, period_obj.effective_end_date, effective_start_date=cutoff
            )
            _, p_status = resolve_elapsed_days(
                y, m, ref_date, effective_start_date=cutoff, effective_end_date=cutoff_end
            )
            txs = self.list_period_transactions(y, m, include_deleted=False)
            eligible_spent_d = Decimal("0.00")
            if p_status != "future":
                for tx in txs:
                    if (
                        tx.deleted_at is None
                        and tx.transaction_type == "expense"
                        and not tx.is_reward
                        and getattr(tx, "locked_pocket_id", None) is None
                        and getattr(tx, "category_budget_scope", "daily") != "special"
                        and cutoff <= tx.transaction_date <= cutoff_end
                        and (p_status == "past" or tx.transaction_date <= ref_date)
                    ):
                        eligible_spent_d += to_money_decimal(tx.amount)
            monthly_target_d = max(Decimal("0.00"), to_money_decimal(period_obj.monthly_budget))
            sisa_budget_operasional_d = max(Decimal("0.00"), monthly_target_d - eligible_spent_d)
        else:
            sisa_budget_operasional_d = Decimal("0.00")

        dana_bebas_murni_d = total_saldo_kas_d - sisa_budget_operasional_d - sisa_pos_terkunci_d
        is_cash_deficit = dana_bebas_murni_d < Decimal("0.00")

        # Persentase 3 lapis untuk Stacked Progress Bar
        pos_budget_d = max(Decimal("0.00"), sisa_budget_operasional_d)
        pos_locked_d = max(Decimal("0.00"), sisa_pos_terkunci_d)
        pos_free_d = max(Decimal("0.00"), dana_bebas_murni_d)
        stack_denom_d = pos_budget_d + pos_locked_d + pos_free_d
        if stack_denom_d > Decimal("0.00"):
            sisa_budget_pct = round(float((pos_budget_d * Decimal("100")) / stack_denom_d), 1)
            sisa_pos_terkunci_pct = round(float((pos_locked_d * Decimal("100")) / stack_denom_d), 1)
            dana_bebas_pct = max(0.0, round(100.0 - sisa_budget_pct - sisa_pos_terkunci_pct, 1))
        else:
            sisa_budget_pct = 0.0
            sisa_pos_terkunci_pct = 0.0
            dana_bebas_pct = 0.0

        # Ringkasan progress Pos Terkunci aktif
        locked_pockets_summary: list[dict[str, Any]] = []
        total_locked_target_d = Decimal("0.00")
        for p in active_pockets:
            target_d = max(Decimal("0.00"), to_money_decimal(p.allocated_amount))
            used_d = max(Decimal("0.00"), to_money_decimal(p.spent_amount))
            rem_d = max(Decimal("0.00"), to_money_decimal(p.remaining_amount))
            total_locked_target_d += target_d
            pct_remaining = round(float((rem_d * Decimal("100")) / target_d), 1) if target_d > Decimal("0.00") else 0.0
            pct_used = round(float((used_d * Decimal("100")) / target_d), 1) if target_d > Decimal("0.00") else 0.0
            locked_pockets_summary.append(
                {
                    "id": p.id,
                    "name": p.name,
                    "pocket_type": p.pocket_type,
                    "pocket_type_label": LOCKED_POCKET_TYPE_LABELS.get(p.pocket_type, p.pocket_type),
                    "target_amount": to_money_number(target_d),
                    "target_amount_formatted": format_rupiah(target_d),
                    "used_amount": to_money_number(used_d),
                    "used_amount_formatted": format_rupiah(used_d),
                    "remaining_amount": to_money_number(rem_d),
                    "remaining_amount_formatted": format_rupiah(rem_d),
                    "pct_remaining": pct_remaining,
                    "pct_used": min(100.0, pct_used),
                    "account_id": p.account_id,
                    "account_name": p.account_name or "",
                }
            )

        # Saldo Efektif (+Piutang / -Utang)
        if self.reimbursement_repo is not None:
            person_summary = self.get_person_ledger()["summary"]
            piutang_aktif_d = to_money_decimal(person_summary.get("receivable_open_total", 0))
            utang_aktif_d = to_money_decimal(person_summary.get("payable_open_total", 0))
            net_piutang_utang_d = to_money_decimal(person_summary.get("net_open_total", 0))
        else:
            piutang_aktif_d = Decimal("0.00")
            utang_aktif_d = Decimal("0.00")
            net_piutang_utang_d = Decimal("0.00")
        saldo_efektif_d = total_saldo_kas_d + net_piutang_utang_d

        # Arus Kas Bersih Bulan Ini (Net Cashflow) + Burn Rate + Cash Runway + Proyeksi Saldo Nyata EOM
        cutoff_eff = resolve_effective_start_date(
            y, m, period_obj.effective_start_date if period_obj is not None else None
        )
        cutoff_end_eff = resolve_effective_end_date(
            y,
            m,
            period_obj.effective_end_date if period_obj is not None else None,
            effective_start_date=cutoff_eff,
        )
        elapsed_days_cash, period_status_cash = resolve_elapsed_days(
            y,
            m,
            ref_date,
            effective_start_date=cutoff_eff,
            effective_end_date=cutoff_end_eff,
        )
        active_days_cash = resolve_active_days_count(y, m, cutoff_eff, cutoff_end_eff)
        remaining_days_cash = max(0, active_days_cash - elapsed_days_cash)

        month_incomes = self.list_month_incomes(y, m, include_deleted=False)
        month_txs = self.list_month_transactions(y, m, include_deleted=False)
        total_masuk_d = Decimal("0.00")
        keluar_operasional_d = Decimal("0.00")
        keluar_pos_terkunci_d = Decimal("0.00")
        keluar_reward_d = Decimal("0.00")

        if period_status_cash != "future":
            for inc in month_incomes:
                if inc.is_deleted:
                    continue
                if period_status_cash == "current" and inc.entry_date > ref_date:
                    continue
                total_masuk_d += to_money_decimal(inc.amount)

            for tx in month_txs:
                if tx.deleted_at is not None or tx.transaction_type != "expense":
                    continue
                if period_status_cash == "current" and tx.transaction_date > ref_date:
                    continue
                amt_d = to_money_decimal(tx.amount)
                if (
                    getattr(tx, "locked_pocket_id", None) is not None
                    or getattr(tx, "category_budget_scope", "daily") == "special"
                ):
                    keluar_pos_terkunci_d += amt_d
                elif tx.is_reward:
                    keluar_reward_d += amt_d
                else:
                    keluar_operasional_d += amt_d

        total_keluar_riil_d = keluar_operasional_d + keluar_pos_terkunci_d + keluar_reward_d
        net_cashflow_d = total_masuk_d - total_keluar_riil_d
        if net_cashflow_d > Decimal("0.00"):
            net_cashflow_status = "surplus"
        elif net_cashflow_d < Decimal("0.00"):
            net_cashflow_status = "defisit"
        else:
            net_cashflow_status = "impas"

        # Burn rate operasional & budget dasar untuk Runway + Proyeksi Saldo Nyata EOM
        if period_status_cash != "future" and elapsed_days_cash > 0:
            op_spent_since_cutoff_d = Decimal("0.00")
            for tx in month_txs:
                if (
                    tx.deleted_at is None
                    and tx.transaction_type == "expense"
                    and not tx.is_reward
                    and getattr(tx, "locked_pocket_id", None) is None
                    and getattr(tx, "category_budget_scope", "daily") != "special"
                    and tx.transaction_date >= cutoff_eff
                    and (period_status_cash == "past" or tx.transaction_date <= ref_date)
                ):
                    op_spent_since_cutoff_d += to_money_decimal(tx.amount)
            burn_rate_daily_d = (op_spent_since_cutoff_d / Decimal(elapsed_days_cash)).quantize(
                Decimal("0.01")
            )
        else:
            burn_rate_daily_d = Decimal("0.00")

        base_daily_d = (
            to_money_decimal(period_obj.default_daily_budget)
            if period_obj is not None
            else to_money_decimal(DEFAULT_BUDGET_CONFIG.default_daily_budget)
        )

        kas_cair_d = max(Decimal("0.00"), total_saldo_kas_d)
        kas_operasional_d = max(Decimal("0.00"), total_saldo_kas_d - sisa_pos_terkunci_d)
        runway_burn_days = (
            round(float(kas_cair_d / burn_rate_daily_d), 1)
            if burn_rate_daily_d > Decimal("0.00")
            else None
        )
        runway_budget_days = (
            round(float(kas_cair_d / base_daily_d), 1)
            if base_daily_d > Decimal("0.00")
            else None
        )
        op_runway_burn_days = (
            round(float(kas_operasional_d / burn_rate_daily_d), 1)
            if burn_rate_daily_d > Decimal("0.00")
            else None
        )
        op_runway_budget_days = (
            round(float(kas_operasional_d / base_daily_d), 1)
            if base_daily_d > Decimal("0.00")
            else None
        )

        # Proyeksi Saldo Kas Nyata Akhir Bulan (2 Skenario)
        if period_status_cash == "past" or remaining_days_cash == 0:
            proj_spend_patuh_d = Decimal("0.00")
            proj_spend_burn_d = Decimal("0.00")
        elif period_status_cash == "future":
            proj_spend_patuh_d = (
                max(Decimal("0.00"), to_money_decimal(period_obj.monthly_budget))
                if period_obj is not None
                else Decimal("0.00")
            )
            proj_spend_burn_d = Decimal("0.00")
        else:
            proj_spend_patuh_d = sisa_budget_operasional_d
            proj_spend_burn_d = burn_rate_daily_d * Decimal(remaining_days_cash)

        projected_cash_patuh_d = total_saldo_kas_d - proj_spend_patuh_d
        projected_cash_burn_d = total_saldo_kas_d - proj_spend_burn_d
        delta_patuh_vs_burn_d = projected_cash_patuh_d - projected_cash_burn_d

        # Perincian per dompet untuk badge `Terkunci RpX | Bebas RpY`
        locked_by_acc: dict[int, Decimal] = {}
        count_by_acc: dict[int, int] = {}
        for p in active_pockets:
            if p.account_id is not None:
                aid = int(p.account_id)
                locked_by_acc[aid] = locked_by_acc.get(aid, Decimal("0.00")) + max(
                    Decimal("0.00"), to_money_decimal(p.remaining_amount)
                )
                count_by_acc[aid] = count_by_acc.get(aid, 0) + 1

        account_breakdown: dict[int, dict[str, Any]] = {}
        for acc in ledger.accounts:
            if acc.id is None:
                continue
            aid = int(acc.id)
            bal_d = to_money_decimal(acc.current_balance)
            l_d = locked_by_acc.get(aid, Decimal("0.00"))
            f_d = bal_d - l_d
            account_breakdown[aid] = {
                "locked_amount": to_money_number(l_d),
                "locked_amount_formatted": format_rupiah(l_d),
                "free_amount": to_money_number(f_d),
                "free_amount_formatted": format_signed_rupiah(f_d) if f_d < Decimal("0.00") else format_rupiah(f_d),
                "linked_pocket_count": count_by_acc.get(aid, 0),
                "is_deficit": f_d < Decimal("0.00"),
            }

        return {
            "year": y,
            "month": m,
            "reference_date": ref_date.isoformat(),
            "period_exists": period_exists,
            "total_saldo_kas": to_money_number(total_saldo_kas_d),
            "total_saldo_kas_formatted": format_rupiah(total_saldo_kas_d),
            "sisa_budget_operasional": to_money_number(sisa_budget_operasional_d),
            "sisa_budget_operasional_formatted": format_rupiah(sisa_budget_operasional_d),
            "sisa_budget_pct": sisa_budget_pct,
            "sisa_pos_terkunci": to_money_number(sisa_pos_terkunci_d),
            "sisa_pos_terkunci_formatted": format_rupiah(sisa_pos_terkunci_d),
            "sisa_pos_terkunci_pct": sisa_pos_terkunci_pct,
            "dana_bebas_murni": to_money_number(dana_bebas_murni_d),
            "dana_bebas_murni_formatted": (
                format_signed_rupiah(dana_bebas_murni_d)
                if is_cash_deficit
                else format_rupiah(dana_bebas_murni_d)
            ),
            "dana_bebas_pct": dana_bebas_pct,
            "is_cash_deficit": is_cash_deficit,
            "deficit_amount": to_money_number(abs(dana_bebas_murni_d)) if is_cash_deficit else 0,
            "deficit_amount_formatted": (
                format_rupiah(abs(dana_bebas_murni_d)) if is_cash_deficit else format_rupiah(0)
            ),
            "active_locked_pockets_count": len(locked_pockets_summary),
            "total_locked_target": to_money_number(total_locked_target_d),
            "total_locked_target_formatted": format_rupiah(total_locked_target_d),
            "locked_pockets_summary": locked_pockets_summary,
            "piutang_aktif": to_money_number(piutang_aktif_d),
            "piutang_aktif_formatted": format_rupiah(piutang_aktif_d),
            "utang_aktif": to_money_number(utang_aktif_d),
            "utang_aktif_formatted": format_rupiah(utang_aktif_d),
            "piutang_utang_bersih": to_money_number(net_piutang_utang_d),
            "piutang_utang_bersih_formatted": format_signed_rupiah(net_piutang_utang_d),
            "saldo_efektif": to_money_number(saldo_efektif_d),
            "saldo_efektif_formatted": (
                format_signed_rupiah(saldo_efektif_d)
                if saldo_efektif_d < Decimal("0.00")
                else format_rupiah(saldo_efektif_d)
            ),
            "net_cashflow": {
                "total_masuk": to_money_number(total_masuk_d),
                "total_masuk_formatted": format_rupiah(total_masuk_d),
                "total_keluar_riil": to_money_number(total_keluar_riil_d),
                "total_keluar_riil_formatted": format_rupiah(total_keluar_riil_d),
                "keluar_operasional": to_money_number(keluar_operasional_d),
                "keluar_pos_terkunci": to_money_number(keluar_pos_terkunci_d),
                "keluar_reward": to_money_number(keluar_reward_d),
                "net_amount": to_money_number(net_cashflow_d),
                "net_amount_formatted": format_signed_rupiah(net_cashflow_d),
                "status": net_cashflow_status,
            },
            "cash_runway": {
                "liquid_cash": to_money_number(kas_cair_d),
                "liquid_cash_formatted": format_rupiah(kas_cair_d),
                "operational_cash": to_money_number(kas_operasional_d),
                "operational_cash_formatted": format_rupiah(kas_operasional_d),
                "burn_rate_daily": to_money_number(burn_rate_daily_d),
                "burn_rate_daily_formatted": format_rupiah(burn_rate_daily_d),
                "base_daily_budget": to_money_number(base_daily_d),
                "base_daily_budget_formatted": format_rupiah(base_daily_d),
                "days_on_burn_rate": runway_burn_days,
                "days_on_base_budget": runway_budget_days,
                "op_days_on_burn_rate": op_runway_burn_days,
                "op_days_on_base_budget": op_runway_budget_days,
            },
            "cash_projection": {
                "current_cash": to_money_number(total_saldo_kas_d),
                "current_cash_formatted": format_rupiah(total_saldo_kas_d),
                "remaining_days": remaining_days_cash,
                "projected_spend_patuh_budget": to_money_number(proj_spend_patuh_d),
                "projected_spend_patuh_budget_formatted": format_rupiah(proj_spend_patuh_d),
                "projected_spend_burn_rate": to_money_number(proj_spend_burn_d),
                "projected_spend_burn_rate_formatted": format_rupiah(proj_spend_burn_d),
                "projected_end_patuh_budget": to_money_number(projected_cash_patuh_d),
                "projected_end_patuh_budget_formatted": (
                    format_signed_rupiah(projected_cash_patuh_d)
                    if projected_cash_patuh_d < Decimal("0.00")
                    else format_rupiah(projected_cash_patuh_d)
                ),
                "projected_end_burn_rate": to_money_number(projected_cash_burn_d),
                "projected_end_burn_rate_formatted": (
                    format_signed_rupiah(projected_cash_burn_d)
                    if projected_cash_burn_d < Decimal("0.00")
                    else format_rupiah(projected_cash_burn_d)
                ),
                "delta_patuh_vs_burn": to_money_number(delta_patuh_vs_burn_d),
                "delta_patuh_vs_burn_formatted": format_signed_rupiah(delta_patuh_vs_burn_d),
            },
            "account_breakdown": account_breakdown,
        }

    def record_income(
        self,
        *,
        account_id: int,
        entry_date: date | str,
        amount: MoneyAmount,
        source: str,
        notes: str = "",
        idempotency_hash: str | None = None,
    ) -> IncomeEntry:
        """Mencatat pemasukan kas ke akun tujuan tanpa mengubah `monthly_budget` secara otomatis."""
        account_repo, income_repo, _, _ = self._require_ledger_repos()
        validated = validate_income_input(
            account_id=account_id,
            entry_date=entry_date,
            amount=amount,
            source=source,
            notes=notes,
            idempotency_hash=idempotency_hash,
        )
        inc_date: date = validated["entry_date"]
        self._assert_date_period_is_open(inc_date, "mencatat pemasukan baru")

        acc = account_repo.get_by_id(validated["account_id"])
        if acc is None or not acc.is_active:
            raise ValidationError("Akun tujuan pemasukan tidak ditemukan atau tidak aktif.")

        if validated["idempotency_hash"] is not None:
            if income_repo.exists_by_idempotency_hash(validated["idempotency_hash"]):
                raise ValidationError(
                    "Pemasukan duplikat terdeteksi berdasarkan idempotency_hash dan tidak disimpan ulang."
                )

        period = self.period_repo.get_by_year_month(inc_date.year, inc_date.month)
        entry = IncomeEntry(
            id=None,
            period_id=period.id if period is not None else None,
            account_id=validated["account_id"],
            entry_date=inc_date,
            amount=validated["amount"],
            source=validated["source"],
            notes=validated["notes"],
            is_deleted=False,
            idempotency_hash=validated["idempotency_hash"],
        )
        created = income_repo.create(entry)
        self._recalculate_accounts(created.account_id)
        return created

    def update_income(
        self,
        income_id: int,
        *,
        account_id: int,
        entry_date: date | str,
        amount: MoneyAmount,
        source: str,
        notes: str = "",
    ) -> IncomeEntry:
        """Memperbarui catatan pemasukan beserta pindah dompet/tanggal dan hitung ulang kedua rekening."""
        account_repo, income_repo, _, _ = self._require_ledger_repos()
        existing = income_repo.get_by_id(income_id, include_deleted=False)
        if existing is None:
            raise LookupError("Catatan pemasukan tidak ditemukan.")

        validated = validate_income_input(
            account_id=account_id,
            entry_date=entry_date,
            amount=amount,
            source=source,
            notes=notes,
            idempotency_hash=existing.idempotency_hash,
        )
        inc_date: date = validated["entry_date"]
        self._assert_date_period_is_open(existing.entry_date, "mengubah catatan pemasukan")
        self._assert_date_period_is_open(inc_date, "mengubah catatan pemasukan")

        acc = account_repo.get_by_id(validated["account_id"])
        if acc is None or (not acc.is_active and acc.id != existing.account_id):
            raise ValidationError("Akun tujuan pemasukan tidak ditemukan atau tidak aktif.")

        period = self.period_repo.get_by_year_month(inc_date.year, inc_date.month)
        updated = income_repo.update(
            IncomeEntry(
                id=income_id,
                period_id=period.id if period is not None else None,
                account_id=validated["account_id"],
                entry_date=inc_date,
                amount=validated["amount"],
                source=validated["source"],
                notes=validated["notes"],
                is_deleted=False,
                idempotency_hash=existing.idempotency_hash,
            )
        )
        self._recalculate_accounts(existing.account_id, updated.account_id)
        return updated

    def soft_delete_income(self, income_id: int) -> bool:
        _, income_repo, _, _ = self._require_ledger_repos()
        existing = income_repo.get_by_id(income_id, include_deleted=False)
        if existing is None:
            return False
        self._assert_date_period_is_open(existing.entry_date, "menghapus catatan pemasukan")
        deleted = income_repo.soft_delete(income_id)
        if deleted:
            self._recalculate_accounts(existing.account_id)
        return deleted

    def restore_income(self, income_id: int) -> bool:
        _, income_repo, _, _ = self._require_ledger_repos()
        existing = income_repo.get_by_id(income_id, include_deleted=True)
        if existing is None or not existing.is_deleted:
            return False
        self._assert_date_period_is_open(existing.entry_date, "memulihkan catatan pemasukan")
        restored = income_repo.restore(income_id)
        if restored:
            self._recalculate_accounts(existing.account_id)
        return restored

    def list_month_incomes(
        self,
        year: int,
        month: int,
        *,
        include_deleted: bool = False,
    ) -> list[IncomeEntry]:
        if self.income_repo is None:
            return []
        start_date, end_date = get_month_date_range(year, month)
        return self.income_repo.list_by_date_range(
            start_date, end_date, include_deleted=include_deleted
        )

    def list_period_incomes(
        self,
        year: int,
        month: int,
        *,
        include_deleted: bool = False,
    ) -> list[IncomeEntry]:
        """Mengambil pemasukan dalam rentang aktual [period_start, period_end] slot (year, month)."""
        if self.income_repo is None:
            return []
        start_date, end_date = self.get_period_date_range(year, month)
        return self.income_repo.list_by_date_range(
            start_date, end_date, include_deleted=include_deleted
        )

    def _resolve_transfer_fee_category_id(self) -> int:
        for preferred in ("Tagihan & Utilitas", "Lainnya"):
            cat = self.category_repo.get_by_name(preferred)
            if cat is not None and cat.id is not None and cat.is_active:
                return int(cat.id)
        active = self.category_repo.list_all(active_only=True)
        if active and active[0].id is not None:
            return int(active[0].id)
        created = self.category_repo.create("Lainnya", transaction_type="expense")
        assert created.id is not None
        return int(created.id)

    def record_transfer(
        self,
        *,
        from_account_id: int,
        to_account_id: int,
        transfer_date: date | str,
        amount: MoneyAmount,
        fee_amount: MoneyAmount = 0,
        notes: str = "",
    ) -> AccountTransfer:
        """Memindahkan dana antar-akun secara atomik tanpa double-counting pokok transfer pada budget.

        Jika `fee_amount > 0`, biaya admin dicatat sebagai pengeluaran nyata (`transactions`)
        pada akun asal sehingga hanya biaya admin yang mengurangi budget, sedangkan pokok
        transfer hanya memindahkan saldo antar-akun.
        """
        account_repo, _, transfer_repo, _ = self._require_ledger_repos()
        validated = validate_transfer_input(
            from_account_id=from_account_id,
            to_account_id=to_account_id,
            transfer_date=transfer_date,
            amount=amount,
            fee_amount=fee_amount,
            notes=notes,
        )
        from_acc = account_repo.get_by_id(validated["from_account_id"])
        to_acc = account_repo.get_by_id(validated["to_account_id"])
        if from_acc is None or not from_acc.is_active:
            raise ValidationError("Akun asal transfer tidak ditemukan atau tidak aktif.")
        if to_acc is None or not to_acc.is_active:
            raise ValidationError("Akun tujuan transfer tidak ditemukan atau tidak aktif.")

        tr_date: date = validated["transfer_date"]
        fee_tx_id: int | None = None
        if validated["fee_amount"] > 0:
            self._assert_date_period_is_open(tr_date, "mencatat biaya admin transfer")
            fee_cat_id = self._resolve_transfer_fee_category_id()
            fee_desc = f"Biaya admin transfer {from_acc.name} ke {to_acc.name}"
            if validated["notes"]:
                fee_desc = f"{fee_desc} ({validated['notes']})"
            fee_tx = self.transaction_repo.create(
                Transaction(
                    id=None,
                    transaction_date=tr_date,
                    transaction_type="expense",
                    amount=validated["fee_amount"],
                    category_id=fee_cat_id,
                    description=fee_desc[:200],
                    is_reward=False,
                    is_complete=True,
                    account_id=validated["from_account_id"],
                )
            )
            fee_tx_id = fee_tx.id

        transfer = AccountTransfer(
            id=None,
            from_account_id=validated["from_account_id"],
            to_account_id=validated["to_account_id"],
            transfer_date=tr_date,
            amount=validated["amount"],
            fee_amount=validated["fee_amount"],
            notes=validated["notes"],
            fee_transaction_id=fee_tx_id,
        )
        created = transfer_repo.create(transfer)
        self._recalculate_accounts(created.from_account_id, created.to_account_id)
        return created

    def list_transfers(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[AccountTransfer]:
        if self.transfer_repo is None:
            return []
        return self.transfer_repo.list_all(start_date=start_date, end_date=end_date)

    def reconcile_account_balance(
        self,
        *,
        account_id: int,
        actual_balance: MoneyAmount,
        reconciliation_date: date | str | None = None,
        notes: str = "",
    ) -> BalanceReconciliation:
        """Merekonsiliasi saldo sistem akun terhadap saldo aktual pada tanggal acuan serta mencatat selisihnya."""
        account_repo, _, _, recon_repo = self._require_ledger_repos()
        validated = validate_reconciliation_input(
            account_id=account_id,
            reconciliation_date=reconciliation_date or get_today_wib(),
            actual_balance=actual_balance,
            notes=notes,
        )
        acc = account_repo.get_by_id(validated["account_id"])
        if acc is None:
            raise ValidationError("Akun untuk rekonsiliasi tidak ditemukan.")

        refreshed, events, _ = self._collect_account_mutation_events(validated["account_id"])
        rec_date: date = validated["reconciliation_date"]
        # Hitung saldo sistem sampai akhir tanggal rekonsiliasi agar pencocokan mundur tetap presisi.
        system_bal_d = to_money_decimal(refreshed.initial_balance) + sum(
            (to_money_decimal(ev["delta_amount"]) for ev in events if ev["date"] <= rec_date),
            Decimal("0.00"),
        )
        system_bal = to_money_number(system_bal_d)
        actual_bal = to_money_number(validated["actual_balance"])
        discrepancy = to_money_number(to_money_decimal(actual_bal) - system_bal_d)

        record = BalanceReconciliation(
            id=None,
            account_id=validated["account_id"],
            reconciliation_date=rec_date,
            system_balance=system_bal,
            actual_balance=actual_bal,
            discrepancy_amount=discrepancy,
            notes=validated["notes"],
        )
        created = recon_repo.create(record)
        self._recalculate_accounts(validated["account_id"])
        return created

    def list_reconciliations(self, *, account_id: int | None = None) -> list[BalanceReconciliation]:
        if self.reconciliation_repo is None:
            return []
        return self.reconciliation_repo.list_all(account_id=account_id)

    def delete_transfer(self, transfer_id: int) -> bool:
        """Menghapus catatan transfer antar-akun beserta transaksi biaya admin tertaut dan menghitung ulang saldo."""
        _, _, transfer_repo, _ = self._require_ledger_repos()
        existing = transfer_repo.get_by_id(transfer_id)
        if existing is None:
            return False
        fee_tx_acc_id: int | None = None
        if existing.fee_transaction_id is not None:
            fee_tx = self.transaction_repo.get_by_id(existing.fee_transaction_id, include_deleted=False)
            if fee_tx is not None:
                self._assert_date_period_is_open(
                    fee_tx.transaction_date, "menghapus biaya admin transfer"
                )
                fee_tx_acc_id = fee_tx.account_id
                self.transaction_repo.soft_delete(existing.fee_transaction_id)
        deleted = transfer_repo.delete(transfer_id)
        if deleted:
            self._recalculate_accounts(existing.from_account_id, existing.to_account_id, fee_tx_acc_id)
        return deleted

    def update_transfer(
        self,
        transfer_id: int,
        *,
        from_account_id: int,
        to_account_id: int,
        transfer_date: date | str,
        amount: MoneyAmount,
        fee_amount: MoneyAmount = 0,
        notes: str = "",
    ) -> AccountTransfer:
        """Memperbarui transfer antar-akun beserta biaya admin dan menghitung ulang kedua rekening."""
        account_repo, _, transfer_repo, _ = self._require_ledger_repos()
        existing = transfer_repo.get_by_id(transfer_id)
        if existing is None:
            raise LookupError("Catatan transfer tidak ditemukan.")

        validated = validate_transfer_input(
            from_account_id=from_account_id,
            to_account_id=to_account_id,
            transfer_date=transfer_date,
            amount=amount,
            fee_amount=fee_amount,
            notes=notes,
        )
        from_acc = account_repo.get_by_id(validated["from_account_id"])
        to_acc = account_repo.get_by_id(validated["to_account_id"])
        if from_acc is None or not from_acc.is_active:
            raise ValidationError("Akun asal transfer tidak ditemukan atau tidak aktif.")
        if to_acc is None or not to_acc.is_active:
            raise ValidationError("Akun tujuan transfer tidak ditemukan atau tidak aktif.")

        tr_date: date = validated["transfer_date"]
        fee_tx_id = existing.fee_transaction_id
        existing_fee_tx = (
            self.transaction_repo.get_by_id(fee_tx_id, include_deleted=False)
            if fee_tx_id is not None
            else None
        )
        old_fee_tx_acc_id = existing_fee_tx.account_id if existing_fee_tx is not None else None

        if validated["fee_amount"] > 0:
            self._assert_date_period_is_open(tr_date, "mengubah biaya admin transfer")
            fee_cat_id = self._resolve_transfer_fee_category_id()
            fee_desc = f"Biaya admin transfer {from_acc.name} ke {to_acc.name}"
            if validated["notes"]:
                fee_desc = f"{fee_desc} ({validated['notes']})"
            if existing_fee_tx is not None and existing_fee_tx.id is not None:
                self._assert_date_period_is_open(
                    existing_fee_tx.transaction_date, "mengubah biaya admin transfer"
                )
                self.transaction_repo.update(
                    Transaction(
                        id=existing_fee_tx.id,
                        transaction_date=tr_date,
                        transaction_type="expense",
                        amount=validated["fee_amount"],
                        category_id=fee_cat_id,
                        description=fee_desc[:200],
                        is_reward=False,
                        is_complete=True,
                        account_id=validated["from_account_id"],
                    )
                )
            else:
                new_fee_tx = self.transaction_repo.create(
                    Transaction(
                        id=None,
                        transaction_date=tr_date,
                        transaction_type="expense",
                        amount=validated["fee_amount"],
                        category_id=fee_cat_id,
                        description=fee_desc[:200],
                        is_reward=False,
                        is_complete=True,
                        account_id=validated["from_account_id"],
                    )
                )
                fee_tx_id = new_fee_tx.id
        elif existing_fee_tx is not None and existing_fee_tx.id is not None:
            self._assert_date_period_is_open(
                existing_fee_tx.transaction_date, "menghapus biaya admin transfer"
            )
            self.transaction_repo.soft_delete(existing_fee_tx.id)
            fee_tx_id = None

        updated = transfer_repo.update(
            AccountTransfer(
                id=transfer_id,
                from_account_id=validated["from_account_id"],
                to_account_id=validated["to_account_id"],
                transfer_date=tr_date,
                amount=validated["amount"],
                fee_amount=validated["fee_amount"],
                notes=validated["notes"],
                fee_transaction_id=fee_tx_id,
            )
        )
        self._recalculate_accounts(
            existing.from_account_id,
            existing.to_account_id,
            old_fee_tx_acc_id,
            updated.from_account_id,
            updated.to_account_id,
        )
        return updated

    @staticmethod
    def _same_day_ts_key(event_date: date, created_at: datetime | None) -> str:
        if created_at is None:
            return ""
        aware = created_at if created_at.tzinfo is not None else created_at.replace(tzinfo=timezone.utc)
        if get_now_wib(aware).date() == event_date:
            return aware.astimezone(timezone.utc).isoformat(timespec="microseconds")
        return ""

    def _collect_account_mutation_events(
        self,
        account_id: int,
    ) -> tuple[Account, list[dict[str, Any]], dict[str, Any]]:
        """Satu sumber kebenaran seluruh mutasi yang memengaruhi saldo satu rekening."""
        account_repo, income_repo, transfer_repo, recon_repo = self._require_ledger_repos()
        account = account_repo.recalculate_balance(account_id)
        orphan_info = self.find_orphan_split_bill_records(account_id=account_id)
        orphan_reimb_ids = {
            r.id for r in orphan_info["orphan_reimbursements"] if r.id is not None
        }

        raw_events: list[dict[str, Any]] = []

        # 1. Pengeluaran (`transactions` expense yang terhubung ke rekening ini)
        all_txs = self.transaction_repo.list_by_date_range(
            date(2000, 1, 1), date(2100, 12, 31), include_deleted=False
        )
        for tx in all_txs:
            if tx.account_id != account_id or tx.deleted_at is not None or tx.transaction_type != "expense":
                continue
            is_locked = getattr(tx, "locked_pocket_id", None) is not None
            if is_locked:
                kind = "locked"
                badge = f"Pos: {getattr(tx, 'locked_pocket_name', '') or 'Terkunci'}"
            elif tx.is_reward:
                kind = "reward"
                badge = "Reward"
            else:
                kind = "expense"
                badge = tx.category_name or "Pengeluaran"
            amt = to_money_number(tx.amount)
            raw_events.append(
                {
                    "date": tx.transaction_date,
                    "sort_order": 40,
                    "same_day_ts": self._same_day_ts_key(tx.transaction_date, tx.created_at),
                    "entity_type": "transaction",
                    "entity_id": tx.id,
                    "parent_id": None,
                    "split_bill_id": getattr(tx, "split_bill_id", None),
                    "is_orphan": False,
                    "kind": kind,
                    "badge": badge,
                    "category_id": tx.category_id,
                    "category_name": tx.category_name or "Tanpa Kategori",
                    "account_id": tx.account_id,
                    "amount": amt,
                    "locked_pocket_id": getattr(tx, "locked_pocket_id", None),
                    "locked_pocket_name": getattr(tx, "locked_pocket_name", None) or "",
                    "is_reward": bool(tx.is_reward),
                    "is_complete": bool(tx.is_complete),
                    "description": tx.description or "",
                    "title": tx.description or tx.category_name or "Pengeluaran",
                    "subtitle": f"{tx.category_name or 'Tanpa Kategori'}",
                    "delta_amount": -amt,
                    "editable": True,
                    "deletable": True,
                }
            )

        # 2. Pemasukan (`income_entries`)
        all_incomes = income_repo.list_by_date_range(date(2000, 1, 1), date(2100, 12, 31), include_deleted=False)
        for inc in all_incomes:
            if inc.account_id != account_id or inc.is_deleted:
                continue
            amt = to_money_number(inc.amount)
            raw_events.append(
                {
                    "date": inc.entry_date,
                    "sort_order": 10,
                    "same_day_ts": self._same_day_ts_key(inc.entry_date, inc.created_at),
                    "entity_type": "income",
                    "entity_id": inc.id,
                    "parent_id": None,
                    "split_bill_id": None,
                    "is_orphan": False,
                    "kind": "income",
                    "badge": "Pemasukan",
                    "account_id": inc.account_id,
                    "entry_date": inc.entry_date.isoformat(),
                    "amount": amt,
                    "source": inc.source or "Lainnya",
                    "notes": inc.notes or "",
                    "title": inc.source or "Pemasukan",
                    "subtitle": inc.notes or "Kas masuk rekening",
                    "delta_amount": amt,
                    "editable": True,
                    "deletable": True,
                }
            )

        # 3. Transfer Masuk, Keluar & Biaya Admin non-transaksi (`account_transfers`)
        all_transfers = transfer_repo.list_all()
        for tr in all_transfers:
            if tr.from_account_id != account_id and tr.to_account_id != account_id:
                continue
            amt = to_money_number(tr.amount)
            from_name = tr.from_account_name or f"Akun #{tr.from_account_id}"
            to_name = tr.to_account_name or f"Akun #{tr.to_account_id}"
            fee_v = to_money_number(tr.fee_amount)
            fee_note = f" | Admin {format_rupiah(fee_v)}" if fee_v > 0 else ""
            tr_ts = self._same_day_ts_key(tr.transfer_date, tr.created_at)
            if tr.from_account_id == account_id:
                raw_events.append(
                    {
                        "date": tr.transfer_date,
                        "sort_order": 30,
                        "same_day_ts": tr_ts,
                        "entity_type": "transfer",
                        "entity_id": tr.id,
                        "parent_id": None,
                        "split_bill_id": None,
                        "is_orphan": False,
                        "kind": "transfer",
                        "badge": "Transfer Keluar",
                        "title": f"{from_name} -> {to_name}",
                        "subtitle": (tr.notes or "Pindah dana antar rekening") + fee_note,
                        "delta_amount": -amt,
                        "editable": True,
                        "deletable": True,
                    }
                )
                if tr.fee_transaction_id is None and to_money_decimal(tr.fee_amount) > Decimal("0.00"):
                    raw_events.append(
                        {
                            "date": tr.transfer_date,
                            "sort_order": 35,
                            "same_day_ts": tr_ts,
                            "entity_type": "transfer",
                            "entity_id": tr.id,
                            "parent_id": None,
                            "split_bill_id": None,
                            "is_orphan": False,
                            "kind": "transfer",
                            "badge": "Biaya Admin Transfer",
                            "title": f"Biaya admin {from_name} -> {to_name}",
                            "subtitle": tr.notes or "Biaya admin transfer",
                            "delta_amount": -fee_v,
                            "editable": True,
                            "deletable": True,
                        }
                    )
            if tr.to_account_id == account_id:
                raw_events.append(
                    {
                        "date": tr.transfer_date,
                        "sort_order": 20,
                        "same_day_ts": tr_ts,
                        "entity_type": "transfer",
                        "entity_id": tr.id,
                        "parent_id": None,
                        "split_bill_id": None,
                        "is_orphan": False,
                        "kind": "transfer",
                        "badge": "Transfer Masuk",
                        "title": f"{from_name} -> {to_name}",
                        "subtitle": (tr.notes or "Terima transfer antar rekening") + fee_note,
                        "delta_amount": amt,
                        "editable": True,
                        "deletable": True,
                    }
                )

        # 4. Cocokkan Saldo (`balance_reconciliations`)
        for rec in recon_repo.list_all(account_id=account_id):
            disc = to_money_number(rec.discrepancy_amount)
            raw_events.append(
                {
                    "date": rec.reconciliation_date,
                    "sort_order": 90,
                    "same_day_ts": self._same_day_ts_key(rec.reconciliation_date, rec.created_at),
                    "entity_type": "reconciliation",
                    "entity_id": rec.id,
                    "parent_id": None,
                    "split_bill_id": None,
                    "is_orphan": False,
                    "kind": "reconciliation",
                    "badge": "Cocokkan Saldo",
                    "title": f"Penyesuaian saldo aktual {format_rupiah(rec.actual_balance)}",
                    "subtitle": rec.notes or f"Selisih sistem {format_signed_rupiah(disc)}",
                    "delta_amount": disc,
                    "editable": False,
                    "deletable": True,
                }
            )

        # 5. Otomatisasi Bunga / Admin Non-Budget (`account_automation_logs`)
        if self.automation_repo is not None:
            for log in self.automation_repo.list_logs(account_id=account_id, include_skipped=False):
                if log.status != "applied" or log.linked_transaction_id is not None:
                    continue
                net_v = to_money_number(log.net_amount)
                is_interest = log.rule_type == "interest"
                raw_events.append(
                    {
                        "date": log.effective_date,
                        "sort_order": 80,
                        "same_day_ts": self._same_day_ts_key(log.effective_date, log.created_at),
                        "entity_type": "automation_log",
                        "entity_id": log.id,
                        "parent_id": None,
                        "split_bill_id": None,
                        "is_orphan": False,
                        "kind": "automation",
                        "badge": "Bunga Otomatis" if is_interest else "Biaya Admin",
                        "title": (
                            f"Bunga rekening (gross {format_rupiah(log.gross_amount)}, pajak {format_rupiah(log.tax_amount)})"
                            if is_interest
                            else "Potongan biaya admin bulanan"
                        ),
                        "subtitle": log.notes or "Otomatisasi aturan rekening",
                        "delta_amount": net_v,
                        "editable": False,
                        "deletable": True,
                    }
                )

        # 6. Utang/Piutang & Cicilan (`reimbursements`)
        if self.reimbursement_repo is not None:
            for r in self.reimbursement_repo.list_all(include_deleted=False):
                if (
                    r.direction == "receivable"
                    and r.account_id == account_id
                    and to_money_decimal(r.reimbursable_amount) > Decimal("0.00")
                ):
                    out_amt = to_money_number(r.reimbursable_amount)
                    is_orphan = r.id in orphan_reimb_ids
                    raw_events.append(
                        {
                            "date": r.transaction_date,
                            "sort_order": 50,
                            "same_day_ts": self._same_day_ts_key(r.transaction_date, r.created_at),
                            "entity_type": "reimbursement",
                            "entity_id": r.id,
                            "parent_id": r.split_bill_id,
                            "split_bill_id": r.split_bill_id,
                            "is_orphan": is_orphan,
                            "kind": "debt",
                            "badge": "Talangan Sisa (Orphan)" if is_orphan else "Talangan / Piutang",
                            "title": f"Talangan ke {r.counterparty}",
                            "subtitle": (
                                f"{r.description or 'Split Bill'} (data sisa yang bisa dibersihkan)"
                                if is_orphan
                                else (r.description or "Dana keluar sementara untuk piutang")
                            ),
                            "delta_amount": -out_amt,
                            "editable": not is_orphan,
                            "deletable": True,
                        }
                    )
                elif (
                    r.direction == "payable"
                    and r.split_bill_id is None
                    and r.account_id == account_id
                    and to_money_decimal(r.reimbursable_amount) > Decimal("0.00")
                ):
                    in_amt = to_money_number(r.reimbursable_amount)
                    raw_events.append(
                        {
                            "date": r.transaction_date,
                            "sort_order": 50,
                            "same_day_ts": self._same_day_ts_key(r.transaction_date, r.created_at),
                            "entity_type": "reimbursement",
                            "entity_id": r.id,
                            "parent_id": None,
                            "split_bill_id": None,
                            "is_orphan": False,
                            "kind": "debt",
                            "badge": "Pencairan Utang",
                            "title": f"Pencairan utang dari {r.counterparty}",
                            "subtitle": r.description or "Pinjaman masuk ke dompet (utang aktif)",
                            "delta_amount": in_amt,
                            "editable": True,
                            "deletable": True,
                        }
                    )
                for pay in getattr(r, "payments", []) or []:
                    if pay.account_id != account_id:
                        continue
                    p_amt = to_money_number(pay.amount)
                    is_in = r.direction == "receivable"
                    raw_events.append(
                        {
                            "date": pay.payment_date,
                            "sort_order": 55,
                            "same_day_ts": self._same_day_ts_key(pay.payment_date, pay.created_at),
                            "entity_type": "reimbursement_payment",
                            "entity_id": pay.id,
                            "parent_id": r.id,
                            "split_bill_id": r.split_bill_id,
                            "is_orphan": False,
                            "kind": "settlement",
                            "badge": "Pelunasan Masuk" if is_in else "Bayar Utang",
                            "title": (
                                f"Pelunasan dari {r.counterparty}"
                                if is_in
                                else f"Pembayaran utang ke {r.counterparty}"
                            ),
                            "subtitle": pay.notes or r.description or "Cicilan / pelunasan",
                            "delta_amount": p_amt if is_in else -p_amt,
                            "editable": False,
                            "deletable": True,
                        }
                    )

        # 7. Mutasi Aset Kekayaan & Kontribusi Target (`wealth_repo`)
        if self.wealth_repo is not None:
            for mv in self.wealth_repo.list_asset_movements():
                if mv.account_id != account_id:
                    continue
                m_amt = to_money_number(mv.amount)
                if mv.movement_type == "topup":
                    delta = -m_amt
                    badge = "Top-Up Aset"
                elif mv.movement_type == "withdraw":
                    delta = m_amt
                    badge = "Tarik Aset"
                else:
                    continue
                mv_dt = mv.movement_date or get_today_wib()
                raw_events.append(
                    {
                        "date": mv_dt,
                        "sort_order": 60,
                        "same_day_ts": self._same_day_ts_key(mv_dt, mv.created_at),
                        "entity_type": "wealth_movement",
                        "entity_id": mv.id,
                        "parent_id": mv.asset_id,
                        "split_bill_id": None,
                        "is_orphan": False,
                        "kind": "wealth",
                        "badge": badge,
                        "title": mv.notes or badge,
                        "subtitle": "Integrasi aset kekayaan",
                        "delta_amount": delta,
                        "editable": False,
                        "deletable": False,
                    }
                )
            for gc in self.wealth_repo.list_goal_contributions():
                if gc.account_id != account_id:
                    continue
                g_amt = to_money_number(gc.amount)
                gc_dt = gc.contribution_date or get_today_wib()
                raw_events.append(
                    {
                        "date": gc_dt,
                        "sort_order": 65,
                        "same_day_ts": self._same_day_ts_key(gc_dt, gc.created_at),
                        "entity_type": "goal_contribution",
                        "entity_id": gc.id,
                        "parent_id": gc.goal_id,
                        "split_bill_id": None,
                        "is_orphan": False,
                        "kind": "wealth",
                        "badge": "Target Finansial",
                        "title": gc.notes or "Setor dana target finansial",
                        "subtitle": "Alokasi target kekayaan",
                        "delta_amount": -g_amt,
                        "editable": False,
                        "deletable": False,
                    }
                )
            for lp in self.wealth_repo.list_liability_payments():
                if lp.account_id != account_id:
                    continue
                l_amt = to_money_number(lp.amount)
                lp_dt = lp.payment_date or get_today_wib()
                liab_title = lp.liability_name or f"Utang #{lp.liability_id}"
                raw_events.append(
                    {
                        "date": lp_dt,
                        "sort_order": 67,
                        "same_day_ts": self._same_day_ts_key(lp_dt, lp.created_at),
                        "entity_type": "wealth_liability_payment",
                        "entity_id": lp.id,
                        "parent_id": lp.liability_id,
                        "split_bill_id": None,
                        "is_orphan": False,
                        "kind": "wealth",
                        "badge": "Bayar Utang",
                        "title": f"Bayar Utang: {liab_title}",
                        "subtitle": lp.notes or "Pembayaran utang manual kekayaan",
                        "delta_amount": -l_amt,
                        "editable": False,
                        "deletable": True,
                    }
                )

        # Urutkan kronologis dari terlama untuk running_balance yang 100% akurat
        raw_events.sort(
            key=lambda e: (e["date"], e["same_day_ts"], e["sort_order"], int(e["entity_id"] or 0))
        )
        return account, raw_events, orphan_info

    def get_account_mutation_counts(self) -> dict[int, int]:
        """Mengembalikan jumlah baris mutasi aktif persis sama dengan Drawer Mutasi per rekening."""
        if self.account_repo is None:
            return {}
        counts: dict[int, int] = {}
        for acc in self.account_repo.list_all(active_only=False):
            if acc.id is None:
                continue
            _, events, _ = self._collect_account_mutation_events(acc.id)
            counts[acc.id] = len(events)
        return counts

    def get_account_mutations(
        self,
        account_id: int,
        *,
        year: int | None = None,
        month: int | None = None,
        mutation_type: str = "all",
    ) -> dict[str, Any]:
        """Menghasilkan mutasi kronologis bergaya m-Banking lengkap untuk satu rekening."""
        account_repo, _, _, _ = self._require_ledger_repos()
        if account_repo.get_by_id(account_id) is None:
            raise LookupError("Rekening/dompet tidak ditemukan.")

        account, raw_events, orphan_info = self._collect_account_mutation_events(account_id)
        running_d = to_money_decimal(account.initial_balance)
        enriched_events: list[dict[str, Any]] = []
        opening_d = to_money_decimal(account.initial_balance)
        period_start = date(year, month, 1) if (year is not None and month is not None) else None
        for idx, ev in enumerate(raw_events, start=1):
            delta_d = to_money_decimal(ev["delta_amount"])
            if period_start is not None and ev["date"] < period_start:
                opening_d += delta_d
            running_d += delta_d
            clean_ev = {k: v for k, v in ev.items() if k != "same_day_ts"}
            enriched_events.append(
                {
                    **clean_ev,
                    "seq": idx,
                    "date": ev["date"].isoformat(),
                    "date_label": format_indonesian_date(ev["date"]),
                    "delta_amount": to_money_number(delta_d),
                    "delta_formatted": format_signed_rupiah(delta_d),
                    "running_balance": to_money_number(running_d),
                    "running_balance_formatted": format_rupiah(running_d),
                }
            )

        # Filter periode & jenis mutasi
        clean_type = (mutation_type or "all").strip().lower()
        filtered: list[dict[str, Any]] = []
        for item in enriched_events:
            item_date = date.fromisoformat(item["date"])
            if year is not None and item_date.year != year:
                continue
            if month is not None and item_date.month != month:
                continue
            if clean_type == "settlement":
                if item["kind"] not in ("debt", "settlement"):
                    continue
            elif clean_type != "all" and item["kind"] != clean_type:
                continue
            filtered.append(item)

        # Tampilkan terbaru di atas bergaya m-Banking
        filtered.sort(key=lambda item: (item["date"], item["seq"]), reverse=True)

        total_in_d = sum(
            (to_money_decimal(i["delta_amount"]) for i in filtered if to_money_decimal(i["delta_amount"]) > Decimal("0.00")),
            Decimal("0.00"),
        )
        total_out_d = sum(
            (abs(to_money_decimal(i["delta_amount"])) for i in filtered if to_money_decimal(i["delta_amount"]) < Decimal("0.00")),
            Decimal("0.00"),
        )
        net_d = total_in_d - total_out_d
        closing_d = opening_d + net_d if clean_type == "all" else running_d

        linked_pockets = [
            p for p in self.list_locked_pockets(active_only=True) if p.account_id == account_id
        ]
        locked_acc_d = sum(
            (max(Decimal("0.00"), to_money_decimal(p.remaining_amount)) for p in linked_pockets),
            Decimal("0.00"),
        )
        free_acc_d = to_money_decimal(account.current_balance) - locked_acc_d

        return {
            "account": account,
            "locked_amount": to_money_number(locked_acc_d),
            "locked_amount_formatted": format_rupiah(locked_acc_d),
            "free_amount": to_money_number(free_acc_d),
            "free_amount_formatted": (
                format_signed_rupiah(free_acc_d) if free_acc_d < Decimal("0.00") else format_rupiah(free_acc_d)
            ),
            "linked_pockets": linked_pockets,
            "orphan_count": int(orphan_info["count"]),
            "orphan_total": to_money_number(orphan_info["total_amount"]),
            "orphan_total_formatted": format_rupiah(orphan_info["total_amount"]),
            "orphans": orphan_info["orphan_reimbursements"],
            "summary": {
                "count": len(filtered),
                "total_count_all": len(enriched_events),
                "opening_balance": to_money_number(opening_d),
                "opening_balance_formatted": format_rupiah(opening_d),
                "closing_balance": to_money_number(closing_d),
                "closing_balance_formatted": format_rupiah(closing_d),
                "total_in": to_money_number(total_in_d),
                "total_in_formatted": format_rupiah(total_in_d),
                "total_out": to_money_number(total_out_d),
                "total_out_formatted": format_rupiah(total_out_d),
                "net_change": to_money_number(net_d),
                "net_change_formatted": format_signed_rupiah(net_d),
            },
            "mutations": filtered,
        }

    def delete_reconciliation(self, reconciliation_id: int) -> bool:
        """Menghapus satu entri Cocokkan Saldo dan menghitung ulang saldo rekening secara bersih."""
        _, _, _, recon_repo = self._require_ledger_repos()
        existing = recon_repo.get_by_id(reconciliation_id)
        if existing is None:
            return False
        deleted = recon_repo.delete(reconciliation_id)
        if deleted:
            self._recalculate_accounts(existing.account_id)
        return deleted

    def _require_automation_repo(self) -> AccountAutomationRepository:
        if self.automation_repo is None:
            raise RuntimeError("Repository otomatisasi rekening belum dikonfigurasi pada BudgetControlService.")
        return self.automation_repo

    def update_account_automation_rules(
        self,
        account_id: int,
        *,
        interest_enabled: bool = False,
        interest_rate_pa: Any = 0,
        interest_frequency: str = "daily",
        interest_day: int = 1,
        interest_day_count: int = 365,
        interest_rounding: str = "floor_rupiah",
        interest_start_date: date | str | None = None,
        interest_tax_mode: str = "auto_id_7_5m",
        interest_tax_rate: Any = 0,
        admin_fee_enabled: bool = False,
        monthly_admin_fee: MoneyAmount = 0,
        admin_fee_day: int = 1,
        admin_fee_affects_budget: bool = False,
    ) -> Account:
        """Menyimpan aturan dinamis bunga otomatis & biaya admin bulanan untuk satu akun."""
        account_repo, _, _, _ = self._require_ledger_repos()
        existing = account_repo.get_by_id(account_id)
        if existing is None:
            raise LookupError("Akun tidak ditemukan.")
        validated = validate_account_automation_rules(
            interest_enabled=interest_enabled,
            interest_rate_pa=interest_rate_pa,
            interest_frequency=interest_frequency,
            interest_day=interest_day,
            interest_day_count=interest_day_count,
            interest_rounding=interest_rounding,
            interest_start_date=interest_start_date,
            interest_tax_mode=interest_tax_mode,
            interest_tax_rate=interest_tax_rate,
            admin_fee_enabled=admin_fee_enabled,
            monthly_admin_fee=monthly_admin_fee,
            admin_fee_day=admin_fee_day,
            admin_fee_affects_budget=admin_fee_affects_budget,
        )
        return account_repo.update_automation_rules(account_id, **validated)

    def run_account_automation(
        self,
        *,
        as_of_date: date | None = None,
        account_id: int | None = None,
    ) -> dict[str, Any]:
        """Menjalankan mesin bunga harian/bulanan & biaya admin bulanan secara idempoten (WIB)."""
        return process_account_automation(self, as_of_date=as_of_date, account_id=account_id)

    def list_account_automation_logs(
        self,
        *,
        account_id: int | None = None,
        rule_type: str | None = None,
        include_skipped: bool = False,
    ) -> list[AccountAutomationLog]:
        if self.automation_repo is None:
            return []
        return self.automation_repo.list_logs(
            account_id=account_id,
            rule_type=rule_type,
            include_skipped=include_skipped,
        )

    def update_account_automation_log(
        self,
        log_id: int,
        *,
        amount: MoneyAmount,
        tax_amount: MoneyAmount = 0,
        notes: str = "",
    ) -> AccountAutomationLog:
        """Memperbarui nominal/catatan log bunga atau biaya admin lalu menghitung ulang saldo."""
        auto_repo = self._require_automation_repo()
        existing = auto_repo.get_log(log_id)
        if existing is None:
            raise LookupError("Riwayat otomatisasi rekening tidak ditemukan.")

        clean_amt = validate_rupiah_amount(amount, "Nominal riwayat otomatis", allow_zero=False)
        clean_tax = validate_rupiah_amount(tax_amount, "Pajak bunga", allow_zero=True)
        clean_notes = validate_description(notes) or existing.notes

        if existing.rule_type == "admin_fee":
            net_d = -to_money_decimal(clean_amt)
            gross_d = to_money_decimal(clean_amt)
            tax_d = Decimal("0.00")
            if existing.linked_transaction_id is not None:
                tx = self.transaction_repo.get_by_id(existing.linked_transaction_id, include_deleted=False)
                if tx is not None:
                    self.transaction_repo.update(
                        Transaction(
                            id=tx.id,
                            transaction_date=tx.transaction_date,
                            amount=to_money_number(gross_d),
                            category_id=tx.category_id,
                            description=clean_notes or tx.description,
                            transaction_type=tx.transaction_type,
                            is_reward=tx.is_reward,
                            account_id=tx.account_id,
                            locked_pocket_id=tx.locked_pocket_id,
                        )
                    )
        else:
            net_d = to_money_decimal(clean_amt)
            tax_d = to_money_decimal(clean_tax)
            gross_d = net_d + tax_d

        updated = auto_repo.update_log(
            log_id,
            gross_amount=to_money_number(gross_d),
            tax_amount=to_money_number(tax_d),
            net_amount=to_money_number(net_d),
            notes=clean_notes,
            status="applied",
        )
        self._recalculate_accounts(existing.account_id)
        return updated

    def delete_account_automation_log(self, log_id: int) -> bool:
        """Menghapus entri bunga/biaya otomatis dengan rollback saldo dan penanda skip agar tidak digenerate ulang."""
        auto_repo = self._require_automation_repo()
        existing = auto_repo.get_log(log_id)
        if existing is None:
            return False
        if existing.linked_transaction_id is not None:
            tx = self.transaction_repo.get_by_id(existing.linked_transaction_id, include_deleted=False)
            if tx is not None:
                self.transaction_repo.soft_delete(existing.linked_transaction_id)
        marked = auto_repo.mark_skipped(log_id)
        if marked is not None:
            self._recalculate_accounts(existing.account_id)
            return True
        return False

    def disburse_period_reward_and_savings(
        self,
        year: int,
        month: int,
        *,
        source_account_id: int | None = None,
        savings_account_id: int | None = None,
        reward_account_id: int | None = None,
        disbursement_date: date | None = None,
        as_of_date: date | None = None,
    ) -> RewardDisbursementResult:
        """Menyalurkan alokasi tabungan & reward periode tertutup ke akun `savings` dan `reward_wallet`.

        Aturan ketat:
        - Periode wajib sudah ditutup (`period_closed = True`) dan reward berstatus `is_unlocked = True`.
        - Penyaluran hanya dapat dilakukan satu kali per periode (`reward_disbursed_at IS NULL`).
        - Menggunakan transfer antar-akun tanpa biaya admin (`fee_amount = 0`) agar tidak mengubah
          pengeluaran periode tertutup dan menjaga konservasi net worth.
        """
        account_repo, _, _, _ = self._require_ledger_repos()
        period = self.period_repo.get_by_year_month(year, month)
        if period is None or not period.period_closed:
            raise ValidationError(
                f"Periode {format_month_year(year, month)} belum ditutup dan dikonfirmasi. "
                "Tutup periode terlebih dahulu sebelum menyalurkan tabungan & reward."
            )
        if period.reward_disbursed_at is not None:
            raise ValidationError(
                f"Alokasi tabungan & reward untuk {format_month_year(year, month)} sudah pernah disalurkan."
            )

        ref_date = as_of_date or get_today_wib()
        snapshot = self.get_dashboard_snapshot(year, month, as_of_date=ref_date)
        rw = snapshot.reward_evaluation
        if not rw.is_unlocked:
            reason = rw.lock_reasons[0] if rw.lock_reasons else "Syarat kelayakan reward belum terpenuhi."
            raise ValidationError(f"Penyaluran ditolak karena reward masih terkunci: {reason}")

        active_accounts = account_repo.list_all(active_only=True)
        if source_account_id is not None:
            source_acc = account_repo.get_by_id(source_account_id)
        else:
            source_acc = next(
                (a for a in active_accounts if a.account_type in ("bank", "ewallet", "cash")),
                None,
            )
        if source_acc is None or not source_acc.is_active or source_acc.id is None:
            raise ValidationError(
                "Akun sumber penyaluran (rekening bank/e-wallet/tunai aktif) tidak ditemukan."
            )

        savings_acc = (
            account_repo.get_by_id(savings_account_id)
            if savings_account_id is not None
            else next((a for a in active_accounts if a.account_type == "savings"), None)
        )
        reward_acc = (
            account_repo.get_by_id(reward_account_id)
            if reward_account_id is not None
            else next((a for a in active_accounts if a.account_type == "reward_wallet"), None)
        )

        if rw.savings_allocation > 0:
            if savings_acc is None or not savings_acc.is_active or savings_acc.id is None:
                raise ValidationError(
                    "Akun Tabungan (tipe 'savings') aktif tidak ditemukan. Buat akun tabungan terlebih dahulu."
                )
            if savings_acc.id == source_acc.id:
                raise ValidationError("Akun sumber penyaluran tidak boleh sama dengan akun Tabungan tujuan.")

        if rw.reward_allowance > 0:
            if reward_acc is None or not reward_acc.is_active or reward_acc.id is None:
                raise ValidationError(
                    "Akun Dompet Reward (tipe 'reward_wallet') aktif tidak ditemukan. Buat akun Dompet Reward terlebih dahulu."
                )
            if reward_acc.id == source_acc.id:
                raise ValidationError("Akun sumber penyaluran tidak boleh sama dengan akun Dompet Reward.")

        transfer_dt = disbursement_date or ref_date
        period_label = format_month_year(year, month)

        savings_tr: AccountTransfer | None = None
        reward_tr: AccountTransfer | None = None

        if rw.savings_allocation > 0 and savings_acc is not None and savings_acc.id is not None:
            savings_tr = self.record_transfer(
                from_account_id=source_acc.id,
                to_account_id=savings_acc.id,
                transfer_date=transfer_dt,
                amount=rw.savings_allocation,
                fee_amount=0,
                notes=f"Penyaluran alokasi tabungan periode {period_label}",
            )

        if rw.reward_allowance > 0 and reward_acc is not None and reward_acc.id is not None:
            reward_tr = self.record_transfer(
                from_account_id=source_acc.id,
                to_account_id=reward_acc.id,
                transfer_date=transfer_dt,
                amount=rw.reward_allowance,
                fee_amount=0,
                notes=f"Penyaluran reward allowance periode {period_label}",
            )

        updated_period = self.period_repo.set_reward_disbursed(
            year, month, disbursed_at=datetime.now(timezone.utc)
        )
        return RewardDisbursementResult(
            period=updated_period,
            savings_amount=rw.savings_allocation,
            reward_amount=rw.reward_allowance,
            savings_transfer=savings_tr,
            reward_transfer=reward_tr,
        )
