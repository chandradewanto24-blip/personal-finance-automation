"""Halaman Pengaturan Budget — Mengatur monthly budget, daily base budget, dan aturan reward."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components.metrics import render_page_header
from components.sidebar import get_active_context
from models.validators import ValidationError
from utils.date_utils import get_days_in_month
from utils.formatting import format_month_year, format_rupiah

service, year, month, _ = get_active_context()
period, is_saved = service.get_or_default_budget_period(year, month)
days_in_month = get_days_in_month(year, month)

render_page_header(
    f"Pengaturan Budget — {format_month_year(year, month)}",
    "Tetapkan target monthly budget, daily base budget, pembagian alokasi savings/reward/buffer, dan batas maksimum reward.",
)

if period.period_closed:
    st.warning(
        f"Periode **{format_month_year(year, month)}** sudah **Ditutup & Dikonfirmasi**. "
        "Pengubahan target budget ditolak hingga periode dibuka kembali melalui halaman **Evaluasi Reward**."
    )
elif is_saved:
    st.success(f"Periode **{format_month_year(year, month)}** sudah tersimpan (status: **Terbuka**).")
else:
    st.info(
        f"Periode **{format_month_year(year, month)}** belum tersimpan. "
        "Simpan formulir di bawah untuk menetapkannya secara permanen."
    )

with st.form("budget_period_form"):
    st.subheader("Target Budget Utama (Integer Rupiah)")
    c1, c2 = st.columns(2)
    with c1:
        monthly_budget = st.number_input(
            "Monthly Budget (Rp)",
            min_value=0,
            value=int(period.monthly_budget),
            step=100_000,
            format="%d",
            help="Total batas pengeluaran bulanan dalam bilangan bulat rupiah.",
        )
    with c2:
        default_daily_budget = st.number_input(
            "Default Daily Base Budget (Rp)",
            min_value=0,
            value=int(period.default_daily_budget),
            step=10_000,
            format="%d",
            help="Alokasi standar per hari sebelum penyesuaian rollover.",
        )

    implied_monthly = int(default_daily_budget) * days_in_month
    st.caption(
        f"Referensi kalender: {format_month_year(year, month)} memiliki **{days_in_month} hari**. "
        f"Total daily base × {days_in_month} hari = **{format_rupiah(implied_monthly)}**."
    )
    if implied_monthly > int(monthly_budget) and int(monthly_budget) > 0:
        st.warning(
            f"Total alokasi harian ({format_rupiah(implied_monthly)}) lebih besar dari monthly budget "
            f"({format_rupiah(int(monthly_budget))}). Guardrail batas bulanan akan otomatis menjaga "
            "effective available budget agar tidak melebihi sisa budget bulanan."
        )

    st.divider()
    st.subheader("Kebijakan Alokasi Penghematan Terkonfirmasi & Reward")
    p1, p2, p3, p4 = st.columns(4)
    with p1:
        savings_pct = st.number_input(
            "Tabungan (%)",
            min_value=0,
            max_value=100,
            value=int(period.savings_percentage),
            step=5,
            format="%d",
        )
    with p2:
        reward_pct = st.number_input(
            "Reward Allowance (%)",
            min_value=0,
            max_value=100,
            value=int(period.reward_percentage),
            step=5,
            format="%d",
        )
    with p3:
        buffer_pct = st.number_input(
            "Next-Month Buffer (%)",
            min_value=0,
            max_value=100,
            value=int(period.next_month_buffer_percentage),
            step=5,
            format="%d",
        )
    with p4:
        maximum_reward = st.number_input(
            "Maksimum Reward (Rp)",
            min_value=0,
            value=int(period.maximum_reward),
            step=10_000,
            format="%d",
            help="Batas atas reward allowance per bulan (default Rp100.000).",
        )

    pct_total = int(savings_pct) + int(reward_pct) + int(buffer_pct)
    st.caption(f"Total persentase alokasi saat ini: **{pct_total}%** (wajib tepat **100%**).")

    st.divider()
    st.subheader("Kontrol Rollover Lanjutan (Rollover Guardrails — Phase 2)")
    st.caption(
        "Aturan berikut hanya membatasi pelepasan rollover **positif** agar surplus harian tidak memicu belanja berlebih. "
        "Defisit (rollover negatif) tetap diterapkan 100% penuh."
    )
    g1, g2, g3 = st.columns(3)
    with g1:
        rollover_release_pct = st.number_input(
            "Pelepasan Rollover Positif (%)",
            min_value=0,
            max_value=100,
            value=int(period.rollover_release_percentage),
            step=10,
            format="%d",
            help="Persentase rollover positif yang dilepas ke kapasitas harian (default 100%, misal 50% untuk lebih konservatif).",
        )
    with g2:
        max_rollover_cap = st.number_input(
            "Maksimum Rollover Harian (Rp, 0 = Tanpa Batas)",
            min_value=0,
            value=int(period.max_daily_rollover_cap or 0),
            step=25_000,
            format="%d",
            help="Batas atas nominal rollover positif yang bisa dipakai dalam satu hari (0 berarti tanpa batas).",
        )
    with g3:
        protected_savings_buf = st.number_input(
            "Protected Savings Buffer (Rp)",
            min_value=0,
            value=int(period.protected_savings_buffer),
            step=50_000,
            format="%d",
            help="Nominal penghematan yang dikunci dan tidak boleh digunakan untuk kapasitas belanja harian.",
        )

    submitted = st.form_submit_button("Simpan Pengaturan Budget", type="primary")
    if submitted:
        try:
            saved = service.save_budget_period(
                year=year,
                month=month,
                monthly_budget=int(monthly_budget),
                default_daily_budget=int(default_daily_budget),
                savings_percentage=int(savings_pct),
                reward_percentage=int(reward_pct),
                next_month_buffer_percentage=int(buffer_pct),
                maximum_reward=int(maximum_reward),
                rollover_release_percentage=int(rollover_release_pct),
                max_daily_rollover_cap=int(max_rollover_cap) if int(max_rollover_cap) > 0 else None,
                protected_savings_buffer=int(protected_savings_buf),
            )
            st.success(
                f"Pengaturan budget {format_month_year(saved.year, saved.month)} berhasil disimpan: "
                f"Monthly {format_rupiah(saved.monthly_budget)} | Daily {format_rupiah(saved.default_daily_budget)} | "
                f"Rollover Release {saved.rollover_release_percentage}%."
            )
            st.rerun()
        except ValidationError as exc:
            st.error(f"Validasi gagal: {exc}")

st.divider()
st.subheader("Daftar Seluruh Periode Budget Tersimpan")
all_periods = service.list_budget_periods()
if all_periods:
    df_periods = pd.DataFrame(
        [
            {
                "Periode": format_month_year(p.year, p.month),
                "Status Penutupan": "Tertutup (Terkonfirmasi)" if p.period_closed else "Terbuka",
                "Monthly Budget": format_rupiah(p.monthly_budget),
                "Daily Base Budget": format_rupiah(p.default_daily_budget),
                "Rollover Release": f"{p.rollover_release_percentage}%",
                "Cap Rollover/Hari": (
                    format_rupiah(p.max_daily_rollover_cap) if p.max_daily_rollover_cap else "Tanpa Batas"
                ),
                "Protected Buffer": format_rupiah(p.protected_savings_buffer),
                "Split (Tabungan / Reward / Buffer)": (
                    f"{p.savings_percentage}% / {p.reward_percentage}% / {p.next_month_buffer_percentage}%"
                ),
                "Maksimum Reward": format_rupiah(p.maximum_reward),
            }
            for p in all_periods
        ]
    )
    st.dataframe(df_periods, width="stretch", hide_index=True)
else:
    st.info("Belum ada periode budget yang tersimpan.")
