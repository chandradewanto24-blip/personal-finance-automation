"""Mixin analitik kategori, perbandingan MoM, dan drill-down transaksi kategori."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from models.domain import Category, Transaction
from services.stats_engine import (
    build_all_periods_analytics,
    build_rich_analytics,
    is_non_daily_expense,
)
from utils.date_utils import (
    INDONESIAN_MONTHS_SHORT,
    get_days_in_month,
    get_month_date_range,
    get_period_dates,
    get_period_weeks,
    get_today_wib,
    resolve_effective_end_date,
    resolve_effective_start_date,
    resolve_elapsed_days,
    resolve_period_date_range,
    shift_year_month,
)
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_period_range_short,
    format_rupiah,
    format_signed_rupiah,
    to_money_decimal,
    to_money_number,
)


class AnalyticsMixin:
    """Analitik kategori, MoM, dan drill-down transaksi per kategori."""

    # ------------------------------------------------------------------
    # Analitik Kategori, MoM & Drill-Down Transaksi Kategori (Sesi 3)
    # ------------------------------------------------------------------
    def _filter_operational_month_expenses(
        self,
        transactions: list[Transaction],
        year: int,
        month: int,
        as_of_date: date,
        *,
        effective_start_date: date | None = None,
        effective_end_date: date | None = None,
    ) -> list[Transaction]:
        cutoff_date = resolve_effective_start_date(year, month, effective_start_date)
        cutoff_end = resolve_effective_end_date(
            year, month, effective_end_date, effective_start_date=cutoff_date
        )
        _, period_status = resolve_elapsed_days(
            year,
            month,
            as_of_date,
            effective_start_date=cutoff_date,
            effective_end_date=cutoff_end,
        )
        if period_status == "future":
            return []

        eligible: list[Transaction] = []
        for tx in transactions:
            if (
                tx.deleted_at is not None
                or tx.transaction_type != "expense"
                or tx.is_reward
                or getattr(tx, "locked_pocket_id", None) is not None
            ):
                continue
            if tx.transaction_date < cutoff_date or tx.transaction_date > cutoff_end:
                continue
            if period_status == "current" and tx.transaction_date > as_of_date:
                continue
            eligible.append(tx)
        return eligible

    def get_category_detail(
        self,
        category_id: int,
        year: int,
        month: int,
        as_of_date: date | None = None,
        *,
        scope: str = "period",
    ) -> dict[str, Any]:
        """Mengembalikan rincian target dan daftar seluruh transaksi satu kategori dalam satu bulan atau semua periode."""
        ref_date = as_of_date or get_today_wib()
        cat = self.category_repo.get_by_id(int(category_id))
        if cat is None:
            raise LookupError("Kategori tidak ditemukan.")

        clean_scope = "all" if str(scope or "").strip().lower() == "all" else "period"
        if clean_scope == "all":
            all_hist_txs = self.transaction_repo.list_by_date_range(
                date(2000, 1, 1), ref_date, include_deleted=False
            )
            cat_txs = [
                tx
                for tx in all_hist_txs
                if tx.deleted_at is None
                and tx.transaction_type == "expense"
                and tx.category_id is not None
                and int(tx.category_id) == int(category_id)
            ]
            cat_txs.sort(key=lambda t: (t.transaction_date.toordinal(), t.id or 0), reverse=True)
            all_spent_d = sum((to_money_decimal(tx.amount) for tx in cat_txs), Decimal("0.00"))
            avg_d = (
                (all_spent_d / Decimal(len(cat_txs))).quantize(Decimal("0.01"))
                if cat_txs
                else Decimal("0.00")
            )
            max_d = max((to_money_decimal(tx.amount) for tx in cat_txs), default=Decimal("0.00"))
            return {
                "scope": "all",
                "category": cat,
                "year": int(year),
                "month": int(month),
                "month_label": "Semua Periode",
                "allocated_percentage": 0.0,
                "allocated_amount": 0,
                "allocated_amount_formatted": format_rupiah(0),
                "operational_spent": to_money_number(all_spent_d),
                "operational_spent_formatted": format_rupiah(all_spent_d),
                "total_spent": to_money_number(all_spent_d),
                "total_spent_formatted": format_rupiah(all_spent_d),
                "tx_count": len(cat_txs),
                "operational_tx_count": len(cat_txs),
                "avg_amount": to_money_number(avg_d),
                "avg_amount_formatted": format_rupiah(avg_d),
                "max_amount": to_money_number(max_d),
                "max_amount_formatted": format_rupiah(max_d),
                "pct_of_target": None,
                "pct_of_monthly_budget": 0.0,
                "transactions": cat_txs,
            }

        period, _ = self.get_or_default_budget_period(year, month)
        month_txs = self.list_period_transactions(year, month, include_deleted=False)
        allocations = self.list_budget_allocations(year, month)
        monthly_budget_d = max(Decimal("0.00"), to_money_decimal(period.monthly_budget))

        allocated_pct = 0.0
        matched_alloc = None
        for alloc in allocations:
            if alloc.category_id is not None and int(alloc.category_id) == int(category_id):
                matched_alloc = alloc
                break
        if getattr(cat, "budget_scope", "daily") == "special":
            allocated_pct = 0.0
            allocated_amount_d = (
                to_money_decimal(matched_alloc.allocated_amount)
                if matched_alloc is not None
                else Decimal("0.00")
            )
        else:
            allocated_pct = float(matched_alloc.percentage) if matched_alloc is not None else 0.0
            if matched_alloc is not None and to_money_decimal(matched_alloc.allocated_amount) > Decimal("0.00"):
                allocated_amount_d = to_money_decimal(matched_alloc.allocated_amount)
            elif allocated_pct > 0 and monthly_budget_d > Decimal("0.00"):
                allocated_amount_d = (
                    monthly_budget_d * Decimal(str(allocated_pct)) / Decimal("100")
                ).quantize(Decimal("1"))
            else:
                allocated_amount_d = Decimal("0.00")

        cat_txs = [
            tx
            for tx in month_txs
            if tx.deleted_at is None
            and tx.transaction_type == "expense"
            and tx.category_id is not None
            and int(tx.category_id) == int(category_id)
        ]
        cat_txs.sort(key=lambda t: (t.transaction_date.toordinal(), t.id or 0), reverse=True)

        cutoff_date = resolve_effective_start_date(year, month, period.effective_start_date)
        cutoff_end = resolve_effective_end_date(
            year, month, period.effective_end_date, effective_start_date=cutoff_date
        )
        _, period_status = resolve_elapsed_days(
            year,
            month,
            ref_date,
            effective_start_date=cutoff_date,
            effective_end_date=cutoff_end,
        )
        if period_status == "future":
            op_txs = []
        elif getattr(cat, "budget_scope", "daily") == "special":
            op_txs = [
                tx
                for tx in cat_txs
                if cutoff_date <= tx.transaction_date <= cutoff_end
                and (period_status == "past" or tx.transaction_date <= ref_date)
            ]
        else:
            base_op = self._filter_operational_month_expenses(
                cat_txs,
                year,
                month,
                ref_date,
                effective_start_date=period.effective_start_date,
                effective_end_date=period.effective_end_date,
            )
            base_ids = {tx.id for tx in base_op if tx.id is not None}
            reward_in_window = [
                tx
                for tx in cat_txs
                if tx.is_reward
                and (tx.id is None or tx.id not in base_ids)
                and cutoff_date <= tx.transaction_date <= cutoff_end
                and (period_status == "past" or tx.transaction_date <= ref_date)
            ]
            op_txs = base_op + reward_in_window
        operational_spent_d = sum((to_money_decimal(tx.amount) for tx in op_txs), Decimal("0.00"))
        all_spent_d = sum((to_money_decimal(tx.amount) for tx in cat_txs), Decimal("0.00"))
        base_for_avg = op_txs if op_txs else cat_txs
        spent_for_stats_d = operational_spent_d if op_txs else all_spent_d

        avg_d = (
            (spent_for_stats_d / Decimal(len(base_for_avg))).quantize(Decimal("0.01"))
            if base_for_avg
            else Decimal("0.00")
        )
        max_d = max((to_money_decimal(tx.amount) for tx in base_for_avg), default=Decimal("0.00"))

        pct_of_target = (
            round(float((operational_spent_d * Decimal("100")) / allocated_amount_d), 1)
            if allocated_amount_d > Decimal("0.00")
            else None
        )
        pct_of_monthly_budget = (
            round(float((operational_spent_d * Decimal("100")) / monthly_budget_d), 1)
            if monthly_budget_d > Decimal("0.00")
            else 0.0
        )

        return {
            "scope": "period",
            "category": cat,
            "year": int(year),
            "month": int(month),
            "month_label": format_month_year(year, month),
            "allocated_percentage": allocated_pct,
            "allocated_amount": to_money_number(allocated_amount_d),
            "allocated_amount_formatted": format_rupiah(allocated_amount_d),
            "operational_spent": to_money_number(operational_spent_d),
            "operational_spent_formatted": format_rupiah(operational_spent_d),
            "total_spent": to_money_number(all_spent_d),
            "total_spent_formatted": format_rupiah(all_spent_d),
            "tx_count": len(cat_txs),
            "operational_tx_count": len(op_txs),
            "avg_amount": to_money_number(avg_d),
            "avg_amount_formatted": format_rupiah(avg_d),
            "max_amount": to_money_number(max_d),
            "max_amount_formatted": format_rupiah(max_d),
            "pct_of_target": pct_of_target,
            "pct_of_monthly_budget": pct_of_monthly_budget,
            "transactions": cat_txs,
        }

    def get_category_analytics(
        self,
        year: int,
        month: int,
        as_of_date: date | None = None,
        *,
        months_back: int = 4,
    ) -> dict[str, Any]:
        """Menghitung analitik kategori interaktif: ranking, budget vs realisasi, MoM, tren mingguan & bulanan."""
        ref_date = as_of_date or get_today_wib()
        period, _ = self.get_or_default_budget_period(year, month)
        monthly_budget_d = max(Decimal("0.00"), to_money_decimal(period.monthly_budget))
        allocations = self.list_budget_allocations(year, month)
        all_categories = self.list_categories(active_only=False)
        cat_lookup: dict[int, Category] = {
            int(c.id): c for c in all_categories if c.id is not None
        }
        alloc_pct_map: dict[int, float] = {
            int(a.category_id): float(a.percentage)
            for a in allocations
            if a.category_id is not None and float(a.percentage) > 0
        }

        cur_txs_all = self.list_period_transactions(year, month, include_deleted=False)
        cur_op_txs = self._filter_operational_month_expenses(
            cur_txs_all,
            year,
            month,
            ref_date,
            effective_start_date=period.effective_start_date,
            effective_end_date=period.effective_end_date,
        )

        prev_y, prev_m = shift_year_month(year, month, -1)
        prev_period = self.get_budget_period(prev_y, prev_m)
        prev_cutoff = prev_period.effective_start_date if prev_period is not None else None
        prev_cutoff_end = prev_period.effective_end_date if prev_period is not None else None
        prev_txs_all = self.list_period_transactions(prev_y, prev_m, include_deleted=False)
        _, prev_end = self.get_period_date_range(prev_y, prev_m)
        prev_op_txs = self._filter_operational_month_expenses(
            prev_txs_all,
            prev_y,
            prev_m,
            prev_end,
            effective_start_date=prev_cutoff,
            effective_end_date=prev_cutoff_end,
        )

        cur_totals: dict[int | None, Decimal] = defaultdict(lambda: Decimal("0.00"))
        cur_counts: dict[int | None, int] = defaultdict(int)
        cur_max_tx: dict[int | None, Transaction] = {}
        cur_names: dict[int | None, str] = {}

        for tx in cur_op_txs:
            cid = int(tx.category_id) if tx.category_id is not None else None
            amt_d = to_money_decimal(tx.amount)
            cur_totals[cid] += amt_d
            cur_counts[cid] += 1
            if cid is not None and cid in cat_lookup:
                cur_names[cid] = cat_lookup[cid].name
            else:
                cur_names[cid] = tx.category_name or "Tanpa Kategori"
            prev_best = cur_max_tx.get(cid)
            if prev_best is None or amt_d > to_money_decimal(prev_best.amount):
                cur_max_tx[cid] = tx

        prev_totals: dict[int | None, Decimal] = defaultdict(lambda: Decimal("0.00"))
        prev_counts: dict[int | None, int] = defaultdict(int)
        for tx in prev_op_txs:
            cid = int(tx.category_id) if tx.category_id is not None else None
            prev_totals[cid] += to_money_decimal(tx.amount)
            prev_counts[cid] += 1
            if cid not in cur_names:
                if cid is not None and cid in cat_lookup:
                    cur_names[cid] = cat_lookup[cid].name
                else:
                    cur_names[cid] = tx.category_name or "Tanpa Kategori"

        for cid, pct in alloc_pct_map.items():
            if pct > 0 and cid not in cur_names and cid in cat_lookup:
                cur_names[cid] = cat_lookup[cid].name

        grand_cur_d = sum(cur_totals.values(), Decimal("0.00"))
        grand_prev_d = sum(prev_totals.values(), Decimal("0.00"))
        has_prev_month_data = grand_prev_d > Decimal("0.00") or len(prev_op_txs) > 0

        candidate_ids = set(cur_totals.keys()) | set(prev_totals.keys()) | set(alloc_pct_map.keys())
        category_rows: list[dict[str, Any]] = []
        for cid in candidate_ids:
            cname = cur_names.get(cid) or "Tanpa Kategori"
            cur_d = cur_totals.get(cid, Decimal("0.00"))
            prev_d = prev_totals.get(cid, Decimal("0.00"))
            cnt = cur_counts.get(cid, 0)
            prev_cnt = prev_counts.get(cid, 0)
            alloc_pct = alloc_pct_map.get(cid, 0.0) if cid is not None else 0.0
            alloc_amt_d = (
                (monthly_budget_d * Decimal(str(alloc_pct)) / Decimal("100")).quantize(Decimal("1"))
                if alloc_pct > 0 and monthly_budget_d > Decimal("0.00")
                else Decimal("0.00")
            )
            util_pct = (
                round(float((cur_d * Decimal("100")) / alloc_amt_d), 1)
                if alloc_amt_d > Decimal("0.00")
                else None
            )
            if alloc_amt_d <= Decimal("0.00"):
                alloc_status = "unallocated"
            elif util_pct is not None and util_pct > 100.0:
                alloc_status = "over_limit"
            elif util_pct is not None and util_pct >= 80.0:
                alloc_status = "near_limit"
            else:
                alloc_status = "safe"

            share_pct = (
                round(float((cur_d * Decimal("100")) / grand_cur_d), 1)
                if grand_cur_d > Decimal("0.00")
                else 0.0
            )
            avg_d = (cur_d / Decimal(cnt)).quantize(Decimal("0.01")) if cnt > 0 else Decimal("0.00")
            max_tx = cur_max_tx.get(cid)
            max_amt_d = to_money_decimal(max_tx.amount) if max_tx is not None else Decimal("0.00")

            delta_d = cur_d - prev_d
            if not has_prev_month_data or (prev_d == Decimal("0.00") and cur_d > Decimal("0.00")):
                mom_pct = None
                mom_dir = "no_prev"
            elif prev_d == Decimal("0.00") and cur_d == Decimal("0.00"):
                mom_pct = 0.0
                mom_dir = "flat"
            else:
                mom_pct = round(float((delta_d * Decimal("100")) / prev_d), 1)
                if delta_d > Decimal("0.00"):
                    mom_dir = "up"
                elif delta_d < Decimal("0.00"):
                    mom_dir = "down"
                else:
                    mom_dir = "flat"

            category_rows.append(
                {
                    "category_id": cid,
                    "category_name": cname,
                    "total_spent": to_money_number(cur_d),
                    "total_spent_formatted": format_rupiah(cur_d),
                    "share_percentage": share_pct,
                    "allocated_percentage": alloc_pct,
                    "allocated_amount": to_money_number(alloc_amt_d),
                    "allocated_amount_formatted": format_rupiah(alloc_amt_d),
                    "budget_utilization_pct": util_pct,
                    "allocation_status": alloc_status,
                    "tx_count": cnt,
                    "avg_amount": to_money_number(avg_d),
                    "avg_amount_formatted": format_rupiah(avg_d),
                    "max_amount": to_money_number(max_amt_d),
                    "max_amount_formatted": format_rupiah(max_amt_d),
                    "max_tx_description": (max_tx.description or cname) if max_tx is not None else "",
                    "max_tx_date": max_tx.transaction_date.isoformat() if max_tx is not None else None,
                    "prev_month_spent": to_money_number(prev_d),
                    "prev_month_spent_formatted": format_rupiah(prev_d),
                    "prev_month_tx_count": prev_cnt,
                    "has_prev_data": prev_d > Decimal("0.00"),
                    "mom_delta": to_money_number(delta_d),
                    "mom_delta_formatted": format_signed_rupiah(delta_d),
                    "mom_delta_pct": mom_pct,
                    "mom_direction": mom_dir,
                }
            )

        category_rows.sort(
            key=lambda r: (-float(r["total_spent"]), -float(r["allocated_amount"]), r["category_name"])
        )

        # MoM Summary keseluruhan
        mom_total_delta_d = grand_cur_d - grand_prev_d
        if not has_prev_month_data or grand_prev_d == Decimal("0.00"):
            mom_total_pct = None
            mom_direction = "no_prev" if grand_cur_d > Decimal("0.00") else "flat"
        else:
            mom_total_pct = round(float((mom_total_delta_d * Decimal("100")) / grand_prev_d), 1)
            if mom_total_delta_d > Decimal("0.00"):
                mom_direction = "up"
            elif mom_total_delta_d < Decimal("0.00"):
                mom_direction = "down"
            else:
                mom_direction = "flat"

        gainers = [r for r in category_rows if r["has_prev_data"] and r["mom_delta"] > 0]
        savers = [r for r in category_rows if r["has_prev_data"] and r["mom_delta"] < 0]
        top_gainer = max(gainers, key=lambda r: r["mom_delta"]) if gainers else None
        top_saver = min(savers, key=lambda r: r["mom_delta"]) if savers else None

        # Tren Mingguan per Kategori di periode aktif
        m_start, m_end = get_month_date_range(year, month)
        p_start, p_end = resolve_period_date_range(
            year, month, period.effective_start_date, period.effective_end_date
        )
        weekly_trends: list[dict[str, Any]] = []
        if p_start < m_start or p_end > m_end:
            for idx, (w_start, w_end) in enumerate(get_period_weeks(p_start, p_end), start=1):
                w_by_cat: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
                w_total_d = Decimal("0.00")
                for tx in cur_op_txs:
                    if w_start <= tx.transaction_date <= w_end:
                        key = str(tx.category_id) if tx.category_id is not None else "none"
                        amt_d = to_money_decimal(tx.amount)
                        w_by_cat[key] += amt_d
                        w_total_d += amt_d
                w_label_range = format_period_range_short(w_start, w_end)
                weekly_trends.append(
                    {
                        "week_index": idx,
                        "label": f"M{idx} ({w_label_range})",
                        "start_date": w_start.isoformat(),
                        "end_date": w_end.isoformat(),
                        "total": to_money_number(w_total_d),
                        "total_formatted": format_rupiah(w_total_d),
                        "by_category": {k: to_money_number(v) for k, v in w_by_cat.items()},
                    }
                )
        else:
            days_in_month = get_days_in_month(year, month)
            week_ranges = [(1, 7), (8, 14), (15, 21), (22, 28)]
            if days_in_month >= 29:
                week_ranges.append((29, days_in_month))
            for idx, (start_day, end_day) in enumerate(week_ranges, start=1):
                w_start = date(year, month, start_day)
                w_end = date(year, month, min(end_day, days_in_month))
                w_by_cat = defaultdict(lambda: Decimal("0.00"))
                w_total_d = Decimal("0.00")
                for tx in cur_op_txs:
                    if w_start <= tx.transaction_date <= w_end:
                        key = str(tx.category_id) if tx.category_id is not None else "none"
                        amt_d = to_money_decimal(tx.amount)
                        w_by_cat[key] += amt_d
                        w_total_d += amt_d
                weekly_trends.append(
                    {
                        "week_index": idx,
                        "label": f"M{idx} ({start_day}-{min(end_day, days_in_month)})",
                        "start_date": w_start.isoformat(),
                        "end_date": w_end.isoformat(),
                        "total": to_money_number(w_total_d),
                        "total_formatted": format_rupiah(w_total_d),
                        "by_category": {k: to_money_number(v) for k, v in w_by_cat.items()},
                    }
                )

        # Tren Antar Bulan (multi-month) per Kategori
        monthly_trends: list[dict[str, Any]] = []
        safe_months_back = max(2, min(12, int(months_back)))
        for offset in range(-(safe_months_back - 1), 1):
            ty, tm = shift_year_month(year, month, offset)
            if ty == year and tm == month:
                m_op_txs = cur_op_txs
            else:
                t_period = self.get_budget_period(ty, tm)
                t_cutoff = t_period.effective_start_date if t_period is not None else None
                t_cutoff_end = t_period.effective_end_date if t_period is not None else None
                _, t_end = self.get_period_date_range(ty, tm)
                t_all = self.list_period_transactions(ty, tm, include_deleted=False)
                m_op_txs = self._filter_operational_month_expenses(
                    t_all,
                    ty,
                    tm,
                    min(ref_date, t_end) if (ty == ref_date.year and tm == ref_date.month) else t_end,
                    effective_start_date=t_cutoff,
                    effective_end_date=t_cutoff_end,
                )
            m_by_cat: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
            m_total_d = Decimal("0.00")
            for tx in m_op_txs:
                key = str(tx.category_id) if tx.category_id is not None else "none"
                amt_d = to_money_decimal(tx.amount)
                m_by_cat[key] += amt_d
                m_total_d += amt_d
            monthly_trends.append(
                {
                    "year": ty,
                    "month": tm,
                    "label": format_month_year(ty, tm),
                    "total": to_money_number(m_total_d),
                    "total_formatted": format_rupiah(m_total_d),
                    "by_category": {k: to_money_number(v) for k, v in m_by_cat.items()},
                }
            )

        return {
            "year": int(year),
            "month": int(month),
            "month_label": format_month_year(year, month),
            "total_spent": to_money_number(grand_cur_d),
            "total_spent_formatted": format_rupiah(grand_cur_d),
            "monthly_budget": to_money_number(monthly_budget_d),
            "monthly_budget_formatted": format_rupiah(monthly_budget_d),
            "categories": category_rows,
            "mom_summary": {
                "current_month_label": format_month_year(year, month),
                "prev_month_label": format_month_year(prev_y, prev_m),
                "current_total": to_money_number(grand_cur_d),
                "current_total_formatted": format_rupiah(grand_cur_d),
                "prev_total": to_money_number(grand_prev_d),
                "prev_total_formatted": format_rupiah(grand_prev_d),
                "has_prev_month_data": has_prev_month_data,
                "delta_amount": to_money_number(mom_total_delta_d),
                "delta_amount_formatted": format_signed_rupiah(mom_total_delta_d),
                "delta_pct": mom_total_pct,
                "direction": mom_direction,
                "top_gainer": top_gainer,
                "top_saver": top_saver,
            },
            "weekly_trends": weekly_trends,
            "monthly_trends": monthly_trends,
        }

    def _collect_period_active_expenses(
        self,
        year: int,
        month: int,
        as_of_date: date,
        *,
        effective_start_date: date | None = None,
        effective_end_date: date | None = None,
    ) -> tuple[list[Transaction], date, date, str]:
        p_start, p_end = resolve_period_date_range(
            year, month, effective_start_date, effective_end_date
        )
        _, period_status = resolve_elapsed_days(
            year,
            month,
            as_of_date,
            effective_start_date=p_start,
            effective_end_date=p_end,
        )
        if period_status == "future":
            return [], p_start, p_end, period_status
        txs = self.list_period_transactions(year, month, include_deleted=False)
        active_expenses = [
            tx
            for tx in txs
            if tx.deleted_at is None
            and tx.transaction_type == "expense"
            and p_start <= tx.transaction_date <= p_end
            and (period_status == "past" or tx.transaction_date <= as_of_date)
        ]
        return active_expenses, p_start, p_end, period_status

    def get_rich_analytics(
        self,
        year: int,
        month: int,
        as_of_date: date | None = None,
    ) -> dict[str, Any]:
        """Menghitung analitik statistika lengkap (harian, non-harian, proyeksi, pola hari, dan tren)."""
        ref_date = as_of_date or get_today_wib()
        period, _ = self.get_or_default_budget_period(year, month)
        all_categories = self.list_categories(active_only=False)
        cat_scope_map: dict[int, str] = {
            int(c.id): ("special" if getattr(c, "budget_scope", "daily") == "special" else "daily")
            for c in all_categories
            if c.id is not None
        }
        allocations = self.list_budget_allocations(year, month)
        cur_expenses, p_start, p_end, period_status = self._collect_period_active_expenses(
            year,
            month,
            ref_date,
            effective_start_date=period.effective_start_date,
            effective_end_date=period.effective_end_date,
        )

        # Data periode sebelumnya untuk delta MoM kategori harian
        prev_y, prev_m = shift_year_month(year, month, -1)
        prev_period = self.get_budget_period(prev_y, prev_m)
        prev_start, prev_end = resolve_period_date_range(
            prev_y,
            prev_m,
            prev_period.effective_start_date if prev_period is not None else None,
            prev_period.effective_end_date if prev_period is not None else None,
        )
        prev_ref = min(ref_date, prev_end) if prev_start <= ref_date <= prev_end else prev_end
        prev_active_days = (
            max(1, (prev_ref - prev_start).days + 1)
            if prev_ref >= prev_start
            else max(1, (prev_end - prev_start).days + 1)
        )
        prev_expenses, _, _, _ = self._collect_period_active_expenses(
            prev_y,
            prev_m,
            prev_ref,
            effective_start_date=prev_period.effective_start_date if prev_period is not None else None,
            effective_end_date=prev_period.effective_end_date if prev_period is not None else None,
        )

        # Hitung hari berjalan pada periode aktif
        elapsed_dates = [
            d
            for d in get_period_dates(p_start, p_end)
            if period_status != "future" and (period_status == "past" or d <= ref_date)
        ]

        # Kumpulkan sampel harian untuk pola Senin sampai Minggu (gabung hingga 2 periode lalu bila < 14 hari)
        weekday_sample_map: dict[date, Decimal] = {}
        if len(elapsed_dates) < 14:
            for offset in (-2, -1):
                ty, tm = shift_year_month(year, month, offset)
                t_period = self.get_budget_period(ty, tm)
                t_eff_s = t_period.effective_start_date if t_period is not None else None
                t_eff_e = t_period.effective_end_date if t_period is not None else None
                t_start, t_end = resolve_period_date_range(ty, tm, t_eff_s, t_eff_e)
                if t_start > ref_date:
                    continue
                t_ref = min(ref_date, t_end) if t_start <= ref_date <= t_end else t_end
                t_exps, t_ps, t_pe, t_st = self._collect_period_active_expenses(
                    ty,
                    tm,
                    t_ref,
                    effective_start_date=t_eff_s,
                    effective_end_date=t_eff_e,
                )
                if not t_exps:
                    continue
                t_daily: dict[date, Decimal] = defaultdict(lambda: Decimal("0.00"))
                for tx in t_exps:
                    if not is_non_daily_expense(tx, cat_scope_map):
                        t_daily[tx.transaction_date] += to_money_decimal(tx.amount)
                for d in get_period_dates(t_ps, t_pe):
                    if t_st != "future" and (t_st == "past" or d <= t_ref):
                        weekday_sample_map[d] = t_daily.get(d, Decimal("0.00"))

        cur_daily: dict[date, Decimal] = defaultdict(lambda: Decimal("0.00"))
        for tx in cur_expenses:
            if not is_non_daily_expense(tx, cat_scope_map):
                cur_daily[tx.transaction_date] += to_money_decimal(tx.amount)
        for d in elapsed_dates:
            weekday_sample_map[d] = cur_daily.get(d, Decimal("0.00"))
        weekday_samples = sorted(weekday_sample_map.items(), key=lambda item: item[0])

        # Tren multi-periode (hingga 4 periode terakhir urut kronologis)
        period_inputs: list[dict[str, Any]] = []
        cur_income_d = Decimal("0.00")
        for offset in (-3, -2, -1, 0):
            ty, tm = shift_year_month(year, month, offset)
            if offset == 0:
                t_exps = cur_expenses
                t_ps, t_pe, t_st = p_start, p_end, period_status
                t_ref = ref_date
                t_saved: Any = period
            else:
                t_saved = self.get_budget_period(ty, tm)
                t_eff_s = t_saved.effective_start_date if t_saved is not None else None
                t_eff_e = t_saved.effective_end_date if t_saved is not None else None
                t_start, t_end = resolve_period_date_range(ty, tm, t_eff_s, t_eff_e)
                if t_start > ref_date:
                    continue
                t_ref = min(ref_date, t_end) if t_start <= ref_date <= t_end else t_end
                t_exps, t_ps, t_pe, t_st = self._collect_period_active_expenses(
                    ty,
                    tm,
                    t_ref,
                    effective_start_date=t_eff_s,
                    effective_end_date=t_eff_e,
                )

            t_incomes = self.list_period_incomes(ty, tm, include_deleted=False)
            t_income_d = Decimal("0.00")
            if t_st != "future":
                for inc in t_incomes:
                    if inc.is_deleted:
                        continue
                    if not (t_ps <= inc.entry_date <= t_pe):
                        continue
                    if t_st == "current" and inc.entry_date > t_ref:
                        continue
                    t_income_d += to_money_decimal(inc.amount)

            if offset == 0:
                cur_income_d = t_income_d

            t_daily_d = Decimal("0.00")
            t_non_daily_d = Decimal("0.00")
            for tx in t_exps:
                amt_d = to_money_decimal(tx.amount)
                if is_non_daily_expense(tx, cat_scope_map):
                    t_non_daily_d += amt_d
                else:
                    t_daily_d += amt_d

            if (
                offset == 0
                or t_saved is not None
                or t_income_d > Decimal("0.00")
                or t_daily_d > Decimal("0.00")
                or t_non_daily_d > Decimal("0.00")
            ):
                period_inputs.append(
                    {
                        "year": ty,
                        "month": tm,
                        "period_label": format_period_range_short(t_ps, t_pe),
                        "income_total": to_money_number(t_income_d),
                        "daily_spent": to_money_number(t_daily_d),
                        "non_daily_spent": to_money_number(t_non_daily_d),
                    }
                )

        active_days = max(1, (p_end - p_start).days + 1)
        monthly_budget_d = max(Decimal("0.00"), to_money_decimal(period.monthly_budget))
        daily_base_d = max(Decimal("0.00"), to_money_decimal(period.default_daily_budget))
        if daily_base_d <= Decimal("0.00") and monthly_budget_d > Decimal("0.00"):
            daily_base_d = monthly_budget_d / Decimal(active_days)

        return build_rich_analytics(
            period_start=p_start,
            period_end=p_end,
            period_status=period_status,
            as_of_date=ref_date,
            daily_base_budget=to_money_number(daily_base_d),
            total_daily_budget=to_money_number(monthly_budget_d),
            active_expenses=cur_expenses,
            prev_expenses=prev_expenses,
            categories=all_categories,
            allocations=allocations,
            weekday_samples=weekday_samples,
            period_inputs=period_inputs,
            prev_active_days=prev_active_days,
            income_total=to_money_number(cur_income_d),
        )

    def get_all_periods_analytics(
        self,
        as_of_date: date | None = None,
    ) -> dict[str, Any]:
        """Menghitung analitik gabungan lintas seluruh periode aktif dan historis hingga as_of_date."""
        ref_date = as_of_date or get_today_wib()
        all_categories = self.list_categories(active_only=False)
        cat_scope_map: dict[int, str] = {
            int(c.id): ("special" if getattr(c, "budget_scope", "daily") == "special" else "daily")
            for c in all_categories
            if c.id is not None
        }
        all_hist_txs = [
            tx
            for tx in self.transaction_repo.list_by_date_range(
                date(2000, 1, 1), ref_date, include_deleted=False
            )
            if tx.deleted_at is None and tx.transaction_type == "expense"
        ]
        all_hist_incs = (
            [
                inc
                for inc in self.income_repo.list_by_date_range(
                    date(2000, 1, 1), ref_date, include_deleted=False
                )
                if not inc.is_deleted
            ]
            if self.income_repo is not None
            else []
        )

        # Kumpulkan bucket dari periode tersimpan terlebih dahulu
        buckets: list[dict[str, Any]] = []
        covered_ranges: list[tuple[date, date]] = []
        for p in self.list_budget_periods():
            ps, pe = resolve_period_date_range(
                p.year, p.month, p.effective_start_date, p.effective_end_date
            )
            if ps > ref_date:
                continue
            mb_d = max(Decimal("0.00"), to_money_decimal(p.monthly_budget))
            db_d = max(Decimal("0.00"), to_money_decimal(p.default_daily_budget))
            if db_d <= Decimal("0.00") and mb_d > Decimal("0.00"):
                db_d = mb_d / Decimal(max(1, (pe - ps).days + 1))
            buckets.append(
                {
                    "year": int(p.year),
                    "month": int(p.month),
                    "p_start": ps,
                    "p_end": pe,
                    "daily_base": db_d,
                    "is_saved": True,
                }
            )
            covered_ranges.append((ps, pe))

        # Tambah bulan kalender yang punya transaksi/pemasukan namun belum tercakup periode tersimpan
        uncovered_ym: set[tuple[int, int]] = set()
        for tx in all_hist_txs:
            if not any(ps <= tx.transaction_date <= pe for ps, pe in covered_ranges):
                uncovered_ym.add((tx.transaction_date.year, tx.transaction_date.month))
        for inc in all_hist_incs:
            if not any(ps <= inc.entry_date <= pe for ps, pe in covered_ranges):
                uncovered_ym.add((inc.entry_date.year, inc.entry_date.month))
        for uy, um in sorted(uncovered_ym):
            ms, me = get_month_date_range(uy, um)
            if ms > ref_date:
                continue
            buckets.append(
                {
                    "year": uy,
                    "month": um,
                    "p_start": ms,
                    "p_end": me,
                    "daily_base": Decimal("0.00"),
                    "is_saved": False,
                }
            )

        buckets.sort(key=lambda b: (b["p_start"], b["year"], b["month"]))

        # Assign tiap transaksi & pemasukan ke tepat satu bucket (prioritaskan periode tersimpan)
        bucket_exps: list[list[Transaction]] = [[] for _ in buckets]
        bucket_incs: list[list[Any]] = [[] for _ in buckets]
        saved_bucket_indices = [i for i, b in enumerate(buckets) if b["is_saved"]]
        unsaved_bucket_indices = [i for i, b in enumerate(buckets) if not b["is_saved"]]
        bucket_search_order = saved_bucket_indices + unsaved_bucket_indices
        for tx in all_hist_txs:
            for idx in bucket_search_order:
                b = buckets[idx]
                if b["p_start"] <= tx.transaction_date <= b["p_end"]:
                    bucket_exps[idx].append(tx)
                    break
        for inc in all_hist_incs:
            for idx in bucket_search_order:
                b = buckets[idx]
                if b["p_start"] <= inc.entry_date <= b["p_end"]:
                    bucket_incs[idx].append(inc)
                    break

        period_entries: list[dict[str, Any]] = []
        weekday_sample_map: dict[date, Decimal] = {}
        start_dates: list[date] = []
        end_eff_dates: list[date] = []

        for idx, b in enumerate(buckets):
            ps = b["p_start"]
            pe = b["p_end"]
            pe_eff = min(ref_date, pe) if ps <= ref_date <= pe else pe
            if pe_eff < ps:
                continue
            start_dates.append(ps)
            end_eff_dates.append(pe_eff)

            exps = bucket_exps[idx]
            incs = bucket_incs[idx]
            inc_d = sum((to_money_decimal(i.amount) for i in incs), Decimal("0.00"))
            daily_d = Decimal("0.00")
            non_daily_d = Decimal("0.00")
            daily_by_date: dict[date, Decimal] = defaultdict(lambda: Decimal("0.00"))
            for tx in exps:
                amt_d = to_money_decimal(tx.amount)
                if is_non_daily_expense(tx, cat_scope_map):
                    non_daily_d += amt_d
                else:
                    daily_d += amt_d
                    daily_by_date[tx.transaction_date] += amt_d

            base_d = b["daily_base"]
            safe_days = 0
            zero_spend_days = 0
            over_days = 0
            elapsed_days = 0
            for d in get_period_dates(ps, pe_eff):
                if not b["is_saved"] and any(cps <= d <= cpe for cps, cpe in covered_ranges):
                    continue
                d_amt = daily_by_date.get(d, Decimal("0.00"))
                weekday_sample_map[d] = d_amt
                elapsed_days += 1
                if d_amt == Decimal("0.00"):
                    zero_spend_days += 1
                elif base_d <= Decimal("0.00") or d_amt <= base_d:
                    safe_days += 1
                else:
                    over_days += 1

            period_entries.append(
                {
                    "year": b["year"],
                    "month": b["month"],
                    "period_label": format_period_range_short(ps, pe),
                    "income_total": to_money_number(inc_d),
                    "daily_spent": to_money_number(daily_d),
                    "non_daily_spent": to_money_number(non_daily_d),
                    "safe_days": safe_days,
                    "zero_spend_days": zero_spend_days,
                    "over_days": over_days,
                    "elapsed_days": elapsed_days,
                }
            )

        if start_dates and end_eff_dates:
            first_d = min(start_dates)
            last_d = max(end_eff_dates)
            if first_d == last_d:
                date_range_label = (
                    f"{first_d.day} {INDONESIAN_MONTHS_SHORT[first_d.month]} {first_d.year}"
                )
            else:
                date_range_label = (
                    f"{first_d.day} {INDONESIAN_MONTHS_SHORT[first_d.month]} {first_d.year} "
                    f"sampai {last_d.day} {INDONESIAN_MONTHS_SHORT[last_d.month]} {last_d.year}"
                )
        else:
            date_range_label = "Belum ada periode tercatat"

        weekday_samples = sorted(weekday_sample_map.items(), key=lambda item: item[0])
        return build_all_periods_analytics(
            period_entries=period_entries,
            all_expenses=all_hist_txs,
            categories=all_categories,
            weekday_samples=weekday_samples,
            date_range_label=date_range_label,
        )

    def get_data_check_hints(
        self,
        year: int,
        month: int,
        as_of_date: date | None = None,
        *,
        rich_analytics: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Menghasilkan maksimal 4 kartu Perlu Dicek 1-klik dalam bahasa sehari-hari."""
        ref_date = as_of_date or get_today_wib()
        period, _ = self.get_or_default_budget_period(year, month)
        analytics = (
            rich_analytics
            if rich_analytics is not None
            else self.get_rich_analytics(year, month, as_of_date=ref_date)
        )
        dismissed_keys = set(
            self.get_dismissed_data_check_hints()
            if hasattr(self, "get_dismissed_data_check_hints")
            else []
        )
        all_categories = self.list_categories(active_only=False)
        cat_lookup: dict[int, Category] = {
            int(c.id): c for c in all_categories if c.id is not None
        }
        cat_scope_map: dict[int, str] = {
            cid: ("special" if getattr(c, "budget_scope", "daily") == "special" else "daily")
            for cid, c in cat_lookup.items()
        }
        active_expenses, _, _, _ = self._collect_period_active_expenses(
            year,
            month,
            ref_date,
            effective_start_date=period.effective_start_date,
            effective_end_date=period.effective_end_date,
        )

        hints: list[dict[str, Any]] = []
        daily_stats = analytics.get("daily_stats") or {}
        elapsed_days = int(daily_stats.get("elapsed_days", 0))
        monthly_budget_d = max(Decimal("0.00"), to_money_decimal(period.monthly_budget))

        # 1. Indikasi salah masuk Harian
        if elapsed_days >= 4 and monthly_budget_d > Decimal("0.00"):
            upper_fence_d = to_money_decimal(daily_stats.get("upper_fence", 0))
            median_d = to_money_decimal(daily_stats.get("median_daily", 0))
            spike_threshold = max(upper_fence_d, median_d * Decimal("3"))
            budget_share_min = monthly_budget_d * Decimal("0.20")
            spike_candidates = [
                tx
                for tx in active_expenses
                if tx.id is not None
                and not is_non_daily_expense(tx, cat_scope_map)
                and to_money_decimal(tx.amount) > spike_threshold
                and to_money_decimal(tx.amount) >= budget_share_min
                and f"daily_spike_candidate:{year}-{month:02d}:tx:{int(tx.id)}" not in dismissed_keys
            ]
            if spike_candidates:
                best = max(
                    spike_candidates,
                    key=lambda tx: (to_money_decimal(tx.amount), tx.transaction_date.toordinal()),
                )
                hint_key = f"daily_spike_candidate:{year}-{month:02d}:tx:{int(best.id)}"
                desc = (best.description or "").strip() or (
                    cat_lookup[int(best.category_id)].name
                    if best.category_id is not None and int(best.category_id) in cat_lookup
                    else (best.category_name or "Pengeluaran")
                )
                amt_d = to_money_decimal(best.amount)
                hints.append(
                    {
                        "hint_key": hint_key,
                        "code": "daily_spike_candidate",
                        "section_title": "Perlu Dicek",
                        "title": "Pengeluaran besar masuk Harian",
                        "message": (
                            f"{desc} ({format_rupiah(amt_d)} pada "
                            f"{format_indonesian_date(best.transaction_date)}) jauh di atas "
                            "belanja harian normal. Pindahkan ke Non-Harian?"
                        ),
                        "action_type": "mark_non_daily",
                        "action_label": "Pindahkan ke Non-Harian",
                        "transaction_id": int(best.id),
                        "amount": to_money_number(amt_d),
                        "date": best.transaction_date.isoformat(),
                    }
                )

        # 2. Indikasi transaksi ganda (kecuali split bill & template rutin)
        recurring_tx_ids: set[int] = set()
        if self.recurring_repo is not None:
            for occ in self.list_recurring_occurrences():
                if occ.status == "recorded" and occ.linked_transaction_id is not None:
                    recurring_tx_ids.add(int(occ.linked_transaction_id))

        dup_groups: dict[tuple[date, Decimal, int | None], list[Transaction]] = defaultdict(list)
        for tx in active_expenses:
            if tx.id is None:
                continue
            if getattr(tx, "split_bill_id", None) is not None:
                continue
            if int(tx.id) in recurring_tx_ids:
                continue
            key = (tx.transaction_date, to_money_decimal(tx.amount), tx.account_id)
            dup_groups[key].append(tx)

        dup_candidates: list[tuple[tuple[date, Decimal, int | None], list[Transaction], list[int], str]] = []
        for key, grp in dup_groups.items():
            if len(grp) < 2:
                continue
            dup_date, dup_amt_d, _ = key
            tx_ids = sorted(int(t.id) for t in grp if t.id is not None)
            hint_key = (
                f"possible_duplicate:{year}-{month:02d}:{dup_date.isoformat()}:"
                f"{int(round(float(dup_amt_d)))}:{','.join(map(str, tx_ids))}"
            )
            if hint_key in dismissed_keys:
                continue
            dup_candidates.append((key, grp, tx_ids, hint_key))
        if dup_candidates:
            (dup_date, dup_amt_d, _), grp, tx_ids, hint_key = max(
                dup_candidates,
                key=lambda item: (item[0][1] * Decimal(len(item[1])), item[0][0].toordinal()),
            )
            hints.append(
                {
                    "hint_key": hint_key,
                    "code": "possible_duplicate",
                    "section_title": "Perlu Dicek",
                    "title": "Ada catatan yang terlihat kembar",
                    "message": (
                        f"Ditemukan {len(grp)} pengeluaran sebesar {format_rupiah(dup_amt_d)} "
                        f"pada {format_indonesian_date(dup_date)} dari dompet yang sama. "
                        "Pastikan bukan dobel catat."
                    ),
                    "action_type": "review_duplicate",
                    "action_label": "Cek Transaksi",
                    "transaction_ids": tx_ids,
                    "date": dup_date.isoformat(),
                    "amount": to_money_number(dup_amt_d),
                }
            )

        # 3. Kategori "Lainnya" atau tanpa kategori terlalu besar (> 25% dan >= 2 transaksi)
        total_spent_d = sum(
            (to_money_decimal(tx.amount) for tx in active_expenses), Decimal("0.00")
        )
        uncat_names = {"lainnya", "lain-lain", "tanpa kategori", "uncategorized"}
        uncat_txs: list[Transaction] = []
        for tx in active_expenses:
            if tx.category_id is None:
                uncat_txs.append(tx)
                continue
            cname = (
                cat_lookup[int(tx.category_id)].name
                if int(tx.category_id) in cat_lookup
                else (tx.category_name or "")
            )
            if cname.strip().lower() in uncat_names:
                uncat_txs.append(tx)

        uncat_spent_d = sum(
            (to_money_decimal(tx.amount) for tx in uncat_txs), Decimal("0.00")
        )
        uncat_hint_key = f"uncategorized_heavy:{year}-{month:02d}:n:{len(uncat_txs)}"
        if (
            len(uncat_txs) >= 2
            and total_spent_d > Decimal("0.00")
            and uncat_spent_d * Decimal("100") > total_spent_d * Decimal("25")
            and uncat_hint_key not in dismissed_keys
        ):
            pct_val = round(float((uncat_spent_d * Decimal("100")) / total_spent_d))
            cat_id_hint = next(
                (int(tx.category_id) for tx in uncat_txs if tx.category_id is not None),
                None,
            )
            hints.append(
                {
                    "hint_key": uncat_hint_key,
                    "code": "uncategorized_heavy",
                    "section_title": "Perlu Dicek",
                    "title": "Kategori Lainnya terlalu besar",
                    "message": (
                        f"{len(uncat_txs)} transaksi ({pct_val}% pengeluaran) masih masuk "
                        "kategori Lainnya atau tanpa kategori. Rapikan agar ringkasan lebih jelas."
                    ),
                    "action_type": "filter_category",
                    "action_label": "Rapikan Kategori",
                    "category_id": cat_id_hint,
                    "tx_count": len(uncat_txs),
                }
            )

        # 4. Dompet lama belum disamakan dengan bank (> 14 hari)
        if self.account_repo is not None:
            active_accounts = self.list_accounts(active_only=True)
            earliest_activity: dict[int, date] = {}
            all_hist_txs = self.transaction_repo.list_by_date_range(
                date(2000, 1, 1), ref_date, include_deleted=False
            )
            for tx in all_hist_txs:
                if tx.account_id is not None:
                    aid = int(tx.account_id)
                    if aid not in earliest_activity or tx.transaction_date < earliest_activity[aid]:
                        earliest_activity[aid] = tx.transaction_date
            if self.income_repo is not None:
                all_hist_incs = self.income_repo.list_by_date_range(
                    date(2000, 1, 1), ref_date, include_deleted=False
                )
                for inc in all_hist_incs:
                    if not inc.is_deleted and inc.account_id is not None:
                        aid = int(inc.account_id)
                        if aid not in earliest_activity or inc.entry_date < earliest_activity[aid]:
                            earliest_activity[aid] = inc.entry_date

            stale_candidates: list[tuple[int, Any, str, str]] = []
            for acc in active_accounts:
                if acc.id is None:
                    continue
                aid = int(acc.id)
                if aid not in earliest_activity:
                    continue
                hint_key = f"stale_reconcile:{year}-{month:02d}:acc:{aid}"
                if hint_key in dismissed_keys:
                    continue
                recons = [
                    r
                    for r in self.list_reconciliations(account_id=aid)
                    if r.reconciliation_date <= ref_date
                ]
                if recons:
                    last_recon = max(recons, key=lambda r: r.reconciliation_date)
                    days_since = (ref_date - last_recon.reconciliation_date).days
                    reason_txt = f"terakhir dicocokkan {days_since} hari lalu"
                else:
                    earliest_dt = earliest_activity[aid]
                    days_since = (ref_date - earliest_dt).days
                    reason_txt = (
                        f"belum pernah dicocokkan sejak {format_indonesian_date(earliest_dt)}"
                    )
                if days_since > 14:
                    stale_candidates.append((days_since, acc, reason_txt, hint_key))

            if stale_candidates:
                days_since, acc, reason_txt, hint_key = max(
                    stale_candidates, key=lambda item: (item[0], item[1].name)
                )
                hints.append(
                    {
                        "hint_key": hint_key,
                        "code": "stale_reconcile",
                        "section_title": "Perlu Dicek",
                        "title": "Saldo dompet lama belum dicek",
                        "message": (
                            f"Dompet {acc.name} {reason_txt}. "
                            "Cocokkan dengan saldo bank supaya catatan tetap akurat."
                        ),
                        "action_type": "open_reconcile",
                        "action_label": "Samakan dengan Bank",
                        "account_id": int(acc.id),
                        "account_name": acc.name,
                        "days_since_reconcile": days_since,
                    }
                )

        return hints[:4]

