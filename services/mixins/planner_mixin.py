"""Mixin dashboard dan perencana budget visual."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from models.domain import (
    BudgetAllocation,
    BudgetFundingSource,
    DailyBudgetOverride,
    DashboardSnapshot,
    MoneyAmount,
    ProjectionInsights,
)
from models.validators import (
    ValidationError,
    validate_date_value,
    validate_description,
    validate_funding_mode,
    validate_rupiah_amount,
)
from repositories.interfaces import BudgetPlannerRepository
from services.budget_engine import (
    build_allocation_presets,
    build_kpi_report,
    calculate_category_breakdown,
    calculate_daily_summaries,
    calculate_forecast,
    calculate_monthly_summary,
    calculate_projection_insights,
    calculate_weekly_summaries,
    resolve_dynamic_daily_budget_plan,
)
from services.mixins._shared import _KEEP_EXISTING
from services.reward_engine import evaluate_reward
from utils.date_utils import (
    get_days_in_month,
    get_month_date_range,
    get_period_dates,
    get_today_wib,
    resolve_active_days_count,
    resolve_effective_end_date,
    resolve_effective_start_date,
    resolve_elapsed_days,
    shift_year_month,
)
from utils.formatting import (
    format_period_range_full,
    format_rupiah,
    sum_money,
    to_money_decimal,
    to_money_number,
)


class PlannerDashboardMixin:
    """Snapshot dashboard, proyeksi, visual budget planner, dan daily overrides."""

    # ------------------------------------------------------------------
    # Dashboard Snapshot & Deterministic Aggregation
    # ------------------------------------------------------------------
    def get_dashboard_snapshot(
        self,
        year: int,
        month: int,
        as_of_date: date | None = None,
    ) -> DashboardSnapshot:
        """Menghitung snapshot lengkap satu bulan secara deterministik dari source transactions & ledger."""
        ref_date = as_of_date or get_today_wib()
        period, _ = self.get_or_default_budget_period(year, month)
        transactions = self.list_period_transactions(year, month, include_deleted=False)
        incomes = self.list_period_incomes(year, month, include_deleted=False)

        _, period_status = resolve_elapsed_days(
            year,
            month,
            ref_date,
            effective_start_date=period.effective_start_date,
            effective_end_date=period.effective_end_date,
        )
        if period_status == "past":
            total_cash_inflow = sum_money(inc.amount for inc in incomes)
        elif period_status == "current":
            total_cash_inflow = sum_money(inc.amount for inc in incomes if inc.entry_date <= ref_date)
        else:
            total_cash_inflow = 0

        pacing_thresholds = self.get_pacing_thresholds()
        adherence_thresholds = self.get_adherence_thresholds()
        reward_policy = self.get_reward_policy()

        daily_overrides = self.list_daily_overrides(year, month)
        daily_summaries = calculate_daily_summaries(
            period,
            transactions,
            ref_date,
            daily_overrides=daily_overrides,
        )
        weekly_summaries = calculate_weekly_summaries(
            year, month, daily_summaries, adherence_thresholds
        )
        forecast = calculate_forecast(period, daily_summaries, ref_date)
        monthly_summary = calculate_monthly_summary(
            period=period,
            daily_summaries=daily_summaries,
            weekly_summaries=weekly_summaries,
            forecast=forecast,
            active_transaction_count=len(transactions),
            as_of_date=ref_date,
            pacing_thresholds=pacing_thresholds,
            adherence_thresholds=adherence_thresholds,
            total_cash_inflow=total_cash_inflow,
        )
        kpi_report = build_kpi_report(monthly_summary, forecast)
        reward_eval = evaluate_reward(
            period=period,
            monthly_summary=monthly_summary,
            transactions=transactions,
            as_of_date=ref_date,
            reward_policy=reward_policy,
        )
        category_breakdown = calculate_category_breakdown(
            transactions,
            year,
            month,
            ref_date,
            effective_start_date=period.effective_start_date,
            effective_end_date=period.effective_end_date,
        )

        # Tentukan fokus hari untuk ringkasan "Hari Ini / Hari Referensi"
        focus_day = None
        if daily_summaries:
            if period_status == "current":
                focus_day = next(
                    (d for d in daily_summaries if d.target_date == ref_date),
                    daily_summaries[-1],
                )
            elif period_status == "past":
                focus_day = daily_summaries[-1]
            else:
                focus_day = daily_summaries[0]

        ledger_summary = self.get_ledger_summary() if self.account_repo is not None else None

        return DashboardSnapshot(
            budget_period=period,
            reference_date=ref_date,
            focus_day=focus_day,
            daily_summaries=daily_summaries,
            weekly_summaries=weekly_summaries,
            monthly_summary=monthly_summary,
            forecast=forecast,
            kpi_report=kpi_report,
            reward_evaluation=reward_eval,
            category_breakdown=category_breakdown,
            transactions=transactions,
            incomes=incomes,
            ledger_summary=ledger_summary,
        )

    def get_projection_insights(
        self,
        year: int,
        month: int,
        as_of_date: date | None = None,
        *,
        snapshot: DashboardSnapshot | None = None,
    ) -> ProjectionInsights:
        """Menghitung analitik proyeksi otomatis bulan berjalan (jatah adaptif, burn rate, estimasi habis/surplus)."""
        ref_date = as_of_date or get_today_wib()
        snap = snapshot or self.get_dashboard_snapshot(year, month, as_of_date=ref_date)
        return calculate_projection_insights(
            snap.budget_period,
            snap.daily_summaries,
            snap.monthly_summary,
            snap.forecast,
            ref_date,
        )

    # ------------------------------------------------------------------
    # Visual Budget Planner (Sumber Akun + Alokasi Kategori + Preset)
    # ------------------------------------------------------------------
    def _require_planner_repo(self) -> BudgetPlannerRepository:
        if self.planner_repo is None:
            raise RuntimeError("Repository Budget Planner belum dikonfigurasi pada BudgetControlService.")
        return self.planner_repo

    def list_budget_allocations(self, year: int, month: int) -> list[BudgetAllocation]:
        if self.planner_repo is None:
            return []
        return self.planner_repo.list_allocations(year, month)

    def list_all_budget_allocations(self) -> list[BudgetAllocation]:
        if self.planner_repo is None:
            return []
        return self.planner_repo.list_all_allocations()

    def list_budget_funding_sources(self, year: int, month: int) -> list[BudgetFundingSource]:
        if self.planner_repo is None:
            return []
        return self.planner_repo.list_funding_sources(year, month)

    def list_all_budget_funding_sources(self) -> list[BudgetFundingSource]:
        if self.planner_repo is None:
            return []
        return self.planner_repo.list_all_funding_sources()

    def list_daily_overrides(self, year: int, month: int) -> list[DailyBudgetOverride]:
        if self.planner_repo is None:
            return []
        return self.planner_repo.list_daily_overrides(year, month)

    def list_all_daily_overrides(self) -> list[DailyBudgetOverride]:
        if self.planner_repo is None:
            return []
        return self.planner_repo.list_all_daily_overrides()

    def get_dynamic_daily_plan(self, year: int, month: int) -> dict[str, Any]:
        """Mengembalikan ringkasan rencana jatah harian dinamis dan auto-rebalance untuk periode aktif."""
        period, period_exists = self.get_or_default_budget_period(year, month)
        overrides = self.list_daily_overrides(year, month)
        plan = resolve_dynamic_daily_budget_plan(period, overrides)
        plan["period_exists"] = period_exists
        plan["monthly_budget"] = to_money_number(period.monthly_budget)
        plan["default_daily_budget"] = to_money_number(period.default_daily_budget)
        plan["overrides"] = [
            {
                "date": ov.target_date.isoformat(),
                "custom_amount": to_money_number(ov.custom_amount),
                "custom_amount_formatted": format_rupiah(ov.custom_amount),
                "notes": ov.notes,
            }
            for ov in overrides
        ]
        return plan

    def save_daily_overrides(
        self,
        *,
        year: int,
        month: int,
        target_dates: list[date | str],
        custom_amount: MoneyAmount | None = None,
        reset_to_auto: bool = False,
        notes: str = "",
    ) -> dict[str, Any]:
        """Menetapkan atau mereset jatah harian custom pada 1 atau beberapa tanggal sekaligus."""
        planner_repo = self._require_planner_repo()
        self._assert_period_is_open(year, month, "mengubah jatah harian kalender")
        if not target_dates:
            raise ValidationError("Pilih minimal 1 tanggal untuk diatur jatah hariannya.")

        period, _ = self.get_or_default_budget_period(year, month)
        cutoff = resolve_effective_start_date(year, month, period.effective_start_date)
        cutoff_end = resolve_effective_end_date(
            year, month, period.effective_end_date, effective_start_date=cutoff
        )

        parsed_dates: list[date] = []
        seen: set[date] = set()
        for raw_d in target_dates:
            d = raw_d if isinstance(raw_d, date) else validate_date_value(raw_d, "Tanggal target")
            if d < cutoff:
                raise ValidationError(
                    f"Tanggal {d.isoformat()} berada sebelum tanggal mulai efektif ({cutoff.isoformat()})."
                )
            if d > cutoff_end:
                raise ValidationError(
                    f"Tanggal {d.isoformat()} berada setelah tanggal akhir efektif ({cutoff_end.isoformat()})."
                )
            if d not in seen:
                seen.add(d)
                parsed_dates.append(d)

        if reset_to_auto or custom_amount is None:
            planner_repo.delete_daily_overrides(year, month, parsed_dates)
        else:
            clean_amt = validate_rupiah_amount(custom_amount, "Jatah harian custom", allow_zero=True)
            clean_note = validate_description(notes)
            items = [
                DailyBudgetOverride(
                    id=None,
                    year=year,
                    month=month,
                    target_date=d,
                    custom_amount=clean_amt,
                    notes=clean_note,
                )
                for d in parsed_dates
            ]
            planner_repo.upsert_daily_overrides(year, month, items)

        return self.get_dynamic_daily_plan(year, month)

    def apply_daily_override_preset(
        self,
        *,
        year: int,
        month: int,
        preset_type: str = "weekday_weekend",
        weekday_amount: MoneyAmount | None = None,
        weekend_amount: MoneyAmount | None = None,
    ) -> dict[str, Any]:
        """Menerapkan preset cepat pola Weekday vs Weekend (atau reset total) ke bulan aktif."""
        planner_repo = self._require_planner_repo()
        self._assert_period_is_open(year, month, "menerapkan preset jatah harian")
        clean_type = str(preset_type or "weekday_weekend").strip().lower()
        if clean_type == "reset_all":
            planner_repo.delete_daily_overrides(year, month, None)
            return self.get_dynamic_daily_plan(year, month)
        if clean_type != "weekday_weekend":
            raise ValidationError("Tipe preset harus 'weekday_weekend' atau 'reset_all'.")

        period, _ = self.get_or_default_budget_period(year, month)
        cutoff = resolve_effective_start_date(year, month, period.effective_start_date)
        cutoff_end = resolve_effective_end_date(
            year, month, period.effective_end_date, effective_start_date=cutoff
        )
        active_dates = get_period_dates(cutoff, cutoff_end)

        if weekday_amount is None and weekend_amount is None:
            raise ValidationError("Isi minimal nominal jatah Weekday atau Weekend.")

        clean_wd = (
            validate_rupiah_amount(weekday_amount, "Jatah Weekday", allow_zero=True)
            if weekday_amount is not None
            else None
        )
        clean_we = (
            validate_rupiah_amount(weekend_amount, "Jatah Weekend", allow_zero=True)
            if weekend_amount is not None
            else None
        )

        planner_repo.delete_daily_overrides(year, month, None)
        overrides: list[DailyBudgetOverride] = []
        for d in active_dates:
            is_weekend = d.weekday() >= 5
            if is_weekend and clean_we is not None:
                overrides.append(
                    DailyBudgetOverride(
                        id=None,
                        year=year,
                        month=month,
                        target_date=d,
                        custom_amount=clean_we,
                        notes="Preset Weekend",
                    )
                )
            elif not is_weekend and clean_wd is not None:
                overrides.append(
                    DailyBudgetOverride(
                        id=None,
                        year=year,
                        month=month,
                        target_date=d,
                        custom_amount=clean_wd,
                        notes="Preset Weekday",
                    )
                )

        if overrides:
            planner_repo.upsert_daily_overrides(year, month, overrides)
        return self.get_dynamic_daily_plan(year, month)

    def get_budget_planner_state(
        self,
        year: int,
        month: int,
        as_of_date: date | None = None,
    ) -> dict[str, Any]:
        """Menyusun data lengkap Visual Budget Planner untuk periode (year, month)."""
        ref_date = as_of_date or get_today_wib()
        period, period_exists = self.get_or_default_budget_period(year, month)
        days_in_month = get_days_in_month(year, month)
        cutoff_date = resolve_effective_start_date(year, month, period.effective_start_date)
        cutoff_end = resolve_effective_end_date(
            year, month, period.effective_end_date, effective_start_date=cutoff_date
        )
        active_days_in_month = resolve_active_days_count(
            year, month, period.effective_start_date, period.effective_end_date
        )
        categories = self.list_categories(active_only=True)
        accounts = self.list_accounts(active_only=True)
        locked_pockets = self.list_locked_pockets(active_only=True)
        ledger = self.get_ledger_summary()

        saved_allocs = self.list_budget_allocations(year, month)
        saved_sources = self.list_budget_funding_sources(year, month)
        alloc_by_cat = {a.category_id: a for a in saved_allocs}
        source_by_acc = {s.account_id: s for s in saved_sources}

        # Realisasi pengeluaran kategori bulan aktif (abaikan di luar jendela cutoff; is_reward tetap masuk kategori)
        curr_txs = self.list_period_transactions(year, month, include_deleted=False)
        operational_spent_by_cat: dict[int, Decimal] = {}
        locked_spent_by_cat: dict[int, Decimal] = {}
        reward_spent_by_cat: dict[int, Decimal] = {}
        for tx in curr_txs:
            if (
                tx.deleted_at is None
                and tx.transaction_type == "expense"
                and tx.category_id is not None
                and cutoff_date <= tx.transaction_date <= cutoff_end
            ):
                amt_d = to_money_decimal(tx.amount)
                if tx.is_reward:
                    reward_spent_by_cat[tx.category_id] = (
                        reward_spent_by_cat.get(tx.category_id, Decimal("0.00")) + amt_d
                    )
                elif (
                    getattr(tx, "locked_pocket_id", None) is None
                    and getattr(tx, "category_budget_scope", "daily") != "special"
                ):
                    operational_spent_by_cat[tx.category_id] = (
                        operational_spent_by_cat.get(tx.category_id, Decimal("0.00")) + amt_d
                    )
                else:
                    locked_spent_by_cat[tx.category_id] = (
                        locked_spent_by_cat.get(tx.category_id, Decimal("0.00")) + amt_d
                    )

        # Riwayat 3 bulan ke belakang (plus bulan aktif) untuk preset rekomendasi otomatis
        hist_start_y, hist_start_m = shift_year_month(year, month, -3)
        hist_start, _ = get_month_date_range(hist_start_y, hist_start_m)
        _, hist_end = self.get_period_date_range(year, month)
        hist_txs = self.transaction_repo.list_by_date_range(hist_start, hist_end, include_deleted=False)
        hist_totals: dict[int, MoneyAmount] = {}
        hist_totals_dec: dict[int, Decimal] = {}
        for tx in hist_txs:
            if (
                tx.deleted_at is None
                and not tx.is_reward
                and getattr(tx, "locked_pocket_id", None) is None
                and getattr(tx, "category_budget_scope", "daily") != "special"
                and tx.category_id is not None
            ):
                hist_totals_dec[tx.category_id] = (
                    hist_totals_dec.get(tx.category_id, Decimal("0.00"))
                    + to_money_decimal(tx.amount)
                )
        for cid, dec_tot in hist_totals_dec.items():
            hist_totals[cid] = to_money_number(dec_tot)

        daily_categories = [
            c for c in categories if getattr(c, "budget_scope", "daily") != "special"
        ]
        presets = build_allocation_presets(daily_categories, hist_totals)

        monthly_target_d = to_money_decimal(period.monthly_budget)
        is_whole_target = monthly_target_d == monthly_target_d.to_integral_value()
        divisor_days = max(1, active_days_in_month)
        category_rows: list[dict[str, Any]] = []
        special_alloc_total_d = Decimal("0.00")
        special_spent_total_d = Decimal("0.00")
        for cat in categories:
            if cat.id is None:
                continue
            cat_scope = "special" if getattr(cat, "budget_scope", "daily") == "special" else "daily"
            al = alloc_by_cat.get(cat.id)
            if cat_scope == "special":
                pct = 0
                alloc_amt_d = (
                    to_money_decimal(al.allocated_amount)
                    if al is not None
                    else Decimal("0.00")
                )
                alloc_amt = to_money_number(alloc_amt_d)
                daily_amt: MoneyAmount = 0
                op_spent_d = Decimal("0.00")
                lp_spent_d = locked_spent_by_cat.get(cat.id, Decimal("0.00"))
                rw_spent_d = reward_spent_by_cat.get(cat.id, Decimal("0.00"))
                spent_d = (
                    operational_spent_by_cat.get(cat.id, Decimal("0.00"))
                    + lp_spent_d
                    + rw_spent_d
                )
                special_alloc_total_d += alloc_amt_d
                special_spent_total_d += spent_d
            else:
                pct = int(al.percentage) if al is not None else 0
                if al is not None and to_money_decimal(al.allocated_amount) > Decimal("0.00"):
                    alloc_amt_d = to_money_decimal(al.allocated_amount)
                elif is_whole_target:
                    alloc_amt_d = Decimal((int(monthly_target_d) * pct) // 100)
                else:
                    alloc_amt_d = (monthly_target_d * Decimal(pct)) / Decimal(100)
                alloc_amt = to_money_number(alloc_amt_d)
                if is_whole_target and alloc_amt_d == alloc_amt_d.to_integral_value():
                    daily_amt = to_money_number(int(alloc_amt_d) // divisor_days)
                else:
                    daily_amt = to_money_number(alloc_amt_d / Decimal(divisor_days))
                op_spent_d = operational_spent_by_cat.get(cat.id, Decimal("0.00"))
                lp_spent_d = locked_spent_by_cat.get(cat.id, Decimal("0.00"))
                rw_spent_d = reward_spent_by_cat.get(cat.id, Decimal("0.00"))
                is_allocated = alloc_amt_d > Decimal("0.00")
                spent_d = (op_spent_d + lp_spent_d + rw_spent_d) if is_allocated else (op_spent_d + rw_spent_d)
                special_spent_total_d += rw_spent_d
            spent_amt = to_money_number(spent_d)
            category_rows.append(
                {
                    "category_id": int(cat.id),
                    "category_name": cat.name,
                    "budget_scope": cat_scope,
                    "budget_scope_label": "Budget Khusus" if cat_scope == "special" else "Harian",
                    "percentage": pct,
                    "allocated_amount": alloc_amt,
                    "daily_amount": daily_amt,
                    "operational_spent_amount": to_money_number(op_spent_d),
                    "locked_pocket_spent_amount": to_money_number(lp_spent_d),
                    "spent_amount": spent_amt,
                    "remaining_amount": to_money_number(to_money_decimal(alloc_amt) - spent_d),
                }
            )

        locked_by_acc: dict[int, Decimal] = {}
        for p in locked_pockets:
            if p.account_id is not None and p.is_active:
                locked_by_acc[p.account_id] = (
                    locked_by_acc.get(p.account_id, Decimal("0.00"))
                    + max(Decimal("0.00"), to_money_decimal(p.remaining_amount))
                )

        account_rows: list[dict[str, Any]] = []
        for acc in accounts:
            if acc.id is None:
                continue
            src = source_by_acc.get(acc.id)
            pct = int(src.percentage) if src is not None else 0
            bal_d = to_money_decimal(acc.current_balance)
            locked_acc_d = locked_by_acc.get(acc.id, Decimal("0.00"))
            free_bal_d = max(Decimal("0.00"), bal_d - locked_acc_d)
            if free_bal_d == free_bal_d.to_integral_value():
                drawn_d = Decimal((int(free_bal_d) * pct) // 100)
            else:
                drawn_d = (free_bal_d * Decimal(pct)) / Decimal(100)
            drawn = to_money_number(drawn_d)
            safe_rem = to_money_number(bal_d - locked_acc_d - to_money_decimal(drawn))
            account_rows.append(
                {
                    "account_id": int(acc.id),
                    "account_name": acc.name,
                    "account_type": acc.account_type,
                    "current_balance": to_money_number(bal_d),
                    "locked_amount": to_money_number(locked_acc_d),
                    "available_free_balance": to_money_number(free_bal_d),
                    "percentage": pct,
                    "drawn_amount": drawn,
                    "remaining_safe_balance": safe_rem,
                }
            )

        locked_total_d = to_money_decimal(ledger.locked_pocket_total)
        free_after_all_d = to_money_decimal(ledger.liquid_balance) - monthly_target_d - locked_total_d
        daily_pool_d = monthly_target_d

        return {
            "year": year,
            "month": month,
            "days_in_month": days_in_month,
            "active_days_in_month": active_days_in_month,
            "effective_start_date": period.effective_start_date,
            "effective_end_date": period.effective_end_date,
            "period_start": cutoff_date,
            "period_end": cutoff_end,
            "period_range_label": format_period_range_full(cutoff_date, cutoff_end),
            "is_cross_month": (
                cutoff_date < get_month_date_range(year, month)[0]
                or cutoff_end > get_month_date_range(year, month)[1]
            ),
            "period": period,
            "period_exists": period_exists,
            "funding_mode": period.funding_mode if period_exists else "manual",
            "category_allocations": category_rows,
            "funding_sources": account_rows,
            "locked_pockets": locked_pockets,
            "locked_pocket_total": to_money_number(locked_total_d),
            "free_after_operational_and_locked": to_money_number(free_after_all_d),
            "special_allocated_total": to_money_number(special_alloc_total_d),
            "special_spent_total": to_money_number(special_spent_total_d),
            "daily_pool_amount": to_money_number(daily_pool_d),
            "presets": presets,
            "total_allocated_pct": sum(
                r["percentage"] for r in category_rows if r["budget_scope"] != "special"
            ),
            "reference_date": ref_date,
        }

    def save_budget_planner(
        self,
        *,
        year: int,
        month: int,
        funding_mode: str = "manual",
        monthly_budget: MoneyAmount | None = None,
        default_daily_budget: MoneyAmount | None = None,
        funding_sources: list[dict[str, int]] | None = None,
        category_allocations: list[dict[str, Any]] | None = None,
        savings_percentage: int | None = None,
        reward_percentage: int | None = None,
        next_month_buffer_percentage: int | None = None,
        maximum_reward: MoneyAmount | None = None,
        rollover_release_percentage: int | None = None,
        max_daily_rollover_cap: MoneyAmount | None = _KEEP_EXISTING,
        protected_savings_buffer: MoneyAmount | None = None,
        effective_start_date: date | str | None = _KEEP_EXISTING,
        effective_end_date: date | str | None = _KEEP_EXISTING,
    ) -> dict[str, Any]:
        """Menyimpan pengaturan Visual Budget Planner (target bulanan, cutoff, sumber akun, dan alokasi kategori)."""
        planner_repo = self._require_planner_repo()
        clean_mode = validate_funding_mode(funding_mode)
        self._assert_period_is_open(year, month, "mengubah pengaturan budget planner")

        existing_period, _ = self.get_or_default_budget_period(year, month)
        if effective_start_date is _KEEP_EXISTING:
            resolved_eff_start = existing_period.effective_start_date
        elif effective_start_date is not None and str(effective_start_date).strip():
            resolved_eff_start = validate_date_value(effective_start_date, "Tanggal mulai periode")
        else:
            resolved_eff_start = None

        if effective_end_date is _KEEP_EXISTING:
            resolved_eff_end = existing_period.effective_end_date
        elif effective_end_date is not None and str(effective_end_date).strip():
            resolved_eff_end = validate_date_value(effective_end_date, "Tanggal akhir periode")
        else:
            resolved_eff_end = None

        m_start, m_end = get_month_date_range(year, month)
        check_start = resolved_eff_start if resolved_eff_start is not None else m_start
        check_end = resolved_eff_end if resolved_eff_end is not None else m_end
        if check_end < check_start:
            raise ValidationError(
                "Tanggal akhir periode tidak boleh lebih awal dari tanggal mulai periode."
            )
        active_days = resolve_active_days_count(year, month, resolved_eff_start, resolved_eff_end)

        # Hitung sumber dana dari saldo bebas akun (dikurangi sisa Pos Terkunci aktif) bila mode == 'accounts'
        locked_by_acc: dict[int, Decimal] = {}
        for p in self.list_locked_pockets(active_only=True):
            if p.account_id is not None and p.is_active:
                locked_by_acc[p.account_id] = (
                    locked_by_acc.get(p.account_id, Decimal("0.00"))
                    + max(Decimal("0.00"), to_money_decimal(p.remaining_amount))
                )
        clean_sources: list[BudgetFundingSource] = []
        computed_from_accounts_d = Decimal("0.00")
        if funding_sources is not None:
            for item in funding_sources:
                acc_id = int(item["account_id"])
                pct = int(item.get("percentage", 0))
                if pct < 0 or pct > 100:
                    raise ValidationError("Persentase penarikan saldo akun harus antara 0% sampai 100%.")
                if pct == 0:
                    continue
                if self.account_repo is None:
                    raise ValidationError("Repository akun belum tersedia.")
                acc = self.account_repo.get_by_id(acc_id)
                if acc is None:
                    raise ValidationError(f"Akun ID {acc_id} tidak ditemukan.")
                locked_acc_d = locked_by_acc.get(acc_id, Decimal("0.00"))
                free_bal_d = max(Decimal("0.00"), to_money_decimal(acc.current_balance) - locked_acc_d)
                if free_bal_d == free_bal_d.to_integral_value():
                    drawn = (int(free_bal_d) * pct) // 100
                else:
                    drawn = to_money_number((free_bal_d * Decimal(pct)) / Decimal(100))
                computed_from_accounts_d += to_money_decimal(drawn)
                clean_sources.append(
                    BudgetFundingSource(
                        id=None,
                        year=year,
                        month=month,
                        account_id=acc_id,
                        percentage=pct,
                        drawn_amount=drawn,
                    )
                )

        if clean_mode == "accounts":
            if computed_from_accounts_d <= Decimal("0.00"):
                if monthly_budget is not None and to_money_decimal(monthly_budget) > Decimal("0.00"):
                    resolved_monthly_d = to_money_decimal(monthly_budget)
                else:
                    raise ValidationError(
                        "Geser minimal satu slider akun dengan saldo positif agar total budget terbentuk (> Rp0)."
                    )
            else:
                resolved_monthly_d = computed_from_accounts_d
        else:
            resolved_monthly_d = (
                to_money_decimal(monthly_budget)
                if monthly_budget is not None
                else to_money_decimal(existing_period.monthly_budget)
            )
        resolved_monthly = to_money_number(resolved_monthly_d)
        is_whole_monthly = resolved_monthly_d == resolved_monthly_d.to_integral_value()

        resolved_cap = (
            existing_period.max_daily_rollover_cap
            if max_daily_rollover_cap is _KEEP_EXISTING
            else max_daily_rollover_cap
        )

        # Validasi alokasi kategori: daily memakai slider %, special memakai nominal Rupiah bebas
        clean_allocs: list[BudgetAllocation] | None = None
        if category_allocations is not None:
            clean_allocs = []
            daily_allocs: list[BudgetAllocation] = []
            total_pct = 0
            seen_cats: set[int] = set()
            for item in category_allocations:
                cat_id = int(item["category_id"])
                if cat_id in seen_cats:
                    continue
                seen_cats.add(cat_id)
                pct = int(item.get("percentage", 0) or 0)
                raw_alloc_amt = item.get("allocated_amount")
                has_explicit_amt = (
                    raw_alloc_amt is not None and str(raw_alloc_amt).strip() != ""
                )
                cat = self.category_repo.get_by_id(cat_id)
                if cat is None:
                    amt_nonzero = has_explicit_amt and to_money_decimal(raw_alloc_amt) > Decimal("0.00")
                    if pct > 0 or amt_nonzero:
                        raise ValidationError(f"Kategori ID {cat_id} tidak ditemukan.")
                    continue
                cat_scope = "special" if getattr(cat, "budget_scope", "daily") == "special" else "daily"
                if cat_scope == "special":
                    alloc_amt_d = (
                        to_money_decimal(raw_alloc_amt)
                        if has_explicit_amt
                        else Decimal("0.00")
                    )
                    if alloc_amt_d < Decimal("0.00"):
                        raise ValidationError("Nominal alokasi Budget Khusus tidak boleh negatif.")
                    if alloc_amt_d > Decimal("0.00"):
                        clean_allocs.append(
                            BudgetAllocation(
                                id=None,
                                year=year,
                                month=month,
                                category_id=cat_id,
                                percentage=0,
                                allocated_amount=to_money_number(alloc_amt_d),
                            )
                        )
                    continue

                if pct < 0 or pct > 100:
                    raise ValidationError("Persentase alokasi kategori harian harus antara 0% sampai 100%.")
                if pct == 0:
                    continue
                total_pct += pct
                if is_whole_monthly:
                    alloc_amt = (int(resolved_monthly_d) * pct) // 100
                else:
                    alloc_amt = to_money_number((resolved_monthly_d * Decimal(pct)) / Decimal(100))
                alloc_obj = BudgetAllocation(
                    id=None,
                    year=year,
                    month=month,
                    category_id=cat_id,
                    percentage=pct,
                    allocated_amount=alloc_amt,
                )
                daily_allocs.append(alloc_obj)
                clean_allocs.append(alloc_obj)

            if total_pct > 100:
                raise ValidationError(
                    f"Total alokasi kategori harian tidak boleh melebihi 100% (saat ini {total_pct}%)."
                )
            # Distribusikan sisa pembulatan ke kategori harian terbesar bila total tepat 100%
            if total_pct == 100 and daily_allocs:
                alloc_sum_d = sum(
                    (to_money_decimal(a.allocated_amount) for a in daily_allocs),
                    Decimal("0.00"),
                )
                diff_d = resolved_monthly_d - alloc_sum_d
                if diff_d > Decimal("0.00"):
                    largest = max(daily_allocs, key=lambda a: a.percentage)
                    largest.allocated_amount = to_money_number(
                        to_money_decimal(largest.allocated_amount) + diff_d
                    )

        if default_daily_budget is not None and to_money_decimal(default_daily_budget) > Decimal("0.00"):
            resolved_daily_d = to_money_decimal(default_daily_budget)
        else:
            if resolved_monthly_d == resolved_monthly_d.to_integral_value():
                resolved_daily_d = Decimal(max(1, int(resolved_monthly_d) // max(1, active_days)))
            else:
                resolved_daily_d = max(
                    Decimal("0.01"),
                    to_money_decimal(resolved_monthly_d / Decimal(max(1, active_days))),
                )
        if resolved_daily_d > resolved_monthly_d:
            resolved_daily_d = resolved_monthly_d
        resolved_daily = to_money_number(resolved_daily_d)

        self.save_budget_period(
            year=year,
            month=month,
            monthly_budget=resolved_monthly,
            default_daily_budget=resolved_daily,
            savings_percentage=(
                int(savings_percentage)
                if savings_percentage is not None
                else int(existing_period.savings_percentage)
            ),
            reward_percentage=(
                int(reward_percentage)
                if reward_percentage is not None
                else int(existing_period.reward_percentage)
            ),
            next_month_buffer_percentage=(
                int(next_month_buffer_percentage)
                if next_month_buffer_percentage is not None
                else int(existing_period.next_month_buffer_percentage)
            ),
            maximum_reward=(
                to_money_number(maximum_reward)
                if maximum_reward is not None
                else to_money_number(existing_period.maximum_reward)
            ),
            rollover_release_percentage=(
                int(rollover_release_percentage)
                if rollover_release_percentage is not None
                else int(existing_period.rollover_release_percentage)
            ),
            max_daily_rollover_cap=resolved_cap,
            protected_savings_buffer=(
                to_money_number(protected_savings_buffer)
                if protected_savings_buffer is not None
                else to_money_number(existing_period.protected_savings_buffer)
            ),
            funding_mode=clean_mode,
            effective_start_date=resolved_eff_start,
            effective_end_date=resolved_eff_end,
        )

        if clean_mode == "accounts":
            planner_repo.replace_funding_sources(year, month, clean_sources)
        elif funding_sources is not None:
            planner_repo.replace_funding_sources(year, month, [])

        if clean_allocs is not None:
            planner_repo.replace_allocations(year, month, clean_allocs)

        return self.get_budget_planner_state(year, month)
