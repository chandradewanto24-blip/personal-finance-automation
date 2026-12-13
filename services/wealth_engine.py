"""Mesin perhitungan deterministik untuk Mode Kekayaan (Net Worth, Arus Kas, Komposisi Aset, Goals, Progress, dan 6 Rasio Checkup).

Prinsip arsitektur:
- 100% bebas ketergantungan SQLite/FastAPI agar mudah diuji unit dan konsisten di semua backend.
- Seluruh nominal uang menggunakan aritmetika `Decimal` eksak 2 angka desimal (sen).
- Aman dari division-by-zero, NaN, maupun data kosong (mode bersih 0).
- Mendukung override fleksibel untuk Dana Darurat, Pendapatan Bulanan, dan Setoran Investasi/Tabungan.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_CEILING, Decimal
from typing import Any

from models.domain import (
    FinancialCheckupReport,
    FinancialGoal,
    FinancialRatioResult,
    NetWorthSnapshot,
    ReimbursementEntry,
    WealthAsset,
    WealthLiability,
)
from utils.date_utils import shift_year_month
from utils.formatting import (
    MoneyAmount,
    format_indonesian_date,
    format_month_year,
    format_percentage,
    format_rupiah,
    format_signed_rupiah,
    safe_float,
    to_money_decimal,
    to_money_number,
)


def compute_net_worth_breakdown(
    *,
    wallet_cash_balance: MoneyAmount,
    reimbursements: list[ReimbursementEntry],
    assets: list[WealthAsset],
    liabilities: list[WealthLiability],
    include_receivables: bool = True,
    include_payables: bool = True,
) -> dict[str, MoneyAmount]:
    """Menghitung rincian Kekayaan Bersih (Net Worth) secara deterministik dengan presisi 2 desimal."""
    def _remaining_debt(entry: ReimbursementEntry) -> Decimal:
        total_d = to_money_decimal(entry.reimbursable_amount)
        paid_d = to_money_decimal(getattr(entry, "paid_amount", 0))
        return max(Decimal("0.00"), total_d - paid_d)

    active_receivables_d = sum(
        (
            _remaining_debt(r)
            for r in reimbursements
            if r.deleted_at is None and r.status in ("open", "partial") and r.direction == "receivable"
        ),
        Decimal("0.00"),
    )
    active_payables_d = sum(
        (
            _remaining_debt(r)
            for r in reimbursements
            if r.deleted_at is None and r.status in ("open", "partial") and r.direction == "payable"
        ),
        Decimal("0.00"),
    )

    wallet_cash_d = to_money_decimal(wallet_cash_balance)
    liquid_assets_d = sum(
        (to_money_decimal(a.current_value) for a in assets if a.asset_group == "liquid"),
        Decimal("0.00"),
    )
    effective_receivables_d = active_receivables_d if include_receivables else Decimal("0.00")
    effective_payables_d = active_payables_d if include_payables else Decimal("0.00")

    cash_assets_d = wallet_cash_d + liquid_assets_d + effective_receivables_d
    investment_assets_d = sum(
        (to_money_decimal(a.current_value) for a in assets if a.asset_group == "investment"),
        Decimal("0.00"),
    )
    fixed_assets_d = sum(
        (to_money_decimal(a.current_value) for a in assets if a.asset_group == "fixed"),
        Decimal("0.00"),
    )
    total_assets_d = cash_assets_d + investment_assets_d + fixed_assets_d

    manual_short_term_d = sum(
        (to_money_decimal(l.remaining_amount) for l in liabilities if l.liability_group == "short_term"),
        Decimal("0.00"),
    )
    short_term_liabilities_d = effective_payables_d + manual_short_term_d
    long_term_liabilities_d = sum(
        (to_money_decimal(l.remaining_amount) for l in liabilities if l.liability_group == "long_term"),
        Decimal("0.00"),
    )
    total_liabilities_d = short_term_liabilities_d + long_term_liabilities_d
    net_worth_d = total_assets_d - total_liabilities_d
    monthly_installments_d = sum(
        (to_money_decimal(l.monthly_installment) for l in liabilities),
        Decimal("0.00"),
    )

    return {
        "wallet_cash_balance": to_money_number(wallet_cash_d),
        "liquid_assets": to_money_number(liquid_assets_d),
        "active_receivables": to_money_number(active_receivables_d),
        "included_receivables": to_money_number(effective_receivables_d),
        "include_receivables": bool(include_receivables),
        "cash_assets": to_money_number(cash_assets_d),
        "investment_assets": to_money_number(investment_assets_d),
        "fixed_assets": to_money_number(fixed_assets_d),
        "total_assets": to_money_number(total_assets_d),
        "active_payables": to_money_number(active_payables_d),
        "included_payables": to_money_number(effective_payables_d),
        "include_payables": bool(include_payables),
        "manual_short_term_liabilities": to_money_number(manual_short_term_d),
        "short_term_liabilities": to_money_number(short_term_liabilities_d),
        "long_term_liabilities": to_money_number(long_term_liabilities_d),
        "total_liabilities": to_money_number(total_liabilities_d),
        "net_worth": to_money_number(net_worth_d),
        "monthly_installments_total": to_money_number(monthly_installments_d),
    }


def compute_asset_composition(
    *,
    cash_assets: MoneyAmount,
    investment_assets: MoneyAmount,
    fixed_assets: MoneyAmount,
    total_liabilities: MoneyAmount,
) -> dict[str, Any]:
    """Menghitung komposisi aset (Kas Likuid, Investasi Produktif, Aset Tetap), rasio aset vs utang, dan 1 kalimat insight."""
    cash_actual_d = to_money_decimal(cash_assets)
    cash_pos_d = max(Decimal("0.00"), cash_actual_d)
    inv_d = max(Decimal("0.00"), to_money_decimal(investment_assets))
    fix_d = max(Decimal("0.00"), to_money_decimal(fixed_assets))
    liab_d = max(Decimal("0.00"), to_money_decimal(total_liabilities))

    total_pos_d = cash_pos_d + inv_d + fix_d
    total_assets_d = cash_actual_d + inv_d + fix_d
    net_worth_d = total_assets_d - liab_d

    if total_pos_d > Decimal("0.00"):
        cash_pct = safe_float(round((cash_pos_d * Decimal(100)) / total_pos_d, 1))
        inv_pct = safe_float(round((inv_d * Decimal(100)) / total_pos_d, 1))
        fix_pct = safe_float(round((fix_d * Decimal(100)) / total_pos_d, 1))
        productive_ratio_pct = inv_pct
    else:
        cash_pct = 0.0
        inv_pct = 0.0
        fix_pct = 0.0
        productive_ratio_pct = 0.0

    max_bar_d = max(total_pos_d, liab_d, Decimal("1.00"))
    assets_bar_pct = safe_float(round((total_pos_d * Decimal(100)) / max_bar_d, 1)) if total_pos_d > Decimal("0.00") else 0.0
    liabilities_bar_pct = safe_float(round((liab_d * Decimal(100)) / max_bar_d, 1)) if liab_d > Decimal("0.00") else 0.0
    debt_to_asset_pct = (
        safe_float(round((liab_d * Decimal(100)) / total_assets_d, 1))
        if total_assets_d > Decimal("0.00")
        else None
    )

    if total_pos_d <= Decimal("0.00"):
        insight = "Belum ada data aset tercatat. Tambahkan saldo dompet, investasi, atau aset tetap untuk melihat komposisi kekayaanmu."
        insight_tone = "neutral"
    elif productive_ratio_pct >= 40.0:
        insight = (
            f"Aset investasi produktifmu sudah kuat di {format_percentage(productive_ratio_pct)} "
            "dari total aset, bagus untuk pertumbuhan kekayaan jangka panjang."
        )
        insight_tone = "green"
    elif productive_ratio_pct >= 20.0:
        insight = (
            f"Porsi aset investasi produktifmu saat ini {format_percentage(productive_ratio_pct)} "
            "dari total aset; kamu bisa tambah pelan-pelan dari surplus kas bulanan."
        )
        insight_tone = "green"
    elif productive_ratio_pct > 0.0:
        insight = (
            f"Aset investasi produktifmu baru {format_percentage(productive_ratio_pct)} "
            "(mayoritas masih di kas atau aset tetap); pertimbangkan memindahkan sebagian kas berlebih ke instrumen produktif."
        )
        insight_tone = "yellow"
    else:
        insight = (
            "Saat ini seluruh asetmu masih di kas likuid atau aset tetap. "
            "Mulai alokasikan sebagian surplus ke aset investasi produktif setelah dana darurat aman."
        )
        insight_tone = "yellow"

    return {
        "cash_assets": to_money_number(cash_actual_d),
        "cash_assets_formatted": format_rupiah(cash_actual_d),
        "investment_assets": to_money_number(inv_d),
        "investment_assets_formatted": format_rupiah(inv_d),
        "fixed_assets": to_money_number(fix_d),
        "fixed_assets_formatted": format_rupiah(fix_d),
        "total_assets": to_money_number(total_assets_d),
        "total_assets_formatted": format_rupiah(total_assets_d),
        "total_liabilities": to_money_number(liab_d),
        "total_liabilities_formatted": format_rupiah(liab_d),
        "net_worth": to_money_number(net_worth_d),
        "net_worth_formatted": format_rupiah(net_worth_d),
        "cash_pct": cash_pct,
        "investment_pct": inv_pct,
        "fixed_pct": fix_pct,
        "productive_ratio_pct": productive_ratio_pct,
        "assets_bar_pct": assets_bar_pct,
        "liabilities_bar_pct": liabilities_bar_pct,
        "debt_to_asset_pct": debt_to_asset_pct,
        "debt_to_asset_formatted": (
            format_percentage(debt_to_asset_pct) if debt_to_asset_pct is not None else "0,0%"
        ),
        "insight": insight,
        "insight_tone": insight_tone,
        "segments": [
            {
                "key": "cash",
                "label": "Kas Likuid",
                "amount": to_money_number(cash_pos_d),
                "amount_formatted": format_rupiah(cash_actual_d),
                "pct": cash_pct,
                "color": "#0F766E",
            },
            {
                "key": "investment",
                "label": "Investasi Produktif",
                "amount": to_money_number(inv_d),
                "amount_formatted": format_rupiah(inv_d),
                "pct": inv_pct,
                "color": "#2563EB",
            },
            {
                "key": "fixed",
                "label": "Aset Tetap",
                "amount": to_money_number(fix_d),
                "amount_formatted": format_rupiah(fix_d),
                "pct": fix_pct,
                "color": "#D97706",
            },
        ],
    }


def compute_cash_flow_report(
    *,
    monthly_income: MoneyAmount,
    monthly_debt_payment: MoneyAmount,
    explicit_monthly_saving: MoneyAmount,
    effective_monthly_saving: MoneyAmount,
    monthly_living_expense: MoneyAmount,
    income_source_note: str = "",
    saving_source_note: str = "",
) -> dict[str, Any]:
    """Menyusun Laporan Arus Kas Bulanan (Cash Flow) lengkap dengan aliran 3 pos utama dan Surplus/Defisit Bersih."""
    inflow_d = max(Decimal("0.00"), to_money_decimal(monthly_income))
    debt_d = max(Decimal("0.00"), to_money_decimal(monthly_debt_payment))
    explicit_saving_d = max(Decimal("0.00"), to_money_decimal(explicit_monthly_saving))
    effective_saving_d = max(Decimal("0.00"), to_money_decimal(effective_monthly_saving))
    living_d = max(Decimal("0.00"), to_money_decimal(monthly_living_expense))

    # Gunakan setoran tabungan/investasi eksplisit (transfer tabungan atau override);
    # sisa setelah kewajiban, masa depan, dan biaya hidup menjadi Surplus/Defisit Bersih.
    future_d = explicit_saving_d
    total_allocated_d = debt_d + future_d + living_d
    net_surplus_d = inflow_d - total_allocated_d
    operating_surplus_d = inflow_d - debt_d - living_d

    # Basis persentase untuk diagram aliran uang: total kas masuk (atau total keluar bila kas masuk 0 / defisit)
    pct_base_d = inflow_d if inflow_d > Decimal("0.00") else total_allocated_d

    def _pct(val_d: Decimal) -> float:
        if pct_base_d <= Decimal("0.00"):
            return 0.0
        return safe_float(round((val_d * Decimal(100)) / pct_base_d, 1))

    debt_pct = _pct(debt_d)
    future_pct = _pct(future_d)
    living_pct = _pct(living_d)
    surplus_pct = _pct(net_surplus_d) if net_surplus_d > Decimal("0.00") else 0.0
    deficit_pct = _pct(abs(net_surplus_d)) if net_surplus_d < Decimal("0.00") else 0.0

    # Proporsi untuk Stacked Flow Bar (total bar selalu 100% agar proporsional)
    bar_denom_d = max(inflow_d, total_allocated_d)
    def _bar_pct(val_d: Decimal) -> float:
        if bar_denom_d <= Decimal("0.00") or val_d <= Decimal("0.00"):
            return 0.0
        return safe_float(round((val_d * Decimal(100)) / bar_denom_d, 1))

    flow_segments = [
        {
            "key": "debt",
            "label": "Kewajiban / Cicilan",
            "amount": to_money_number(debt_d),
            "amount_formatted": format_rupiah(debt_d),
            "pct_of_inflow": debt_pct,
            "bar_pct": _bar_pct(debt_d),
            "color": "#DC2626",
            "target_hint": "Target < 30%",
        },
        {
            "key": "future",
            "label": "Masa Depan (Tabungan & Investasi)",
            "amount": to_money_number(future_d),
            "amount_formatted": format_rupiah(future_d),
            "pct_of_inflow": future_pct,
            "bar_pct": _bar_pct(future_d),
            "color": "#2563EB",
            "target_hint": "Target >= 10% - 20%+",
        },
        {
            "key": "living",
            "label": "Biaya Hidup",
            "amount": to_money_number(living_d),
            "amount_formatted": format_rupiah(living_d),
            "pct_of_inflow": living_pct,
            "bar_pct": _bar_pct(living_d),
            "color": "#D97706",
            "target_hint": "Target < 60%",
        },
    ]
    if net_surplus_d > Decimal("0.00"):
        flow_segments.append(
            {
                "key": "surplus",
                "label": "Surplus Kas Bebas",
                "amount": to_money_number(net_surplus_d),
                "amount_formatted": format_rupiah(net_surplus_d),
                "pct_of_inflow": surplus_pct,
                "bar_pct": _bar_pct(net_surplus_d),
                "color": "#0F766E",
                "target_hint": "Siap ditabung atau diinvestasikan",
            }
        )

    if inflow_d == Decimal("0.00") and total_allocated_d == Decimal("0.00"):
        status_label = "Belum Ada Data"
        status_tone = "neutral"
        summary_note = "Catat pemasukan, pengeluaran, atau atur asumsi bulanan agar laporan arus kas langsung terisi."
    elif net_surplus_d > Decimal("0.00"):
        status_label = "Surplus Bersih"
        status_tone = "green"
        if future_d > Decimal("0.00"):
            summary_note = (
                f"Keren! Setelah bayar cicilan, alokasi masa depan {format_rupiah(future_d)}, dan biaya hidup, "
                f"masih tersisa surplus bersih {format_rupiah(net_surplus_d)}."
            )
        else:
            summary_note = (
                f"Arus kasmu surplus {format_rupiah(net_surplus_d)}. "
                "Kamu bisa alokasikan sebagian ke tabungan, dana darurat, atau investasi."
            )
    elif net_surplus_d == Decimal("0.00"):
        status_label = "Impas (Rp0)"
        status_tone = "yellow"
        summary_note = "Seluruh kas masuk sudah habis teralokasi tepat ke cicilan, tabungan/investasi, dan biaya hidup."
    else:
        status_label = "Defisit Kas"
        status_tone = "red"
        summary_note = (
            f"Total pengeluaran & alokasi melebihi kas masuk sebesar {format_rupiah(abs(net_surplus_d))}. "
            "Cek kembali pos biaya hidup atau cicilan bulan ini."
        )

    return {
        "total_inflow": to_money_number(inflow_d),
        "total_inflow_formatted": format_rupiah(inflow_d),
        "debt_obligations": to_money_number(debt_d),
        "debt_obligations_formatted": format_rupiah(debt_d),
        "debt_pct": debt_pct,
        "future_savings": to_money_number(future_d),
        "future_savings_formatted": format_rupiah(future_d),
        "future_pct": future_pct,
        "effective_monthly_saving": to_money_number(effective_saving_d),
        "effective_monthly_saving_formatted": format_rupiah(effective_saving_d),
        "living_expenses": to_money_number(living_d),
        "living_expenses_formatted": format_rupiah(living_d),
        "living_pct": living_pct,
        "total_outflow_and_allocations": to_money_number(total_allocated_d),
        "total_outflow_and_allocations_formatted": format_rupiah(total_allocated_d),
        "operating_surplus": to_money_number(operating_surplus_d),
        "operating_surplus_formatted": format_signed_rupiah(operating_surplus_d),
        "net_surplus": to_money_number(net_surplus_d),
        "net_surplus_formatted": format_signed_rupiah(net_surplus_d),
        "surplus_pct": surplus_pct,
        "deficit_pct": deficit_pct,
        "status_label": status_label,
        "status_tone": status_tone,
        "summary_note": summary_note,
        "income_source_note": income_source_note,
        "saving_source_note": saving_source_note,
        "flow_segments": flow_segments,
    }


def _format_months_duration(months: int) -> str:
    """Memformat jumlah bulan menjadi teks durasi santai Indonesia (mis. '1 tahun 4 bulan')."""
    if months <= 0:
        return "Sudah tercapai"
    years, rem_months = divmod(months, 12)
    if years == 0:
        return f"{rem_months} bulan lagi"
    if rem_months == 0:
        return f"{years} tahun lagi"
    return f"{years} tahun {rem_months} bulan lagi"


def evaluate_financial_goals(
    goals: list[FinancialGoal],
    *,
    avg_monthly_savings: MoneyAmount,
    reference_date: date,
    linked_balances: dict[str, dict[int, tuple[str, MoneyAmount]]] | None = None,
) -> list[dict[str, Any]]:
    """Menghitung progres %, sisa nominal, dan estimasi bulan/tahun tercapai untuk setiap Target Finansial."""
    avg_sav_d = max(Decimal("0.00"), to_money_decimal(avg_monthly_savings))
    links = linked_balances or {}
    accounts_map = links.get("accounts", {})
    pockets_map = links.get("pockets", {})
    assets_map = links.get("assets", {})
    results: list[dict[str, Any]] = []

    for goal in goals:
        target_d = to_money_decimal(goal.target_amount)
        curr_d = to_money_decimal(goal.current_amount)
        link_source_label = ""
        if goal.linked_account_id is not None and goal.linked_account_id in accounts_map:
            acc_name, acc_bal = accounts_map[goal.linked_account_id]
            curr_d = max(curr_d, to_money_decimal(acc_bal)) if to_money_decimal(acc_bal) >= Decimal("0.00") else curr_d
            link_source_label = f"Akun: {acc_name}"
        elif goal.linked_pocket_id is not None and goal.linked_pocket_id in pockets_map:
            pkt_name, pkt_rem = pockets_map[goal.linked_pocket_id]
            curr_d = max(curr_d, to_money_decimal(pkt_rem))
            link_source_label = f"Pos Terkunci: {pkt_name}"
        elif goal.linked_asset_id is not None and goal.linked_asset_id in assets_map:
            ast_name, ast_val = assets_map[goal.linked_asset_id]
            curr_d = max(curr_d, to_money_decimal(ast_val))
            link_source_label = f"Aset: {ast_name}"

        monthly_custom_d = to_money_decimal(goal.monthly_contribution)
        remaining_d = max(Decimal("0.00"), target_d - curr_d)
        is_completed = curr_d >= target_d and target_d > Decimal("0.00")
        progress_pct = (
            safe_float(round(min(Decimal("100.0"), (curr_d * Decimal(100)) / target_d), 1))
            if target_d > Decimal("0.00")
            else 0.0
        )

        if monthly_custom_d > Decimal("0.00"):
            rate_d = monthly_custom_d
            rate_source = "custom"
            rate_source_label = f"Setoran rutin {format_rupiah(rate_d)}/bln"
        elif avg_sav_d > Decimal("0.00"):
            rate_d = avg_sav_d
            rate_source = "surplus"
            rate_source_label = f"Estimasi surplus {format_rupiah(rate_d)}/bln"
        else:
            rate_d = Decimal("0.00")
            rate_source = "none"
            rate_source_label = "Belum ada setoran bulanan"

        estimated_months: int | None = None
        estimated_completion_date: str | None = None
        if is_completed:
            estimated_months = 0
            estimated_completion_date = reference_date.isoformat()
            estimated_completion_label = "Sudah Tercapai"
            duration_label = "Target terpenuhi"
            eta_tone = "green"
        elif rate_d > Decimal("0.00"):
            months_needed = max(
                1,
                int((remaining_d / rate_d).to_integral_value(rounding=ROUND_CEILING)),
            )
            estimated_months = months_needed
            if months_needed > 600:
                estimated_completion_label = "Lebih dari 50 tahun"
                duration_label = f"Sekitar {months_needed} bulan"
                eta_tone = "yellow"
            else:
                est_y, est_m = shift_year_month(reference_date.year, reference_date.month, months_needed)
                estimated_completion_date = f"{est_y:04d}-{est_m:02d}-01"
                estimated_completion_label = format_month_year(est_y, est_m)
                duration_label = _format_months_duration(months_needed)
                eta_tone = "green" if months_needed <= 24 else "neutral"
        else:
            estimated_completion_label = "Atur setoran bulanan"
            duration_label = "Isi target setoran per bulan atau catat surplus bulanan"
            eta_tone = "neutral"

        results.append(
            {
                "id": goal.id,
                "name": goal.name,
                "category": goal.category,
                "target_amount": to_money_number(target_d),
                "target_amount_formatted": format_rupiah(target_d),
                "current_amount": to_money_number(curr_d),
                "current_amount_formatted": format_rupiah(curr_d),
                "manual_current_amount": to_money_number(goal.current_amount),
                "remaining_amount": to_money_number(remaining_d),
                "remaining_amount_formatted": format_rupiah(remaining_d),
                "monthly_contribution": to_money_number(monthly_custom_d),
                "monthly_contribution_formatted": format_rupiah(monthly_custom_d),
                "effective_monthly_rate": to_money_number(rate_d),
                "effective_monthly_rate_formatted": format_rupiah(rate_d),
                "rate_source": rate_source,
                "rate_source_label": rate_source_label,
                "progress_pct": progress_pct,
                "is_completed": is_completed,
                "estimated_months": estimated_months,
                "estimated_completion_date": estimated_completion_date,
                "estimated_completion_label": estimated_completion_label,
                "duration_label": duration_label,
                "eta_tone": eta_tone,
                "target_date": goal.target_date.isoformat() if goal.target_date else None,
                "target_date_label": format_indonesian_date(goal.target_date) if goal.target_date else "",
                "notes": goal.notes or "",
                "linked_account_id": goal.linked_account_id,
                "linked_pocket_id": goal.linked_pocket_id,
                "linked_asset_id": goal.linked_asset_id,
                "link_source_label": link_source_label,
            }
        )

    return results


def compute_snapshot_growth_series(snapshots: list[NetWorthSnapshot]) -> list[dict[str, Any]]:
    """Menghitung seri pertumbuhan Net Worth bulanan (selisih rupiah & % growth antar bulan)."""
    ordered = sorted(snapshots, key=lambda s: (s.year, s.month))
    series: list[dict[str, Any]] = []
    prev_nw_d: Decimal | None = None

    for snap in ordered:
        curr_nw_d = to_money_decimal(snap.net_worth)
        delta_amount: MoneyAmount | None = None
        growth_pct: float | None = None
        if prev_nw_d is not None:
            delta_d = curr_nw_d - prev_nw_d
            delta_amount = to_money_number(delta_d)
            if prev_nw_d != Decimal("0.00"):
                pct_dec = (delta_d * Decimal(100)) / abs(prev_nw_d)
                growth_pct = safe_float(round(pct_dec, 2))
        prev_nw_d = curr_nw_d

        series.append(
            {
                "id": snap.id,
                "year": snap.year,
                "month": snap.month,
                "label": format_month_year(snap.year, snap.month),
                "short_label": f"{snap.month:02d}/{str(snap.year)[-2:]}",
                "snapshot_date": snap.snapshot_date.isoformat(),
                "cash_assets": to_money_number(snap.cash_assets),
                "investment_assets": to_money_number(snap.investment_assets),
                "fixed_assets": to_money_number(snap.fixed_assets),
                "total_assets": to_money_number(snap.total_assets),
                "short_term_liabilities": to_money_number(snap.short_term_liabilities),
                "long_term_liabilities": to_money_number(snap.long_term_liabilities),
                "total_liabilities": to_money_number(snap.total_liabilities),
                "net_worth": to_money_number(curr_nw_d),
                "delta_amount": delta_amount,
                "growth_pct": growth_pct,
                "notes": snap.notes or "",
            }
        )
    return series


def evaluate_financial_checkup(
    *,
    auto_monthly_income: MoneyAmount,
    auto_monthly_living_expense: MoneyAmount,
    auto_monthly_expense_basis: MoneyAmount,
    auto_monthly_debt_payment: MoneyAmount,
    auto_monthly_saving_transfer: MoneyAmount,
    auto_emergency_fund_balance: MoneyAmount,
    total_assets: MoneyAmount,
    total_liabilities: MoneyAmount,
    emergency_fund_override: MoneyAmount | None = None,
    monthly_income_override: MoneyAmount | None = None,
    monthly_saving_override: MoneyAmount | None = None,
    monthly_expense_override: MoneyAmount | None = None,
) -> FinancialCheckupReport:
    """Menghitung Arus Kas & 6 Rasio Financial Checkup Otomatis beserta skor kesehatan 0 sampai 100.

    6 Rasio wajib:
    1. Kecukupan Dana Darurat (target >= 6x pengeluaran bulanan)
    2. Arus Kas Bersih (target Positif > Rp0)
    3. Rasio Cicilan vs Pendapatan (target < 30%)
    4. Rasio Investasi & Tabungan (target >= 10% sampai 20%+)
    5. Rasio Biaya Hidup (target < 60%)
    6. Rasio Solvabilitas Aset / Utang (target > 100% atau bebas utang)
    """
    if monthly_income_override is not None:
        income_d = max(Decimal("0.00"), to_money_decimal(monthly_income_override))
        income_note = "Memakai nominal asumsi pendapatan bulanan buatanmu."
    else:
        income_d = max(Decimal("0.00"), to_money_decimal(auto_monthly_income))
        income_note = "Otomatis dari total pemasukan tercatat bulan aktif."

    debt_d = max(Decimal("0.00"), to_money_decimal(auto_monthly_debt_payment))
    if monthly_expense_override is not None:
        living_d = max(Decimal("0.00"), to_money_decimal(monthly_expense_override))
        expense_basis_d = living_d + debt_d
    else:
        living_d = max(Decimal("0.00"), to_money_decimal(auto_monthly_living_expense))
        expense_basis_d = max(Decimal("0.00"), to_money_decimal(auto_monthly_expense_basis)) + debt_d

    net_cash_flow_d = income_d - living_d - debt_d

    if emergency_fund_override is not None:
        emergency_fund_d = max(Decimal("0.00"), to_money_decimal(emergency_fund_override))
        emergency_note = "Memakai nominal khusus Dana Darurat yang kamu atur."
    else:
        emergency_fund_d = max(Decimal("0.00"), to_money_decimal(auto_emergency_fund_balance))
        emergency_note = "Otomatis dari saldo Dana Cair + Tabungan di Dompet (bisa di-override bila tercampur uang jajan)."

    auto_sav_d = max(Decimal("0.00"), to_money_decimal(auto_monthly_saving_transfer))
    if monthly_saving_override is not None:
        saving_d = max(Decimal("0.00"), to_money_decimal(monthly_saving_override))
        saving_note = "Memakai nominal asumsi setoran investasi & tabungan buatanmu."
    elif auto_sav_d > Decimal("0.00"):
        saving_d = auto_sav_d
        saving_note = "Otomatis dari transfer ke akun Tabungan pada bulan aktif."
    elif net_cash_flow_d > Decimal("0.00"):
        saving_d = net_cash_flow_d
        saving_note = "Estimasi otomatis dari surplus arus kas bulan ini (belum ada transfer tabungan tercatat)."
    else:
        saving_d = Decimal("0.00")
        saving_note = "Belum ada transfer tabungan atau surplus arus kas positif bulan ini."

    total_assets_d = to_money_decimal(total_assets)
    total_liab_d = to_money_decimal(total_liabilities)

    ratios: list[FinancialRatioResult] = []

    # 1. Kecukupan Dana Darurat (target >= 6x pengeluaran bulanan)
    if expense_basis_d <= Decimal("0.00"):
        ratios.append(
            FinancialRatioResult(
                key="emergency_fund",
                label="Kecukupan Dana Darurat",
                raw_value=None,
                formatted_value="Belum Ada Data",
                target_label=">= 6x pengeluaran",
                status_label="Belum Ada Data",
                status_tone="neutral",
                score=None,
                summary="Catat pengeluaran atau atur target budget dulu supaya kebutuhan dana darurat bisa dihitung.",
                tip="Sisihkan dana darurat terpisah dari rekening harian supaya tidak terpakai jajan.",
                formula="Dana Darurat / Pengeluaran Bulanan",
            )
        )
    else:
        ef_dec = emergency_fund_d / expense_basis_d
        ef_val = safe_float(round(ef_dec, 1))
        if ef_dec >= Decimal("6"):
            ef_st, ef_tone, ef_score = "Sehat", "green", 100
            ef_tip = "Mantap! Cadangan dana daruratmu sudah cukup kuat untuk menghadapi kondisi tak terduga."
        elif ef_dec >= Decimal("3"):
            ef_st, ef_tone, ef_score = "Waspada", "yellow", 60
            gap_d = max(Decimal("0.00"), Decimal("6") * expense_basis_d - emergency_fund_d)
            ef_tip = f"Sudah lumayan aman, tambah sekitar {format_rupiah(gap_d)} lagi untuk mencapai target ideal 6x."
        else:
            ef_st, ef_tone, ef_score = "Perlu Perbaikan", "red", 20
            gap_d = max(Decimal("0.00"), Decimal("6") * expense_basis_d - emergency_fund_d)
            ef_tip = f"Prioritaskan bangun dana darurat dulu. Kekurangan menuju 6x pengeluaran sekitar {format_rupiah(gap_d)}."
        ratios.append(
            FinancialRatioResult(
                key="emergency_fund",
                label="Kecukupan Dana Darurat",
                raw_value=ef_val,
                formatted_value=f"{ef_val:.1f}x".replace(".", ","),
                target_label=">= 6x pengeluaran",
                status_label=ef_st,
                status_tone=ef_tone,
                score=ef_score,
                summary=f"Dana darurat {format_rupiah(emergency_fund_d)} dibanding kebutuhan {format_rupiah(expense_basis_d)}/bulan.",
                tip=ef_tip,
                formula="Dana Darurat / Pengeluaran Bulanan",
            )
        )

    # 2. Arus Kas Bersih (target Positif)
    if income_d == Decimal("0.00") and living_d == Decimal("0.00") and debt_d == Decimal("0.00"):
        ratios.append(
            FinancialRatioResult(
                key="net_cash_flow",
                label="Arus Kas Bersih",
                raw_value=None,
                formatted_value="Belum Ada Data",
                target_label="Positif (> Rp0)",
                status_label="Belum Ada Data",
                status_tone="neutral",
                score=None,
                summary="Catat pemasukan dan pengeluaran bulan ini atau isi asumsi bulanan untuk melihat arus kas.",
                tip="Pastikan pemasukan selalu lebih besar daripada total pengeluaran dan cicilan.",
                formula="Pendapatan - Biaya Hidup - Cicilan",
            )
        )
    else:
        if net_cash_flow_d > Decimal("0.00"):
            cf_st, cf_tone, cf_score = "Sehat", "green", 100
            cf_fmt = f"+{format_rupiah(net_cash_flow_d)}"
            cf_tip = "Arus kas positif! Arahkan sebagian surplus ini ke dana darurat atau investasi rutin."
        elif net_cash_flow_d == Decimal("0.00"):
            cf_st, cf_tone, cf_score = "Waspada", "yellow", 60
            cf_fmt = format_rupiah(0)
            cf_tip = "Arus kas pas-pasan (impas). Coba sisihkan minimal 10% pendapatan sebelum dipakai belanja."
        else:
            cf_st, cf_tone, cf_score = "Perlu Perbaikan", "red", 20
            cf_fmt = format_rupiah(net_cash_flow_d)
            cf_tip = "Pengeluaran dan cicilan melebihi pendapatan. Evaluasi pos gaya hidup atau pakai Mode Hemat."
        ratios.append(
            FinancialRatioResult(
                key="net_cash_flow",
                label="Arus Kas Bersih",
                raw_value=to_money_number(net_cash_flow_d),
                formatted_value=cf_fmt,
                target_label="Positif (> Rp0)",
                status_label=cf_st,
                status_tone=cf_tone,
                score=cf_score,
                summary=(
                    f"Pendapatan {format_rupiah(income_d)} dikurangi biaya hidup {format_rupiah(living_d)} "
                    f"dan cicilan {format_rupiah(debt_d)}."
                ),
                tip=cf_tip,
                formula="Pendapatan - Biaya Hidup - Cicilan",
            )
        )

    # 3. Rasio Cicilan vs Pendapatan (target < 30%)
    if income_d <= Decimal("0.00"):
        if debt_d == Decimal("0.00"):
            ratios.append(
                FinancialRatioResult(
                    key="debt_service_ratio",
                    label="Rasio Cicilan vs Pendapatan",
                    raw_value=None,
                    formatted_value="Belum Ada Data",
                    target_label="< 30%",
                    status_label="Belum Ada Data",
                    status_tone="neutral",
                    score=None,
                    summary="Belum ada data pendapatan bulanan dan tidak ada cicilan tercatat.",
                    tip="Isi pemasukan bulanan atau asumsi pendapatan agar rasio cicilan bisa dihitung.",
                    formula="(Total Cicilan Bulanan / Pendapatan) x 100%",
                )
            )
        else:
            ratios.append(
                FinancialRatioResult(
                    key="debt_service_ratio",
                    label="Rasio Cicilan vs Pendapatan",
                    raw_value=100.0,
                    formatted_value="> 100%",
                    target_label="< 30%",
                    status_label="Perlu Perbaikan",
                    status_tone="red",
                    score=20,
                    summary=f"Ada cicilan {format_rupiah(debt_d)}/bulan tetapi pendapatan bulanan masih Rp0.",
                    tip="Catat pemasukan atau isi asumsi pendapatan bulanan, lalu pastikan beban cicilan tetap di bawah 30%.",
                    formula="(Total Cicilan Bulanan / Pendapatan) x 100%",
                )
            )
    else:
        dsr_dec = (debt_d * Decimal(100)) / income_d
        dsr_val = safe_float(round(dsr_dec, 1))
        if dsr_dec < Decimal("30"):
            dsr_st, dsr_tone, dsr_score = "Sehat", "green", 100
            dsr_tip = (
                "Keren, kamu bebas cicilan bulanan!"
                if debt_d == Decimal("0.00")
                else "Porsi cicilan masih aman di bawah 30% pendapatan."
            )
        elif dsr_dec <= Decimal("40"):
            dsr_st, dsr_tone, dsr_score = "Waspada", "yellow", 60
            dsr_tip = "Beban cicilan mulai padat (30% sampai 40%). Hindari ambil cicilan baru dulu."
        else:
            dsr_st, dsr_tone, dsr_score = "Perlu Perbaikan", "red", 20
            dsr_tip = "Cicilan terlalu berat (> 40%). Fokus lunasi utang berbunga paling tinggi lebih dulu."
        ratios.append(
            FinancialRatioResult(
                key="debt_service_ratio",
                label="Rasio Cicilan vs Pendapatan",
                raw_value=dsr_val,
                formatted_value=format_percentage(dsr_val),
                target_label="< 30%",
                status_label=dsr_st,
                status_tone=dsr_tone,
                score=dsr_score,
                summary=f"Total cicilan {format_rupiah(debt_d)} dari pendapatan {format_rupiah(income_d)}/bulan.",
                tip=dsr_tip,
                formula="(Total Cicilan Bulanan / Pendapatan) x 100%",
            )
        )

    # 4. Rasio Investasi & Tabungan (target 10% - 20% atau lebih)
    if income_d <= Decimal("0.00"):
        ratios.append(
            FinancialRatioResult(
                key="saving_investment_ratio",
                label="Rasio Investasi & Tabungan",
                raw_value=None,
                formatted_value="Belum Ada Data",
                target_label=">= 10% - 20%+",
                status_label="Belum Ada Data",
                status_tone="neutral",
                score=None,
                summary="Catat pendapatan bulanan dulu untuk mengevaluasi porsi tabungan & investasi.",
                tip="Biasakan sisihkan minimal 10% sampai 20% gaji di awal bulan sebelum belanja.",
                formula="(Tabungan & Investasi Bulanan / Pendapatan) x 100%",
            )
        )
    else:
        sav_dec = (saving_d * Decimal(100)) / income_d
        sav_val = safe_float(round(sav_dec, 1))
        if sav_dec >= Decimal("20"):
            sav_st, sav_tone, sav_score = "Sehat", "green", 100
            sav_tip = "Sangat ideal! Porsi tabungan & investasimu sudah melampaui 20% pendapatan."
        elif sav_dec >= Decimal("10"):
            sav_st, sav_tone, sav_score = "Sehat", "green", 100
            sav_tip = "Sudah masuk rentang sehat 10% sampai 20%. Pertahankan dan naikkan pelan-pelan bila memungkinkan."
        elif sav_dec >= Decimal("5"):
            sav_st, sav_tone, sav_score = "Waspada", "yellow", 60
            sav_tip = "Porsi tabungan masih di bawah 10%. Coba otomatisasi transfer tabungan saat gajian."
        else:
            sav_st, sav_tone, sav_score = "Perlu Perbaikan", "red", 20
            sav_tip = "Tabungan & investasi masih sangat tipis (< 5%). Mulai dari nominal kecil yang konsisten tiap bulan."
        ratios.append(
            FinancialRatioResult(
                key="saving_investment_ratio",
                label="Rasio Investasi & Tabungan",
                raw_value=sav_val,
                formatted_value=format_percentage(sav_val),
                target_label=">= 10% - 20%+",
                status_label=sav_st,
                status_tone=sav_tone,
                score=sav_score,
                summary=f"Setoran/surplus {format_rupiah(saving_d)} dari pendapatan {format_rupiah(income_d)}/bulan.",
                tip=sav_tip,
                formula="(Tabungan & Investasi Bulanan / Pendapatan) x 100%",
            )
        )

    # 5. Rasio Biaya Hidup (target < 60%)
    if income_d <= Decimal("0.00"):
        ratios.append(
            FinancialRatioResult(
                key="living_cost_ratio",
                label="Rasio Biaya Hidup",
                raw_value=None,
                formatted_value="Belum Ada Data",
                target_label="< 60%",
                status_label="Belum Ada Data",
                status_tone="neutral",
                score=None,
                summary="Catat pendapatan bulanan atau atur asumsi pendapatan agar rasio biaya hidup bisa dihitung.",
                tip="Jaga biaya hidup rutin di bawah 60% pendapatan agar ruang menabung tetap lega.",
                formula="(Biaya Hidup Bulanan / Pendapatan) x 100%",
            )
        )
    else:
        liv_dec = (living_d * Decimal(100)) / income_d
        liv_val = safe_float(round(liv_dec, 1))
        if liv_dec < Decimal("60"):
            liv_st, liv_tone, liv_score = "Sehat", "green", 100
            liv_tip = "Pengeluaran biaya hidupmu terjaga rapi di bawah 60% pendapatan."
        elif liv_dec <= Decimal("75"):
            liv_st, liv_tone, liv_score = "Waspada", "yellow", 60
            liv_tip = "Biaya hidup mulai agak tinggi (60% sampai 75%). Cek kategori pengeluaran terbesar di Dashboard."
        else:
            liv_st, liv_tone, liv_score = "Perlu Perbaikan", "red", 20
            liv_tip = "Biaya hidup melebihi 75% pendapatan. Coba aktifkan preset Mode Hemat di Budget Planner."
        ratios.append(
            FinancialRatioResult(
                key="living_cost_ratio",
                label="Rasio Biaya Hidup",
                raw_value=liv_val,
                formatted_value=format_percentage(liv_val),
                target_label="< 60%",
                status_label=liv_st,
                status_tone=liv_tone,
                score=liv_score,
                summary=f"Pengeluaran {format_rupiah(living_d)} dari pendapatan {format_rupiah(income_d)}/bulan.",
                tip=liv_tip,
                formula="(Biaya Hidup Bulanan / Pendapatan) x 100%",
            )
        )

    # 6. Rasio Solvabilitas Aset / Utang (target > 100%)
    if total_assets_d == Decimal("0.00") and total_liab_d == Decimal("0.00"):
        ratios.append(
            FinancialRatioResult(
                key="solvency_ratio",
                label="Rasio Solvabilitas (Aset/Utang)",
                raw_value=None,
                formatted_value="Belum Ada Data",
                target_label="> 100%",
                status_label="Belum Ada Data",
                status_tone="neutral",
                score=None,
                summary="Tambahkan saldo dompet, aset, atau utang untuk melihat daya tutup aset terhadap utang.",
                tip="Usahakan total aset selalu jauh lebih besar daripada total utang.",
                formula="(Total Aset / Total Utang) x 100%",
            )
        )
    elif total_liab_d <= Decimal("0.00"):
        if total_assets_d > Decimal("0.00"):
            ratios.append(
                FinancialRatioResult(
                    key="solvency_ratio",
                    label="Rasio Solvabilitas (Aset/Utang)",
                    raw_value=None,
                    formatted_value="Bebas Utang",
                    target_label="> 100%",
                    status_label="Sehat",
                    status_tone="green",
                    score=100,
                    summary=f"Total aset {format_rupiah(total_assets_d)} dengan total utang Rp0 (100% milik sendiri).",
                    tip="Posisi neraca super kuat! Teruskan akumulasi aset produktif dan investasi.",
                    formula="(Total Aset / Total Utang) x 100%",
                )
            )
        else:
            ratios.append(
                FinancialRatioResult(
                    key="solvency_ratio",
                    label="Rasio Solvabilitas (Aset/Utang)",
                    raw_value=0.0,
                    formatted_value="0,0%",
                    target_label="> 100%",
                    status_label="Perlu Perbaikan",
                    status_tone="red",
                    score=20,
                    summary=f"Total aset bernilai negatif ({format_rupiah(total_assets_d)}).",
                    tip="Pulihkan saldo kas ke posisi positif terlebih dahulu.",
                    formula="(Total Aset / Total Utang) x 100%",
                )
            )
    else:
        solv_dec = (total_assets_d * Decimal(100)) / total_liab_d
        solv_val = safe_float(round(solv_dec, 1))
        if solv_dec > Decimal("100"):
            solv_st, solv_tone, solv_score = "Sehat", "green", 100
            solv_tip = "Total asetmu lebih besar dari seluruh utang, artinya kekayaan bersih berada di zona positif."
        elif solv_dec >= Decimal("80"):
            solv_st, solv_tone, solv_score = "Waspada", "yellow", 60
            solv_tip = "Aset hampir setara atau sedikit di bawah utang. Fokus kurangi utang konsumtif."
        else:
            solv_st, solv_tone, solv_score = "Perlu Perbaikan", "red", 20
            solv_tip = "Total utang jauh melampaui aset (< 80%). Susun rencana pelunasan bertahap dan tahan utang baru."
        ratios.append(
            FinancialRatioResult(
                key="solvency_ratio",
                label="Rasio Solvabilitas (Aset/Utang)",
                raw_value=solv_val,
                formatted_value=format_percentage(solv_val),
                target_label="> 100%",
                status_label=solv_st,
                status_tone=solv_tone,
                score=solv_score,
                summary=f"Total aset {format_rupiah(total_assets_d)} dibanding total utang {format_rupiah(total_liab_d)}.",
                tip=solv_tip,
                formula="(Total Aset / Total Utang) x 100%",
            )
        )

    scored = [r.score for r in ratios if r.score is not None]
    if not scored:
        overall_score = 0
        overall_label = "Belum Ada Data"
        overall_tone = "neutral"
    else:
        overall_score = int(round(sum(scored) / len(scored)))
        if overall_score >= 80:
            overall_label, overall_tone = "Sehat", "green"
        elif overall_score >= 55:
            overall_label, overall_tone = "Waspada", "yellow"
        else:
            overall_label, overall_tone = "Perlu Perbaikan", "red"

    return FinancialCheckupReport(
        overall_score=overall_score,
        overall_status_label=overall_label,
        overall_status_tone=overall_tone,
        monthly_income=to_money_number(income_d),
        monthly_living_expense=to_money_number(living_d),
        monthly_debt_payment=to_money_number(debt_d),
        monthly_saving_investment=to_money_number(saving_d),
        net_cash_flow=to_money_number(net_cash_flow_d),
        emergency_fund_balance=to_money_number(emergency_fund_d),
        emergency_expense_basis=to_money_number(expense_basis_d),
        total_assets=to_money_number(total_assets_d),
        total_liabilities=to_money_number(total_liab_d),
        income_source_note=income_note,
        saving_source_note=saving_note,
        emergency_source_note=emergency_note,
        ratios=ratios,
    )
