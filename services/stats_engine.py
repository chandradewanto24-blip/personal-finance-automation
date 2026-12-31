"""Mesin analitik statistika murni untuk pengeluaran harian dan non-harian.

Modul ini tidak melakukan query database atau memanggil framework web sehingga
mudah diuji secara deterministik. Istilah teknis hanya dipakai pada nama file,
fungsi, dan variabel kode, sedangkan seluruh teks tampilan menggunakan bahasa
sehari-hari yang ramah.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from models.domain import BudgetAllocation, Category, MoneyAmount, Transaction
from utils.date_utils import (
    INDONESIAN_MONTHS_SHORT,
    INDONESIAN_WEEKDAYS,
    get_period_dates,
)
from utils.formatting import (
    format_rupiah,
    format_signed_rupiah,
    round_rupiah_half_up,
    to_money_decimal,
    to_money_number,
)

EWMA_ALPHA = Decimal("0.3")
EWMA_ONE_MINUS_ALPHA = Decimal("0.7")
MIN_ELAPSED_FOR_ANALYTICS = 4


def is_non_daily_expense(
    tx: Transaction,
    category_scope_map: dict[int, str] | None = None,
) -> bool:
    """Menentukan apakah transaksi pengeluaran termasuk kategori Non-Harian."""
    if tx.is_reward:
        return True
    if getattr(tx, "locked_pocket_id", None) is not None:
        return True
    if getattr(tx, "category_budget_scope", "daily") == "special":
        return True
    if tx.category_id is not None and category_scope_map is not None:
        if category_scope_map.get(int(tx.category_id)) == "special":
            return True
    return False


def _percentile(sorted_vals: list[float], p: float) -> float:
    """Menghitung persentil dengan interpolasi linear pada list terurut menaik."""
    n = len(sorted_vals)
    if n == 0:
        return 0.0
    if n == 1:
        return float(sorted_vals[0])
    pos = max(0.0, min(1.0, p)) * (n - 1)
    lo = int(pos)
    hi = min(n - 1, lo + 1)
    frac = pos - lo
    return float(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac)


def _format_rp_compact(amount: MoneyAmount | Decimal) -> str:
    """Format rupiah ringkas untuk kalimat penjelasan (mis. Rp31rb, Rp460rb, Rp1,25jt)."""
    d = to_money_decimal(amount)
    is_neg = d < Decimal("0.00")
    abs_val = int(abs(d).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    sign = "-" if is_neg else ""
    if abs_val == 0:
        return "Rp0"
    if abs_val < 1_000:
        return f"{sign}Rp{abs_val}"
    if abs_val < 1_000_000:
        whole_rb = abs_val // 1_000
        rem_100 = (abs_val % 1_000) // 100
        if whole_rb < 100 and rem_100 > 0:
            return f"{sign}Rp{whole_rb},{rem_100}rb"
        rounded_rb = (abs_val + 500) // 1_000
        if rounded_rb >= 1_000:
            return f"{sign}Rp1jt"
        return f"{sign}Rp{rounded_rb}rb"
    whole_jt = abs_val // 1_000_000
    rem_10k = (abs_val % 1_000_000) // 10_000
    if rem_10k == 0:
        return f"{sign}Rp{whole_jt}jt"
    frac = f"{rem_10k:02d}".rstrip("0")
    return f"{sign}Rp{whole_jt},{frac}jt"


def _short_date_label(d: date) -> str:
    return f"{d.day} {INDONESIAN_MONTHS_SHORT[d.month]}"


def compute_robust_daily_stats(
    elapsed_daily: list[tuple[date, Decimal]],
) -> dict[str, Any]:
    """Menghitung statistik harian tahan lonjakan dan mendeteksi hari belanja melonjak."""
    elapsed_days = len(elapsed_daily)
    has_enough_data = elapsed_days >= MIN_ELAPSED_FOR_ANALYTICS
    if elapsed_days == 0:
        return {
            "label": "Belanja normal/hari",
            "elapsed_days": 0,
            "has_enough_data": False,
            "median_daily": 0,
            "median_daily_formatted": format_rupiah(0),
            "mean_daily": 0,
            "mean_daily_formatted": format_rupiah(0),
            "q1": 0,
            "q3": 0,
            "iqr": 0,
            "upper_fence": 0,
            "mean_median_divergent": False,
            "spike_count": 0,
            "spike_days": [],
            "normal_spend_summary": "Belum ada hari berjalan pada periode ini.",
            "spike_summary": "",
        }

    vals = [float(amt) for _, amt in elapsed_daily]
    svals = sorted(vals)
    median_val = _percentile(svals, 0.5)
    mean_val = sum(vals) / len(vals)
    q1_val = _percentile(svals, 0.25)
    q3_val = _percentile(svals, 0.75)
    iqr_val = q3_val - q1_val

    base_fence = max(q3_val + 1.5 * iqr_val, median_val * 2.5)
    if iqr_val == 0.0 or median_val == 0.0:
        positive_vals = sorted([v for v in vals if v > 0.0])
        if not positive_vals:
            upper_fence = 0.0
        else:
            pos_median = _percentile(positive_vals, 0.5)
            pos_mad = _percentile(sorted(abs(x - pos_median) for x in positive_vals), 0.5)
            mad_fence = (
                pos_median + 3.5 * (1.4826 * pos_mad)
                if pos_mad > 0.0
                else pos_median * 2.5
            )
            upper_fence = max(base_fence, pos_median * 2.5, mad_fence)
    else:
        upper_fence = base_fence

    mean_median_divergent = bool(median_val > 0.0 and mean_val > median_val * 1.35)

    spike_days: list[dict[str, Any]] = []
    spike_date_set: set[date] = set()
    if has_enough_data and upper_fence > 0.0:
        raw_spikes = [
            (d, amt) for d, amt in elapsed_daily if float(amt) > upper_fence
        ]
        raw_spikes.sort(key=lambda item: (-float(item[1]), item[0]))
        for d, amt in raw_spikes:
            spike_date_set.add(d)
            amt_num = to_money_number(amt)
            spike_days.append(
                {
                    "date": d.isoformat(),
                    "date_label": _short_date_label(d),
                    "amount": amt_num,
                    "amount_formatted": format_rupiah(amt_num),
                    "amount_short": _format_rp_compact(amt_num),
                }
            )

    if mean_median_divergent:
        normal_spend_summary = (
            f"Belanja normal/hari {_format_rp_compact(median_val)} "
            f"(rata-rata naik ke {_format_rp_compact(mean_val)} karena ada hari lonjakan)."
        )
    else:
        normal_spend_summary = f"Belanja normal/hari {_format_rp_compact(median_val)}."

    if not has_enough_data:
        spike_summary = ""
    elif spike_days:
        non_spike_vals = sorted(
            [float(amt) for d, amt in elapsed_daily if d not in spike_date_set]
        )
        normal_median = _percentile(non_spike_vals, 0.5) if non_spike_vals else median_val
        top_items = [f"{s['date_label']} {s['amount_short']}" for s in spike_days[:2]]
        top_txt = ", ".join(top_items)
        if len(spike_days) > 2:
            top_txt = f"{top_txt} (+{len(spike_days) - 2} lainnya)"
        spike_summary = (
            f"{len(spike_days)} hari belanja melonjak ({top_txt}). "
            f"Tanpa hari lonjakan, belanja harian di kisaran {_format_rp_compact(normal_median)}/hari."
        )
    else:
        spike_summary = "Pola belanja harian stabil, belum ada hari lonjakan."

    median_num = to_money_number(median_val)
    mean_num = to_money_number(mean_val)
    return {
        "label": "Belanja normal/hari",
        "elapsed_days": elapsed_days,
        "has_enough_data": has_enough_data,
        "median_daily": median_num,
        "median_daily_formatted": format_rupiah(median_num),
        "mean_daily": mean_num,
        "mean_daily_formatted": format_rupiah(mean_num),
        "q1": to_money_number(q1_val),
        "q3": to_money_number(q3_val),
        "iqr": to_money_number(iqr_val),
        "upper_fence": to_money_number(upper_fence),
        "mean_median_divergent": mean_median_divergent,
        "spike_count": len(spike_days),
        "spike_days": spike_days,
        "normal_spend_summary": normal_spend_summary,
        "spike_summary": spike_summary,
    }


def compute_daily_series_and_projection(
    *,
    period_start: date,
    period_end: date,
    elapsed_days: int,
    period_status: str,
    as_of_date: date,
    daily_base_budget: MoneyAmount,
    total_daily_budget: MoneyAmount,
    daily_by_date: dict[date, Decimal],
    non_daily_by_date: dict[date, Decimal],
    spike_date_set: set[date],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Menyusun deret waktu harian (kumulatif, target ideal, MA-7, EWMA) dan perkiraan akhir periode."""
    all_dates = get_period_dates(period_start, period_end)
    daily_base_d = max(Decimal("0.00"), to_money_decimal(daily_base_budget))
    total_budget_d = max(Decimal("0.00"), to_money_decimal(total_daily_budget))

    series: list[dict[str, Any]] = []
    cumulative_d = Decimal("0.00")
    elapsed_vals: list[Decimal] = []
    ewma_d: Decimal | None = None

    for day_index, d in enumerate(all_dates, start=1):
        is_future = (period_status == "future") or (
            period_status == "current" and d > as_of_date
        )
        ideal_cum_d = daily_base_d * Decimal(day_index)

        if is_future:
            series.append(
                {
                    "date": d.isoformat(),
                    "day_label": _short_date_label(d),
                    "daily_spent": 0,
                    "non_daily_spent": 0,
                    "total_spent": 0,
                    "cumulative_daily": None,
                    "ideal_cumulative": to_money_number(ideal_cum_d),
                    "ma7_smoothed": None,
                    "ewma_smoothed": None,
                    "is_spike": False,
                    "is_future": True,
                }
            )
            continue

        d_amt = daily_by_date.get(d, Decimal("0.00"))
        nd_amt = non_daily_by_date.get(d, Decimal("0.00"))
        cumulative_d += d_amt
        elapsed_vals.append(d_amt)

        window = elapsed_vals[-7:]
        ma7_d = sum(window, Decimal("0.00")) / Decimal(len(window))
        if ewma_d is None:
            ewma_d = d_amt
        else:
            ewma_d = EWMA_ALPHA * d_amt + EWMA_ONE_MINUS_ALPHA * ewma_d

        series.append(
            {
                "date": d.isoformat(),
                "day_label": _short_date_label(d),
                "daily_spent": to_money_number(d_amt),
                "non_daily_spent": to_money_number(nd_amt),
                "total_spent": to_money_number(d_amt + nd_amt),
                "cumulative_daily": to_money_number(cumulative_d),
                "ideal_cumulative": to_money_number(ideal_cum_d),
                "ma7_smoothed": to_money_number(ma7_d),
                "ewma_smoothed": to_money_number(ewma_d),
                "is_spike": d in spike_date_set,
                "is_future": False,
            }
        )

    total_days = len(all_dates)
    actual_elapsed = len(elapsed_vals)
    remaining_days = max(0, total_days - actual_elapsed)
    has_enough_data = actual_elapsed >= MIN_ELAPSED_FOR_ANALYTICS

    if not has_enough_data:
        projection = {
            "total_days": total_days,
            "elapsed_days": actual_elapsed,
            "remaining_days": remaining_days,
            "has_enough_data": False,
            "projected_end_daily": None,
            "projected_end_daily_formatted": "",
            "projected_variance": None,
            "projected_variance_formatted": "",
            "safe_daily_remaining": None,
            "safe_daily_remaining_formatted": "",
            "status": "insufficient",
            "projection_message": (
                f"Baru {actual_elapsed} hari tercatat. Perkiraan muncul setelah minimal 4 hari."
            ),
        }
    else:
        ewma_latest = ewma_d if ewma_d is not None else Decimal("0.00")
        proj_end_d = cumulative_d + ewma_latest * Decimal(remaining_days)
        proj_var_d = total_budget_d - proj_end_d
        safe_rem_d = max(
            Decimal("0.00"),
            (total_budget_d - cumulative_d) / Decimal(max(1, remaining_days)),
        )
        proj_end_num = to_money_number(proj_end_d)
        proj_var_num = to_money_number(proj_var_d)
        safe_rem_num = to_money_number(Decimal(round_rupiah_half_up(safe_rem_d)))
        if proj_var_d >= Decimal("0.00"):
            status = "hemat"
            projection_message = (
                f"Perkiraan akhir periode: hemat {format_rupiah(proj_var_d)}."
            )
        else:
            status = "lewat"
            projection_message = (
                f"Perkiraan akhir periode: lewat {format_rupiah(abs(proj_var_d))}."
            )
        projection = {
            "total_days": total_days,
            "elapsed_days": actual_elapsed,
            "remaining_days": remaining_days,
            "has_enough_data": True,
            "projected_end_daily": proj_end_num,
            "projected_end_daily_formatted": format_rupiah(proj_end_num),
            "projected_variance": proj_var_num,
            "projected_variance_formatted": format_signed_rupiah(proj_var_num),
            "safe_daily_remaining": safe_rem_num,
            "safe_daily_remaining_formatted": format_rupiah(safe_rem_num),
            "status": status,
            "projection_message": projection_message,
        }

    return series, projection


