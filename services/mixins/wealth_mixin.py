"""Mixin mode kekayaan: aset, utang, kategori custom, snapshot net worth, checkup, dan target finansial."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from models.domain import (
    FinancialGoal,
    FinancialGoalContribution,
    MoneyAmount,
    NetWorthSnapshot,
    WealthAsset,
    WealthAssetMovement,
    WealthCustomCategory,
    WealthLiability,
    WealthLiabilityPayment,
)
from models.validators import (
    ValidationError,
    validate_date_value,
    validate_description,
    validate_financial_goal_input,
    validate_net_worth_snapshot_input,
    validate_rupiah_amount,
    validate_wealth_asset_input,
    validate_wealth_custom_category_input,
    validate_wealth_liability_input,
)
from repositories.interfaces import WealthRepository
from services.mixins._shared import _KEEP_EXISTING
from services.wealth_engine import (
    compute_asset_composition,
    compute_cash_flow_report,
    compute_net_worth_breakdown,
    compute_snapshot_growth_series,
    evaluate_financial_checkup,
    evaluate_financial_goals,
)
from utils.date_utils import get_today_wib
from utils.formatting import (
    format_month_year,
    format_rupiah,
    format_signed_rupiah,
    parse_nominal_decimal,
    sum_money,
    to_money_decimal,
    to_money_number,
)


class WealthMixin:
    """Mode kekayaan (aset, utang, kategori custom, snapshot, checkup) dan target finansial."""

    # ------------------------------------------------------------------
    # Mode Kekayaan: Aset, Utang, Kategori Custom, Snapshot & Financial Checkup
    # ------------------------------------------------------------------
    def _require_wealth_repo(self) -> WealthRepository:
        if self.wealth_repo is None:
            raise RuntimeError("Repository Kekayaan belum dikonfigurasi pada BudgetControlService.")
        return self.wealth_repo

    def list_wealth_custom_categories(
        self, *, entity_type: str | None = None
    ) -> list[WealthCustomCategory]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_custom_categories(entity_type=entity_type)

    def create_wealth_custom_category(
        self,
        *,
        entity_type: str,
        name: str,
        parent_group: str = "",
    ) -> WealthCustomCategory:
        wealth_repo = self._require_wealth_repo()
        validated = validate_wealth_custom_category_input(
            entity_type=entity_type,
            name=name,
            parent_group=parent_group,
        )
        existing = wealth_repo.list_custom_categories(entity_type=validated["entity_type"])
        if any(c.name.strip().lower() == validated["name"].lower() for c in existing):
            raise ValidationError(
                f"Kategori custom '{validated['name']}' sudah ada untuk tipe ini."
            )
        return wealth_repo.create_custom_category(
            WealthCustomCategory(
                id=None,
                entity_type=validated["entity_type"],
                name=validated["name"],
                parent_group=validated["parent_group"],
                is_active=True,
            )
        )

    def update_wealth_custom_category(
        self,
        category_id: int,
        *,
        name: str,
        parent_group: str = "",
        entity_type: str | None = None,
    ) -> WealthCustomCategory:
        wealth_repo = self._require_wealth_repo()
        all_cats = wealth_repo.list_custom_categories()
        existing = next((c for c in all_cats if c.id == category_id), None)
        if existing is None:
            raise LookupError("Kategori custom Mode Kekayaan tidak ditemukan.")
        resolved_type = entity_type or existing.entity_type
        validated = validate_wealth_custom_category_input(
            entity_type=resolved_type,
            name=name,
            parent_group=parent_group,
        )
        if any(
            c.id != category_id
            and c.entity_type == validated["entity_type"]
            and c.name.strip().lower() == validated["name"].lower()
            for c in all_cats
        ):
            raise ValidationError(
                f"Kategori custom '{validated['name']}' sudah dipakai kategori lain."
            )
        return wealth_repo.update_custom_category(
            category_id,
            name=validated["name"],
            parent_group=validated["parent_group"],
        )

    def delete_wealth_custom_category(self, category_id: int) -> bool:
        return self._require_wealth_repo().delete_custom_category(category_id)

    def list_wealth_assets(self, *, asset_group: str | None = None) -> list[WealthAsset]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_assets(asset_group=asset_group)

    def create_wealth_asset(
        self,
        *,
        asset_group: str,
        category: str,
        name: str,
        current_value: MoneyAmount,
        acquisition_value: MoneyAmount = 0,
        updated_date: date | str | None = None,
        notes: str = "",
    ) -> WealthAsset:
        wealth_repo = self._require_wealth_repo()
        validated = validate_wealth_asset_input(
            asset_group=asset_group,
            category=category,
            name=name,
            current_value=current_value,
            acquisition_value=acquisition_value,
            updated_date=updated_date,
            notes=notes,
        )
        return wealth_repo.create_asset(WealthAsset(id=None, **validated))

    def update_wealth_asset(
        self,
        asset_id: int,
        *,
        asset_group: str,
        category: str,
        name: str,
        current_value: MoneyAmount,
        acquisition_value: MoneyAmount = 0,
        updated_date: date | str | None = None,
        notes: str = "",
    ) -> WealthAsset:
        wealth_repo = self._require_wealth_repo()
        validated = validate_wealth_asset_input(
            asset_group=asset_group,
            category=category,
            name=name,
            current_value=current_value,
            acquisition_value=acquisition_value,
            updated_date=updated_date,
            notes=notes,
        )
        return wealth_repo.update_asset(WealthAsset(id=asset_id, **validated))

    def delete_wealth_asset(self, asset_id: int) -> bool:
        wealth_repo = self._require_wealth_repo()
        movements = wealth_repo.list_asset_movements(asset_id=asset_id)
        touched_accounts = [m.account_id for m in movements if m.account_id is not None]
        deleted = wealth_repo.delete_asset(asset_id)
        if deleted and touched_accounts:
            self._recalculate_accounts(*touched_accounts)
        return deleted

    def list_wealth_asset_movements(
        self, *, asset_id: int | None = None
    ) -> list[WealthAssetMovement]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_asset_movements(asset_id=asset_id)

    def delete_wealth_asset_movement(self, movement_id: int) -> WealthAssetMovement:
        """Menghapus satu riwayat mutasi aset (topup/tarik/revaluasi) beserta rollback nilai aset & dompet."""
        wealth_repo = self._require_wealth_repo()
        mv = wealth_repo.delete_asset_movement(movement_id)
        if mv is None:
            raise LookupError("Riwayat mutasi aset tidak ditemukan.")
        asset = wealth_repo.get_asset(mv.asset_id)
        if asset is not None:
            delta_d = to_money_decimal(mv.delta_value)
            next_val_d = max(Decimal("0.00"), to_money_decimal(asset.current_value) - delta_d)
            next_acq_d = to_money_decimal(asset.acquisition_value)
            if mv.movement_type == "topup":
                next_acq_d = max(Decimal("0.00"), next_acq_d - max(Decimal("0.00"), delta_d))
            wealth_repo.update_asset(
                WealthAsset(
                    id=asset.id,
                    asset_group=asset.asset_group,
                    category=asset.category,
                    name=asset.name,
                    current_value=to_money_number(next_val_d),
                    acquisition_value=to_money_number(next_acq_d),
                    updated_date=get_today_wib(),
                    notes=asset.notes,
                )
            )
        if mv.account_id is not None:
            self._recalculate_accounts(mv.account_id)
        return mv

    def topup_wealth_asset(
        self,
        asset_id: int,
        *,
        amount: MoneyAmount,
        movement_date: date | str | None = None,
        account_id: int | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        """Menambah dana/top-up ke item aset (opsional memotong saldo dompet sumber)."""
        wealth_repo = self._require_wealth_repo()
        existing = wealth_repo.get_asset(asset_id)
        if existing is None:
            raise LookupError("Aset tidak ditemukan.")
        clean_amt = validate_rupiah_amount(amount, "Nominal top up aset", allow_zero=False)
        clean_dt = (
            validate_date_value(movement_date, "Tanggal top up aset")
            if movement_date is not None and str(movement_date).strip()
            else get_today_wib()
        )
        clean_notes = validate_description(notes)

        clean_acc_id: int | None = None
        if account_id is not None:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(account_id)
            if acc is None or not acc.is_active:
                raise ValidationError("Dompet sumber dana top-up tidak ditemukan atau tidak aktif.")
            clean_acc_id = account_id

        prev_val = to_money_number(existing.current_value)
        amt_d = to_money_decimal(clean_amt)
        new_val = to_money_number(to_money_decimal(prev_val) + amt_d)
        new_acq = to_money_number(to_money_decimal(existing.acquisition_value) + amt_d)

        updated_asset = wealth_repo.update_asset(
            WealthAsset(
                id=asset_id,
                asset_group=existing.asset_group,
                category=existing.category,
                name=existing.name,
                current_value=new_val,
                acquisition_value=new_acq,
                updated_date=clean_dt,
                notes=existing.notes,
            )
        )
        movement = wealth_repo.record_asset_movement(
            WealthAssetMovement(
                id=None,
                asset_id=asset_id,
                movement_type="topup",
                amount=clean_amt,
                previous_value=prev_val,
                new_value=new_val,
                delta_value=clean_amt,
                account_id=clean_acc_id,
                movement_date=clean_dt,
                notes=clean_notes or f"Top up {existing.name}",
            )
        )
        self._recalculate_accounts(clean_acc_id)
        return {"asset": updated_asset, "movement": movement}

    def withdraw_wealth_asset(
        self,
        asset_id: int,
        *,
        amount: MoneyAmount,
        movement_date: date | str | None = None,
        account_id: int | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        """Menarik sebagian atau seluruh nilai aset (opsional masuk ke saldo dompet tujuan)."""
        wealth_repo = self._require_wealth_repo()
        existing = wealth_repo.get_asset(asset_id)
        if existing is None:
            raise LookupError("Aset tidak ditemukan.")
        clean_amt = validate_rupiah_amount(amount, "Nominal penarikan aset", allow_zero=False)
        amt_d = to_money_decimal(clean_amt)
        prev_d = to_money_decimal(existing.current_value)
        if amt_d > prev_d:
            raise ValidationError("Nominal penarikan melebihi nilai aset saat ini.")

        clean_dt = (
            validate_date_value(movement_date, "Tanggal penarikan aset")
            if movement_date is not None and str(movement_date).strip()
            else get_today_wib()
        )
        clean_notes = validate_description(notes)

        clean_acc_id: int | None = None
        if account_id is not None:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(account_id)
            if acc is None or not acc.is_active:
                raise ValidationError("Dompet tujuan pencairan aset tidak ditemukan atau tidak aktif.")
            clean_acc_id = account_id

        prev_val = to_money_number(prev_d)
        new_val_d = max(Decimal("0.00"), prev_d - amt_d)
        new_val = to_money_number(new_val_d)
        acq_d = to_money_decimal(existing.acquisition_value)
        new_acq = to_money_number(max(Decimal("0.00"), acq_d - amt_d))

        updated_asset = wealth_repo.update_asset(
            WealthAsset(
                id=asset_id,
                asset_group=existing.asset_group,
                category=existing.category,
                name=existing.name,
                current_value=new_val,
                acquisition_value=new_acq,
                updated_date=clean_dt,
                notes=existing.notes,
            )
        )
        movement = wealth_repo.record_asset_movement(
            WealthAssetMovement(
                id=None,
                asset_id=asset_id,
                movement_type="withdraw",
                amount=clean_amt,
                previous_value=prev_val,
                new_value=new_val,
                delta_value=to_money_number(-amt_d),
                account_id=clean_acc_id,
                movement_date=clean_dt,
                notes=clean_notes or f"Tarik dana dari {existing.name}",
            )
        )
        self._recalculate_accounts(clean_acc_id)
        return {"asset": updated_asset, "movement": movement}

    def revalue_wealth_asset(
        self,
        asset_id: int,
        *,
        new_value: MoneyAmount,
        movement_date: date | str | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        """Memperbarui nilai pasar aset tanpa mengubah modal perolehan sehingga selisih untung/rugi tercatat."""
        wealth_repo = self._require_wealth_repo()
        existing = wealth_repo.get_asset(asset_id)
        if existing is None:
            raise LookupError("Aset tidak ditemukan.")
        clean_new = validate_rupiah_amount(new_value, "Nilai pasar terbaru", allow_zero=True)
        clean_dt = (
            validate_date_value(movement_date, "Tanggal update nilai pasar")
            if movement_date is not None and str(movement_date).strip()
            else get_today_wib()
        )
        clean_notes = validate_description(notes)

        prev_d = to_money_decimal(existing.current_value)
        new_d = to_money_decimal(clean_new)
        delta_d = new_d - prev_d

        updated_asset = wealth_repo.update_asset(
            WealthAsset(
                id=asset_id,
                asset_group=existing.asset_group,
                category=existing.category,
                name=existing.name,
                current_value=clean_new,
                acquisition_value=existing.acquisition_value,
                updated_date=clean_dt,
                notes=existing.notes,
            )
        )
        movement = wealth_repo.record_asset_movement(
            WealthAssetMovement(
                id=None,
                asset_id=asset_id,
                movement_type="revalue",
                amount=to_money_number(abs(delta_d)),
                previous_value=to_money_number(prev_d),
                new_value=clean_new,
                delta_value=to_money_number(delta_d),
                account_id=None,
                movement_date=clean_dt,
                notes=clean_notes or "Update nilai pasar terkini",
            )
        )
        return {"asset": updated_asset, "movement": movement}

    def list_wealth_liabilities(self, *, liability_group: str | None = None) -> list[WealthLiability]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_liabilities(liability_group=liability_group)

    def create_wealth_liability(
        self,
        *,
        liability_group: str,
        category: str,
        name: str,
        remaining_amount: MoneyAmount,
        monthly_installment: MoneyAmount = 0,
        due_date: date | str | None = None,
        notes: str = "",
    ) -> WealthLiability:
        wealth_repo = self._require_wealth_repo()
        validated = validate_wealth_liability_input(
            liability_group=liability_group,
            category=category,
            name=name,
            remaining_amount=remaining_amount,
            monthly_installment=monthly_installment,
            due_date=due_date,
            notes=notes,
        )
        return wealth_repo.create_liability(WealthLiability(id=None, **validated))

    def update_wealth_liability(
        self,
        liability_id: int,
        *,
        liability_group: str,
        category: str,
        name: str,
        remaining_amount: MoneyAmount,
        monthly_installment: MoneyAmount = 0,
        due_date: date | str | None = None,
        notes: str = "",
    ) -> WealthLiability:
        wealth_repo = self._require_wealth_repo()
        validated = validate_wealth_liability_input(
            liability_group=liability_group,
            category=category,
            name=name,
            remaining_amount=remaining_amount,
            monthly_installment=monthly_installment,
            due_date=due_date,
            notes=notes,
        )
        return wealth_repo.update_liability(WealthLiability(id=liability_id, **validated))

    def delete_wealth_liability(self, liability_id: int) -> bool:
        wealth_repo = self._require_wealth_repo()
        payments = wealth_repo.list_liability_payments(liability_id=liability_id)
        touched_accounts = [p.account_id for p in payments if p.account_id is not None]
        deleted = wealth_repo.delete_liability(liability_id)
        if deleted and touched_accounts:
            self._recalculate_accounts(*touched_accounts)
        return deleted

    def list_wealth_liability_payments(
        self, *, liability_id: int | None = None
    ) -> list[WealthLiabilityPayment]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_liability_payments(liability_id=liability_id)

    def pay_wealth_liability(
        self,
        liability_id: int,
        *,
        amount: MoneyAmount,
        payment_date: date | str | None = None,
        account_id: int | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        """Membayar atau mencicil utang manual kekayaan (opsional memotong dompet) tanpa membuat transaksi pengeluaran harian."""
        wealth_repo = self._require_wealth_repo()
        existing = wealth_repo.get_liability(liability_id)
        if existing is None:
            raise LookupError("Utang manual tidak ditemukan.")
        clean_amt = validate_rupiah_amount(
            amount, "Nominal pembayaran utang", allow_zero=False
        )
        rem_d = to_money_decimal(existing.remaining_amount)
        pay_d = to_money_decimal(clean_amt)
        if pay_d > rem_d:
            raise ValidationError(
                f"Nominal pembayaran ({format_rupiah(clean_amt)}) melebihi sisa utang ({format_rupiah(existing.remaining_amount)})."
            )
        clean_dt = (
            validate_date_value(payment_date, "Tanggal pembayaran utang")
            if payment_date is not None and str(payment_date).strip()
            else get_today_wib()
        )
        clean_notes = validate_description(notes)

        clean_acc_id: int | None = None
        if account_id is not None:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(account_id)
            if acc is None or not acc.is_active:
                raise ValidationError("Dompet sumber pembayaran utang tidak ditemukan atau tidak aktif.")
            clean_acc_id = account_id

        new_remaining = to_money_number(max(Decimal("0.00"), rem_d - pay_d))
        updated_liability = wealth_repo.update_liability(
            WealthLiability(
                id=existing.id,
                liability_group=existing.liability_group,
                category=existing.category,
                name=existing.name,
                remaining_amount=new_remaining,
                monthly_installment=existing.monthly_installment,
                due_date=existing.due_date,
                notes=existing.notes,
            )
        )
        payment = wealth_repo.add_liability_payment(
            WealthLiabilityPayment(
                id=None,
                liability_id=liability_id,
                amount=clean_amt,
                account_id=clean_acc_id,
                payment_date=clean_dt,
                notes=clean_notes or f"Bayar utang {existing.name}",
            )
        )
        if clean_acc_id is not None:
            self._recalculate_accounts(clean_acc_id)
        return {"liability": updated_liability, "payment": payment}

    def delete_wealth_liability_payment(self, payment_id: int) -> WealthLiabilityPayment:
        """Menghapus riwayat pembayaran utang manual serta mengembalikan sisa utang dan saldo dompet."""
        wealth_repo = self._require_wealth_repo()
        payment = wealth_repo.delete_liability_payment(payment_id)
        if payment is None:
            raise LookupError("Riwayat pembayaran utang tidak ditemukan.")
        existing = wealth_repo.get_liability(payment.liability_id)
        if existing is not None:
            restored_remaining = to_money_number(
                to_money_decimal(existing.remaining_amount) + to_money_decimal(payment.amount)
            )
            wealth_repo.update_liability(
                WealthLiability(
                    id=existing.id,
                    liability_group=existing.liability_group,
                    category=existing.category,
                    name=existing.name,
                    remaining_amount=restored_remaining,
                    monthly_installment=existing.monthly_installment,
                    due_date=existing.due_date,
                    notes=existing.notes,
                )
            )
        if payment.account_id is not None:
            self._recalculate_accounts(payment.account_id)
        return payment

    def list_net_worth_snapshots(self) -> list[NetWorthSnapshot]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_snapshots()

    def save_net_worth_snapshot(
        self,
        *,
        year: int,
        month: int,
        snapshot_date: date | str,
        cash_assets: MoneyAmount,
        investment_assets: MoneyAmount,
        fixed_assets: MoneyAmount,
        short_term_liabilities: MoneyAmount,
        long_term_liabilities: MoneyAmount,
        notes: str = "",
    ) -> NetWorthSnapshot:
        wealth_repo = self._require_wealth_repo()
        validated = validate_net_worth_snapshot_input(
            year=year,
            month=month,
            snapshot_date=snapshot_date,
            cash_assets=cash_assets,
            investment_assets=investment_assets,
            fixed_assets=fixed_assets,
            short_term_liabilities=short_term_liabilities,
            long_term_liabilities=long_term_liabilities,
            notes=notes,
        )
        return wealth_repo.upsert_snapshot(NetWorthSnapshot(id=None, **validated))

    def capture_net_worth_snapshot(
        self,
        year: int,
        month: int,
        *,
        snapshot_date: date | None = None,
        notes: str = "",
    ) -> NetWorthSnapshot:
        """Menangkap kondisi Net Worth terbaru (Dompet + Aset + Piutang - Utang) sebagai snapshot bulanan."""
        ledger = self.get_ledger_summary()
        reimbs = self.list_reimbursements()
        assets = self.list_wealth_assets()
        liabilities = self.list_wealth_liabilities()
        integ = self.get_wealth_integration_settings()
        nw = compute_net_worth_breakdown(
            wallet_cash_balance=ledger.total_net_worth,
            reimbursements=reimbs,
            assets=assets,
            liabilities=liabilities,
            include_receivables=integ["include_receivables"],
            include_payables=integ["include_payables"],
            person_profiles=self.list_person_profiles(),
        )
        snap_dt = snapshot_date or get_today_wib()
        return self.save_net_worth_snapshot(
            year=year,
            month=month,
            snapshot_date=snap_dt,
            cash_assets=nw["cash_assets"],
            investment_assets=nw["investment_assets"],
            fixed_assets=nw["fixed_assets"],
            short_term_liabilities=nw["short_term_liabilities"],
            long_term_liabilities=nw["long_term_liabilities"],
            notes=notes or f"Snapshot otomatis {format_month_year(year, month)}",
        )

    def delete_net_worth_snapshot(self, year: int, month: int) -> bool:
        return self._require_wealth_repo().delete_snapshot(year, month)

    # ------------------------------------------------------------------
    # Target Finansial (Financial Goals)
    # ------------------------------------------------------------------
    def _validate_goal_links(
        self,
        *,
        linked_account_id: int | None,
        linked_pocket_id: int | None,
        linked_asset_id: int | None,
    ) -> None:
        if linked_account_id is not None:
            if self.account_repo is None or self.account_repo.get_by_id(linked_account_id) is None:
                raise ValidationError("Akun dompet tertaut untuk Target Finansial tidak ditemukan.")
        if linked_pocket_id is not None:
            if self.locked_pocket_repo is None or self.locked_pocket_repo.get_by_id(linked_pocket_id) is None:
                raise ValidationError("Pos Terkunci tertaut untuk Target Finansial tidak ditemukan.")
        if linked_asset_id is not None:
            if self.wealth_repo is None or self.wealth_repo.get_asset(linked_asset_id) is None:
                raise ValidationError("Aset tertaut untuk Target Finansial tidak ditemukan.")

    def list_financial_goals(self) -> list[FinancialGoal]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_goals()

    def get_financial_goal(self, goal_id: int) -> FinancialGoal | None:
        if self.wealth_repo is None:
            return None
        return self.wealth_repo.get_goal(goal_id)

    def create_financial_goal(
        self,
        *,
        name: str,
        category: str = "Tabungan Khusus",
        target_amount: MoneyAmount,
        current_amount: MoneyAmount = 0,
        monthly_contribution: MoneyAmount = 0,
        target_date: date | str | None = None,
        notes: str = "",
        linked_account_id: int | None = None,
        linked_pocket_id: int | None = None,
        linked_asset_id: int | None = None,
    ) -> FinancialGoal:
        wealth_repo = self._require_wealth_repo()
        validated = validate_financial_goal_input(
            name=name,
            category=category,
            target_amount=target_amount,
            current_amount=current_amount,
            monthly_contribution=monthly_contribution,
            target_date=target_date,
            notes=notes,
            linked_account_id=linked_account_id,
            linked_pocket_id=linked_pocket_id,
            linked_asset_id=linked_asset_id,
        )
        self._validate_goal_links(
            linked_account_id=validated["linked_account_id"],
            linked_pocket_id=validated["linked_pocket_id"],
            linked_asset_id=validated["linked_asset_id"],
        )
        return wealth_repo.create_goal(FinancialGoal(id=None, **validated))

    def update_financial_goal(
        self,
        goal_id: int,
        *,
        name: str,
        category: str = "Tabungan Khusus",
        target_amount: MoneyAmount,
        current_amount: MoneyAmount = 0,
        monthly_contribution: MoneyAmount = 0,
        target_date: date | str | None = None,
        notes: str = "",
        linked_account_id: int | None = _KEEP_EXISTING,
        linked_pocket_id: int | None = _KEEP_EXISTING,
        linked_asset_id: int | None = _KEEP_EXISTING,
    ) -> FinancialGoal:
        wealth_repo = self._require_wealth_repo()
        existing = wealth_repo.get_goal(goal_id)
        if existing is None:
            raise LookupError("Target Finansial tidak ditemukan.")
        resolved_acc = existing.linked_account_id if linked_account_id is _KEEP_EXISTING else linked_account_id
        resolved_pocket = existing.linked_pocket_id if linked_pocket_id is _KEEP_EXISTING else linked_pocket_id
        resolved_asset = existing.linked_asset_id if linked_asset_id is _KEEP_EXISTING else linked_asset_id
        validated = validate_financial_goal_input(
            name=name,
            category=category,
            target_amount=target_amount,
            current_amount=current_amount,
            monthly_contribution=monthly_contribution,
            target_date=target_date,
            notes=notes,
            linked_account_id=resolved_acc,
            linked_pocket_id=resolved_pocket,
            linked_asset_id=resolved_asset,
        )
        self._validate_goal_links(
            linked_account_id=validated["linked_account_id"],
            linked_pocket_id=validated["linked_pocket_id"],
            linked_asset_id=validated["linked_asset_id"],
        )
        return wealth_repo.update_goal(FinancialGoal(id=goal_id, **validated))

    def delete_financial_goal(self, goal_id: int) -> bool:
        wealth_repo = self._require_wealth_repo()
        contribs = wealth_repo.list_goal_contributions(goal_id=goal_id)
        touched_accounts = [c.account_id for c in contribs if c.account_id is not None]
        deleted = wealth_repo.delete_goal(goal_id)
        if deleted and touched_accounts:
            self._recalculate_accounts(*touched_accounts)
        return deleted

    def list_goal_contributions(
        self, *, goal_id: int | None = None
    ) -> list[FinancialGoalContribution]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_goal_contributions(goal_id=goal_id)

    def contribute_financial_goal(
        self,
        goal_id: int,
        *,
        amount: MoneyAmount,
        contribution_date: date | str | None = None,
        account_id: int | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        """Menambahkan dana langsung ke Target Finansial (opsional memotong dompet sumber)."""
        wealth_repo = self._require_wealth_repo()
        existing = wealth_repo.get_goal(goal_id)
        if existing is None:
            raise LookupError("Target Finansial tidak ditemukan.")
        clean_amt = validate_rupiah_amount(amount, "Nominal tambah dana target", allow_zero=False)
        clean_dt = (
            validate_date_value(contribution_date, "Tanggal setoran target")
            if contribution_date is not None and str(contribution_date).strip()
            else get_today_wib()
        )
        clean_notes = validate_description(notes)

        clean_acc_id: int | None = None
        if account_id is not None:
            if existing.linked_account_id is not None and account_id == existing.linked_account_id:
                raise ValidationError(
                    "Target ini sudah terhubung langsung ke dompet tersebut. Pilih dompet sumber lain atau transfer ke dompet tujuan."
                )
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(account_id)
            if acc is None or not acc.is_active:
                raise ValidationError("Dompet sumber dana setoran tidak ditemukan atau tidak aktif.")
            clean_acc_id = account_id

        contribution = wealth_repo.add_goal_contribution(
            FinancialGoalContribution(
                id=None,
                goal_id=goal_id,
                amount=clean_amt,
                account_id=clean_acc_id,
                contribution_date=clean_dt,
                notes=clean_notes or f"Setoran ke {existing.name}",
            )
        )
        self._recalculate_accounts(clean_acc_id)
        updated_goal = wealth_repo.get_goal(goal_id)
        return {"goal": updated_goal, "contribution": contribution}

    def delete_goal_contribution(self, contribution_id: int) -> FinancialGoalContribution:
        """Menghapus riwayat setoran target finansial beserta rollback saldo target dan dompet."""
        wealth_repo = self._require_wealth_repo()
        contrib = wealth_repo.delete_goal_contribution(contribution_id)
        if contrib is None:
            raise LookupError("Riwayat setoran target tidak ditemukan.")
        if contrib.account_id is not None:
            self._recalculate_accounts(contrib.account_id)
        return contrib

    def get_checkup_assumptions(self) -> dict[str, MoneyAmount | None]:
        """Membaca override asumsi Financial Checkup (Dana Darurat, Pendapatan, Tabungan/Investasi, Biaya Hidup)."""
        smap = self._get_settings_map()

        def _parse_opt(key: str) -> MoneyAmount | None:
            raw = smap.get(key, "").strip()
            if not raw:
                return None
            try:
                dec = parse_nominal_decimal(
                    raw,
                    allow_zero=True,
                    allow_negative=False,
                    round_extra_decimals=True,
                )
                return to_money_number(dec)
            except ValueError:
                return None

        return {
            "emergency_fund_override": _parse_opt("checkup_emergency_fund_override"),
            "monthly_income_override": _parse_opt("checkup_monthly_income_override"),
            "monthly_saving_override": _parse_opt("checkup_monthly_saving_override"),
            "monthly_expense_override": _parse_opt("checkup_monthly_expense_override"),
        }

    def save_checkup_assumptions(
        self,
        *,
        emergency_fund_override: MoneyAmount | None = None,
        monthly_income_override: MoneyAmount | None = None,
        monthly_saving_override: MoneyAmount | None = None,
        monthly_expense_override: MoneyAmount | None = None,
    ) -> dict[str, MoneyAmount | None]:
        """Menyimpan atau mengosongkan (None -> otomatis) override asumsi Financial Checkup."""
        fields = (
            ("checkup_emergency_fund_override", emergency_fund_override, "Override Dana Darurat untuk Financial Checkup."),
            ("checkup_monthly_income_override", monthly_income_override, "Override Pendapatan Bulanan untuk Financial Checkup."),
            ("checkup_monthly_saving_override", monthly_saving_override, "Override Setoran Investasi & Tabungan Bulanan."),
            ("checkup_monthly_expense_override", monthly_expense_override, "Override Biaya Hidup Bulanan untuk Financial Checkup."),
        )
        for key, raw_val, desc in fields:
            if raw_val is None:
                self.settings_repo.upsert(key, "", description=desc)
            else:
                clean = validate_rupiah_amount(raw_val, key, allow_zero=True)
                self.settings_repo.upsert(key, str(clean), description=desc)
        return self.get_checkup_assumptions()

    def get_wealth_overview(
        self,
        year: int,
        month: int,
        as_of_date: date | None = None,
    ) -> dict[str, Any]:
        """Menghitung seluruh data Mode Kekayaan: Net Worth, Komposisi Aset, Arus Kas, Progress Bulanan, Target Finansial, dan 6 Rasio Checkup."""
        ref_date = as_of_date or get_today_wib()
        ledger = self.get_ledger_summary()
        reimbs = self.list_reimbursements()
        assets = self.list_wealth_assets()
        liabilities = self.list_wealth_liabilities()
        snapshots = self.list_net_worth_snapshots()
        goals = self.list_financial_goals()
        custom_categories = self.list_wealth_custom_categories()
        asset_movements = self.list_wealth_asset_movements()
        goal_contributions = self.list_goal_contributions()
        liability_payments = self.list_wealth_liability_payments()
        locked_pockets = self.list_locked_pockets(active_only=True)
        integ = self.get_wealth_integration_settings()

        person_profiles = self.list_person_profiles()
        nw = compute_net_worth_breakdown(
            wallet_cash_balance=ledger.total_net_worth,
            reimbursements=reimbs,
            assets=assets,
            liabilities=liabilities,
            include_receivables=integ["include_receivables"],
            include_payables=integ["include_payables"],
            person_profiles=person_profiles,
        )
        asset_composition = compute_asset_composition(
            cash_assets=nw["cash_assets"],
            investment_assets=nw["investment_assets"],
            fixed_assets=nw["fixed_assets"],
            total_liabilities=nw["total_liabilities"],
        )
        growth_series = compute_snapshot_growth_series(snapshots)

        # Data arus kas bulan aktif untuk Laporan Arus Kas & 6 Rasio Financial Checkup
        saved_period = self.get_budget_period(year, month)
        period_exists = saved_period is not None
        dash_snap = self.get_dashboard_snapshot(year, month, as_of_date=ref_date)
        ms = dash_snap.monthly_summary

        # Hitung transfer menuju akun bertipe 'savings', top-up aset investasi, dan setoran target
        # pada periode aktif (hindari hitung ganda bila setoran/top-up berasal dari akun 'savings').
        period_start, period_end = self.get_period_date_range(year, month)
        savings_acc_ids = {a.id for a in ledger.accounts if a.account_type == "savings" and a.id is not None}
        month_transfers = self.list_transfers(start_date=period_start, end_date=period_end)
        transfer_to_savings_d = sum(
            (
                to_money_decimal(tr.amount)
                for tr in month_transfers
                if tr.to_account_id in savings_acc_ids
                and tr.from_account_id not in savings_acc_ids
            ),
            Decimal("0.00"),
        )
        investment_asset_ids = {
            int(a.id)
            for a in assets
            if a.id is not None and a.asset_group == "investment"
        }
        funded_from_savings_d = Decimal("0.00")
        funded_external_d = Decimal("0.00")
        for mv in asset_movements:
            if mv.movement_type != "topup" or mv.asset_id not in investment_asset_ids:
                continue
            mv_dt = mv.movement_date
            if mv_dt is None or not (period_start <= mv_dt <= period_end):
                continue
            amt_d = to_money_decimal(mv.amount)
            if mv.account_id in savings_acc_ids:
                funded_from_savings_d += amt_d
            else:
                funded_external_d += amt_d
        for gc in goal_contributions:
            gc_dt = gc.contribution_date
            if gc_dt is None or not (period_start <= gc_dt <= period_end):
                continue
            amt_d = to_money_decimal(gc.amount)
            if gc.account_id in savings_acc_ids:
                funded_from_savings_d += amt_d
            else:
                funded_external_d += amt_d
        saving_transfers = to_money_number(
            funded_external_d + max(transfer_to_savings_d, funded_from_savings_d)
        )

        # Basis pengeluaran bulanan untuk dana darurat: bila bulan sedang berjalan dan budget sudah diatur,
        # pakai max(actual_outflow, monthly_budget) agar awal bulan tidak membuat rasio dana darurat tampak semu tinggi.
        outflow_d = to_money_decimal(ms.total_cash_outflow)
        monthly_bgt_d = to_money_decimal(ms.monthly_budget)
        if ms.period_status == "current" and period_exists:
            expense_basis = to_money_number(max(outflow_d, monthly_bgt_d))
        elif outflow_d > Decimal("0.00"):
            expense_basis = to_money_number(outflow_d)
        elif period_exists:
            expense_basis = to_money_number(monthly_bgt_d)
        else:
            expense_basis = 0

        assumptions = self.get_checkup_assumptions()
        auto_emergency = sum_money((ledger.liquid_balance, ledger.savings_balance))
        auto_income = to_money_number(ms.total_cash_inflow)
        auto_living = to_money_number(outflow_d)

        checkup = evaluate_financial_checkup(
            auto_monthly_income=auto_income,
            auto_monthly_living_expense=auto_living,
            auto_monthly_expense_basis=expense_basis,
            auto_monthly_debt_payment=nw["monthly_installments_total"],
            auto_monthly_saving_transfer=saving_transfers,
            auto_emergency_fund_balance=auto_emergency,
            total_assets=nw["total_assets"],
            total_liabilities=nw["total_liabilities"],
            emergency_fund_override=assumptions["emergency_fund_override"],
            monthly_income_override=assumptions["monthly_income_override"],
            monthly_saving_override=assumptions["monthly_saving_override"],
            monthly_expense_override=assumptions["monthly_expense_override"],
        )

        explicit_saving = (
            assumptions["monthly_saving_override"]
            if assumptions["monthly_saving_override"] is not None
            else saving_transfers
        )
        cash_flow = compute_cash_flow_report(
            monthly_income=checkup.monthly_income,
            monthly_debt_payment=checkup.monthly_debt_payment,
            explicit_monthly_saving=explicit_saving,
            effective_monthly_saving=checkup.monthly_saving_investment,
            monthly_living_expense=checkup.monthly_living_expense,
            income_source_note=checkup.income_source_note,
            saving_source_note=checkup.saving_source_note,
        )
        linked_balances = {
            "accounts": {
                int(a.id): (a.name, a.current_balance)
                for a in ledger.accounts
                if a.id is not None
            },
            "pockets": {
                int(p.id): (p.name, p.remaining_amount)
                for p in locked_pockets
                if p.id is not None
            },
            "assets": {
                int(a.id): (a.name, a.current_value)
                for a in assets
                if a.id is not None
            },
        }
        evaluated_goals = evaluate_financial_goals(
            goals,
            avg_monthly_savings=checkup.monthly_saving_investment,
            reference_date=ref_date,
            linked_balances=linked_balances,
        )

        open_receivables = [
            r
            for r in reimbs
            if r.deleted_at is None and r.status in ("open", "partial") and r.direction == "receivable"
        ]
        open_payables = [
            r
            for r in reimbs
            if r.deleted_at is None and r.status in ("open", "partial") and r.direction == "payable"
        ]

        person_ledger = self.get_person_ledger(reimbursements=reimbs, profiles=person_profiles)
        ledger_summary = person_ledger["summary"]
        open_payable_people = [
            {
                "person_key": p["person_key"],
                "canonical_name": p["display_name"],
                "display_name": p["display_name"],
                "net_amount": p["abs_saldo_bersih"],
                "net_amount_formatted": p["abs_saldo_bersih_formatted"],
                "open_count": int(p["active_item_count"]),
                "payable_count": int(p["payable_active_count"]),
                "receivable_count": int(p["receivable_active_count"]),
                "default_account_id": p["default_account_id"],
                "has_mutual_offset": bool(p["has_mutual_offset"]),
                "offsettable_amount": p["offsettable_amount"],
                "offsettable_amount_formatted": p["offsettable_amount_formatted"],
            }
            for p in person_ledger["people"]
            if p["net_direction"] == "payable" and float(p["abs_saldo_bersih"]) > 0
        ]
        open_receivable_people = [
            {
                "person_key": p["person_key"],
                "canonical_name": p["display_name"],
                "display_name": p["display_name"],
                "net_amount": p["abs_saldo_bersih"],
                "net_amount_formatted": p["abs_saldo_bersih_formatted"],
                "open_count": int(p["active_item_count"]),
                "payable_count": int(p["payable_active_count"]),
                "receivable_count": int(p["receivable_active_count"]),
                "default_account_id": p["default_account_id"],
                "has_mutual_offset": bool(p["has_mutual_offset"]),
                "offsettable_amount": p["offsettable_amount"],
                "offsettable_amount_formatted": p["offsettable_amount_formatted"],
            }
            for p in person_ledger["people"]
            if p["net_direction"] == "receivable" and float(p["abs_saldo_bersih"]) > 0
        ]

        daily_sync_accounts = [
            {
                "id": int(a.id),
                "name": a.name,
                "account_type": a.account_type,
                "current_balance": to_money_number(a.current_balance),
                "current_balance_formatted": format_rupiah(a.current_balance),
                "read_only": True,
                "sync_label": "Tersinkron dari Mode Harian",
            }
            for a in ledger.accounts
            if a.id is not None
        ]
        net_debt_pos = to_money_number(
            to_money_decimal(nw["active_receivables"]) - to_money_decimal(nw["active_payables"])
        )

        return {
            "year": year,
            "month": month,
            "reference_date": ref_date,
            "net_worth": nw,
            "asset_composition": asset_composition,
            "cash_flow": cash_flow,
            "goals": evaluated_goals,
            "raw_goals": goals,
            "ledger_summary": ledger,
            "assets": assets,
            "liabilities": liabilities,
            "custom_categories": custom_categories,
            "asset_movements": asset_movements,
            "goal_contributions": goal_contributions,
            "liability_payments": liability_payments,
            "locked_pockets": locked_pockets,
            "integration_settings": integ,
            "open_receivables": open_receivables,
            "open_payables": open_payables,
            "open_payable_people": open_payable_people,
            "open_receivable_people": open_receivable_people,
            "receivables_summary": {
                "count": int(ledger_summary["receivable_person_count"]),
                "item_count": len(open_receivables),
                "total": nw["active_receivables"],
                "included": integ["include_receivables"],
            },
            "payables_summary": {
                "count": int(ledger_summary["payable_person_count"]),
                "item_count": len(open_payables),
                "total": nw["active_payables"],
                "included": integ["include_payables"],
            },
            "daily_sync": {
                "sync_label": "Tersinkron dari Mode Harian",
                "read_only": True,
                "wallet_cash": to_money_number(ledger.total_net_worth),
                "wallet_cash_formatted": format_rupiah(ledger.total_net_worth),
                "liquid_balance": to_money_number(ledger.liquid_balance),
                "savings_balance": to_money_number(ledger.savings_balance),
                "reward_balance": to_money_number(ledger.reward_wallet_balance),
                "accounts": daily_sync_accounts,
                "receivable_total": to_money_number(nw["active_receivables"]),
                "payable_total": to_money_number(nw["active_payables"]),
                "net_debt_position": net_debt_pos,
                "net_debt_position_formatted": format_signed_rupiah(net_debt_pos),
                "include_receivables": integ["include_receivables"],
                "include_payables": integ["include_payables"],
            },
            "snapshots": growth_series,
            "assumptions": assumptions,
            "auto_values": {
                "emergency_fund": auto_emergency,
                "monthly_income": auto_income,
                "monthly_saving_transfer": saving_transfers,
                "monthly_living_expense": auto_living,
                "monthly_expense_basis": expense_basis,
                "monthly_debt_payment": nw["monthly_installments_total"],
            },
            "checkup": checkup,
        }
