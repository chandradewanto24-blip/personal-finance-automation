"""Mesin perhitungan deterministik untuk Mode Kekayaan (Net Worth), Progress Bulanan, dan 6 Rasio Financial Checkup.

Prinsip arsitektur:
- 100% bebas ketergantungan SQLite/FastAPI agar mudah diuji unit dan konsisten di semua backend.
- Seluruh nominal uang menggunakan integer rupiah (`int`) dan rasio memakai `Decimal` eksak.
- Aman dari division-by-zero, NaN, maupun data kosong (mode bersih 0).
- Mendukung override fleksibel untuk Dana Darurat, Pendapatan Bulanan, dan Setoran Investasi/Tabungan.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from models.domain import (
    FinancialCheckupReport,
    FinancialRatioResult,
    NetWorthSnapshot,
    ReimbursementEntry,
    WealthAsset,
    WealthLiability,
)
from utils.formatting import format_month_year, format_percentage, format_rupiah, safe_float


def compute_net_worth_breakdown(
    *,
    wallet_cash_balance: int,
    reimbursements: list[ReimbursementEntry],
    assets: list[WealthAsset],
    liabilities: list[WealthLiability],
) -> dict[str, int]:
    """Menghitung rincian Kekayaan Bersih (Net Worth) secara deterministik."""
    active_receivables = sum(
        int(r.reimbursable_amount)
        for r in reimbursements
        if r.deleted_at is None and r.status == "open" and r.direction == "receivable"
    )
    active_payables = sum(
        int(r.reimbursable_amount)
        for r in reimbursements
        if r.deleted_at is None and r.status == "open" and r.direction == "payable"
    )

    cash_assets = int(wallet_cash_balance) + active_receivables
    investment_assets = sum(
        int(a.current_value) for a in assets if a.asset_group == "investment"
    )
    fixed_assets = sum(
        int(a.current_value) for a in assets if a.asset_group == "fixed"
    )
    total_assets = cash_assets + investment_assets + fixed_assets

    manual_short_term = sum(
        int(l.remaining_amount) for l in liabilities if l.liability_group == "short_term"
    )
    short_term_liabilities = active_payables + manual_short_term
    long_term_liabilities = sum(
        int(l.remaining_amount) for l in liabilities if l.liability_group == "long_term"
    )
    total_liabilities = short_term_liabilities + long_term_liabilities
    net_worth = total_assets - total_liabilities
    monthly_installments_total = sum(int(l.monthly_installment) for l in liabilities)

    return {
        "wallet_cash_balance": int(wallet_cash_balance),
        "active_receivables": active_receivables,
        "cash_assets": cash_assets,
        "investment_assets": investment_assets,
        "fixed_assets": fixed_assets,
        "total_assets": total_assets,
        "active_payables": active_payables,
        "manual_short_term_liabilities": manual_short_term,
        "short_term_liabilities": short_term_liabilities,
        "long_term_liabilities": long_term_liabilities,
        "total_liabilities": total_liabilities,
        "net_worth": net_worth,
        "monthly_installments_total": monthly_installments_total,
    }


def compute_snapshot_growth_series(snapshots: list[NetWorthSnapshot]) -> list[dict[str, Any]]:
    """Menghitung seri pertumbuhan Net Worth bulanan (selisih rupiah & % growth antar bulan)."""
    ordered = sorted(snapshots, key=lambda s: (s.year, s.month))
    series: list[dict[str, Any]] = []
    prev_nw: int | None = None

    for snap in ordered:
        delta_amount: int | None = None
        growth_pct: float | None = None
        if prev_nw is not None:
            delta_amount = int(snap.net_worth) - prev_nw
            if prev_nw != 0:
                pct_dec = (Decimal(delta_amount) * Decimal(100)) / Decimal(abs(prev_nw))
                growth_pct = safe_float(round(pct_dec, 2))
        prev_nw = int(snap.net_worth)

        series.append(
            {
                "id": snap.id,
                "year": snap.year,
                "month": snap.month,
                "label": format_month_year(snap.year, snap.month),
                "short_label": f"{snap.month:02d}/{str(snap.year)[-2:]}",
                "snapshot_date": snap.snapshot_date.isoformat(),
                "cash_assets": int(snap.cash_assets),
                "investment_assets": int(snap.investment_assets),
                "fixed_assets": int(snap.fixed_assets),
                "total_assets": int(snap.total_assets),
                "short_term_liabilities": int(snap.short_term_liabilities),
                "long_term_liabilities": int(snap.long_term_liabilities),
                "total_liabilities": int(snap.total_liabilities),
                "net_worth": int(snap.net_worth),
                "delta_amount": delta_amount,
                "growth_pct": growth_pct,
                "notes": snap.notes or "",
            }
        )
    return series


def evaluate_financial_checkup(
    *,
    auto_monthly_income: int,
    auto_monthly_living_expense: int,
    auto_monthly_expense_basis: int,
    auto_monthly_debt_payment: int,
    auto_monthly_saving_transfer: int,
    auto_emergency_fund_balance: int,
    total_assets: int,
    total_liabilities: int,
    emergency_fund_override: int | None = None,
    monthly_income_override: int | None = None,
    monthly_saving_override: int | None = None,
    monthly_expense_override: int | None = None,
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
    # Resolusi input otomatis vs override pengguna
    if monthly_income_override is not None:
        income = max(0, int(monthly_income_override))
        income_note = "Memakai nominal asumsi pendapatan bulanan buatanmu."
    else:
        income = max(0, int(auto_monthly_income))
        income_note = "Otomatis dari total pemasukan tercatat bulan aktif."

    if monthly_expense_override is not None:
        living_expense = max(0, int(monthly_expense_override))
        expense_basis = living_expense + max(0, int(auto_monthly_debt_payment))
    else:
        living_expense = max(0, int(auto_monthly_living_expense))
        expense_basis = max(0, int(auto_monthly_expense_basis)) + max(0, int(auto_monthly_debt_payment))

    debt_payment = max(0, int(auto_monthly_debt_payment))
    net_cash_flow = income - living_expense - debt_payment

    if emergency_fund_override is not None:
        emergency_fund = max(0, int(emergency_fund_override))
        emergency_note = "Memakai nominal khusus Dana Darurat yang kamu atur."
    else:
        emergency_fund = max(0, int(auto_emergency_fund_balance))
        emergency_note = "Otomatis dari saldo Dana Cair + Tabungan di Dompet (bisa di-override bila tercampur uang jajan)."

    if monthly_saving_override is not None:
        saving_investment = max(0, int(monthly_saving_override))
        saving_note = "Memakai nominal asumsi setoran investasi & tabungan buatanmu."
    elif int(auto_monthly_saving_transfer) > 0:
        saving_investment = int(auto_monthly_saving_transfer)
        saving_note = "Otomatis dari transfer ke akun Tabungan pada bulan aktif."
    elif net_cash_flow > 0:
        saving_investment = net_cash_flow
        saving_note = "Estimasi otomatis dari surplus arus kas bulan ini (belum ada transfer tabungan tercatat)."
    else:
        saving_investment = 0
        saving_note = "Belum ada transfer tabungan atau surplus arus kas positif bulan ini."

    ratios: list[FinancialRatioResult] = []

    # 1. Kecukupan Dana Darurat (target >= 6x pengeluaran bulanan)
    if expense_basis <= 0:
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
        ef_dec = Decimal(emergency_fund) / Decimal(expense_basis)
        ef_val = safe_float(round(ef_dec, 1))
        if ef_dec >= Decimal("6"):
            ef_st, ef_tone, ef_score = "Sehat", "green", 100
            ef_tip = "Mantap! Cadangan dana daruratmu sudah cukup kuat untuk menghadapi kondisi tak terduga."
        elif ef_dec >= Decimal("3"):
            ef_st, ef_tone, ef_score = "Waspada", "yellow", 60
            gap = max(0, 6 * expense_basis - emergency_fund)
            ef_tip = f"Sudah lumayan aman, tambah sekitar {format_rupiah(gap)} lagi untuk mencapai target ideal 6x."
        else:
            ef_st, ef_tone, ef_score = "Perlu Perbaikan", "red", 20
            gap = max(0, 6 * expense_basis - emergency_fund)
            ef_tip = f"Prioritaskan bangun dana darurat dulu. Kekurangan menuju 6x pengeluaran sekitar {format_rupiah(gap)}."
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
                summary=f"Dana darurat {format_rupiah(emergency_fund)} dibanding kebutuhan {format_rupiah(expense_basis)}/bulan.",
                tip=ef_tip,
                formula="Dana Darurat / Pengeluaran Bulanan",
            )
        )

    # 2. Arus Kas Bersih (target Positif)
    if income == 0 and living_expense == 0 and debt_payment == 0:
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
        if net_cash_flow > 0:
            cf_st, cf_tone, cf_score = "Sehat", "green", 100
            cf_fmt = f"+{format_rupiah(net_cash_flow)}"
            cf_tip = "Arus kas positif! Arahkan sebagian surplus ini ke dana darurat atau investasi rutin."
        elif net_cash_flow == 0:
            cf_st, cf_tone, cf_score = "Waspada", "yellow", 60
            cf_fmt = format_rupiah(0)
            cf_tip = "Arus kas pas-pasan (impas). Coba sisihkan minimal 10% pendapatan sebelum dipakai belanja."
        else:
            cf_st, cf_tone, cf_score = "Perlu Perbaikan", "red", 20
            cf_fmt = format_rupiah(net_cash_flow)
            cf_tip = "Pengeluaran dan cicilan melebihi pendapatan. Evaluasi pos gaya hidup atau pakai Mode Hemat."
        ratios.append(
            FinancialRatioResult(
                key="net_cash_flow",
                label="Arus Kas Bersih",
                raw_value=net_cash_flow,
                formatted_value=cf_fmt,
                target_label="Positif (> Rp0)",
                status_label=cf_st,
                status_tone=cf_tone,
                score=cf_score,
                summary=(
                    f"Pendapatan {format_rupiah(income)} dikurangi biaya hidup {format_rupiah(living_expense)} "
                    f"dan cicilan {format_rupiah(debt_payment)}."
                ),
                tip=cf_tip,
                formula="Pendapatan - Biaya Hidup - Cicilan",
            )
        )

    # 3. Rasio Cicilan vs Pendapatan (target < 30%)
    if income <= 0:
        if debt_payment == 0:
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
                    summary=f"Ada cicilan {format_rupiah(debt_payment)}/bulan tetapi pendapatan bulanan masih Rp0.",
                    tip="Catat pemasukan atau isi asumsi pendapatan bulanan, lalu pastikan beban cicilan tetap di bawah 30%.",
                    formula="(Total Cicilan Bulanan / Pendapatan) x 100%",
                )
            )
    else:
        dsr_dec = (Decimal(debt_payment) * Decimal(100)) / Decimal(income)
        dsr_val = safe_float(round(dsr_dec, 1))
        if dsr_dec < Decimal("30"):
            dsr_st, dsr_tone, dsr_score = "Sehat", "green", 100
            dsr_tip = (
                "Keren, kamu bebas cicilan bulanan!"
                if debt_payment == 0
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
                summary=f"Total cicilan {format_rupiah(debt_payment)} dari pendapatan {format_rupiah(income)}/bulan.",
                tip=dsr_tip,
                formula="(Total Cicilan Bulanan / Pendapatan) x 100%",
            )
        )

    # 4. Rasio Investasi & Tabungan (target 10% - 20% atau lebih)
    if income <= 0:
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
        sav_dec = (Decimal(saving_investment) * Decimal(100)) / Decimal(income)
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
                summary=f"Setoran/surplus {format_rupiah(saving_investment)} dari pendapatan {format_rupiah(income)}/bulan.",
                tip=sav_tip,
                formula="(Tabungan & Investasi Bulanan / Pendapatan) x 100%",
            )
        )

    # 5. Rasio Biaya Hidup (target < 60%)
    if income <= 0:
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
        liv_dec = (Decimal(living_expense) * Decimal(100)) / Decimal(income)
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
                summary=f"Pengeluaran {format_rupiah(living_expense)} dari pendapatan {format_rupiah(income)}/bulan.",
                tip=liv_tip,
                formula="(Biaya Hidup Bulanan / Pendapatan) x 100%",
            )
        )

    # 6. Rasio Solvabilitas Aset / Utang (target > 100%)
    if total_assets == 0 and total_liabilities == 0:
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
    elif total_liabilities <= 0:
        if total_assets > 0:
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
                    summary=f"Total aset {format_rupiah(total_assets)} dengan total utang Rp0 (100% milik sendiri).",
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
                    summary=f"Total aset bernilai negatif ({format_rupiah(total_assets)}).",
                    tip="Pulihkan saldo kas ke posisi positif terlebih dahulu.",
                    formula="(Total Aset / Total Utang) x 100%",
                )
            )
    else:
        solv_dec = (Decimal(total_assets) * Decimal(100)) / Decimal(total_liabilities)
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
                summary=f"Total aset {format_rupiah(total_assets)} dibanding total utang {format_rupiah(total_liabilities)}.",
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
        monthly_income=income,
        monthly_living_expense=living_expense,
        monthly_debt_payment=debt_payment,
        monthly_saving_investment=saving_investment,
        net_cash_flow=net_cash_flow,
        emergency_fund_balance=emergency_fund,
        emergency_expense_basis=expense_basis,
        total_assets=int(total_assets),
        total_liabilities=int(total_liabilities),
        income_source_note=income_note,
        saving_source_note=saving_note,
        emergency_source_note=emergency_note,
        ratios=ratios,
    )