def _resolve_category_allocation(
    alloc: BudgetAllocation | None,
    *,
    is_special: bool,
    monthly_budget_d: Decimal,
    is_whole_budget: bool,
) -> Decimal:
    if alloc is None:
        return Decimal("0.00")
    explicit_amt = to_money_decimal(alloc.allocated_amount)
    if is_special:
        return max(Decimal("0.00"), explicit_amt)
    if explicit_amt > Decimal("0.00"):
        return explicit_amt
    pct = float(alloc.percentage or 0)
    if pct > 0.0 and monthly_budget_d > Decimal("0.00"):
        if is_whole_budget and pct.is_integer():
            return Decimal((int(monthly_budget_d) * int(pct)) // 100)
        return (monthly_budget_d * Decimal(str(pct)) / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    return Decimal("0.00")


def compute_category_map_and_top_transactions(
    *,
    active_expenses: list[Transaction],
    prev_expenses: list[Transaction],
    categories: list[Category],
    allocations: list[BudgetAllocation],
    monthly_budget: MoneyAmount,
    elapsed_days: int | None = None,
    prev_active_days: int | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Menyusun peta pengeluaran kategori utuh (Harian + Non-Harian) dan 5 transaksi terbesar."""
    cat_lookup: dict[int, Category] = {
        int(c.id): c for c in categories if c.id is not None
    }
    cat_scope_map: dict[int, str] = {
        cid: ("special" if getattr(c, "budget_scope", "daily") == "special" else "daily")
        for cid, c in cat_lookup.items()
    }
    alloc_by_cat: dict[int, BudgetAllocation] = {
        int(a.category_id): a for a in allocations if a.category_id is not None
    }
    monthly_budget_d = max(Decimal("0.00"), to_money_decimal(monthly_budget))
    is_whole_budget = monthly_budget_d == monthly_budget_d.to_integral_value()

    def _cat_name(tx: Transaction) -> str:
        if tx.category_id is not None and int(tx.category_id) in cat_lookup:
            return cat_lookup[int(tx.category_id)].name
        return tx.category_name or "Tanpa Kategori"

    valid_expenses = [
        tx
        for tx in active_expenses
        if tx.deleted_at is None and tx.transaction_type == "expense"
    ]
    valid_prev_expenses = [
        tx
        for tx in prev_expenses
        if tx.deleted_at is None and tx.transaction_type == "expense"
    ]

    daily_totals: dict[int | None, Decimal] = defaultdict(lambda: Decimal("0.00"))
    daily_counts: dict[int | None, int] = defaultdict(int)
    non_daily_totals: dict[int | None, Decimal] = defaultdict(lambda: Decimal("0.00"))
    non_daily_counts: dict[int | None, int] = defaultdict(int)
    combined_totals: dict[int | None, Decimal] = defaultdict(lambda: Decimal("0.00"))
    cat_names: dict[int | None, str] = {
        cid: c.name for cid, c in cat_lookup.items()
    }

    daily_spent_d = Decimal("0.00")
    non_daily_spent_d = Decimal("0.00")

    for tx in valid_expenses:
        cid = int(tx.category_id) if tx.category_id is not None else None
        cname = _cat_name(tx)
        cat_names[cid] = cname
        amt_d = to_money_decimal(tx.amount)
        combined_totals[cid] += amt_d
        if is_non_daily_expense(tx, cat_scope_map):
            non_daily_totals[cid] += amt_d
            non_daily_counts[cid] += 1
            non_daily_spent_d += amt_d
        else:
            daily_totals[cid] += amt_d
            daily_counts[cid] += 1
            daily_spent_d += amt_d

    prev_daily_totals: dict[int | None, Decimal] = defaultdict(lambda: Decimal("0.00"))
    for tx in valid_prev_expenses:
        if not is_non_daily_expense(tx, cat_scope_map):
            cid = int(tx.category_id) if tx.category_id is not None else None
            prev_daily_totals[cid] += to_money_decimal(tx.amount)

    total_spent_d = daily_spent_d + non_daily_spent_d
    if total_spent_d > Decimal("0.00"):
        daily_pct = round(float((daily_spent_d * Decimal("100")) / total_spent_d), 1)
        non_daily_pct = max(0.0, round(100.0 - daily_pct, 1))
    else:
        daily_pct = 0.0
        non_daily_pct = 0.0

    daily_alloc_map: dict[int, Decimal] = {}
    special_alloc_map: dict[int, Decimal] = {}
    for cid, alloc in alloc_by_cat.items():
        is_spec = cat_scope_map.get(cid, "daily") == "special"
        amt_d = _resolve_category_allocation(
            alloc,
            is_special=is_spec,
            monthly_budget_d=monthly_budget_d,
            is_whole_budget=is_whole_budget,
        )
        if amt_d > Decimal("0.00"):
            if is_spec:
                special_alloc_map[cid] = amt_d
            else:
                daily_alloc_map[cid] = amt_d

    daily_categories: list[dict[str, Any]] = []
    daily_candidate_ids = set(daily_totals.keys()) | set(daily_alloc_map.keys())
    for cid in daily_candidate_ids:
        spent_d = daily_totals.get(cid, Decimal("0.00"))
        alloc_d = daily_alloc_map.get(cid, Decimal("0.00")) if cid is not None else Decimal("0.00")
        rem_d = alloc_d - spent_d
        used_pct = (
            round(float((spent_d * Decimal("100")) / alloc_d), 1)
            if alloc_d > Decimal("0.00")
            else 0.0
        )
        pct_of_total = (
            round(float((spent_d * Decimal("100")) / total_spent_d), 1)
            if total_spent_d > Decimal("0.00")
            else 0.0
        )
        prev_d = prev_daily_totals.get(cid, Decimal("0.00"))
        if prev_d > Decimal("0.00"):
            if elapsed_days is not None:
                if int(elapsed_days) < 7:
                    mom_delta_pct: float | None = None
                else:
                    cur_days = max(1, int(elapsed_days))
                    prev_days = max(
                        1, int(prev_active_days) if prev_active_days is not None else cur_days
                    )
                    cur_rate = spent_d / Decimal(cur_days)
                    prev_rate = prev_d / Decimal(prev_days)
                    mom_delta_pct = round(
                        float(((cur_rate - prev_rate) * Decimal("100")) / prev_rate), 1
                    )
            else:
                mom_delta_pct = round(
                    float(((spent_d - prev_d) * Decimal("100")) / prev_d), 1
                )
        else:
            mom_delta_pct = None
        daily_categories.append(
            {
                "category_id": cid,
                "category_name": cat_names.get(cid) or "Tanpa Kategori",
                "spent": to_money_number(spent_d),
                "spent_formatted": format_rupiah(spent_d),
                "allocated": to_money_number(alloc_d),
                "allocated_formatted": format_rupiah(alloc_d),
                "remaining": to_money_number(rem_d),
                "remaining_formatted": format_signed_rupiah(rem_d),
                "used_pct": used_pct,
                "is_over": bool(alloc_d > Decimal("0.00") and spent_d > alloc_d),
                "pct_of_total": pct_of_total,
                "mom_delta_pct": mom_delta_pct,
                "tx_count": daily_counts.get(cid, 0),
            }
        )
    daily_categories.sort(
        key=lambda r: (-float(r["spent"]), -float(r["allocated"]), r["category_name"])
    )

    non_daily_categories: list[dict[str, Any]] = []
    non_daily_candidate_ids = set(non_daily_totals.keys()) | set(special_alloc_map.keys())
    for cid in non_daily_candidate_ids:
        spent_d = non_daily_totals.get(cid, Decimal("0.00"))
        is_special_cat = cid is not None and cat_scope_map.get(cid, "daily") == "special"
        alloc_d = (
            special_alloc_map.get(cid, Decimal("0.00"))
            if is_special_cat
            else Decimal("0.00")
        )
        rem_d = alloc_d - spent_d
        used_pct = (
            round(float((spent_d * Decimal("100")) / alloc_d), 1)
            if alloc_d > Decimal("0.00")
            else 0.0
        )
        if alloc_d == Decimal("0.00"):
            status = "flexible"
            status_label = "Tanpa batas"
        elif spent_d > alloc_d:
            status = "over"
            status_label = f"Lewat {format_rupiah(spent_d - alloc_d)}"
        else:
            status = "safe"
            status_label = f"Sisa {format_rupiah(alloc_d - spent_d)}"
        pct_of_total = (
            round(float((spent_d * Decimal("100")) / total_spent_d), 1)
            if total_spent_d > Decimal("0.00")
            else 0.0
        )
        non_daily_categories.append(
            {
                "category_id": cid,
                "category_name": cat_names.get(cid) or "Tanpa Kategori",
                "spent": to_money_number(spent_d),
                "spent_formatted": format_rupiah(spent_d),
                "allocated": to_money_number(alloc_d),
                "allocated_formatted": format_rupiah(alloc_d),
                "remaining": to_money_number(rem_d),
                "remaining_formatted": format_signed_rupiah(rem_d),
                "used_pct": used_pct,
                "status": status,
                "status_label": status_label,
                "pct_of_total": pct_of_total,
                "tx_count": non_daily_counts.get(cid, 0),
            }
        )
    non_daily_categories.sort(
        key=lambda r: (-float(r["spent"]), -float(r["allocated"]), r["category_name"])
    )

    # Konsentrasi 80% gabungan Harian + Non-Harian
    if total_spent_d <= Decimal("0.00"):
        top_concentration_count = 0
        top_concentration_pct = 0.0
        top_concentration_summary = "Belum ada pengeluaran tercatat pada periode ini."
    else:
        ranked_combined = sorted(
            (
                (cat_names.get(cid) or "Tanpa Kategori", amt_d)
                for cid, amt_d in combined_totals.items()
                if amt_d > Decimal("0.00")
            ),
            key=lambda item: (-item[1], item[0]),
        )
        cum_d = Decimal("0.00")
        picked_names: list[str] = []
        for cname, amt_d in ranked_combined:
            cum_d += amt_d
            picked_names.append(cname)
            if cum_d * Decimal("100") >= total_spent_d * Decimal("80"):
                break
        top_concentration_count = len(picked_names)
        top_concentration_pct = round(
            float((cum_d * Decimal("100")) / total_spent_d), 1
        )
        if len(picked_names) <= 4:
            names_label = ", ".join(picked_names)
        else:
            names_label = f"{', '.join(picked_names[:3])}, dan {len(picked_names) - 3} lainnya"
        top_concentration_summary = (
            f"{top_concentration_count} kategori teratas ({names_label}) "
            f"menyerap {round(top_concentration_pct)}% pengeluaran."
        )

    # Top 5 transaksi terbesar (gabungan Harian & Non-Harian)
    sorted_txs = sorted(
        valid_expenses,
        key=lambda tx: (
            -to_money_decimal(tx.amount),
            -tx.transaction_date.toordinal(),
            -(tx.id or 0),
        ),
    )
    top_transactions: list[dict[str, Any]] = []
    for tx in sorted_txs[:5]:
        cname = _cat_name(tx)
        non_daily_flag = is_non_daily_expense(tx, cat_scope_map)
        amt_num = to_money_number(tx.amount)
        title = (tx.description or "").strip() or cname
        top_transactions.append(
            {
                "id": tx.id,
                "date": tx.transaction_date.isoformat(),
                "date_label": _short_date_label(tx.transaction_date),
                "title": title,
                "category_name": cname,
                "account_name": tx.account_name or "Tanpa Dompet",
                "amount": amt_num,
                "amount_formatted": format_rupiah(amt_num),
                "is_non_daily": non_daily_flag,
                "scope_label": "Non-Harian" if non_daily_flag else "Harian",
            }
        )

    category_map = {
        "total_spent": to_money_number(total_spent_d),
        "total_spent_formatted": format_rupiah(total_spent_d),
        "daily_spent": to_money_number(daily_spent_d),
        "daily_spent_formatted": format_rupiah(daily_spent_d),
        "daily_pct": daily_pct,
        "non_daily_spent": to_money_number(non_daily_spent_d),
        "non_daily_spent_formatted": format_rupiah(non_daily_spent_d),
        "non_daily_pct": non_daily_pct,
        "daily_categories": daily_categories,
        "non_daily_categories": non_daily_categories,
        "top_concentration_count": top_concentration_count,
        "top_concentration_pct": top_concentration_pct,
        "top_concentration_summary": top_concentration_summary,
    }
    return category_map, top_transactions


def compute_weekday_pattern(
    daily_samples: list[tuple[date, Decimal]],
    *,
    elapsed_days: int,
) -> tuple[list[dict[str, Any]], str]:
    """Menghitung pola pengeluaran Harian per hari (Senin sampai Minggu) berbasis median."""
    grouped: dict[int, list[float]] = defaultdict(list)
    for d, amt in daily_samples:
        grouped[d.weekday()].append(float(amt))

    pattern: list[dict[str, Any]] = []
    max_median = 0.0
    for idx in range(7):
        svals = sorted(grouped.get(idx, []))
        med = _percentile(svals, 0.5)
        q1 = _percentile(svals, 0.25)
        q3 = _percentile(svals, 0.75)
        if med > max_median:
            max_median = med
        pattern.append(
            {
                "weekday_index": idx,
                "weekday_label": INDONESIAN_WEEKDAYS[idx],
                "median_spent": to_money_number(med),
                "median_spent_formatted": format_rupiah(med),
                "q1_spent": to_money_number(q1),
                "q3_spent": to_money_number(q3),
                "sample_count": len(svals),
                "is_highest": False,
            }
        )

    if max_median > 0.0:
        for row in pattern:
            if float(row["median_spent"]) == to_money_number(max_median):
                row["is_highest"] = True

    total_samples = len(daily_samples)
    if total_samples < MIN_ELAPSED_FOR_ANALYTICS:
        summary = (
            f"Baru {total_samples} hari tercatat. Pola hari muncul setelah minimal 4 hari."
        )
    elif max_median <= 0.0:
        summary = "Belum ada pengeluaran harian untuk membaca pola hari."
    else:
        highest = next(row for row in pattern if row["is_highest"])
        hi_idx = int(highest["weekday_index"])
        workday_vals = sorted(
            [float(amt) for d, amt in daily_samples if d.weekday() < 5]
        )
        if hi_idx >= 5 and workday_vals:
            cmp_median = _percentile(workday_vals, 0.5)
            cmp_label = "di hari kerja"
        else:
            other_vals = sorted(
                [float(amt) for d, amt in daily_samples if d.weekday() != hi_idx]
            )
            cmp_median = _percentile(other_vals, 0.5) if other_vals else 0.0
            cmp_label = "di hari lain"
        summary = (
            f"{highest['weekday_label']} paling tinggi "
            f"(normal {_format_rp_compact(highest['median_spent'])} "
            f"vs {_format_rp_compact(cmp_median)} {cmp_label})."
        )

    return pattern, summary


def compute_money_flow(
    income_total: MoneyAmount | Decimal,
    daily_spent: MoneyAmount | Decimal,
    non_daily_spent: MoneyAmount | Decimal,
) -> dict[str, Any]:
    """Menghitung ringkasan aliran uang: Masuk -> Harian -> Non-Harian -> Tersimpan."""
    income_d = max(Decimal("0.00"), to_money_decimal(income_total))
    daily_d = max(Decimal("0.00"), to_money_decimal(daily_spent))
    non_daily_d = max(Decimal("0.00"), to_money_decimal(non_daily_spent))
    total_spent_d = daily_d + non_daily_d
    net_saved_d = income_d - total_spent_d

    has_income = income_d > Decimal("0.00")
    is_deficit = bool(has_income and total_spent_d > income_d)
    deficit_d = max(Decimal("0.00"), total_spent_d - income_d) if is_deficit else Decimal("0.00")
    saved_d = max(Decimal("0.00"), net_saved_d) if has_income else Decimal("0.00")

    if has_income:
        daily_pct = round(float((daily_d * Decimal("100")) / income_d), 1)
        non_daily_pct = round(float((non_daily_d * Decimal("100")) / income_d), 1)
        saved_pct: float | None = round(float((net_saved_d * Decimal("100")) / income_d), 1)
        if is_deficit and total_spent_d > Decimal("0.00"):
            deficit_bar_pct = round(float((deficit_d * Decimal("100")) / total_spent_d), 1)
            covered_pct = max(0.0, 100.0 - deficit_bar_pct)
            daily_bar_pct = round(covered_pct * float(daily_d / total_spent_d), 1)
            non_daily_bar_pct = max(0.0, round(covered_pct - daily_bar_pct, 1))
            saved_bar_pct = 0.0
        else:
            deficit_bar_pct = 0.0
            bar_base_d = max(income_d, total_spent_d)
            daily_bar_pct = round(float((daily_d * Decimal("100")) / bar_base_d), 1)
            non_daily_bar_pct = round(float((non_daily_d * Decimal("100")) / bar_base_d), 1)
            saved_bar_pct = max(0.0, round(100.0 - daily_bar_pct - non_daily_bar_pct, 1))
        if is_deficit:
            summary_label = (
                f"Pengeluaran lewat {format_rupiah(deficit_d)} dari pemasukan."
            )
        else:
            summary_label = (
                f"Tersimpan {format_rupiah(saved_d)} ({round(saved_pct)}%) dari pemasukan."
            )
    else:
        saved_pct = None
        deficit_bar_pct = 0.0
        if total_spent_d > Decimal("0.00"):
            daily_pct = round(float((daily_d * Decimal("100")) / total_spent_d), 1)
            non_daily_pct = max(0.0, round(100.0 - daily_pct, 1))
            daily_bar_pct = daily_pct
            non_daily_bar_pct = non_daily_pct
        else:
            daily_pct = 0.0
            non_daily_pct = 0.0
            daily_bar_pct = 0.0
            non_daily_bar_pct = 0.0
        saved_bar_pct = 0.0
        summary_label = (
            "Belum ada pemasukan tercatat. Batang menampilkan perbandingan Harian dan Non-Harian."
            if total_spent_d > Decimal("0.00")
            else "Belum ada pemasukan atau pengeluaran tercatat."
        )

    return {
        "income_total": to_money_number(income_d),
        "income_total_formatted": format_rupiah(income_d),
        "daily_spent": to_money_number(daily_d),
        "daily_spent_formatted": format_rupiah(daily_d),
        "non_daily_spent": to_money_number(non_daily_d),
        "non_daily_spent_formatted": format_rupiah(non_daily_d),
        "total_spent": to_money_number(total_spent_d),
        "total_spent_formatted": format_rupiah(total_spent_d),
        "net_saved": to_money_number(net_saved_d),
        "net_saved_formatted": format_signed_rupiah(net_saved_d),
        "saved_amount": to_money_number(saved_d),
        "saved_amount_formatted": format_rupiah(saved_d),
        "deficit_amount": to_money_number(deficit_d),
        "deficit_amount_formatted": format_rupiah(deficit_d),
        "has_income": has_income,
        "is_deficit": is_deficit,
        "daily_pct": daily_pct,
        "non_daily_pct": non_daily_pct,
        "saved_pct": saved_pct,
        "daily_bar_pct": daily_bar_pct,
        "non_daily_bar_pct": non_daily_bar_pct,
        "saved_bar_pct": saved_bar_pct,
        "deficit_bar_pct": deficit_bar_pct,
        "summary_label": summary_label,
    }


def compute_daily_discipline(
    daily_series: list[dict[str, Any]],
    daily_base_budget: MoneyAmount,
) -> dict[str, Any]:
    """Menyusun strip disiplin harian (Rp0, aman, lewat batas, belum lewat)."""
    base_d = max(Decimal("0.00"), to_money_decimal(daily_base_budget))
    safe_days = 0
    zero_spend_days = 0
    over_days = 0
    days: list[dict[str, Any]] = []

    for row in daily_series:
        is_future = bool(row.get("is_future", False))
        if is_future:
            days.append(
                {
                    "date": str(row.get("date") or ""),
                    "day_label": str(row.get("day_label") or ""),
                    "status": "future",
                    "daily_spent": 0,
                    "daily_spent_formatted": format_rupiah(0),
                }
            )
            continue

        amt_d = max(Decimal("0.00"), to_money_decimal(row.get("daily_spent", 0)))
        if amt_d == Decimal("0.00"):
            status = "zero"
            zero_spend_days += 1
        elif base_d <= Decimal("0.00") or amt_d <= base_d:
            status = "safe"
            safe_days += 1
        else:
            status = "over"
            over_days += 1

        amt_num = to_money_number(amt_d)
        days.append(
            {
                "date": str(row.get("date") or ""),
                "day_label": str(row.get("day_label") or ""),
                "status": status,
                "daily_spent": amt_num,
                "daily_spent_formatted": format_rupiah(amt_num),
            }
        )

    elapsed_days = safe_days + zero_spend_days + over_days
    compliant_days = safe_days + zero_spend_days
    compliant_pct = (
        round((compliant_days * 100.0) / elapsed_days, 1) if elapsed_days > 0 else 0.0
    )
    return {
        "safe_days": safe_days,
        "zero_spend_days": zero_spend_days,
        "over_days": over_days,
        "elapsed_days": elapsed_days,
        "compliant_days": compliant_days,
        "compliant_pct": compliant_pct,
        "daily_base_budget": to_money_number(base_d),
        "daily_base_budget_formatted": format_rupiah(base_d),
        "days": days,
    }


def compute_behavior_summary(
    category_map: dict[str, Any],
    elapsed_days: int,
) -> dict[str, Any]:
    """Merangkum pembagian Harian vs Non-Harian dan kategori paling berubah vs lalu."""
    top_mover: dict[str, Any] | None = None
    if int(elapsed_days) >= 7:
        candidates = [
            c
            for c in category_map.get("daily_categories", [])
            if int(c.get("tx_count", 0)) > 0
            and c.get("mom_delta_pct") is not None
            and float(c["mom_delta_pct"]) != 0.0
        ]
        if candidates:
            best = max(
                candidates,
                key=lambda c: (abs(float(c["mom_delta_pct"])), float(c.get("spent", 0))),
            )
            delta_val = float(best["mom_delta_pct"])
            top_mover = {
                "category_id": best.get("category_id"),
                "category_name": best.get("category_name") or "Tanpa Kategori",
                "mom_delta_pct": delta_val,
                "direction": "up" if delta_val > 0 else "down",
            }

    scope_split = {
        "daily_spent": category_map.get("daily_spent", 0),
        "daily_spent_formatted": category_map.get("daily_spent_formatted", format_rupiah(0)),
        "daily_pct": float(category_map.get("daily_pct", 0.0)),
        "non_daily_spent": category_map.get("non_daily_spent", 0),
        "non_daily_spent_formatted": category_map.get(
            "non_daily_spent_formatted", format_rupiah(0)
        ),
        "non_daily_pct": float(category_map.get("non_daily_pct", 0.0)),
    }
    return {
        "top_mover": top_mover,
        "scope_split": scope_split,
    }


def compute_period_trends(
    period_inputs: list[dict[str, Any]],
    *,
    limit: int | None = 4,
) -> list[dict[str, Any]]:
    """Menghitung tren multi-periode urut kronologis (default hingga 4 periode terakhir)."""
    sliced = period_inputs[-limit:] if (limit is not None and limit > 0) else period_inputs
    trends: list[dict[str, Any]] = []
    for item in sliced:
        income_d = to_money_decimal(item.get("income_total", 0))
        daily_d = to_money_decimal(item.get("daily_spent", 0))
        non_daily_d = to_money_decimal(item.get("non_daily_spent", 0))
        total_d = daily_d + non_daily_d
        net_saved_d = income_d - total_d

        if income_d > Decimal("0.00"):
            saved_pct: float | None = round(
                float((net_saved_d * Decimal("100")) / income_d), 1
            )
            if net_saved_d < Decimal("0.00"):
                saved_label = "Lewat pemasukan"
            else:
                saved_label = f"Tersimpan {round(saved_pct)}%"
        else:
            saved_pct = None
            saved_label = "Belum ada pemasukan"

        trends.append(
            {
                "year": int(item["year"]),
                "month": int(item["month"]),
                "period_label": str(item["period_label"]),
                "income_total": to_money_number(income_d),
                "income_total_formatted": format_rupiah(income_d),
                "daily_spent": to_money_number(daily_d),
                "daily_spent_formatted": format_rupiah(daily_d),
                "non_daily_spent": to_money_number(non_daily_d),
                "non_daily_spent_formatted": format_rupiah(non_daily_d),
                "total_spent": to_money_number(total_d),
                "total_spent_formatted": format_rupiah(total_d),
                "net_saved": to_money_number(net_saved_d),
                "net_saved_formatted": format_signed_rupiah(net_saved_d),
                "saved_pct": saved_pct,
                "saved_label": saved_label,
            }
        )
    return trends


def build_rich_analytics(
    *,
    period_start: date,
    period_end: date,
    period_status: str,
    as_of_date: date,
    daily_base_budget: MoneyAmount,
    total_daily_budget: MoneyAmount,
    active_expenses: list[Transaction],
    prev_expenses: list[Transaction],
    categories: list[Category],
    allocations: list[BudgetAllocation],
    weekday_samples: list[tuple[date, Decimal]] | None = None,
    period_inputs: list[dict[str, Any]] | None = None,
    prev_active_days: int | None = None,
    income_total: MoneyAmount | None = None,
) -> dict[str, Any]:
    """Orkestrasi seluruh perhitungan analitik statistika deterministik untuk satu periode."""
    cat_scope_map: dict[int, str] = {
        int(c.id): ("special" if getattr(c, "budget_scope", "daily") == "special" else "daily")
        for c in categories
        if c.id is not None
    }
    daily_by_date: dict[date, Decimal] = defaultdict(lambda: Decimal("0.00"))
    non_daily_by_date: dict[date, Decimal] = defaultdict(lambda: Decimal("0.00"))
    for tx in active_expenses:
        if tx.deleted_at is not None or tx.transaction_type != "expense":
            continue
        amt_d = to_money_decimal(tx.amount)
        if is_non_daily_expense(tx, cat_scope_map):
            non_daily_by_date[tx.transaction_date] += amt_d
        else:
            daily_by_date[tx.transaction_date] += amt_d

    elapsed_daily: list[tuple[date, Decimal]] = []
    for d in get_period_dates(period_start, period_end):
        if period_status == "future" or (period_status == "current" and d > as_of_date):
            continue
        elapsed_daily.append((d, daily_by_date.get(d, Decimal("0.00"))))

    daily_stats = compute_robust_daily_stats(elapsed_daily)
    spike_date_set = {date.fromisoformat(s["date"]) for s in daily_stats["spike_days"]}
    daily_series, projection = compute_daily_series_and_projection(
        period_start=period_start,
        period_end=period_end,
        elapsed_days=len(elapsed_daily),
        period_status=period_status,
        as_of_date=as_of_date,
        daily_base_budget=daily_base_budget,
        total_daily_budget=total_daily_budget,
        daily_by_date=daily_by_date,
        non_daily_by_date=non_daily_by_date,
        spike_date_set=spike_date_set,
    )
    category_map, top_transactions = compute_category_map_and_top_transactions(
        active_expenses=active_expenses,
        prev_expenses=prev_expenses,
        categories=categories,
        allocations=allocations,
        monthly_budget=total_daily_budget,
        elapsed_days=len(elapsed_daily),
        prev_active_days=prev_active_days,
    )
    effective_weekday_samples = (
        weekday_samples if weekday_samples is not None else elapsed_daily
    )
    weekday_pattern, weekday_summary = compute_weekday_pattern(
        effective_weekday_samples,
        elapsed_days=len(elapsed_daily),
    )
    period_trends = compute_period_trends(period_inputs or [])
    resolved_income = (
        income_total
        if income_total is not None
        else (period_trends[-1]["income_total"] if period_trends else 0)
    )
    money_flow = compute_money_flow(
        resolved_income,
        category_map["daily_spent"],
        category_map["non_daily_spent"],
    )
    discipline = compute_daily_discipline(daily_series, daily_base_budget)
    behavior = compute_behavior_summary(category_map, len(elapsed_daily))

    if period_trends:
        latest_trend = period_trends[-1]
        if latest_trend["income_total"] <= 0:
            current_period_saved_summary = "Belum ada pemasukan periode ini."
        elif latest_trend["net_saved"] < 0:
            current_period_saved_summary = "Pengeluaran lewat pemasukan periode ini."
        else:
            current_period_saved_summary = (
                f"Tersimpan {round(latest_trend['saved_pct'])}% dari pemasukan."
            )
    else:
        current_period_saved_summary = "Belum ada pemasukan periode ini."

    return {
        "daily_stats": daily_stats,
        "daily_series": daily_series,
        "projection": projection,
        "category_map": category_map,
        "top_transactions": top_transactions,
        "weekday_pattern": weekday_pattern,
        "weekday_summary": weekday_summary,
        "period_trends": period_trends,
        "current_period_saved_summary": current_period_saved_summary,
        "money_flow": money_flow,
        "discipline": discipline,
        "top_mover": behavior["top_mover"],
        "scope_split": behavior["scope_split"],
    }


def build_all_periods_analytics(
    *,
    period_entries: list[dict[str, Any]],
    all_expenses: list[Transaction],
    categories: list[Category],
    weekday_samples: list[tuple[date, Decimal]],
    date_range_label: str,
) -> dict[str, Any]:
    """Orkestrasi agregasi analitik lintas seluruh periode tercatat."""
    period_trends = compute_period_trends(period_entries, limit=None)
    total_income_d = sum(
        (to_money_decimal(item.get("income_total", 0)) for item in period_entries),
        Decimal("0.00"),
    )
    category_map, top_transactions = compute_category_map_and_top_transactions(
        active_expenses=all_expenses,
        prev_expenses=[],
        categories=categories,
        allocations=[],
        monthly_budget=0,
        elapsed_days=0,
    )
    money_flow = compute_money_flow(
        total_income_d,
        category_map["daily_spent"],
        category_map["non_daily_spent"],
    )
    daily_stats = compute_robust_daily_stats(weekday_samples)
    weekday_pattern, weekday_summary = compute_weekday_pattern(
        weekday_samples,
        elapsed_days=len(weekday_samples),
    )

    safe_days = sum(int(item.get("safe_days", 0)) for item in period_entries)
    zero_spend_days = sum(int(item.get("zero_spend_days", 0)) for item in period_entries)
    over_days = sum(int(item.get("over_days", 0)) for item in period_entries)
    elapsed_days = sum(int(item.get("elapsed_days", 0)) for item in period_entries)
    compliant_days = safe_days + zero_spend_days
    compliant_pct = (
        round((compliant_days * 100.0) / elapsed_days, 1) if elapsed_days > 0 else 0.0
    )

    behavior = compute_behavior_summary(category_map, 0)
    return {
        "period_count": len(period_entries),
        "date_range_label": date_range_label,
        "money_flow": money_flow,
        "discipline_summary": {
            "safe_days": safe_days,
            "zero_spend_days": zero_spend_days,
            "over_days": over_days,
            "elapsed_days": elapsed_days,
            "compliant_days": compliant_days,
            "compliant_pct": compliant_pct,
        },
        "daily_stats": daily_stats,
        "scope_split": behavior["scope_split"],
        "period_trends": period_trends,
        "category_map": category_map,
        "top_transactions": top_transactions,
        "weekday_pattern": weekday_pattern,
        "weekday_summary": weekday_summary,
    }
