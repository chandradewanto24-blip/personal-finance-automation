"""Mixin analitik kategori, perbandingan MoM, dan drill-down transaksi kategori."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from models.domain import Category, Transaction
from utils.date_utils import (
    get_days_in_month,
    get_month_date_range,
    get_period_weeks,
    get_today_wib,
    resolve_effective_end_date,
    resolve_effective_start_date,
    resolve_elapsed_days,
    resolve_period_date_range,
    shift_year_month,
)
from utils.formatting import (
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
    ) -> dict[str, Any]:
        """Mengembalikan rincian target dan daftar seluruh transaksi satu kategori dalam satu bulan."""
        ref_date = as_of_date or get_today_wib()
        cat = self.category_repo.get_by_id(int(category_id))
        if cat is None:
            raise LookupError("Kategori tidak ditemukan.")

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
