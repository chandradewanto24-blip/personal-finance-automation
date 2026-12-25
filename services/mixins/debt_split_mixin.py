"""Mixin utang, piutang, profil orang/alias, dan split bill."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from models.domain import (
    MoneyAmount,
    PersonProfile,
    ReimbursementEntry,
    SplitBill,
    SplitBillItem,
    Transaction,
)
from models.validators import (
    ValidationError,
    validate_date_value,
    validate_description,
    validate_person_profile_input,
    validate_reimbursement_input,
    validate_reimbursement_payment_input,
    validate_rupiah_amount,
)
from repositories.interfaces import (
    PersonProfileRepository,
    ReimbursementRepository,
    SplitBillRepository,
)
from services.mixins._shared import _KEEP_EXISTING
from services.person_ledger import (
    build_person_ledger,
    clean_person_label,
    format_neat_person_name,
    normalize_person_key,
    reimbursement_remaining_decimal,
    resolve_person_identity,
)
from services.receipt_scanner import calculate_split_bill_shares
from utils.date_utils import get_today_wib
from utils.formatting import format_rupiah, to_money_decimal, to_money_number


class DebtSplitMixin:
    """Utang dan piutang (reimbursements), profil orang/alias, serta split bill."""

    # ------------------------------------------------------------------
    # Talangan, Reimburse & Split Bill (Akuntansi Bersih 2 Arah)
    # ------------------------------------------------------------------
    def _require_reimbursement_repo(self) -> ReimbursementRepository:
        if self.reimbursement_repo is None:
            raise RuntimeError("Repository Talangan belum dikonfigurasi pada BudgetControlService.")
        return self.reimbursement_repo

    def list_reimbursements(
        self,
        *,
        status: str | None = None,
        direction: str | None = None,
        include_deleted: bool = False,
    ) -> list[ReimbursementEntry]:
        if self.reimbursement_repo is None:
            return []
        return self.reimbursement_repo.list_all(
            status=status,
            direction=direction,
            include_deleted=include_deleted,
        )

    def get_reimbursement(self, reimb_id: int) -> ReimbursementEntry | None:
        if self.reimbursement_repo is None:
            return None
        return self.reimbursement_repo.get_by_id(reimb_id)

    # ------------------------------------------------------------------
    # Profil Orang & Alias Custom + Mesin Saldo Bersih Per Orang
    # ------------------------------------------------------------------
    def _require_person_profile_repo(self) -> PersonProfileRepository:
        if self.person_profile_repo is None:
            raise RuntimeError("Repository profil orang belum dikonfigurasi pada BudgetControlService.")
        return self.person_profile_repo

    def list_person_profiles(self) -> list[PersonProfile]:
        if self.person_profile_repo is None:
            return []
        return self.person_profile_repo.list_all()

    def get_person_profile(self, profile_id: int) -> PersonProfile | None:
        if self.person_profile_repo is None:
            return None
        return self.person_profile_repo.get_by_id(profile_id)

    def _assert_profile_no_collisions(
        self,
        *,
        canonical_name: str,
        aliases: list[str],
        exclude_profile_id: int | None = None,
    ) -> None:
        canon_key = normalize_person_key(canonical_name)
        if canon_key == "saya":
            raise ValidationError("Nama 'Saya' dicadangkan untuk akun pribadi dan tidak dapat dijadikan profil teman.")
        for alias in aliases:
            if normalize_person_key(alias) == "saya":
                raise ValidationError("Alias 'Saya' dicadangkan untuk akun pribadi.")

        candidate_keys = {canon_key: canonical_name}
        for alias in aliases:
            akey = normalize_person_key(alias)
            if akey:
                candidate_keys.setdefault(akey, alias)

        for existing in self.list_person_profiles():
            if exclude_profile_id is not None and existing.id == exclude_profile_id:
                continue
            existing_keys: dict[str, str] = {}
            ekey = normalize_person_key(existing.canonical_name)
            if ekey:
                existing_keys[ekey] = existing.canonical_name
            for ex_alias in existing.aliases:
                ak = normalize_person_key(ex_alias)
                if ak:
                    existing_keys.setdefault(ak, ex_alias)
            overlap = next((ck for ck in candidate_keys if ck in existing_keys), None)
            if overlap is not None:
                raise ValidationError(
                    f"Nama atau alias '{candidate_keys[overlap]}' sudah dipakai pada profil '{existing.canonical_name}'. "
                    "Gunakan fitur Gabungkan Nama atau ubah profil tersebut."
                )

    def create_person_profile(
        self,
        *,
        canonical_name: str,
        aliases: Any = (),
        notes: str = "",
    ) -> PersonProfile:
        """Menambahkan profil kontak orang beserta alias panggilannya."""
        repo = self._require_person_profile_repo()
        validated = validate_person_profile_input(
            canonical_name=canonical_name,
            aliases=aliases,
            notes=notes,
        )
        self._assert_profile_no_collisions(
            canonical_name=validated["canonical_name"],
            aliases=validated["aliases"],
        )
        norm_key = normalize_person_key(validated["canonical_name"])
        try:
            created = repo.create(
                PersonProfile(
                    id=None,
                    canonical_name=validated["canonical_name"],
                    normalized_key=norm_key,
                    aliases=list(validated["aliases"]),
                    notes=validated["notes"],
                )
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        keys_to_sync = [created.canonical_name, *created.aliases]
        if self.reimbursement_repo is not None:
            self.reimbursement_repo.rename_counterparties(keys_to_sync, created.canonical_name)
        if self.split_bill_repo is not None:
            self.split_bill_repo.rename_participants(keys_to_sync, created.canonical_name)
        return created

    def update_person_profile(
        self,
        profile_id: int,
        *,
        canonical_name: str,
        aliases: Any = (),
        notes: str = "",
    ) -> PersonProfile:
        """Memperbarui nama utama, daftar alias, atau catatan profil orang."""
        repo = self._require_person_profile_repo()
        existing = repo.get_by_id(profile_id)
        if existing is None:
            raise LookupError("Profil orang tidak ditemukan.")
        validated = validate_person_profile_input(
            canonical_name=canonical_name,
            aliases=aliases,
            notes=notes,
        )
        self._assert_profile_no_collisions(
            canonical_name=validated["canonical_name"],
            aliases=validated["aliases"],
            exclude_profile_id=profile_id,
        )
        norm_key = normalize_person_key(validated["canonical_name"])
        try:
            updated = repo.update(
                PersonProfile(
                    id=profile_id,
                    canonical_name=validated["canonical_name"],
                    normalized_key=norm_key,
                    aliases=list(validated["aliases"]),
                    notes=validated["notes"],
                    created_at=existing.created_at,
                )
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        keys_to_sync = [existing.canonical_name, updated.canonical_name, *updated.aliases]
        if self.reimbursement_repo is not None:
            self.reimbursement_repo.rename_counterparties(keys_to_sync, updated.canonical_name)
        if self.split_bill_repo is not None:
            self.split_bill_repo.rename_participants(keys_to_sync, updated.canonical_name)
        return updated

    def delete_person_profile(self, profile_id: int) -> bool:
        """Menghapus profil orang (catatan transaksi tetap dipertahankan)."""
        return self._require_person_profile_repo().delete(profile_id)

    def _resolve_canonical_person_name(
        self,
        raw_name: str | None,
        *,
        profiles: list[PersonProfile] | None = None,
    ) -> str:
        clean = clean_person_label(raw_name)
        if not clean:
            return ""
        if clean.lower() == "saya":
            return "Saya"
        active_profiles = profiles if profiles is not None else self.list_person_profiles()
        _, resolved_name, matched_profile = resolve_person_identity(clean, active_profiles)
        if matched_profile is not None:
            return resolved_name
        return clean

    def list_known_people(self) -> list[dict[str, Any]]:
        """Mengembalikan daftar saran orang lengkap dari profil, Utang/Piutang, dan Split Bill."""
        profiles = self.list_person_profiles()
        reimbs = self.list_reimbursements()
        ledger = build_person_ledger(reimbs, profiles)
        by_key: dict[str, dict[str, Any]] = {}

        for profile in profiles:
            pkey = normalize_person_key(profile.canonical_name)
            if not pkey or pkey == "saya":
                continue
            by_key[pkey] = {
                "person_key": pkey,
                "display_name": clean_person_label(profile.canonical_name),
                "canonical_name": clean_person_label(profile.canonical_name),
                "profile_id": int(profile.id) if profile.id is not None else None,
                "aliases": list(profile.aliases),
                "notes": str(profile.notes or ""),
                "has_profile": True,
            }

        for grp in ledger["people"]:
            pkey = str(grp["person_key"])
            if not pkey or pkey == "saya":
                continue
            if pkey not in by_key:
                by_key[pkey] = {
                    "person_key": pkey,
                    "display_name": grp["display_name"],
                    "canonical_name": grp["display_name"],
                    "profile_id": grp["profile_id"],
                    "aliases": list(grp["aliases"]),
                    "notes": str(grp.get("notes") or ""),
                    "has_profile": grp["profile_id"] is not None,
                }

        if self.split_bill_repo is not None:
            for raw_p in self.split_bill_repo.list_known_participants():
                pkey, resolved_name, matched = resolve_person_identity(raw_p, profiles)
                if not pkey or pkey == "saya":
                    continue
                if pkey not in by_key:
                    display = resolved_name if matched is not None else format_neat_person_name(raw_p)
                    by_key[pkey] = {
                        "person_key": pkey,
                        "display_name": display,
                        "canonical_name": display,
                        "profile_id": int(matched.id) if (matched is not None and matched.id is not None) else None,
                        "aliases": list(matched.aliases) if matched is not None else [],
                        "notes": str(matched.notes or "") if matched is not None else "",
                        "has_profile": matched is not None,
                    }

        return sorted(by_key.values(), key=lambda item: item["display_name"].lower())

    def get_person_ledger(
        self,
        *,
        reimbursements: list[ReimbursementEntry] | None = None,
        profiles: list[PersonProfile] | None = None,
    ) -> dict[str, Any]:
        """Menghasilkan daftar grup Utang & Piutang per orang beserta saldo bersih auto-netting."""
        active_reimbs = reimbursements if reimbursements is not None else self.list_reimbursements()
        active_profiles = profiles if profiles is not None else self.list_person_profiles()
        return build_person_ledger(active_reimbs, active_profiles)

    def _resolve_default_expense_category_id(self) -> int:
        for preferred in ("Makanan & Minuman", "Lainnya"):
            cat = self.category_repo.get_by_name(preferred)
            if cat is not None and cat.id is not None and cat.is_active:
                return int(cat.id)
        active = self.category_repo.list_all(active_only=True)
        if active and active[0].id is not None:
            return int(active[0].id)
        created = self.category_repo.create("Lainnya", transaction_type="expense")
        assert created.id is not None
        return int(created.id)

    def create_reimbursement(
        self,
        *,
        direction: str,
        transaction_date: date | str,
        counterparty: str,
        description: str = "",
        category_id: int | None = None,
        total_amount: MoneyAmount,
        personal_share: MoneyAmount = 0,
        reimbursable_amount: MoneyAmount | None = None,
        split_count: int = 1,
        account_id: int | None = None,
        status: str = "open",
        settlement_account_id: int | None = None,
        settlement_date: date | str | None = None,
        due_date: date | str | None = None,
        debt_category: str = "",
        split_bill_id: int | None = None,
    ) -> ReimbursementEntry:
        """Mencatat transaksi utang, piutang, talangan, atau split bill dengan akuntansi bersih 2 arah."""
        reimb_repo = self._require_reimbursement_repo()
        validated = validate_reimbursement_input(
            direction=direction,
            transaction_date=transaction_date,
            counterparty=counterparty,
            description=description,
            category_id=category_id,
            total_amount=total_amount,
            personal_share=personal_share,
            reimbursable_amount=reimbursable_amount,
            split_count=split_count,
            account_id=account_id,
            due_date=due_date,
            debt_category=debt_category,
            split_bill_id=split_bill_id,
        )
        validated["counterparty"] = self._resolve_canonical_person_name(validated["counterparty"])
        tx_date: date = validated["transaction_date"]
        if validated["personal_share"] > 0:
            self._assert_date_period_is_open(
                tx_date, "mencatat porsi pribadi transaksi split bill"
            )

        if validated["category_id"] is not None:
            cat = self.category_repo.get_by_id(validated["category_id"])
            if cat is None or not cat.is_active:
                raise ValidationError("Kategori yang dipilih tidak ditemukan atau tidak aktif.")

        if validated["account_id"] is not None:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(validated["account_id"])
            if acc is None or not acc.is_active:
                err_msg = (
                    "Akun sumber dana tidak ditemukan atau tidak aktif."
                    if validated["direction"] == "receivable"
                    else "Akun tujuan pencairan tidak ditemukan atau tidak aktif."
                )
                raise ValidationError(err_msg)

        linked_tx_id: int | None = None
        if validated["personal_share"] > 0:
            tx_cat_id = validated["category_id"] or self._resolve_default_expense_category_id()
            base_desc = validated["description"] or f"Split bill ({validated['counterparty']})"
            tx_desc = f"[Porsi Split] {base_desc}"[:200]
            linked_tx = self.transaction_repo.create(
                Transaction(
                    id=None,
                    transaction_date=tx_date,
                    transaction_type="expense",
                    amount=validated["personal_share"],
                    category_id=tx_cat_id,
                    description=tx_desc,
                    is_reward=False,
                    is_complete=True,
                    account_id=validated["account_id"] if validated["direction"] == "receivable" else None,
                    split_bill_id=validated["split_bill_id"],
                )
            )
            linked_tx_id = linked_tx.id

        clean_status = "settled" if status == "settled" and settlement_account_id is not None else "open"
        clean_settle_dt = (
            validate_date_value(settlement_date, "Tanggal pelunasan")
            if (clean_status == "settled" and settlement_date is not None and str(settlement_date).strip())
            else (tx_date if clean_status == "settled" else None)
        )
        if clean_status == "settled" and settlement_account_id is not None:
            if self.account_repo is None or self.account_repo.get_by_id(settlement_account_id) is None:
                raise ValidationError("Akun pelunasan tidak ditemukan.")

        entry = ReimbursementEntry(
            id=None,
            direction=validated["direction"],
            transaction_date=tx_date,
            counterparty=validated["counterparty"],
            description=validated["description"],
            category_id=validated["category_id"],
            total_amount=validated["total_amount"],
            personal_share=validated["personal_share"],
            reimbursable_amount=validated["reimbursable_amount"],
            split_count=validated["split_count"],
            account_id=validated["account_id"],
            linked_transaction_id=linked_tx_id,
            status=clean_status,
            settlement_account_id=settlement_account_id if clean_status == "settled" else None,
            settlement_date=clean_settle_dt,
            settled_at=datetime.now(timezone.utc) if clean_status == "settled" else None,
            paid_amount=validated["reimbursable_amount"] if clean_status == "settled" else 0,
            due_date=validated["due_date"],
            debt_category=validated["debt_category"],
            split_bill_id=validated["split_bill_id"],
        )
        created = reimb_repo.create(entry)
        self._recalculate_accounts(created.account_id, created.settlement_account_id)
        return created

    def update_reimbursement(
        self,
        reimb_id: int,
        *,
        direction: str,
        transaction_date: date | str,
        counterparty: str,
        description: str = "",
        category_id: int | None = None,
        total_amount: MoneyAmount,
        personal_share: MoneyAmount = 0,
        reimbursable_amount: MoneyAmount | None = None,
        split_count: int = 1,
        account_id: int | None = None,
        due_date: date | str | None = _KEEP_EXISTING,
        debt_category: str = _KEEP_EXISTING,
        split_bill_id: int | None = _KEEP_EXISTING,
    ) -> ReimbursementEntry:
        """Memperbarui catatan utang/piutang/talangan beserta pindah orang dan pembaruan saldo akun."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            raise LookupError("Catatan talangan tidak ditemukan.")

        resolved_due = existing.due_date if due_date is _KEEP_EXISTING else due_date
        resolved_debt_cat = existing.debt_category if debt_category is _KEEP_EXISTING else debt_category
        resolved_split_id = existing.split_bill_id if split_bill_id is _KEEP_EXISTING else split_bill_id

        validated = validate_reimbursement_input(
            direction=direction,
            transaction_date=transaction_date,
            counterparty=counterparty,
            description=description,
            category_id=category_id,
            total_amount=total_amount,
            personal_share=personal_share,
            reimbursable_amount=reimbursable_amount,
            split_count=split_count,
            account_id=account_id,
            due_date=resolved_due,
            debt_category=resolved_debt_cat,
            split_bill_id=resolved_split_id,
        )
        validated["counterparty"] = self._resolve_canonical_person_name(validated["counterparty"])

        if (
            to_money_decimal(getattr(existing, "paid_amount", 0)) > Decimal("0.00")
            and validated["direction"] != existing.direction
        ):
            raise ValidationError(
                "Batalkan pelunasan atau cicilan terlebih dahulu sebelum mengubah tipe Utang/Piutang."
            )

        if validated["account_id"] is not None and validated["account_id"] != existing.account_id:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(validated["account_id"])
            if acc is None or not acc.is_active:
                err_msg = (
                    "Akun sumber dana tidak ditemukan atau tidak aktif."
                    if validated["direction"] == "receivable"
                    else "Akun tujuan pencairan tidak ditemukan atau tidak aktif."
                )
                raise ValidationError(err_msg)

        tx_date: date = validated["transaction_date"]
        linked_tx_id = existing.linked_transaction_id
        tx_account_id = validated["account_id"] if validated["direction"] == "receivable" else None

        # Catatan hasil Split Bill memakai linked_transaction_id bersama untuk porsi pribadi pembuat nota;
        # edit atau pindahkan pemilik item tidak boleh mengubah atau menghapus transaksi Split Bill induk.
        old_linked_tx_acc_id: int | None = None
        if existing.split_bill_id is None:
            if validated["personal_share"] > 0 or existing.linked_transaction_id is not None:
                self._assert_date_period_is_open(tx_date, "mengubah transaksi split bill")

            if validated["personal_share"] > 0:
                tx_cat_id = validated["category_id"] or self._resolve_default_expense_category_id()
                base_desc = validated["description"] or f"Split bill ({validated['counterparty']})"
                tx_desc = f"[Porsi Split] {base_desc}"[:200]
                old_tx = self.transaction_repo.get_by_id(linked_tx_id) if linked_tx_id is not None else None
                if old_tx is not None:
                    old_linked_tx_acc_id = old_tx.account_id
                    self.transaction_repo.update(
                        Transaction(
                            id=linked_tx_id,
                            transaction_date=tx_date,
                            transaction_type="expense",
                            amount=validated["personal_share"],
                            category_id=tx_cat_id,
                            description=tx_desc,
                            is_reward=False,
                            is_complete=True,
                            account_id=tx_account_id,
                            split_bill_id=validated["split_bill_id"],
                        )
                    )
                else:
                    new_tx = self.transaction_repo.create(
                        Transaction(
                            id=None,
                            transaction_date=tx_date,
                            transaction_type="expense",
                            amount=validated["personal_share"],
                            category_id=tx_cat_id,
                            description=tx_desc,
                            is_reward=False,
                            is_complete=True,
                            account_id=tx_account_id,
                            split_bill_id=validated["split_bill_id"],
                        )
                    )
                    linked_tx_id = new_tx.id
            elif linked_tx_id is not None:
                old_tx = self.transaction_repo.get_by_id(linked_tx_id)
                if old_tx is not None:
                    old_linked_tx_acc_id = old_tx.account_id
                self.transaction_repo.soft_delete(linked_tx_id)
                linked_tx_id = None

        payment_acc_ids = [
            p.account_id for p in getattr(existing, "payments", []) if p.account_id is not None
        ]
        try:
            updated = reimb_repo.update(
                ReimbursementEntry(
                    id=reimb_id,
                    direction=validated["direction"],
                    transaction_date=tx_date,
                    counterparty=validated["counterparty"],
                    description=validated["description"],
                    category_id=validated["category_id"],
                    total_amount=validated["total_amount"],
                    personal_share=validated["personal_share"],
                    reimbursable_amount=validated["reimbursable_amount"],
                    split_count=validated["split_count"],
                    account_id=validated["account_id"],
                    linked_transaction_id=linked_tx_id,
                    status=existing.status,
                    settlement_account_id=existing.settlement_account_id,
                    settlement_date=existing.settlement_date,
                    settled_at=existing.settled_at,
                    paid_amount=existing.paid_amount,
                    due_date=validated["due_date"],
                    debt_category=validated["debt_category"],
                    split_bill_id=validated["split_bill_id"],
                )
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        self._recalculate_accounts(
            existing.account_id,
            existing.settlement_account_id,
            updated.account_id,
            updated.settlement_account_id,
            old_linked_tx_acc_id,
            *payment_acc_ids,
        )
        return updated

    def add_reimbursement_payment(
        self,
        reimb_id: int,
        *,
        account_id: int,
        amount: MoneyAmount,
        payment_date: date | str | None = None,
        notes: str = "",
    ) -> ReimbursementEntry:
        """Mencatat cicilan sebagian atau pelunasan utang/piutang tanpa merusak budget harian/gaji."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            raise LookupError("Catatan utang/piutang tidak ditemukan.")
        if existing.status == "settled":
            raise ValidationError("Catatan utang/piutang ini sudah berstatus Lunas.")

        validated = validate_reimbursement_payment_input(
            account_id=account_id,
            payment_date=payment_date,
            amount=amount,
            notes=notes,
        )
        if self.account_repo is None:
            raise ValidationError("Repository akun belum tersedia.")
        acc = self.account_repo.get_by_id(validated["account_id"])
        if acc is None or not acc.is_active:
            raise ValidationError("Dompet/rekening pelunasan tidak ditemukan atau tidak aktif.")

        try:
            updated = reimb_repo.add_payment(
                reimb_id,
                account_id=validated["account_id"],
                payment_date=validated["payment_date"],
                amount=validated["amount"],
                notes=validated["notes"],
                settled_at=datetime.now(timezone.utc),
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        self._recalculate_accounts(existing.account_id, validated["account_id"])
        return updated

    def add_reimbursement_offset_payment(
        self,
        reimb_id: int,
        *,
        amount: MoneyAmount,
        payment_date: date | str | None = None,
        notes: str = "Impas/Kompensasi",
    ) -> ReimbursementEntry:
        """Mencatat kompensasi saling potong tanpa memengaruhi saldo dompet mana pun."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            raise LookupError("Catatan utang/piutang tidak ditemukan.")
        if existing.status == "settled":
            raise ValidationError("Catatan utang/piutang ini sudah berstatus Lunas.")

        validated = validate_reimbursement_payment_input(
            account_id=None,
            payment_date=payment_date,
            amount=amount,
            notes=notes or "Impas/Kompensasi",
            allow_null_account=True,
        )
        try:
            updated = reimb_repo.add_payment(
                reimb_id,
                account_id=None,
                payment_date=validated["payment_date"],
                amount=validated["amount"],
                notes=validated["notes"] or "Impas/Kompensasi",
                settled_at=datetime.now(timezone.utc),
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        return updated

    def delete_reimbursement_payment(
        self, reimb_id: int, payment_id: int
    ) -> ReimbursementEntry:
        """Menghapus satu riwayat cicilan/pelunasan dan mengembalikan saldo dompet terkait."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            raise LookupError("Catatan utang/piutang tidak ditemukan.")
        try:
            updated, deleted_pay = reimb_repo.delete_payment(
                reimb_id, payment_id, settled_at=datetime.now(timezone.utc)
            )
        except LookupError:
            raise
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        self._recalculate_accounts(existing.account_id, deleted_pay.account_id)
        return updated

    def settle_reimbursement(
        self,
        reimb_id: int,
        *,
        settlement_account_id: int,
        settlement_date: date | str | None = None,
    ) -> ReimbursementEntry:
        """Pelunasan 1 klik sisa utang/piutang: memperbarui saldo akun tanpa dihitung sebagai pemasukan baru."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            raise LookupError("Catatan talangan tidak ditemukan.")
        if existing.status == "settled":
            raise ValidationError("Catatan talangan ini sudah berstatus Lunas.")

        if self.account_repo is None:
            raise ValidationError("Repository akun belum tersedia.")
        acc = self.account_repo.get_by_id(settlement_account_id)
        if acc is None or not acc.is_active:
            raise ValidationError("Akun penerima/pembayar pelunasan tidak ditemukan atau tidak aktif.")

        clean_date = (
            validate_date_value(settlement_date, "Tanggal pelunasan")
            if settlement_date is not None and str(settlement_date).strip()
            else get_today_wib()
        )
        settled = reimb_repo.mark_settled(
            reimb_id,
            settlement_account_id=settlement_account_id,
            settlement_date=clean_date,
            settled_at=datetime.now(timezone.utc),
        )
        self._recalculate_accounts(existing.account_id, settled.settlement_account_id)
        return settled

    def settle_person(
        self,
        *,
        person_key: str,
        mode: str = "net_settle",
        account_id: int | None = None,
        amount: MoneyAmount | None = None,
        direction: str | None = None,
        payment_date: date | str | None = None,
        notes: str = "",
        target_reimb_id: int | None = None,
    ) -> dict[str, Any]:
        """Menjalankan pelunasan bersih (auto-netting + saldo bersih), tandai impas Rp0, atau cicilan FIFO per orang."""
        reimb_repo = self._require_reimbursement_repo()
        clean_mode = str(mode or "net_settle").strip().lower()
        if clean_mode not in ("net_settle", "installment"):
            raise ValidationError("Mode pelunasan per orang harus 'net_settle' atau 'installment'.")

        profiles = self.list_person_profiles()
        ledger = self.get_person_ledger(profiles=profiles)
        direct_key = normalize_person_key(person_key)
        resolved_key, _, _ = resolve_person_identity(person_key, profiles)
        group = next(
            (g for g in ledger["people"] if g["person_key"] in (direct_key, resolved_key)),
            None,
        )
        if group is None:
            raise LookupError("Data utang/piutang untuk orang tersebut tidak ditemukan.")

        active_entries = [
            r
            for r in group["items"]
            if r.status in ("open", "partial") and reimbursement_remaining_decimal(r) > Decimal("0.00")
        ]
        if not active_entries:
            raise ValidationError(
                f"Seluruh catatan untuk {group['display_name']} sudah berstatus Lunas."
            )

        clean_date = (
            validate_date_value(payment_date, "Tanggal pembayaran")
            if payment_date is not None and str(payment_date).strip()
            else get_today_wib()
        )
        clean_notes = validate_description(notes)
        now_utc = datetime.now(timezone.utc)

        active_receivables = [r for r in active_entries if r.direction == "receivable"]
        active_payables = [r for r in active_entries if r.direction == "payable"]
        rec_total_d = sum((reimbursement_remaining_decimal(r) for r in active_receivables), Decimal("0.00"))
        pay_total_d = sum((reimbursement_remaining_decimal(r) for r in active_payables), Decimal("0.00"))
        saldo_d = rec_total_d - pay_total_d
        offset_d = min(rec_total_d, pay_total_d)

        affected_accounts: set[int] = set()
        allocations: list[dict[str, Any]] = []

        def _allocate_fifo(
            items_pool: list[ReimbursementEntry],
            target_total_d: Decimal,
            pay_acc_id: int | None,
            pay_note: str,
        ) -> None:
            remaining_to_apply = target_total_d
            for item in items_pool:
                if remaining_to_apply <= Decimal("0.00"):
                    break
                if item.id is None:
                    continue
                fresh = reimb_repo.get_by_id(int(item.id))
                if fresh is None or fresh.status == "settled":
                    continue
                item_rem_d = reimbursement_remaining_decimal(fresh)
                chunk_d = min(item_rem_d, remaining_to_apply)
                if chunk_d <= Decimal("0.00"):
                    continue
                reimb_repo.add_payment(
                    int(item.id),
                    account_id=pay_acc_id,
                    payment_date=clean_date,
                    amount=to_money_number(chunk_d),
                    notes=pay_note,
                    settled_at=now_utc,
                )
                allocations.append(
                    {
                        "reimbursement_id": int(item.id),
                        "direction": item.direction,
                        "amount": to_money_number(chunk_d),
                        "is_offset": pay_acc_id is None,
                    }
                )
                remaining_to_apply -= chunk_d
                if fresh.account_id is not None:
                    affected_accounts.add(int(fresh.account_id))
            if pay_acc_id is not None:
                affected_accounts.add(int(pay_acc_id))

        if clean_mode == "net_settle":
            resolved_acc_id: int | None = None
            if saldo_d != Decimal("0.00"):
                if isinstance(account_id, bool) or not isinstance(account_id, int) or account_id <= 0:
                    raise ValidationError("Pilih dompet aktif untuk memproses pelunasan bersih.")
                if self.account_repo is None:
                    raise ValidationError("Repository akun belum tersedia.")
                acc = self.account_repo.get_by_id(account_id)
                if acc is None or not acc.is_active:
                    raise ValidationError("Dompet pelunasan tidak ditemukan atau tidak aktif.")
                resolved_acc_id = account_id

            if offset_d > Decimal("0.00"):
                offset_note = (
                    clean_notes
                    if (clean_notes and saldo_d == Decimal("0.00"))
                    else f"Impas/Kompensasi ({group['display_name']})"
                )
                _allocate_fifo(active_receivables, offset_d, None, offset_note)
                _allocate_fifo(active_payables, offset_d, None, offset_note)

            cash_settled_d = Decimal("0.00")
            if saldo_d > Decimal("0.00") and resolved_acc_id is not None:
                cash_note = clean_notes or f"Pelunasan bersih dari {group['display_name']}"
                _allocate_fifo(active_receivables, saldo_d, resolved_acc_id, cash_note)
                cash_settled_d = saldo_d
            elif saldo_d < Decimal("0.00") and resolved_acc_id is not None:
                cash_note = clean_notes or f"Pelunasan bersih ke {group['display_name']}"
                _allocate_fifo(active_payables, abs(saldo_d), resolved_acc_id, cash_note)
                cash_settled_d = abs(saldo_d)

            self._recalculate_accounts(*affected_accounts)
            return {
                "person_key": group["person_key"],
                "display_name": group["display_name"],
                "mode": "net_settle",
                "offset_amount": to_money_number(offset_d),
                "cash_amount": to_money_number(cash_settled_d),
                "net_direction": group["net_direction"],
                "allocations": allocations,
            }

        # Mode cicilan parsial (installment)
        if isinstance(account_id, bool) or not isinstance(account_id, int) or account_id <= 0:
            raise ValidationError("Pilih dompet aktif untuk mencatat cicilan.")
        if self.account_repo is None:
            raise ValidationError("Repository akun belum tersedia.")
        acc = self.account_repo.get_by_id(account_id)
        if acc is None or not acc.is_active:
            raise ValidationError("Dompet cicilan tidak ditemukan atau tidak aktif.")
        clean_amount = validate_rupiah_amount(amount, "Nominal cicilan", allow_zero=False)
        amount_d = to_money_decimal(clean_amount)

        if target_reimb_id is not None:
            target_entry = next((r for r in active_entries if r.id == target_reimb_id), None)
            if target_entry is None:
                raise ValidationError("Item tagihan yang dipilih tidak ditemukan pada daftar aktif orang ini.")
            updated_entry = self.add_reimbursement_payment(
                target_reimb_id,
                account_id=account_id,
                amount=clean_amount,
                payment_date=clean_date,
                notes=clean_notes or f"Cicilan item ({group['display_name']})",
            )
            return {
                "person_key": group["person_key"],
                "display_name": group["display_name"],
                "mode": "installment",
                "offset_amount": 0,
                "cash_amount": clean_amount,
                "net_direction": updated_entry.direction,
                "allocations": [
                    {
                        "reimbursement_id": target_reimb_id,
                        "direction": updated_entry.direction,
                        "amount": clean_amount,
                        "is_offset": False,
                    }
                ],
            }

        clean_dir = str(direction or "").strip().lower()
        if clean_dir in ("receivable", "payable"):
            target_dir = clean_dir
        elif saldo_d > Decimal("0.00"):
            target_dir = "receivable"
        elif saldo_d < Decimal("0.00"):
            target_dir = "payable"
        else:
            raise ValidationError(
                "Saldo bersih sedang Impas (Rp0). Gunakan 'Tandai Impas (Rp0)' atau pilih item spesifik."
            )

        target_pool = active_receivables if target_dir == "receivable" else active_payables
        max_pool_d = sum((reimbursement_remaining_decimal(r) for r in target_pool), Decimal("0.00"))
        if max_pool_d <= Decimal("0.00"):
            side_label = "piutang" if target_dir == "receivable" else "utang"
            raise ValidationError(f"Tidak ada sisa {side_label} aktif untuk {group['display_name']}.")
        if amount_d > max_pool_d + Decimal("0.005"):
            raise ValidationError(
                f"Nominal cicilan ({to_money_number(amount_d)}) melebihi total sisa aktif ({to_money_number(max_pool_d)})."
            )

        inst_note = clean_notes or (
            f"Terima cicilan ({group['display_name']})"
            if target_dir == "receivable"
            else f"Bayar cicilan ({group['display_name']})"
        )
        _allocate_fifo(target_pool, amount_d, account_id, inst_note)
        self._recalculate_accounts(*affected_accounts)
        return {
            "person_key": group["person_key"],
            "display_name": group["display_name"],
            "mode": "installment",
            "offset_amount": 0,
            "cash_amount": clean_amount,
            "net_direction": target_dir,
            "allocations": allocations,
        }

    def merge_persons(
        self,
        *,
        source_names: list[str],
        target_name: str,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Menggabungkan beberapa nama panggilan ke 1 nama utama sekaligus menyimpannya sebagai alias permanen."""
        reimb_repo = self._require_reimbursement_repo()
        clean_target = clean_person_label(target_name)
        if not clean_target:
            raise ValidationError("Nama target penggabungan wajib diisi.")
        if normalize_person_key(clean_target) == "saya":
            raise ValidationError("Nama 'Saya' tidak dapat dipakai sebagai target penggabungan.")
        if not isinstance(source_names, list) or not source_names:
            raise ValidationError("Pilih minimal 1 nama sumber yang akan digabungkan.")

        profiles = self.list_person_profiles()
        target_key_input = normalize_person_key(clean_target)
        target_profile = next(
            (
                p
                for p in profiles
                if normalize_person_key(p.canonical_name) == target_key_input
                or any(normalize_person_key(a) == target_key_input for a in p.aliases)
            ),
            None,
        )
        final_canonical = (
            target_profile.canonical_name
            if target_profile is not None
            else format_neat_person_name(clean_target)
        )
        final_key = normalize_person_key(final_canonical)

        source_keys_set: set[str] = {target_key_input, final_key}
        collected_aliases: list[str] = []
        seen_alias_keys: set[str] = {final_key}
        absorbed_profile_ids: list[int] = []
        note_parts: list[str] = []

        if target_profile is not None:
            for existing_a in target_profile.aliases:
                ak = normalize_person_key(existing_a)
                if ak and ak not in seen_alias_keys:
                    seen_alias_keys.add(ak)
                    collected_aliases.append(existing_a)
            if target_profile.notes:
                note_parts.append(target_profile.notes)

        for raw_src in source_names:
            src_label = clean_person_label(raw_src)
            src_key = normalize_person_key(src_label)
            if not src_key:
                continue
            if src_key == "saya":
                raise ValidationError("Nama 'Saya' tidak dapat digabungkan.")
            source_keys_set.add(src_key)
            if src_key not in seen_alias_keys:
                seen_alias_keys.add(src_key)
                collected_aliases.append(src_label)

            matched_src = next(
                (
                    p
                    for p in profiles
                    if normalize_person_key(p.canonical_name) == src_key
                    or any(normalize_person_key(a) == src_key for a in p.aliases)
                ),
                None,
            )
            if matched_src is not None and (target_profile is None or matched_src.id != target_profile.id):
                if matched_src.id is not None and matched_src.id not in absorbed_profile_ids:
                    absorbed_profile_ids.append(int(matched_src.id))
                m_canon_key = normalize_person_key(matched_src.canonical_name)
                if m_canon_key:
                    source_keys_set.add(m_canon_key)
                if m_canon_key and m_canon_key not in seen_alias_keys:
                    seen_alias_keys.add(m_canon_key)
                    collected_aliases.append(matched_src.canonical_name)
                for ma in matched_src.aliases:
                    mak = normalize_person_key(ma)
                    if mak:
                        source_keys_set.add(mak)
                    if mak and mak not in seen_alias_keys:
                        seen_alias_keys.add(mak)
                        collected_aliases.append(ma)
                if matched_src.notes and matched_src.notes not in note_parts:
                    note_parts.append(matched_src.notes)

        final_notes = (
            validate_description(notes)
            if notes is not None
            else (" | ".join(note_parts)[:200] if note_parts else "")
        )

        saved_profile: PersonProfile | None = None
        if self.person_profile_repo is not None:
            for old_pid in absorbed_profile_ids:
                self.person_profile_repo.delete(old_pid)
            if target_profile is not None and target_profile.id is not None:
                saved_profile = self.person_profile_repo.update(
                    PersonProfile(
                        id=int(target_profile.id),
                        canonical_name=final_canonical,
                        normalized_key=final_key,
                        aliases=collected_aliases,
                        notes=final_notes,
                        created_at=target_profile.created_at,
                    )
                )
            else:
                saved_profile = self.person_profile_repo.create(
                    PersonProfile(
                        id=None,
                        canonical_name=final_canonical,
                        normalized_key=final_key,
                        aliases=collected_aliases,
                        notes=final_notes,
                    )
                )

        source_keys = sorted(source_keys_set)
        updated_reimbs = reimb_repo.rename_counterparties(source_keys, final_canonical)
        updated_splits = (
            self.split_bill_repo.rename_participants(source_keys, final_canonical)
            if self.split_bill_repo is not None
            else 0
        )
        return {
            "target_name": final_canonical,
            "person_key": final_key,
            "aliases": collected_aliases,
            "profile": saved_profile,
            "updated_reimbursements": updated_reimbs,
            "updated_split_bills": updated_splits,
        }

    def unsettle_reimbursement(self, reimb_id: int) -> ReimbursementEntry:
        """Mengembalikan utang/piutang ke Belum Lunas dan memulihkan saldo seluruh akun cicilan."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            raise LookupError("Catatan talangan tidak ditemukan.")
        payment_acc_ids = [
            p.account_id for p in getattr(existing, "payments", []) if p.account_id is not None
        ]
        old_settle_acc = existing.settlement_account_id
        reopened = reimb_repo.mark_open(reimb_id)
        self._recalculate_accounts(existing.account_id, old_settle_acc, *payment_acc_ids)
        return reopened

    def delete_reimbursement(self, reimb_id: int) -> bool:
        """Menghapus catatan talangan beserta transaksi porsi pribadinya dan memulihkan saldo akun."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            return False
        payment_acc_ids = [
            p.account_id for p in getattr(existing, "payments", []) if p.account_id is not None
        ]
        linked_tx_acc_id: int | None = None
        if existing.linked_transaction_id is not None and existing.split_bill_id is None:
            linked = self.transaction_repo.get_by_id(existing.linked_transaction_id)
            if linked is not None:
                self._assert_date_period_is_open(
                    linked.transaction_date, "menghapus transaksi split bill"
                )
                linked_tx_acc_id = linked.account_id
                self.transaction_repo.soft_delete(existing.linked_transaction_id)
        deleted = reimb_repo.soft_delete(reimb_id)
        if deleted:
            dead_parent_acc_id: int | None = None
            if existing.split_bill_id is not None and self.split_bill_repo is not None:
                parent_sb = self.split_bill_repo.get_by_id(existing.split_bill_id)
                if parent_sb is not None:
                    parent_tx_dead = (
                        to_money_decimal(parent_sb.personal_share) > Decimal("0.00")
                        and parent_sb.linked_transaction_id is not None
                        and self.transaction_repo.get_by_id(parent_sb.linked_transaction_id, include_deleted=False)
                        is None
                    )
                    if parent_tx_dead:
                        has_remaining_child = any(
                            r.split_bill_id == existing.split_bill_id
                            for r in reimb_repo.list_all(include_deleted=False)
                        )
                        if not has_remaining_child:
                            dead_parent_acc_id = parent_sb.account_id
                            self.split_bill_repo.soft_delete(existing.split_bill_id)
            self._recalculate_accounts(
                existing.account_id,
                existing.settlement_account_id,
                linked_tx_acc_id,
                dead_parent_acc_id,
                *payment_acc_ids,
            )
        return deleted

    # ------------------------------------------------------------------
    # Split Bill ala GoPay (Per Item + Pajak/Service/Diskon + Akuntansi Jujur)
    # ------------------------------------------------------------------
    def _require_split_bill_repo(self) -> SplitBillRepository:
        if self.split_bill_repo is None:
            raise RuntimeError("Repository Split Bill belum dikonfigurasi pada BudgetControlService.")
        return self.split_bill_repo

    def list_split_bills(self, *, include_deleted: bool = False) -> list[SplitBill]:
        if self.split_bill_repo is None:
            return []
        return self.split_bill_repo.list_all(include_deleted=include_deleted)

    def get_split_bill(self, split_bill_id: int) -> SplitBill | None:
        if self.split_bill_repo is None:
            return None
        return self.split_bill_repo.get_by_id(split_bill_id)

    def list_split_bill_participants(self) -> list[str]:
        if (
            self.split_bill_repo is None
            and self.person_profile_repo is None
            and self.reimbursement_repo is None
        ):
            return []
        return [p["display_name"] for p in self.list_known_people()]

    def _prepare_split_bill_payload(
        self,
        *,
        transaction_date: date | str,
        merchant: str,
        items: list[dict[str, Any]],
        participants: list[str],
        category_id: int | None = None,
        payer_type: str = "self",
        payer_name: str = "Saya",
        account_id: int | None = None,
        tax_amount: MoneyAmount = 0,
        service_amount: MoneyAmount = 0,
        fee_amount: MoneyAmount = 0,
        discount_amount: MoneyAmount = 0,
        distribution_mode: str = "proportional",
        destination_account_info: str = "",
        notes: str = "",
        due_date: date | str | None = None,
    ) -> dict[str, Any]:
        """Memvalidasi input dan menghitung porsi eksak Split Bill untuk create maupun update."""
        profiles = self.list_person_profiles()
        tx_date = validate_date_value(transaction_date, "Tanggal Split Bill")
        clean_merchant = str(merchant or "").strip()[:100]
        if not clean_merchant:
            raise ValidationError("Nama merchant atau judul Split Bill wajib diisi.")
        if not isinstance(items, list) or not items:
            raise ValidationError("Tambahkan minimal 1 item untuk membuat Split Bill.")

        clean_payer_type = str(payer_type or "self").strip().lower()
        if clean_payer_type not in ("self", "other"):
            raise ValidationError("Tipe pembayar Split Bill harus 'self' (Saya) atau 'other' (Orang Lain).")

        clean_participants: list[str] = []
        seen_part_keys: set[str] = set()
        for raw_p in (participants or []):
            resolved_p = self._resolve_canonical_person_name(str(raw_p)[:60], profiles=profiles)
            pkey = normalize_person_key(resolved_p)
            if resolved_p and pkey and pkey not in seen_part_keys:
                seen_part_keys.add(pkey)
                clean_participants.append("Saya" if pkey == "saya" else resolved_p[:60])
        if not clean_participants:
            clean_participants = ["Saya"]
        if clean_payer_type == "self" and not any(p.lower() == "saya" for p in clean_participants):
            clean_participants.insert(0, "Saya")

        if clean_payer_type == "self":
            resolved_payer_name = "Saya"
            if account_id is None:
                raise ValidationError("Pilih dompet/rekening sumber yang dipakai membayar struk.")
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(account_id)
            if acc is None or not acc.is_active:
                raise ValidationError("Dompet/rekening pembayar tidak ditemukan atau tidak aktif.")
            resolved_account_id: int | None = account_id
        else:
            resolved_payer_name = self._resolve_canonical_person_name(
                str(payer_name or "")[:80],
                profiles=profiles,
            )
            if not resolved_payer_name or resolved_payer_name.lower() == "saya":
                non_self = next((p for p in clean_participants if p.lower() != "saya"), "")
                if not non_self:
                    raise ValidationError("Pilih atau isi nama teman yang membayar struk duluan.")
                resolved_payer_name = non_self
            resolved_account_id = None

        resolved_cat_id = category_id
        if resolved_cat_id is not None:
            cat = self.category_repo.get_by_id(resolved_cat_id)
            if cat is None or not cat.is_active:
                raise ValidationError("Kategori pengeluaran tidak ditemukan atau tidak aktif.")
        else:
            resolved_cat_id = self._resolve_default_expense_category_id()

        clean_tax = validate_rupiah_amount(tax_amount or 0, "Pajak", allow_zero=True)
        clean_service = validate_rupiah_amount(service_amount or 0, "Biaya layanan", allow_zero=True)
        clean_fee = validate_rupiah_amount(fee_amount or 0, "Ongkir / biaya tambahan", allow_zero=True)
        clean_discount = validate_rupiah_amount(discount_amount or 0, "Diskon", allow_zero=True)
        clean_notes = validate_description(notes)
        clean_dest_info = str(destination_account_info or "").strip()[:160]
        clean_due = (
            validate_date_value(due_date, "Tanggal jatuh tempo")
            if due_date is not None and str(due_date).strip()
            else None
        )

        normalized_items: list[SplitBillItem] = []
        calc_items_input: list[dict[str, Any]] = []
        for idx, raw_item in enumerate(items, start=1):
            it_name = str(raw_item.get("item_name") or raw_item.get("name") or "").strip()[:120]
            if not it_name:
                raise ValidationError(f"Nama item ke-{idx} tidak boleh kosong.")
            try:
                raw_qty = float(raw_item.get("qty", 1) or 1)
            except (TypeError, ValueError) as exc:
                raise ValidationError(f"Qty item '{it_name}' tidak valid.") from exc
            if raw_qty <= 0:
                raise ValidationError(f"Qty item '{it_name}' harus lebih dari 0.")

            raw_unit = raw_item.get("unit_price")
            raw_sub = raw_item.get("subtotal") if raw_item.get("subtotal") is not None else raw_item.get("amount")
            unit_amt = validate_rupiah_amount(raw_unit or 0, f"Harga satuan {it_name}", allow_zero=True)
            if raw_sub is not None and str(raw_sub).strip() != "":
                sub_amt = validate_rupiah_amount(raw_sub, f"Subtotal {it_name}", allow_zero=False)
                if unit_amt == 0 and raw_qty > 0:
                    unit_amt = to_money_number(to_money_decimal(sub_amt) / Decimal(str(raw_qty)))
            else:
                sub_amt = to_money_number(to_money_decimal(unit_amt) * Decimal(str(raw_qty)))
                if to_money_decimal(sub_amt) <= Decimal("0.00"):
                    raise ValidationError(f"Harga item '{it_name}' harus lebih besar dari Rp0.")

            assignments = raw_item.get("assignments") or raw_item.get("assigned_to") or []
            norm_assign: list[dict[str, Any]] = []
            assign_idx_by_key: dict[str, int] = {}
            for entry in assignments:
                if isinstance(entry, str) and entry.strip():
                    raw_p_name = entry.strip()[:60]
                    q_num = 1.0
                elif isinstance(entry, dict):
                    raw_p_name = str(entry.get("participant") or entry.get("name") or "").strip()[:60]
                    if not raw_p_name:
                        continue
                    q_val = entry.get("qty", 1)
                    try:
                        q_num = float(q_val) if q_val is not None else 1.0
                    except (TypeError, ValueError):
                        q_num = 1.0
                    if q_num <= 0:
                        q_num = 1.0
                else:
                    continue

                resolved_assign_name = self._resolve_canonical_person_name(
                    raw_p_name, profiles=profiles
                )[:60]
                akey = normalize_person_key(resolved_assign_name)
                if not resolved_assign_name or not akey:
                    continue
                if akey == "saya":
                    resolved_assign_name = "Saya"
                if akey not in seen_part_keys:
                    seen_part_keys.add(akey)
                    clean_participants.append(resolved_assign_name)
                if akey in assign_idx_by_key:
                    existing_a = norm_assign[assign_idx_by_key[akey]]
                    existing_a["qty"] = round(float(existing_a["qty"]) + q_num, 4)
                else:
                    assign_idx_by_key[akey] = len(norm_assign)
                    norm_assign.append({"participant": resolved_assign_name, "qty": q_num})
            if not norm_assign:
                raise ValidationError(
                    f"Pilih minimal 1 orang untuk item '{it_name}' agar tagihan bisa dibagi."
                )

            item_dict = {
                "item_name": it_name,
                "qty": raw_qty,
                "unit_price": unit_amt,
                "subtotal": sub_amt,
                "assignments": norm_assign,
            }
            calc_items_input.append(item_dict)
            normalized_items.append(
                SplitBillItem(
                    id=None,
                    split_bill_id=None,
                    item_name=it_name,
                    qty=raw_qty,
                    unit_price=unit_amt,
                    subtotal=sub_amt,
                    assignments=norm_assign,
                )
            )

        try:
            computed = calculate_split_bill_shares(
                items=calc_items_input,
                participants=clean_participants,
                tax_amount=clean_tax,
                service_amount=clean_service,
                fee_amount=clean_fee,
                discount_amount=clean_discount,
                distribution_mode=distribution_mode,
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        grand_total = computed["grand_total"]
        if to_money_decimal(grand_total) <= Decimal("0.00"):
            raise ValidationError("Total akhir Split Bill harus lebih besar dari Rp0.")

        return {
            "tx_date": tx_date,
            "clean_merchant": clean_merchant,
            "clean_payer_type": clean_payer_type,
            "resolved_payer_name": resolved_payer_name,
            "resolved_account_id": resolved_account_id,
            "resolved_cat_id": resolved_cat_id,
            "clean_notes": clean_notes,
            "clean_dest_info": clean_dest_info,
            "clean_due": clean_due,
            "normalized_items": normalized_items,
            "computed": computed,
            "grand_total": grand_total,
            "personal_share": computed["personal_share"],
        }

    def create_split_bill(
        self,
        *,
        transaction_date: date | str,
        merchant: str,
        items: list[dict[str, Any]],
        participants: list[str],
        category_id: int | None = None,
        payer_type: str = "self",
        payer_name: str = "Saya",
        account_id: int | None = None,
        tax_amount: MoneyAmount = 0,
        service_amount: MoneyAmount = 0,
        fee_amount: MoneyAmount = 0,
        discount_amount: MoneyAmount = 0,
        distribution_mode: str = "proportional",
        destination_account_info: str = "",
        notes: str = "",
        due_date: date | str | None = None,
    ) -> dict[str, Any]:
        """Menyimpan Split Bill per item beserta akuntansi budget, dompet, dan Buku Utang/Piutang."""
        sb_repo = self._require_split_bill_repo()
        reimb_repo = self._require_reimbursement_repo()
        prep = self._prepare_split_bill_payload(
            transaction_date=transaction_date,
            merchant=merchant,
            items=items,
            participants=participants,
            category_id=category_id,
            payer_type=payer_type,
            payer_name=payer_name,
            account_id=account_id,
            tax_amount=tax_amount,
            service_amount=service_amount,
            fee_amount=fee_amount,
            discount_amount=discount_amount,
            distribution_mode=distribution_mode,
            destination_account_info=destination_account_info,
            notes=notes,
            due_date=due_date,
        )
        tx_date: date = prep["tx_date"]
        clean_merchant: str = prep["clean_merchant"]
        clean_payer_type: str = prep["clean_payer_type"]
        resolved_payer_name: str = prep["resolved_payer_name"]
        resolved_account_id: int | None = prep["resolved_account_id"]
        resolved_cat_id: int = prep["resolved_cat_id"]
        clean_notes: str = prep["clean_notes"]
        clean_dest_info: str = prep["clean_dest_info"]
        clean_due: date | None = prep["clean_due"]
        normalized_items: list[SplitBillItem] = prep["normalized_items"]
        computed: dict[str, Any] = prep["computed"]
        grand_total = prep["grand_total"]
        personal_share = prep["personal_share"]

        if to_money_decimal(personal_share) > Decimal("0.00"):
            self._assert_date_period_is_open(
                tx_date, "mencatat porsi pribadi Split Bill"
            )

        linked_tx_id: int | None = None
        if to_money_decimal(personal_share) > Decimal("0.00"):
            payer_suffix = "" if clean_payer_type == "self" else f" (Bayar: {resolved_payer_name})"
            tx_desc = f"[Split Bill] {clean_merchant}{payer_suffix}"[:200]
            linked_tx = self.transaction_repo.create(
                Transaction(
                    id=None,
                    transaction_date=tx_date,
                    transaction_type="expense",
                    amount=personal_share,
                    category_id=resolved_cat_id,
                    description=tx_desc,
                    is_reward=False,
                    is_complete=True,
                    account_id=resolved_account_id,
                )
            )
            linked_tx_id = linked_tx.id

        sb_model = SplitBill(
            id=None,
            transaction_date=tx_date,
            merchant=clean_merchant,
            category_id=resolved_cat_id,
            payer_type=clean_payer_type,
            payer_name=resolved_payer_name,
            account_id=resolved_account_id,
            subtotal=computed["subtotal"],
            tax_amount=computed["tax_amount"],
            service_amount=computed["service_amount"],
            fee_amount=computed["fee_amount"],
            discount_amount=computed["discount_amount"],
            grand_total=grand_total,
            personal_share=personal_share,
            distribution_mode=computed["distribution_mode"],
            participants=list(computed["participants"]),
            shares=list(computed["shares"]),
            linked_transaction_id=linked_tx_id,
            destination_account_info=clean_dest_info,
            notes=clean_notes,
            items=normalized_items,
        )
        created_sb = sb_repo.create(sb_model)

        if linked_tx_id is not None and created_sb.id is not None:
            existing_tx = self.transaction_repo.get_by_id(linked_tx_id)
            if existing_tx is not None:
                existing_tx.split_bill_id = created_sb.id
                self.transaction_repo.update(existing_tx)

        created_debts: list[ReimbursementEntry] = []
        if clean_payer_type == "self":
            for share in computed["shares"]:
                participant_name = str(share.get("participant") or "").strip()
                share_total = to_money_number(share.get("total") or 0)
                if not participant_name or participant_name.lower() == "saya":
                    continue
                if to_money_decimal(share_total) <= Decimal("0.00"):
                    continue
                rec_entry = reimb_repo.create(
                    ReimbursementEntry(
                        id=None,
                        direction="receivable",
                        transaction_date=tx_date,
                        counterparty=participant_name,
                        description=f"Split Bill {clean_merchant}"[:200],
                        category_id=resolved_cat_id,
                        total_amount=share_total,
                        personal_share=0,
                        reimbursable_amount=share_total,
                        split_count=max(1, len(computed["participants"])),
                        account_id=resolved_account_id,
                        linked_transaction_id=linked_tx_id,
                        status="open",
                        paid_amount=0,
                        due_date=clean_due,
                        debt_category="Split Bill",
                        split_bill_id=created_sb.id,
                    )
                )
                created_debts.append(rec_entry)
        else:
            if to_money_decimal(personal_share) > Decimal("0.00"):
                pay_entry = reimb_repo.create(
                    ReimbursementEntry(
                        id=None,
                        direction="payable",
                        transaction_date=tx_date,
                        counterparty=resolved_payer_name,
                        description=f"Utang Split Bill {clean_merchant}"[:200],
                        category_id=resolved_cat_id,
                        total_amount=personal_share,
                        personal_share=0,
                        reimbursable_amount=personal_share,
                        split_count=max(1, len(computed["participants"])),
                        account_id=None,
                        linked_transaction_id=linked_tx_id,
                        status="open",
                        paid_amount=0,
                        due_date=clean_due,
                        debt_category="Split Bill",
                        split_bill_id=created_sb.id,
                    )
                )
                created_debts.append(pay_entry)

        self._recalculate_accounts(resolved_account_id)
        return {
            "split_bill": created_sb,
            "reimbursements": created_debts,
        }

    def update_split_bill(
        self,
        split_bill_id: int,
        *,
        transaction_date: date | str,
        merchant: str,
        items: list[dict[str, Any]],
        participants: list[str],
        category_id: int | None = None,
        payer_type: str = "self",
        payer_name: str = "Saya",
        account_id: int | None = None,
        tax_amount: MoneyAmount = 0,
        service_amount: MoneyAmount = 0,
        fee_amount: MoneyAmount = 0,
        discount_amount: MoneyAmount = 0,
        distribution_mode: str = "proportional",
        destination_account_info: str = "",
        notes: str = "",
        due_date: date | str | None = None,
    ) -> dict[str, Any]:
        """Memperbarui Split Bill beserta porsi pribadi & seluruh Talangan/Piutang secara atomik."""
        sb_repo = self._require_split_bill_repo()
        reimb_repo = self._require_reimbursement_repo()
        existing = sb_repo.get_by_id(split_bill_id)
        if existing is None:
            raise LookupError("Catatan Split Bill tidak ditemukan.")

        prep = self._prepare_split_bill_payload(
            transaction_date=transaction_date,
            merchant=merchant,
            items=items,
            participants=participants,
            category_id=category_id,
            payer_type=payer_type,
            payer_name=payer_name,
            account_id=account_id,
            tax_amount=tax_amount,
            service_amount=service_amount,
            fee_amount=fee_amount,
            discount_amount=discount_amount,
            distribution_mode=distribution_mode,
            destination_account_info=destination_account_info,
            notes=notes,
            due_date=due_date,
        )
        tx_date: date = prep["tx_date"]
        clean_merchant: str = prep["clean_merchant"]
        clean_payer_type: str = prep["clean_payer_type"]
        resolved_payer_name: str = prep["resolved_payer_name"]
        resolved_account_id: int | None = prep["resolved_account_id"]
        resolved_cat_id: int = prep["resolved_cat_id"]
        clean_notes: str = prep["clean_notes"]
        clean_dest_info: str = prep["clean_dest_info"]
        clean_due: date | None = prep["clean_due"]
        normalized_items: list[SplitBillItem] = prep["normalized_items"]
        computed: dict[str, Any] = prep["computed"]
        grand_total = prep["grand_total"]
        personal_share = prep["personal_share"]

        # Kumpulkan seluruh transaksi porsi pribadi tertaut di SEMUA tanggal
        linked_txs: list[Transaction] = []
        seen_tx_ids: set[int] = set()
        if existing.linked_transaction_id is not None:
            tx_obj = self.transaction_repo.get_by_id(existing.linked_transaction_id, include_deleted=False)
            if tx_obj is not None and tx_obj.id is not None:
                linked_txs.append(tx_obj)
                seen_tx_ids.add(tx_obj.id)
        all_txs = self.transaction_repo.list_by_date_range(
            date(2000, 1, 1), date(2100, 12, 31), include_deleted=False
        )
        for tx_obj in all_txs:
            if tx_obj.id is not None and tx_obj.split_bill_id == split_bill_id and tx_obj.id not in seen_tx_ids:
                linked_txs.append(tx_obj)
                seen_tx_ids.add(tx_obj.id)

        old_linked_ids = set(seen_tx_ids)
        if existing.linked_transaction_id is not None:
            old_linked_ids.add(existing.linked_transaction_id)

        # Kumpulkan seluruh catatan Utang/Piutang anak yang tertaut
        existing_children: list[ReimbursementEntry] = []
        for reimb in reimb_repo.list_all(include_deleted=False):
            if reimb.id is None:
                continue
            if reimb.split_bill_id == split_bill_id or (
                reimb.linked_transaction_id is not None and reimb.linked_transaction_id in old_linked_ids
            ):
                existing_children.append(reimb)

        # Pastikan periode lama & baru masih terbuka
        for old_tx in linked_txs:
            self._assert_date_period_is_open(
                old_tx.transaction_date, "mengubah transaksi Split Bill"
            )
        if to_money_decimal(personal_share) > Decimal("0.00"):
            self._assert_date_period_is_open(
                tx_date, "mengubah porsi pribadi Split Bill"
            )

        # Susun target daftar utang/piutang baru & validasi keamanan cicilan sebelum mutasi apa pun
        desired_debts: list[dict[str, Any]] = []
        if clean_payer_type == "self":
            for share in computed["shares"]:
                participant_name = str(share.get("participant") or "").strip()
                share_total = to_money_number(share.get("total") or 0)
                if not participant_name or participant_name.lower() == "saya":
                    continue
                if to_money_decimal(share_total) <= Decimal("0.00"):
                    continue
                desired_debts.append(
                    {
                        "direction": "receivable",
                        "counterparty": participant_name,
                        "description": f"Split Bill {clean_merchant}"[:200],
                        "amount": share_total,
                        "account_id": resolved_account_id,
                    }
                )
        elif to_money_decimal(personal_share) > Decimal("0.00"):
            desired_debts.append(
                {
                    "direction": "payable",
                    "counterparty": resolved_payer_name,
                    "description": f"Utang Split Bill {clean_merchant}"[:200],
                    "amount": personal_share,
                    "account_id": None,
                }
            )

        available_children = list(existing_children)
        matched_pairs: list[tuple[ReimbursementEntry | None, dict[str, Any]]] = []
        for target in desired_debts:
            t_key = normalize_person_key(target["counterparty"])
            found_idx: int | None = None
            for idx_c, cand in enumerate(available_children):
                if (
                    cand.direction == target["direction"]
                    and normalize_person_key(cand.counterparty) == t_key
                ):
                    found_idx = idx_c
                    break
            matched_child = available_children.pop(found_idx) if found_idx is not None else None
            if matched_child is not None:
                paid_d = to_money_decimal(getattr(matched_child, "paid_amount", 0))
                if paid_d > Decimal("0.00") and to_money_decimal(target["amount"]) < paid_d - Decimal("0.005"):
                    raise ValidationError(
                        f"Nominal baru porsi {target['counterparty']} tidak boleh lebih kecil daripada total yang sudah dibayar."
                    )
            matched_pairs.append((matched_child, target))

        for unmatched in available_children:
            if to_money_decimal(getattr(unmatched, "paid_amount", 0)) > Decimal("0.00"):
                raise ValidationError(
                    f"Batalkan cicilan/pelunasan untuk {unmatched.counterparty} terlebih dahulu "
                    "sebelum menghapus peserta atau mengubah pembayar Split Bill."
                )

        touched_acc_ids: list[int | None] = [existing.account_id, resolved_account_id]
        for tx_obj in linked_txs:
            touched_acc_ids.append(tx_obj.account_id)
        for child in existing_children:
            touched_acc_ids.append(child.account_id)
            touched_acc_ids.append(child.settlement_account_id)
            touched_acc_ids.extend(
                p.account_id for p in getattr(child, "payments", []) if p.account_id is not None
            )

        # 1. Perbarui / buat / hapus transaksi porsi pribadi
        primary_tx_id: int | None = None
        if to_money_decimal(personal_share) > Decimal("0.00"):
            payer_suffix = "" if clean_payer_type == "self" else f" (Bayar: {resolved_payer_name})"
            tx_desc = f"[Split Bill] {clean_merchant}{payer_suffix}"[:200]
            if linked_txs:
                primary_tx = linked_txs[0]
                assert primary_tx.id is not None
                saved_tx = self.transaction_repo.update(
                    Transaction(
                        id=primary_tx.id,
                        transaction_date=tx_date,
                        transaction_type="expense",
                        amount=personal_share,
                        category_id=resolved_cat_id,
                        description=tx_desc,
                        is_reward=False,
                        is_complete=True,
                        account_id=resolved_account_id,
                        idempotency_hash=primary_tx.idempotency_hash,
                        locked_pocket_id=None,
                        split_bill_id=split_bill_id,
                    )
                )
                primary_tx_id = saved_tx.id
                for extra_tx in linked_txs[1:]:
                    if extra_tx.id is not None:
                        self.transaction_repo.soft_delete(extra_tx.id)
            else:
                new_tx = self.transaction_repo.create(
                    Transaction(
                        id=None,
                        transaction_date=tx_date,
                        transaction_type="expense",
                        amount=personal_share,
                        category_id=resolved_cat_id,
                        description=tx_desc,
                        is_reward=False,
                        is_complete=True,
                        account_id=resolved_account_id,
                        split_bill_id=split_bill_id,
                    )
                )
                primary_tx_id = new_tx.id
        else:
            for old_tx in linked_txs:
                if old_tx.id is not None:
                    self.transaction_repo.soft_delete(old_tx.id)
            primary_tx_id = None

        # 2. Perbarui induk Split Bill + items
        updated_sb = sb_repo.update(
            SplitBill(
                id=split_bill_id,
                transaction_date=tx_date,
                merchant=clean_merchant,
                category_id=resolved_cat_id,
                payer_type=clean_payer_type,
                payer_name=resolved_payer_name,
                account_id=resolved_account_id,
                subtotal=computed["subtotal"],
                tax_amount=computed["tax_amount"],
                service_amount=computed["service_amount"],
                fee_amount=computed["fee_amount"],
                discount_amount=computed["discount_amount"],
                grand_total=grand_total,
                personal_share=personal_share,
                distribution_mode=computed["distribution_mode"],
                participants=list(computed["participants"]),
                shares=list(computed["shares"]),
                linked_transaction_id=primary_tx_id,
                destination_account_info=clean_dest_info,
                notes=clean_notes,
                items=normalized_items,
            )
        )

        # 3. Sinkronkan seluruh catatan Talangan / Piutang / Utang anak
        split_count = max(1, len(computed["participants"]))
        active_debts: list[ReimbursementEntry] = []
        for matched_child, target in matched_pairs:
            if matched_child is not None and matched_child.id is not None:
                updated_child = reimb_repo.update(
                    ReimbursementEntry(
                        id=matched_child.id,
                        direction=target["direction"],
                        transaction_date=tx_date,
                        counterparty=target["counterparty"],
                        description=target["description"],
                        category_id=resolved_cat_id,
                        total_amount=target["amount"],
                        personal_share=0,
                        reimbursable_amount=target["amount"],
                        split_count=split_count,
                        account_id=target["account_id"],
                        linked_transaction_id=primary_tx_id,
                        status=matched_child.status,
                        settlement_account_id=matched_child.settlement_account_id,
                        settlement_date=matched_child.settlement_date,
                        settled_at=matched_child.settled_at,
                        paid_amount=matched_child.paid_amount,
                        due_date=clean_due if clean_due is not None else matched_child.due_date,
                        debt_category=matched_child.debt_category or "Split Bill",
                        split_bill_id=split_bill_id,
                    )
                )
                active_debts.append(updated_child)
            else:
                created_child = reimb_repo.create(
                    ReimbursementEntry(
                        id=None,
                        direction=target["direction"],
                        transaction_date=tx_date,
                        counterparty=target["counterparty"],
                        description=target["description"],
                        category_id=resolved_cat_id,
                        total_amount=target["amount"],
                        personal_share=0,
                        reimbursable_amount=target["amount"],
                        split_count=split_count,
                        account_id=target["account_id"],
                        linked_transaction_id=primary_tx_id,
                        status="open",
                        paid_amount=0,
                        due_date=clean_due,
                        debt_category="Split Bill",
                        split_bill_id=split_bill_id,
                    )
                )
                active_debts.append(created_child)

        for unmatched in available_children:
            if unmatched.id is not None:
                reimb_repo.soft_delete(unmatched.id)

        self._recalculate_accounts(*touched_acc_ids)
        return {
            "split_bill": updated_sb,
            "reimbursements": active_debts,
        }

    def delete_split_bill(self, split_bill_id: int) -> bool:
        """Menghapus Split Bill beserta seluruh transaksi porsi pribadi dan utang/piutang tertaut."""
        sb_repo = self._require_split_bill_repo()
        existing = sb_repo.get_by_id(split_bill_id)
        if existing is None:
            return False

        touched_acc_ids: list[int | None] = [existing.account_id]
        linked_tx_ids: list[int] = []
        if existing.linked_transaction_id is not None:
            linked_tx_ids.append(existing.linked_transaction_id)

        # Cari di SEMUA tanggal agar transaksi yang tanggalnya pernah dipindah ke bulan lain tetap terhapus
        all_txs = self.transaction_repo.list_by_date_range(
            date(2000, 1, 1),
            date(2100, 12, 31),
            include_deleted=False,
        )
        for tx in all_txs:
            if tx.id is not None and tx.split_bill_id == split_bill_id and tx.id not in linked_tx_ids:
                linked_tx_ids.append(tx.id)

        for tx_id in linked_tx_ids:
            tx = self.transaction_repo.get_by_id(tx_id)
            if tx is not None:
                self._assert_date_period_is_open(
                    tx.transaction_date, "menghapus transaksi Split Bill"
                )
                touched_acc_ids.append(tx.account_id)

        linked_tx_id_set = set(linked_tx_ids)
        if self.reimbursement_repo is not None:
            for reimb in self.reimbursement_repo.list_all(include_deleted=False):
                if reimb.id is None:
                    continue
                is_child = reimb.split_bill_id == split_bill_id or (
                    reimb.linked_transaction_id is not None
                    and reimb.linked_transaction_id in linked_tx_id_set
                )
                if is_child:
                    touched_acc_ids.append(reimb.account_id)
                    touched_acc_ids.append(reimb.settlement_account_id)
                    touched_acc_ids.extend(
                        p.account_id for p in getattr(reimb, "payments", []) if p.account_id is not None
                    )
                    self.reimbursement_repo.soft_delete(reimb.id)

        for tx_id in linked_tx_ids:
            self.transaction_repo.soft_delete(tx_id)

        deleted = sb_repo.soft_delete(split_bill_id)
        if deleted:
            self._recalculate_accounts(*touched_acc_ids)
        return deleted

    def find_orphan_split_bill_records(
        self,
        *,
        account_id: int | None = None,
    ) -> dict[str, Any]:
        """Mendeteksi catatan Talangan/Piutang atau Split Bill sisa (orphan) dari data produksi lama."""
        if self.reimbursement_repo is None:
            return {
                "orphan_reimbursements": [],
                "orphan_split_bills": [],
                "count": 0,
                "total_amount": 0,
            }

        sb_by_id: dict[int, SplitBill] = {}
        if self.split_bill_repo is not None:
            for sb in self.split_bill_repo.list_all(include_deleted=True):
                if sb.id is not None:
                    sb_by_id[sb.id] = sb

        tx_cache: dict[int, Transaction | None] = {}

        def _tx_is_alive(tx_id: int | None) -> bool:
            if tx_id is None:
                return False
            if tx_id not in tx_cache:
                tx_cache[tx_id] = self.transaction_repo.get_by_id(tx_id, include_deleted=False)
            return tx_cache[tx_id] is not None

        orphan_split_bills: list[SplitBill] = []
        dead_sb_ids: set[int] = set()
        for sb in sb_by_id.values():
            if sb.id is None or sb.deleted_at is not None:
                continue
            if (
                to_money_decimal(sb.personal_share) > Decimal("0.00")
                and sb.linked_transaction_id is not None
                and not _tx_is_alive(sb.linked_transaction_id)
            ):
                dead_sb_ids.add(sb.id)
                if account_id is None or sb.account_id == account_id:
                    orphan_split_bills.append(sb)

        orphan_reimbs: list[ReimbursementEntry] = []
        for r in self.reimbursement_repo.list_all(include_deleted=False):
            if r.id is None:
                continue
            if account_id is not None and r.account_id != account_id:
                continue
            is_orphan = False
            if r.split_bill_id is not None:
                parent_sb = sb_by_id.get(r.split_bill_id)
                if parent_sb is None or parent_sb.deleted_at is not None or r.split_bill_id in dead_sb_ids:
                    is_orphan = True
            elif (
                r.linked_transaction_id is not None
                and to_money_decimal(r.personal_share) > Decimal("0.00")
                and not _tx_is_alive(r.linked_transaction_id)
            ):
                is_orphan = True
            if is_orphan:
                orphan_reimbs.append(r)

        total_d = sum(
            (to_money_decimal(r.reimbursable_amount) for r in orphan_reimbs),
            Decimal("0.00"),
        )
        return {
            "orphan_reimbursements": orphan_reimbs,
            "orphan_split_bills": orphan_split_bills,
            "count": len(orphan_reimbs),
            "total_amount": to_money_number(total_d),
        }

    def cleanup_orphan_split_bill_records(
        self,
        *,
        reimbursement_ids: list[int] | None = None,
        account_id: int | None = None,
    ) -> dict[str, Any]:
        """Membersihkan catatan Talangan/Piutang & Split Bill sisa (orphan) secara aman tanpa mengganggu rekening lain."""
        detected = self.find_orphan_split_bill_records(account_id=account_id)
        target_id_set = set(reimbursement_ids) if reimbursement_ids is not None else None

        touched_acc_ids: list[int | None] = []
        deleted_reimb_ids: list[int] = []
        deleted_sb_ids: list[int] = []
        cleaned_total_d = Decimal("0.00")

        if self.reimbursement_repo is not None:
            for r in detected["orphan_reimbursements"]:
                if r.id is None:
                    continue
                if target_id_set is not None and r.id not in target_id_set:
                    continue
                touched_acc_ids.append(r.account_id)
                touched_acc_ids.append(r.settlement_account_id)
                touched_acc_ids.extend(
                    p.account_id for p in getattr(r, "payments", []) if p.account_id is not None
                )
                if self.reimbursement_repo.soft_delete(r.id):
                    deleted_reimb_ids.append(r.id)
                    cleaned_total_d += to_money_decimal(r.reimbursable_amount)

        if self.split_bill_repo is not None and self.reimbursement_repo is not None:
            remaining_active_reimbs = self.reimbursement_repo.list_all(include_deleted=False)
            active_sb_with_children = {
                r.split_bill_id for r in remaining_active_reimbs if r.split_bill_id is not None
            }
            for sb in detected["orphan_split_bills"]:
                if sb.id is None:
                    continue
                if target_id_set is not None and sb.id in active_sb_with_children:
                    continue
                if sb.id not in active_sb_with_children:
                    touched_acc_ids.append(sb.account_id)
                    if self.split_bill_repo.soft_delete(sb.id):
                        deleted_sb_ids.append(sb.id)

        self._recalculate_accounts(*touched_acc_ids)
        unique_acc_ids = sorted({int(aid) for aid in touched_acc_ids if aid is not None})
        updated_accounts = []
        if self.account_repo is not None:
            for aid in unique_acc_ids:
                acc = self.account_repo.get_by_id(aid)
                if acc is not None:
                    updated_accounts.append(acc)

        cleaned_total_num = to_money_number(cleaned_total_d)
        return {
            "cleaned_ids": deleted_reimb_ids,
            "deleted_reimbursement_ids": deleted_reimb_ids,
            "deleted_split_bill_ids": deleted_sb_ids,
            "cleaned_count": len(deleted_reimb_ids) if deleted_reimb_ids else len(deleted_sb_ids),
            "cleaned_total": cleaned_total_num,
            "cleaned_total_formatted": format_rupiah(cleaned_total_num),
            "touched_account_ids": unique_acc_ids,
            "updated_accounts": updated_accounts,
        }
