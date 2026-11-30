"""Halaman Evaluasi Reward — Kelayakan, Alokasi Savings/Reward/Buffer, dan Alasan Terkunci."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components.metrics import render_metric_card, render_page_header
from components.sidebar import get_active_context
from utils.formatting import format_month_year, format_percentage, format_rupiah

service, year, month, ref_date = get_active_context()
snapshot = service.get_dashboard_snapshot(year, month, as_of_date=ref_date)
rw = snapshot.reward_evaluation
ms = snapshot.monthly_summary

render_page_header(
    f"Evaluasi Reward Bulanan — {format_month_year(year, month)}",
    "Mekanisme reward yang bertanggung jawab: hanya membuka sebagian kecil penghematan terverifikasi setelah seluruh 7 syarat disiplin terpenuhi.",
)

# Banner status utama reward
if rw.is_unlocked:
    st.success(
        f"**Reward Terbuka (Eligible)!** Anda berhak atas reward allowance sebesar "
        f"**{format_rupiah(rw.reward_allowance)}** dari verified monthly savings sebesar "
        f"**{format_rupiah(rw.verified_monthly_savings)}**."
    )
else:
    st.warning(
        f"**Reward Terkunci.** Reward allowance aktual adalah **Rp0** hingga seluruh syarat kelayakan terpenuhi."
    )

# Kartu komponen terpisah sesuai spesifikasi produk
c1, c2, c3, c4, c5 = st.columns(5)
with c1:
    render_metric_card(
        "Verified Savings",
        format_rupiah(rw.verified_monthly_savings),
        "monthly_budget - eligible_expenses",
        status_label="Positif" if rw.verified_monthly_savings > 0 else "Tidak Positif",
        status_tone="green" if rw.verified_monthly_savings > 0 else "red",
    )
with c2:
    render_metric_card(
        "Savings Allocation",
        format_rupiah(rw.savings_allocation),
        f"Target {rw.savings_percentage}% + sisa pembulatan/cap",
    )
with c3:
    render_metric_card(
        "Reward Allowance",
        format_rupiah(rw.reward_allowance),
        f"Target {rw.reward_percentage}% (cap {format_rupiah(rw.maximum_reward)})",
        status_label=rw.status_label,
        status_tone=rw.status_tone,
    )
with c4:
    render_metric_card(
        "Next-Month Buffer",
        format_rupiah(rw.next_month_buffer),
        f"Target {rw.next_month_buffer_percentage}% dari verified savings",
    )
with c5:
    render_metric_card(
        "Maksimum Reward",
        format_rupiah(rw.maximum_reward),
        "Cap bulanan berlaku" if rw.reward_cap_applied else "Batas maksimum per bulan",
        status_label="Cap Aktif" if rw.reward_cap_applied else "Di Bawah Cap",
        status_tone="yellow" if rw.reward_cap_applied else "neutral",
    )

# Jika terkunci tetapi savings positif, tampilkan simulasi terpisah agar transparan
if not rw.is_unlocked and rw.verified_monthly_savings > 0:
    st.subheader("Simulasi Alokasi jika Seluruh Syarat Terpenuhi")
    st.caption(
        "Angka di bawah ini hanya simulasi (belum dapat dibelanjakan sebagai reward selama status masih Terkunci). "
        "Reward yang belum digunakan tidak pernah dihitung sebagai actual expense."
    )
    sim_df = pd.DataFrame(
        [
            {
                "Komponen": "Alokasi Tabungan (Savings)",
                "Persentase Konfigurasi": f"{rw.savings_percentage}% (+ sisa pembulatan/cap)",
                "Simulasi Nominal": format_rupiah(rw.projected_savings_allocation),
            },
            {
                "Komponen": "Reward Allowance",
                "Persentase Konfigurasi": f"{rw.reward_percentage}% (maks {format_rupiah(rw.maximum_reward)})",
                "Simulasi Nominal": format_rupiah(rw.projected_reward_allowance),
            },
            {
                "Komponen": "Next-Month Buffer",
                "Persentase Konfigurasi": f"{rw.next_month_buffer_percentage}%",
                "Simulasi Nominal": format_rupiah(rw.projected_next_month_buffer),
            },
            {
                "Komponen": "Total Alokasi (Wajib = Verified Savings)",
                "Persentase Konfigurasi": "100%",
                "Simulasi Nominal": format_rupiah(
                    rw.projected_savings_allocation
                    + rw.projected_reward_allowance
                    + rw.projected_next_month_buffer
                ),
            },
        ]
    )
    st.dataframe(sim_df, width="stretch", hide_index=True)

st.divider()
left_col, right_col = st.columns(2)

with left_col:
    st.subheader("Alasan Reward Terkunci")
    if rw.lock_reasons:
        for reason in rw.lock_reasons:
            st.error(f"✕ {reason}")
    else:
        st.success("✓ Tidak ada pengunci. Seluruh 7 syarat kelayakan reward telah terpenuhi.")

with right_col:
    st.subheader("Syarat yang Sudah Terpenuhi")
    if rw.passed_checks:
        for item in rw.passed_checks:
            st.success(f"✓ {item}")
    else:
        st.info("Belum ada syarat yang terpenuhi pada periode ini.")

st.divider()
with st.expander("Dokumentasi Formula & Pembulatan Integer Rupiah", expanded=False):
    st.markdown(
        f"""
        - **Verified Monthly Savings** = `monthly_budget - eligible_monthly_expenses` = `{format_rupiah(ms.monthly_budget)} - {format_rupiah(ms.expenses_to_date)} = {format_rupiah(rw.verified_monthly_savings)}`
        - **Reward Allowance (jika terbuka)** = `min((verified_monthly_savings × {rw.reward_percentage}) // 100, {format_rupiah(rw.maximum_reward)})`
        - **Next-Month Buffer (jika terbuka)** = `(verified_monthly_savings × {rw.next_month_buffer_percentage}) // 100`
        - **Savings Allocation** = `verified_monthly_savings - reward_allowance - next_month_buffer`
        - **Metode Pembulatan**: Pembulatan integer ke bawah (`floor // 100`) diterapkan pada reward dan buffer, sedangkan seluruh sisa rupiah pembulatan maupun kelebihan di atas maksimum reward otomatis masuk ke **Savings Allocation**. Total ketiga alokasi selalu tepat sama dengan `verified_monthly_savings`.
        - **Syarat Adherence Minimal**: `{format_percentage(rw.min_adherence_required_pct, decimals=0)}` (saat ini: `{format_percentage(rw.actual_daily_adherence_pct, empty_label='Belum Dimulai')}`).
        - **Penggunaan Reward Expense**: Transaksi dengan `is_reward = True` tercatat terpisah (`{format_rupiah(ms.reward_expenses_to_date)}` pada bulan ini) dan reward yang belum dipakai tidak dihitung sebagai actual expense.
        """
    )
