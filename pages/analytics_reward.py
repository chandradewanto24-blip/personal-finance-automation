"""Halaman 4 — Analitik & Reward.

Menggabungkan seluruh analitik harian/mingguan/bulanan (8 KPI, Forecast, Grafik) serta
Evaluasi Reward, Penutupan & Konfirmasi Periode Akhir Bulan, dan Penyaluran ke Dompet Reward.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components.charts import (
    build_category_breakdown_chart,
    build_daily_spending_trend_chart,
    build_weekly_plan_vs_actual_chart,
)
from components.metrics import render_empty_state, render_metric_card
from components.quick_input import flush_toast, queue_toast
from components.sidebar import get_active_context
from models.validators import ValidationError
from utils.date_utils import INDONESIAN_WEEKDAYS
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_percentage,
    format_rupiah,
    format_signed_rupiah,
)
from utils.ui_theme import appbar_html, badge_html, note_html, stat_strip_html

flush_toast()
service, year, month, ref_date = get_active_context()
snapshot = service.get_dashboard_snapshot(year, month, as_of_date=ref_date)
ms = snapshot.monthly_summary
fc = snapshot.forecast
rw = snapshot.reward_evaluation
period = snapshot.budget_period
daily = snapshot.daily_summaries
weekly = snapshot.weekly_summaries
kpi_list = snapshot.kpi_report.as_list()
pacing_th = service.get_pacing_thresholds()
adh_th = service.get_adherence_thresholds()

st.markdown(
    appbar_html(
        f"Analitik & Reward — {format_month_year(year, month)}",
        f"Acuan: {format_indonesian_date(ref_date, include_weekday=True)}",
        pills=[
            badge_html(
                "Periode Tertutup" if period.period_closed else "Periode Terbuka",
                "neutral" if period.period_closed else "teal",
            ),
            badge_html(rw.status_label, rw.status_tone),
        ],
    ),
    unsafe_allow_html=True,
)

tab_analytics, tab_reward = st.tabs(
    [
        "Tren Mingguan & Bulanan (KPI)",
        "Evaluasi Reward & Tutup Periode",
    ]
)

# ==================================================================
# TAB 1: TREN MINGGUAN & BULANAN (KPI)
# ==================================================================
with tab_analytics:
    req_display = (
        format_rupiah(ms.required_daily_spending_limit)
        if ms.required_daily_spending_limit is not None
        else "Hari Terakhir"
        if ms.period_status == "current"
        else "Selesai"
    )
    proj_label = "Proyeksi Defisit" if fc.is_projected_deficit else "Proyeksi Surplus"

    st.markdown(
        stat_strip_html(
            [
                ("Core Budget Expense", format_rupiah(ms.core_budget_expense), f"dari {format_rupiah(ms.monthly_budget)}", "teal"),
                ("Reward Expense ★", format_rupiah(ms.reward_expense), "Terpisah dari KPI core", "amber"),
                ("Total Cash Outflow", format_rupiah(ms.total_cash_outflow), "Core + Reward", ""),
                ("Rata-Rata Harian (Core)", format_rupiah(ms.average_daily_spending), f"{ms.elapsed_days}/{ms.total_days_in_month} hari berjalan", ""),
                ("Batas Harian Sisa Bulan", req_display, f"{ms.remaining_days} hari tersisa", ""),
                ("Forecast Akhir Bulan", format_rupiah(fc.projected_end_of_month_spending), fc.status_label, "red" if fc.is_projected_deficit else "green"),
                (
                    proj_label,
                    format_signed_rupiah(fc.projected_surplus_or_deficit),
                    "Monthly budget − Forecast",
                    "red" if fc.is_projected_deficit else "green",
                ),
            ]
        ),
        unsafe_allow_html=True,
    )
    st.caption(f"Interpretasi Forecast: {fc.explanation}")

    # Grafik utama
    st.plotly_chart(build_daily_spending_trend_chart(daily), width="stretch")

    g_left, g_right = st.columns([1.25, 1.0], gap="medium")
    with g_left:
        st.plotly_chart(build_weekly_plan_vs_actual_chart(weekly), width="stretch")
    with g_right:
        if snapshot.category_breakdown:
            st.plotly_chart(build_category_breakdown_chart(snapshot.category_breakdown), width="stretch")
        else:
            render_empty_state(
                "Belum Ada Distribusi Kategori",
                "Distribusi muncul otomatis setelah ada pengeluaran budget utama.",
            )

    # Ringkasan 8 KPI
    st.markdown('<div class="pfa-section-title">Monitoring 8 KPI Budgeting Utama</div>', unsafe_allow_html=True)
    kpi_df = pd.DataFrame(
        [
            {
                "KPI": k.label,
                "Nilai": k.formatted_value,
                "Status": k.status_label,
                "Penjelasan": k.explanation,
                "Formula": k.formula,
            }
            for k in kpi_list
        ]
    )
    st.dataframe(kpi_df, width="stretch", hide_index=True)

    # Audit Mingguan & Harian (dalam expander bersih agar tidak penuh sesak)
    with st.expander("Tabel Audit Mingguan (Senin–Minggu) & Saldo Rollover Akhir Minggu", expanded=False):
        w_rows = [
            {
                "Minggu": f"Minggu {w.week_number}" + (" (Parsial)" if w.is_partial_week else ""),
                "Rentang": f"{format_indonesian_date(w.start_date)} – {format_indonesian_date(w.end_date)}",
                "Hari": f"{w.completed_days_count}/{w.days_in_week}",
                "Budget Dasar": format_rupiah(w.planned_base_budget),
                "Rollover Awal": format_signed_rupiah(w.opening_rollover),
                "Total Kapasitas": format_rupiah(w.total_available),
                "Core Expense": format_rupiah(w.actual_expenses),
                "Reward ★": format_rupiah(w.reward_expenses),
                "Total Kas Keluar": format_rupiah(w.total_cash_outflow),
                "Saldo Rollover Akhir Minggu": format_signed_rupiah(w.closing_rollover),
                "Variance": format_signed_rupiah(w.variance),
                "Adherence": format_percentage(w.adherence_percentage, empty_label="—"),
                "Status": w.status_label,
            }
            for w in weekly
        ]
        st.dataframe(pd.DataFrame(w_rows), width="stretch", hide_index=True)
        st.caption(
            "Saldo Rollover Akhir Minggu adalah nilai closing rollover pada hari berjalan terakhir minggu tersebut "
            "(bukan penjumlahan rollover harian)."
        )

    with st.expander("Tabel Audit Harian Lengkap (Rollover & Guardrail)", expanded=False):
        d_rows = [
            {
                "Tanggal": d.target_date.isoformat(),
                "Hari": INDONESIAN_WEEKDAYS[d.target_date.weekday()],
                "Base": format_rupiah(d.daily_base_budget),
                "Rollover Awal": format_signed_rupiah(d.opening_rollover),
                "Rollover Dilepas": format_signed_rupiah(d.usable_opening_rollover),
                "Jatah Efektif": format_rupiah(d.effective_available_today),
                "Core": format_rupiah(d.actual_today) if d.is_elapsed else "—",
                "Reward ★": format_rupiah(d.reward_spending_today) if d.is_elapsed else "—",
                "Total Keluar": format_rupiah(d.total_cash_outflow_today) if d.is_elapsed else "—",
                "Closing Rollover": format_signed_rupiah(d.closing_rollover) if d.is_elapsed else "—",
                "Guardrail": "Ya" if (d.is_monthly_cap_applied or d.rollover_guardrail_applied) else "Tidak",
                "Status": d.status_label,
            }
            for d in daily
        ]
        st.dataframe(pd.DataFrame(d_rows), width="stretch", hide_index=True)

    with st.expander("Referensi Threshold KPI & Kategori", expanded=False):
        t1, t2 = st.columns(2)
        with t1:
            st.markdown("**Threshold Pacing Index**")
            st.dataframe(
                pd.DataFrame(
                    [
                        {"Rentang": f"<= {pacing_th.ahead_max}", "Label": pacing_th.label_ahead},
                        {"Rentang": f"{pacing_th.ahead_max} – {pacing_th.on_track_max}", "Label": pacing_th.label_on_track},
                        {"Rentang": f"{pacing_th.on_track_max} – {pacing_th.at_risk_max}", "Label": pacing_th.label_at_risk},
                        {"Rentang": f"> {pacing_th.at_risk_max}", "Label": pacing_th.label_off_track},
                    ]
                ),
                width="stretch",
                hide_index=True,
            )
        with t2:
            st.markdown("**Threshold Daily & Weekly Adherence**")
            st.dataframe(
                pd.DataFrame(
                    [
                        {"Rentang": f">= {adh_th.excellent_min}%", "Label": adh_th.label_excellent},
                        {"Rentang": f"{adh_th.good_min}% – {adh_th.excellent_min}%", "Label": adh_th.label_good},
                        {"Rentang": f"{adh_th.monitor_min}% – {adh_th.good_min}%", "Label": adh_th.label_monitor},
                        {"Rentang": f"< {adh_th.monitor_min}%", "Label": adh_th.label_action_needed},
                    ]
                ),
                width="stretch",
                hide_index=True,
            )

# ==================================================================
# TAB 2: EVALUASI REWARD & TUTUP PERIODE
# ==================================================================
with tab_reward:
    st.markdown('<div class="pfa-section-title">Penutupan &amp; Konfirmasi Periode Akhir Bulan</div>', unsafe_allow_html=True)

    if period.period_closed:
        closed_at_str = period.closed_at.strftime("%Y-%m-%d %H:%M UTC") if period.closed_at else "-"
        st.markdown(
            note_html(
                f"Periode {format_month_year(year, month)} berstatus Tertutup & Terkonfirmasi ({closed_at_str}). "
                "Mutasi transaksi dikunci untuk menjaga keutuhan perhitungan reward.",
                "ok",
            ),
            unsafe_allow_html=True,
        )
        with st.expander("Perlu mengubah transaksi pada periode ini? Buka Kembali Periode", expanded=False):
            st.caption(
                "Membuka kembali periode akan mengunci ulang reward bulanan hingga periode dikonfirmasi dan ditutup kembali."
            )
            if st.button("Buka Kembali Periode (Reopen)", type="secondary"):
                try:
                    service.reopen_budget_period(year, month)
                    queue_toast(f"Periode {format_month_year(year, month)} dibuka kembali; kelayakan reward dihitung ulang.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(str(exc))
    else:
        if ms.period_status == "past":
            st.markdown(
                note_html(
                    f"Periode {format_month_year(year, month)} sudah berakhir namun masih Terbuka. "
                    "Konfirmasi dan tutup periode di bawah untuk membuka kelayakan reward.",
                    "info",
                ),
                unsafe_allow_html=True,
            )
            with st.form("close_period_form", border=True):
                confirm_all_recorded = st.checkbox(
                    "Saya mengonfirmasi bahwa seluruh transaksi untuk periode ini sudah dicatat.",
                    value=False,
                    help="Konfirmasi eksplisit wajib dicentang sebelum periode dapat ditutup dan reward dievaluasi.",
                )
                if st.form_submit_button("Tutup & Konfirmasi Periode", type="primary"):
                    try:
                        service.close_budget_period(
                            year,
                            month,
                            confirmed=bool(confirm_all_recorded),
                            as_of_date=ref_date,
                        )
                        queue_toast(f"Periode {format_month_year(year, month)} ditutup dan dikonfirmasi.")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(f"Penutupan periode ditolak: {exc}")
        elif ms.period_status == "current":
            st.markdown(
                note_html(
                    f"Periode {format_month_year(year, month)} masih berjalan (Terbuka). "
                    "Penutupan akhir bulan hanya bisa dilakukan setelah bulan selesai sepenuhnya.",
                    "warn",
                ),
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                note_html(
                    f"Periode {format_month_year(year, month)} berada di masa depan sehingga belum dapat ditutup.",
                    "info",
                ),
                unsafe_allow_html=True,
            )

    # 5 kartu komponen Reward
    st.markdown('<div class="pfa-section-title">Alokasi Penghematan &amp; Reward</div>', unsafe_allow_html=True)
    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        render_metric_card(
            rw.savings_label,
            format_rupiah(rw.verified_monthly_savings),
            "monthly_budget − core expense",
            status_label=(
                "Terkonfirmasi"
                if period.period_closed and rw.verified_monthly_savings > 0
                else "Belum Dikonfirmasi"
                if not period.period_closed and rw.verified_monthly_savings > 0
                else "Tidak Positif"
            ),
            status_tone=(
                "green"
                if period.period_closed and rw.verified_monthly_savings > 0
                else "yellow"
                if not period.period_closed and rw.verified_monthly_savings > 0
                else "red"
            ),
        )
    with c2:
        render_metric_card(
            "Savings Allocation",
            format_rupiah(rw.savings_allocation),
            f"Target {rw.savings_percentage}% + sisa cap",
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
            f"Target {rw.next_month_buffer_percentage}%",
        )
    with c5:
        render_metric_card(
            "Maksimum Reward",
            format_rupiah(rw.maximum_reward),
            "Cap aktif" if rw.reward_cap_applied else "Batas per bulan",
            status_label="Cap Aktif" if rw.reward_cap_applied else "Di Bawah Cap",
            status_tone="yellow" if rw.reward_cap_applied else "neutral",
        )

    if not rw.is_unlocked and rw.verified_monthly_savings > 0:
        with st.expander("Simulasi Alokasi jika Periode Ditutup & Syarat Terpenuhi", expanded=False):
            st.dataframe(
                pd.DataFrame(
                    [
                        {"Komponen": "Alokasi Tabungan (Savings)", "Porsi": f"{rw.savings_percentage}% (+ sisa cap)", "Simulasi": format_rupiah(rw.projected_savings_allocation)},
                        {"Komponen": "Reward Allowance", "Porsi": f"{rw.reward_percentage}% (maks {format_rupiah(rw.maximum_reward)})", "Simulasi": format_rupiah(rw.projected_reward_allowance)},
                        {"Komponen": "Next-Month Buffer", "Porsi": f"{rw.next_month_buffer_percentage}%", "Simulasi": format_rupiah(rw.projected_next_month_buffer)},
                        {
                            "Komponen": f"Total Alokasi (= {rw.savings_label})",
                            "Porsi": "100%",
                            "Simulasi": format_rupiah(
                                rw.projected_savings_allocation
                                + rw.projected_reward_allowance
                                + rw.projected_next_month_buffer
                            ),
                        },
                    ]
                ),
                width="stretch",
                hide_index=True,
            )

    # Panel Penyaluran Alokasi Tabungan & Dompet Reward (Phase 2)
    if period.period_closed and rw.is_unlocked:
        st.divider()
        st.subheader("Penyaluran Alokasi ke Akun Tabungan & Dompet Reward")
        if period.reward_disbursed_at is not None:
            disbursed_str = period.reward_disbursed_at.strftime("%Y-%m-%d %H:%M UTC")
            st.markdown(
                note_html(
                    f"Alokasi periode ini sudah disalurkan ({disbursed_str}): "
                    f"Tabungan {format_rupiah(rw.savings_allocation)} & Reward {format_rupiah(rw.reward_allowance)}.",
                    "ok",
                ),
                unsafe_allow_html=True,
            )
        else:
            active_accounts = service.list_accounts(active_only=True)
            source_candidates = [
                a for a in active_accounts if a.account_type in ("bank", "ewallet", "cash") and a.id is not None
            ]
            savings_candidates = [
                a for a in active_accounts if a.account_type == "savings" and a.id is not None
            ]
            reward_candidates = [
                a for a in active_accounts if a.account_type == "reward_wallet" and a.id is not None
            ]
            if (
                not source_candidates
                or (rw.savings_allocation > 0 and not savings_candidates)
                or (rw.reward_allowance > 0 and not reward_candidates)
            ):
                st.markdown(
                    note_html(
                        "Pastikan akun operasional, Tabungan (savings), dan Dompet Reward (reward_wallet) aktif di menu Dompet & Saldo.",
                        "warn",
                    ),
                    unsafe_allow_html=True,
                )
            else:
                with st.form("disburse_reward_form", border=True):
                    dc1, dc2, dc3 = st.columns(3)
                    src_map = {f"{a.name} ({format_rupiah(a.current_balance)})": int(a.id) for a in source_candidates if a.id}
                    sav_map = {f"{a.name} ({format_rupiah(a.current_balance)})": int(a.id) for a in savings_candidates if a.id}
                    rew_map = {f"{a.name} ({format_rupiah(a.current_balance)})": int(a.id) for a in reward_candidates if a.id}
                    with dc1:
                        sel_src = st.selectbox("Akun Sumber Dana", options=list(src_map.keys()))
                    with dc2:
                        sel_sav = st.selectbox("Akun Tabungan Tujuan", options=list(sav_map.keys())) if sav_map else None
                    with dc3:
                        sel_rew = st.selectbox("Akun Dompet Reward Tujuan", options=list(rew_map.keys())) if rew_map else None
                    if st.form_submit_button("Salurkan Alokasi ke Tabungan & Dompet Reward", type="primary"):
                        try:
                            res = service.disburse_period_reward_and_savings(
                                year,
                                month,
                                source_account_id=src_map[sel_src],
                                savings_account_id=sav_map[sel_sav] if sel_sav else None,
                                reward_account_id=rew_map[sel_rew] if sel_rew else None,
                                disbursement_date=ref_date,
                                as_of_date=ref_date,
                            )
                            queue_toast(
                                f"Penyaluran selesai: Tabungan {format_rupiah(res.savings_amount)} & "
                                f"Reward {format_rupiah(res.reward_amount)} dipindahkan."
                            )
                            st.rerun()
                        except ValidationError as exc:
                            st.error(f"Penyaluran gagal: {exc}")

    st.divider()
    ck_left, ck_right = st.columns(2)
    with ck_left:
        st.markdown('<div class="pfa-section-title">Alasan Reward Terkunci</div>', unsafe_allow_html=True)
        if rw.lock_reasons:
            for reason in rw.lock_reasons:
                st.markdown(note_html(reason, "lock"), unsafe_allow_html=True)
        else:
            st.markdown(note_html("Tidak ada pengunci — seluruh syarat reward terpenuhi.", "ok"), unsafe_allow_html=True)

    with ck_right:
        st.markdown('<div class="pfa-section-title">Syarat Terpenuhi</div>', unsafe_allow_html=True)
        if rw.passed_checks:
            for item in rw.passed_checks:
                st.markdown(note_html(item, "ok"), unsafe_allow_html=True)
        else:
            st.markdown(note_html("Belum ada syarat yang terpenuhi pada periode ini.", "info"), unsafe_allow_html=True)

    with st.expander("Dokumentasi Formula & Pembulatan Integer Rupiah", expanded=False):
        st.markdown(
            f"""
- **{rw.savings_label}** = `monthly_budget - core_budget_expense` = `{format_rupiah(ms.monthly_budget)} - {format_rupiah(ms.expenses_to_date)} = {format_rupiah(rw.verified_monthly_savings)}`
- **Reward Allowance (jika terbuka)** = `min((amount × {rw.reward_percentage}) // 100, {format_rupiah(rw.maximum_reward)})`
- **Next-Month Buffer (jika terbuka)** = `(amount × {rw.next_month_buffer_percentage}) // 100`
- **Savings Allocation** = `amount - reward_allowance - next_month_buffer` (seluruh sisa pembulatan/cap masuk ke Tabungan).
- **Adherence Minimal**: `{format_percentage(rw.min_adherence_required_pct, decimals=0)}` (aktual: `{format_percentage(rw.actual_daily_adherence_pct, empty_label='Belum Dimulai')}`).
"""
        )
