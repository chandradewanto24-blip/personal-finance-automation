"""Mesin evaluasi kelayakan dan alokasi reward bulanan yang bertanggung jawab.

Aturan bisnis utama:
- Penghematan terverifikasi: verified_monthly_savings = monthly_budget - eligible_monthly_expenses.
- Pembagian alokasi menggunakan pembulatan integer ke bawah (`// 100`) untuk
  `reward_allowance` dan `next_month_buffer`, lalu seluruh sisa pembulatan maupun
  kelebihan di atas `maximum_reward` dialokasikan ke `savings_allocation`.
- Invarian matematis: untuk verified_monthly_savings > 0,
  `savings_allocation + reward_allowance + next_month_buffer == verified_monthly_savings`
  selalu bernilai benar (100% tepat hingga satuan rupiah).
- Reward hanya terbuka (unlocked) apabila seluruh 7 gerbang kelayakan terpenuhi.
- Reward yang belum digunakan tidak pernah dihitung sebagai actual expense.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from config.settings import REWARD_POLICY, RewardPolicyConfig
from models.domain import (
    BudgetPeriod,
    MonthlyBudgetSummary,
    RewardEvaluation,
    Transaction,
)
from utils.date_utils import get_month_date_range, resolve_elapsed_days
from utils.formatting import format_percentage, format_rupiah, safe_float


def compute_savings_allocation_split(
    verified_monthly_savings: int,
    *,
    savings_percentage: int,
    reward_percentage: int,
    next_month_buffer_percentage: int,
    maximum_reward: int,
) -> tuple[int, int, int, bool]:
    """Menghitung pembagian integer rupiah: (savings, reward, next_month_buffer, cap_applied).

    Metode pembulatan terdokumentasi:
    1. Jika verified_monthly_savings <= 0: seluruh alokasi bernilai 0.
    2. raw_reward = (verified_monthly_savings * reward_percentage) // 100  (floor integer)
    3. reward_allowance = min(raw_reward, maximum_reward)
    4. next_month_buffer = (verified_monthly_savings * next_month_buffer_percentage) // 100
    5. savings_allocation = verified_monthly_savings - reward_allowance - next_month_buffer

    Dengan metode ini:
    - Reward tidak pernah melebihi persentase target maupun cap `maximum_reward`.
    - Sisa pembulatan (residual rounding) dan kelebihan akibat cap otomatis masuk
      ke `savings_allocation` sehingga total alokasi selalu tepat sama dengan
      `verified_monthly_savings`.
    """
    if savings_percentage + reward_percentage + next_month_buffer_percentage != 100:
        raise ValueError(
            "Total persentase alokasi (savings + reward + next_month_buffer) harus tepat 100%."
        )

    if verified_monthly_savings <= 0:
        return 0, 0, 0, False

    raw_reward = (verified_monthly_savings * reward_percentage) // 100
    cap_applied = raw_reward > maximum_reward
    reward_allowance = min(raw_reward, maximum_reward)
    next_month_buffer = (verified_monthly_savings * next_month_buffer_percentage) // 100
    savings_allocation = verified_monthly_savings - reward_allowance - next_month_buffer

    return savings_allocation, reward_allowance, next_month_buffer, cap_applied


def evaluate_reward(
    period: BudgetPeriod,
    monthly_summary: MonthlyBudgetSummary,
    transactions: list[Transaction],
    as_of_date: date,
    *,
    reward_policy: RewardPolicyConfig = REWARD_POLICY,
) -> RewardEvaluation:
    """Mengevaluasi seluruh 7 syarat unlock reward dan menghitung alokasi rupiah."""
    month_start, month_end = get_month_date_range(period.year, period.month)
    _, period_status = resolve_elapsed_days(period.year, period.month, as_of_date)

    # Filter transaksi aktif (non-deleted) dalam bulan periode ini
    active_month_txs = [
        tx
        for tx in transactions
        if tx.deleted_at is None
        and tx.transaction_type == "expense"
        and month_start <= tx.transaction_date <= month_end
    ]

    incomplete_count = sum(1 for tx in active_month_txs if not tx.is_complete)
    uncategorized_count = sum(1 for tx in active_month_txs if tx.category_id is None)
    invalid_amount_count = sum(
        1 for tx in active_month_txs if isinstance(tx.amount, bool) or tx.amount <= 0
    )

    verified_savings = period.monthly_budget - monthly_summary.expenses_to_date
    min_adherence = reward_policy.min_daily_adherence_pct
    min_adherence_float = safe_float(min_adherence)

    savings_label = (
        "Penghematan periode terkonfirmasi"
        if period.period_closed
        else "Surplus berdasarkan transaksi tercatat"
    )

    lock_reasons: list[str] = []
    passed_checks: list[str] = []

    # Syarat 1: Bulan yang dinilai sudah selesai
    if period_status == "past":
        passed_checks.append("Bulan periode sudah selesai sepenuhnya.")
    elif period_status == "future":
        lock_reasons.append("Bulan belum dimulai.")
    else:
        lock_reasons.append("Bulan belum berakhir.")

    # Syarat 2: Periode sudah ditutup dan dikonfirmasi oleh pengguna
    if period.period_closed:
        passed_checks.append(
            "Periode sudah ditutup dan dikonfirmasi oleh pengguna bahwa seluruh transaksi telah dicatat."
        )
    else:
        lock_reasons.append(
            "Periode masih terbuka. Tutup dan konfirmasi akhir bulan terlebih dahulu sebelum reward dapat dibuka."
        )

    # Syarat 3: Monthly core expenses tidak melebihi monthly budget
    if monthly_summary.expenses_to_date <= period.monthly_budget:
        passed_checks.append(
            f"Pengeluaran budget utama ({format_rupiah(monthly_summary.expenses_to_date)}) "
            f"tidak melebihi monthly budget ({format_rupiah(period.monthly_budget)})."
        )
    else:
        overage = monthly_summary.expenses_to_date - period.monthly_budget
        lock_reasons.append(
            f"Budget terlampaui sebesar {format_rupiah(overage)}."
        )

    # Syarat 4: Daily adherence minimal threshold (default 80%)
    if (
        monthly_summary.daily_adherence_pct is not None
        and Decimal(str(monthly_summary.daily_adherence_pct)) >= min_adherence
    ):
        passed_checks.append(
            f"Daily adherence ({format_percentage(monthly_summary.daily_adherence_pct)}) "
            f"memenuhi batas minimal {format_percentage(min_adherence_float, decimals=0)}."
        )
    else:
        actual_label = format_percentage(
            monthly_summary.daily_adherence_pct, empty_label="0,0%"
        )
        lock_reasons.append(
            f"Daily adherence ({actual_label}) masih di bawah "
            f"{format_percentage(min_adherence_float, decimals=0)}."
        )

    # Syarat 5: Surplus / penghematan bernilai positif
    if verified_savings > 0:
        passed_checks.append(
            f"{savings_label} bernilai positif ({format_rupiah(verified_savings)})."
        )
    else:
        lock_reasons.append(f"{savings_label} belum positif.")

    # Syarat 6: Tidak ada transaksi incomplete
    if incomplete_count == 0:
        passed_checks.append("Seluruh transaksi pada periode ini sudah berstatus lengkap.")
    else:
        lock_reasons.append(
            f"Terdapat {incomplete_count} transaksi belum lengkap (incomplete)."
        )

    # Syarat 7: Tidak ada transaksi uncategorized
    if uncategorized_count == 0:
        passed_checks.append("Seluruh transaksi pada periode ini sudah memiliki kategori.")
    else:
        lock_reasons.append(
            f"Terdapat {uncategorized_count} transaksi tanpa kategori (uncategorized)."
        )

    # Syarat 8: Integritas data periode memadai
    pct_sum = (
        period.savings_percentage
        + period.reward_percentage
        + period.next_month_buffer_percentage
    )
    integrity_issues: list[str] = []
    if period.monthly_budget <= 0 or period.default_daily_budget <= 0:
        integrity_issues.append("konfigurasi budget periode tidak valid")
    if pct_sum != 100:
        integrity_issues.append(f"total persentase alokasi bukan 100% ({pct_sum}%)")
    if invalid_amount_count > 0:
        integrity_issues.append(f"{invalid_amount_count} transaksi memiliki nominal tidak valid")
    if len(active_month_txs) == 0:
        integrity_issues.append("belum ada transaksi tercatat pada periode ini")

    if not integrity_issues:
        passed_checks.append(
            f"Integritas data periode memadai ({len(active_month_txs)} transaksi aktif valid)."
        )
    else:
        lock_reasons.append(
            "Integritas data periode belum memadai: " + "; ".join(integrity_issues) + "."
        )

    is_unlocked = len(lock_reasons) == 0

    # Hitung proyeksi split berdasarkan konfigurasi periode
    if pct_sum == 100:
        proj_savings, proj_reward, proj_buffer, cap_applied = compute_savings_allocation_split(
            verified_savings,
            savings_percentage=period.savings_percentage,
            reward_percentage=period.reward_percentage,
            next_month_buffer_percentage=period.next_month_buffer_percentage,
            maximum_reward=period.maximum_reward,
        )
    else:
        proj_savings, proj_reward, proj_buffer, cap_applied = 0, 0, 0, False

    if is_unlocked:
        actual_savings = proj_savings
        actual_reward = proj_reward
        actual_buffer = proj_buffer
        status_label = "Terbuka (Eligible)"
        status_tone = "green"
    else:
        # Saat terkunci, reward allowance aktual adalah Rp0 dan seluruh surplus
        # positif tetap dipertahankan di alokasi tabungan.
        actual_savings = max(0, verified_savings)
        actual_reward = 0
        actual_buffer = 0
        status_label = "Terkunci"
        status_tone = "red" if verified_savings < 0 else "yellow"

    return RewardEvaluation(
        year=period.year,
        month=period.month,
        is_unlocked=is_unlocked,
        status_label=status_label,
        status_tone=status_tone,
        verified_monthly_savings=verified_savings,
        savings_allocation=actual_savings,
        reward_allowance=actual_reward,
        next_month_buffer=actual_buffer,
        projected_savings_allocation=proj_savings,
        projected_reward_allowance=proj_reward,
        projected_next_month_buffer=proj_buffer,
        maximum_reward=period.maximum_reward,
        savings_percentage=period.savings_percentage,
        reward_percentage=period.reward_percentage,
        next_month_buffer_percentage=period.next_month_buffer_percentage,
        min_adherence_required_pct=min_adherence_float,
        actual_daily_adherence_pct=monthly_summary.daily_adherence_pct,
        incomplete_transaction_count=incomplete_count,
        uncategorized_transaction_count=uncategorized_count,
        reward_cap_applied=cap_applied,
        period_closed=period.period_closed,
        closed_at=period.closed_at,
        savings_label=savings_label,
        lock_reasons=lock_reasons,
        passed_checks=passed_checks,
    )
