"""Mixin template dan pengingat transaksi rutin bulanan."""

from __future__ import annotations

from datetime import date
from typing import Any

from models.domain import MoneyAmount, RecurringOccurrence, RecurringTransaction
from models.validators import (
    ValidationError,
    validate_date_value,
    validate_recurring_transaction_input,
)
from repositories.interfaces import RecurringTransactionRepository
from utils.date_utils import get_today_wib
from utils.formatting import format_month_year


class RecurringMixin:
    """Template, occurrence, dan pencatatan transaksi rutin bulanan."""

    # ------------------------------------------------------------------
    # Template & Pengingat Transaksi Rutin Bulanan
    # ------------------------------------------------------------------
    def _require_recurring_repo(self) -> RecurringTransactionRepository:
        if self.recurring_repo is None:
            raise RuntimeError("Repository transaksi rutin belum dikonfigurasi pada BudgetControlService.")
        return self.recurring_repo

    def list_recurring_templates(self, *, active_only: bool = False) -> list[RecurringTransaction]:
        if self.recurring_repo is None:
            return []
        return self.recurring_repo.list_templates(active_only=active_only)

    def create_recurring_template(
        self,
        *,
        name: str,
        tx_type: str = "pengeluaran",
        amount: MoneyAmount,
        category_id: int | None = None,
        account_id: int | None = None,
        locked_pocket_id: int | None = None,
        due_day: int = 1,
        income_source: str = "Lainnya",
        notes: str = "",
        is_active: bool = True,
    ) -> RecurringTransaction:
        repo = self._require_recurring_repo()
        validated = validate_recurring_transaction_input(
            name=name,
            tx_type=tx_type,
            amount=amount,
            category_id=category_id,
            account_id=account_id,
            locked_pocket_id=locked_pocket_id,
            due_day=due_day,
            income_source=income_source,
            notes=notes,
            is_active=is_active,
        )
        if validated["category_id"] is not None:
            if self.category_repo.get_by_id(validated["category_id"]) is None:
                raise ValidationError("Kategori tidak ditemukan.")
        if validated["account_id"] is not None and self.account_repo is not None:
            if self.account_repo.get_by_id(validated["account_id"]) is None:
                raise ValidationError("Dompet tidak ditemukan.")
        if validated["locked_pocket_id"] is not None and self.locked_pocket_repo is not None:
            if self.locked_pocket_repo.get_by_id(validated["locked_pocket_id"]) is None:
                raise ValidationError("Pos Terkunci tidak ditemukan.")
        return repo.create_template(RecurringTransaction(id=None, **validated))

    def update_recurring_template(
        self,
        template_id: int,
        *,
        name: str,
        tx_type: str = "pengeluaran",
        amount: MoneyAmount,
        category_id: int | None = None,
        account_id: int | None = None,
        locked_pocket_id: int | None = None,
        due_day: int = 1,
        income_source: str = "Lainnya",
        notes: str = "",
        is_active: bool = True,
    ) -> RecurringTransaction:
        repo = self._require_recurring_repo()
        existing = repo.get_template(template_id)
        if existing is None:
            raise LookupError("Template transaksi rutin tidak ditemukan.")
        validated = validate_recurring_transaction_input(
            name=name,
            tx_type=tx_type,
            amount=amount,
            category_id=category_id,
            account_id=account_id,
            locked_pocket_id=locked_pocket_id,
            due_day=due_day,
            income_source=income_source,
            notes=notes,
            is_active=is_active,
        )
        return repo.update_template(RecurringTransaction(id=template_id, **validated))

    def delete_recurring_template(self, template_id: int) -> bool:
        return self._require_recurring_repo().delete_template(template_id)

    def list_recurring_occurrences(
        self,
        *,
        year: int | None = None,
        month: int | None = None,
        template_id: int | None = None,
    ) -> list[RecurringOccurrence]:
        if self.recurring_repo is None:
            return []
        return self.recurring_repo.list_occurrences(
            year=year, month=month, template_id=template_id
        )

    def upsert_recurring_occurrence_raw(self, occ: RecurringOccurrence) -> RecurringOccurrence:
        return self._require_recurring_repo().upsert_occurrence(occ)

    def get_recurring_status(
        self,
        year: int | None = None,
        month: int | None = None,
        *,
        as_of_date: date | None = None,
        reminder_window_days: int = 5,
    ) -> dict[str, Any]:
        """Mengembalikan daftar template transaksi rutin beserta status & pengingat bulan berjalan."""
        import calendar

        ref_date = as_of_date or get_today_wib()
        y = int(year or ref_date.year)
        m = int(month or ref_date.month)
        if self.recurring_repo is None:
            return {"year": y, "month": m, "items": [], "reminders": [], "pending_count": 0}

        templates = self.recurring_repo.list_templates(active_only=False)
        occurrences = self.recurring_repo.list_occurrences(year=y, month=m)
        occ_by_tpl = {int(o.template_id): o for o in occurrences}
        max_day = calendar.monthrange(y, m)[1]

        items: list[dict[str, Any]] = []
        reminders: list[dict[str, Any]] = []
        for tpl in templates:
            assert tpl.id is not None
            due_day_eff = min(max(1, int(tpl.due_day)), max_day)
            due_date = date(y, m, due_day_eff)
            occ = occ_by_tpl.get(int(tpl.id))

            # Cek apakah transaksi/pemasukan tertaut masih aktif
            status = "pending"
            if occ is not None:
                if occ.status == "skipped":
                    status = "skipped"
                elif occ.status == "recorded":
                    still_exists = True
                    if occ.linked_transaction_id is not None:
                        tx = self.transaction_repo.get_by_id(occ.linked_transaction_id, include_deleted=False)
                        still_exists = tx is not None
                    elif occ.linked_income_id is not None and self.income_repo is not None:
                        inc = self.income_repo.get_by_id(occ.linked_income_id, include_deleted=False)
                        still_exists = inc is not None
                    status = "recorded" if still_exists else "pending"

            days_until_due = (due_date - ref_date).days
            is_due_or_soon = bool(
                tpl.is_active and status == "pending" and days_until_due <= reminder_window_days
            )
            urgency = "normal"
            if status == "pending" and tpl.is_active:
                if days_until_due < 0:
                    urgency = "overdue"
                elif days_until_due == 0:
                    urgency = "due_today"
                elif days_until_due <= reminder_window_days:
                    urgency = "due_soon"

            item_dict = {
                "template": tpl,
                "year": y,
                "month": m,
                "due_date": due_date,
                "days_until_due": days_until_due,
                "status": status,
                "urgency": urgency,
                "is_due_or_soon": is_due_or_soon,
                "occurrence": occ,
            }
            items.append(item_dict)
            if is_due_or_soon:
                reminders.append(item_dict)

        return {
            "year": y,
            "month": m,
            "reference_date": ref_date,
            "items": items,
            "reminders": reminders,
            "pending_count": len(reminders),
        }

    def record_recurring_for_month(
        self,
        template_id: int,
        *,
        year: int | None = None,
        month: int | None = None,
        action_date: date | str | None = None,
    ) -> dict[str, Any]:
        """Mencatat 1-klik transaksi rutin untuk bulan tertentu tanpa duplikasi ganda."""
        import calendar

        repo = self._require_recurring_repo()
        tpl = repo.get_template(template_id)
        if tpl is None:
            raise LookupError("Template transaksi rutin tidak ditemukan.")

        ref_date = get_today_wib()
        if action_date is not None and str(action_date).strip():
            clean_date = validate_date_value(action_date, "Tanggal pencatatan rutin")
            y = int(year or clean_date.year)
            m = int(month or clean_date.month)
        else:
            y = int(year or ref_date.year)
            m = int(month or ref_date.month)
            max_day = calendar.monthrange(y, m)[1]
            clean_date = date(y, m, min(max(1, int(tpl.due_day)), max_day))

        existing_occs = repo.list_occurrences(year=y, month=m, template_id=template_id)
        existing_occ = existing_occs[0] if existing_occs else None
        if existing_occ is not None and existing_occ.status == "recorded":
            linked_ok = False
            if existing_occ.linked_transaction_id is not None:
                linked_ok = self.transaction_repo.get_by_id(existing_occ.linked_transaction_id, include_deleted=False) is not None
            elif existing_occ.linked_income_id is not None and self.income_repo is not None:
                linked_ok = self.income_repo.get_by_id(existing_occ.linked_income_id, include_deleted=False) is not None
            if linked_ok:
                raise ValidationError(
                    f"Transaksi rutin '{tpl.name}' sudah tercatat pada bulan {format_month_year(y, m)}."
                )

        linked_tx_id: int | None = None
        linked_inc_id: int | None = None
        note_desc = f"{tpl.name}" + (f" ({tpl.notes})" if tpl.notes else "")

        if tpl.tx_type == "pemasukan":
            if tpl.account_id is None:
                raise ValidationError("Pilih dompet tujuan pada template pemasukan rutin dulu.")
            inc = self.record_income(
                account_id=tpl.account_id,
                entry_date=clean_date,
                amount=tpl.amount,
                source=tpl.income_source or "Lainnya",
                notes=note_desc[:200],
            )
            linked_inc_id = inc.id
        else:
            if tpl.category_id is None:
                raise ValidationError("Pilih kategori pada template pengeluaran rutin dulu.")
            pocket_id = tpl.locked_pocket_id if tpl.tx_type == "pos_terkunci" else None
            tx = self.record_expense(
                transaction_date=clean_date,
                amount=tpl.amount,
                category_id=tpl.category_id,
                description=note_desc[:200],
                is_reward=False,
                account_id=tpl.account_id,
                locked_pocket_id=pocket_id,
            )
            linked_tx_id = tx.id

        occ = repo.upsert_occurrence(
            RecurringOccurrence(
                id=None,
                template_id=template_id,
                year=y,
                month=m,
                status="recorded",
                action_date=clean_date,
                linked_transaction_id=linked_tx_id,
                linked_income_id=linked_inc_id,
            )
        )
        return {"template": tpl, "occurrence": occ, "action_date": clean_date}

    def skip_recurring_for_month(
        self,
        template_id: int,
        *,
        year: int | None = None,
        month: int | None = None,
        action_date: date | str | None = None,
    ) -> RecurringOccurrence:
        """Menandai transaksi rutin dilewati untuk bulan tertentu agar pengingat tidak muncul lagi."""
        repo = self._require_recurring_repo()
        tpl = repo.get_template(template_id)
        if tpl is None:
            raise LookupError("Template transaksi rutin tidak ditemukan.")
        ref_date = (
            validate_date_value(action_date, "Tanggal lewati rutin")
            if action_date is not None and str(action_date).strip()
            else get_today_wib()
        )
        y = int(year or ref_date.year)
        m = int(month or ref_date.month)
        return repo.upsert_occurrence(
            RecurringOccurrence(
                id=None,
                template_id=template_id,
                year=y,
                month=m,
                status="skipped",
                action_date=ref_date,
                linked_transaction_id=None,
                linked_income_id=None,
            )
        )
