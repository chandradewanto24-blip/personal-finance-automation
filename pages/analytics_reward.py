"""Halaman 4: Analitik & Reward.

Berisi dua tab utama:
1. Tren & Indikator Bulanan (grafik harian, mingguan, kategori, perkiraan akhir bulan, dan 8 indikator utama).
2. Evaluasi Reward & Tutup Periode (konfirmasi akhir bulan, pembagian tabungan/reward, dan penyaluran ke dompet).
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
from components.section_nav import render_section_nav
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

SECTION_STATE_KEY = "analytics_active_section"
SECTIONS: tuple[str, ...] = (
    "Tren & Ringkasan Bulanan",
    "Evaluasi Reward & Tutup Periode",
)

# Mapping seluruh 8 indikator ke istilah sehari-hari yang mudah dipahami
FRIENDLY_KPI_LABELS: dict[str, str] = {
    "budget_utilization": "Serapan Budget",
    "time_elapsed": "Hari Berjalan",
    "pacing_index": "Laju Belanja",
    "daily_adherence": "Konsistensi Harian",
    "weekly_adherence": "Konsistensi Mingguan",
    "forecast_variance": "Perkiraan Sisa Akhir Bulan",
    "remaining_monthly_budget": "Sisa Budget Bulanan",
    "closing_rollover": "Sisa Bawaan Terakhir",
}


def _friendly_kpi_explanation(kpi_key: str, fallback: str, monthly_summary, forecast) -> str:
    if kpi_key == "budget_utilization":
        return (
            f"Terpakai {format_rupiah(monthly_summary.expenses_to_date)} dari target "
            f"{format_rupiah(monthly_summary.monthly_budget)}."
        )
    if kpi_key == "time_elapsed":
        return (
            f"Sudah jalan {monthly_summary.elapsed_days} dari {monthly_summary.total_days_in_month} hari "
            f"(sisa {monthly_summary.remaining_days} hari)."
        )
    if kpi_key == "pacing_index":
        return (
            "Kecepatan belanja dibanding jumlah hari yang sudah lewat."
            if monthly_summary.pacing_index is not None
            else "Belum dihitung karena bulan ini belum mulai."
        )
    if kpi_key == "daily_adherence":
        return (
            f"{monthly_summary.adherent_days_count} dari {monthly_summary.elapsed_days} hari masih sesuai jatah harian."
            if monthly_summary.elapsed_days > 0
            else "Belum ada hari yang jalan di bulan ini."
        )
    if kpi_key == "weekly_adherence":
        return (
            "Persentase hari yang sesuai budget di minggu ini (Senin sampai Minggu)."
            if monthly_summary.weekly_adherence_pct is not None
            else "Belum ada minggu yang jalan di bulan ini."
        )
    if kpi_key == "forecast_variance":
        if monthly_summary.elapsed_days == 0:
            return "Belum bisa diperkirakan karena bulan ini belum mulai."
        side = "kurang" if forecast.is_projected_deficit else "sisa"
        return (
            f"Kalau rata-rata harian sama, akhir bulan diperkirakan {side} "
            f"{format_rupiah(abs(forecast.projected_surplus_or_deficit))}."
        )
    if kpi_key == "remaining_monthly_budget":
        return (
            f"Sisa target bulan ini setelah dikurangi belanja "
            f"{format_rupiah(monthly_summary.expenses_to_date)}."
        )
    if kpi_key == "closing_rollover":
        return "Sisa lebih (+) atau minus (-) dari hari terakhir yang dibawa ke besok."
    return fallback.replace("\u2014", " - ").replace("\u2013", " sampai ")


def _friendly_forecast_summary(forecast) -> str:
    if forecast.elapsed_days == 0:
        return "Bulan ini belum mulai, jadi perkiraan akhir bulan belum dihitung."
    if forecast.actual_to_date == 0:
        return (
            f"Sampai hari ke-{forecast.elapsed_days} belum ada pengeluaran budget. "
            f"Sisa target masih penuh {format_rupiah(forecast.projected_surplus_or_deficit)}."
        )
    side = "kurang" if forecast.is_projected_deficit else "sisa"
    return (
        f"Dengan rata-rata belanja {format_rupiah(forecast.average_daily_spending)}/hari selama "
        f"{forecast.elapsed_days} hari, total akhir bulan diperkirakan "
        f"{format_rupiah(forecast.projected_end_of_month_spending)} "
        f"({side} {format_rupiah(abs(forecast.projected_surplus_or_deficit))})."
    )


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
        f"Analitik & Reward ({format_month_year(year, month)})",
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

active_section = render_section_nav(SECTIONS, state_key=SECTION_STATE_KEY)

# ==================================================================
# BAGIAN 1: TREN & RINGKASAN BULANAN
# ==================================================================
if active_section == "Tren & Ringkasan Bulanan":
    req_display = (
        format_rupiah(ms.required_daily_spending_limit)
        if ms.required_daily_spending_limit is not None
        else "Hari Terakhir"
        if ms.period_status == "current"
        else "Selesai"
    )
    proj_label = "Estimasi Kurang Akhir Bulan" if fc.is_projected_deficit else "Estimasi Sisa Akhir Bulan"

    # Baris 1: 3 kartu pengeluaran bulanan (lega, tidak terpotong)
    st.markdown(
        stat_strip_html(
            [
                ("Terpakai dari Budget", format_rupiah(ms.core_budget_expense), f"Target {format_rupiah(ms.monthly_budget)}", "teal"),
                ("Pengeluaran Reward ★", format_rupiah(ms.reward_expense), "Di luar target harian", "amber"),
                ("Total Pengeluaran", format_rupiah(ms.total_cash_outflow), "Budget + Reward", ""),
            ],
            columns=3,
        ),
        unsafe_allow_html=True,
    )

    # Baris 2: 4 kartu perkiraan & batas aman harian
    st.markdown(
        stat_strip_html(
            [
                ("Rata-Rata Harian", format_rupiah(ms.average_daily_spending), f"{ms.elapsed_days} dari {ms.total_days_in_month} hari", ""),
                ("Batas Aman Harian", req_display, f"Sisa {ms.remaining_days} hari lagi", ""),
                ("Perkiraan Akhir Bulan", format_rupiah(fc.projected_end_of_month_spending), fc.status_label, "red" if fc.is_projected_deficit else "green"),
                (
                    proj_label,
                    format_signed_rupiah(fc.projected_surplus_or_deficit),
                    "Target dikurangi perkiraan",
                    "red" if fc.is_projected_deficit else "green",
                ),
            ],
            columns=4,
        ),
        unsafe_allow_html=True,
    )
    st.caption(_friendly_forecast_summary(fc))

    # Grafik utama
    st.plotly_chart(build_daily_spending_trend_chart(daily), width="stretch")

    g_left, g_right = st.columns([1.2, 1.0], gap="medium")
    with g_left:
        st.plotly_chart(build_weekly_plan_vs_actual_chart(weekly), width="stretch")
    with g_right:
        if snapshot.category_breakdown:
            st.plotly_chart(build_category_breakdown_chart(snapshot.category_breakdown), width="stretch")
        else:
            render_empty_state(
                "Belum Ada Rincian Kategori",
                "Grafik kategori muncul otomatis setelah ada pengeluaran dari budget bulan ini.",
            )

    # Tabel 8 indikator utama
    st.markdown('<div class="pfa-section-title">8 Indikator Kesehatan Budget</div>', unsafe_allow_html=True)
    kpi_df = pd.DataFrame(
        [
            {
                "Indikator": FRIENDLY_KPI_LABELS.get(k.key, k.label),
                "Nilai": k.formatted_value,
                "Status": k.status_label,
                "Penjelasan": _friendly_kpi_explanation(k.key, k.explanation, ms, fc),
            }
            for k in kpi_list
        ]
    )
    st.dataframe(kpi_df, width="stretch", hide_index=True)

    with st.expander("Lihat Rincian Mingguan (Senin sampai Minggu)", expanded=False):
        w_rows = [
            {
                "Minggu": f"Minggu {w.week_number}" + (" (Parsial)" if w.is_partial_week else ""),
                "Tanggal": f"{format_indonesian_date(w.start_date)} s/d {format_indonesian_date(w.end_date)}",
                "Hari": f"{w.completed_days_count}/{w.days_in_week}",
                "Target Dasar": format_rupiah(w.planned_base_budget),
                "Jatah Mingguan": format_rupiah(w.total_available),
                "Terpakai": format_rupiah(w.actual_expenses),
                "Reward ★": format_rupiah(w.reward_expenses),
                "Total Keluar": format_rupiah(w.total_cash_outflow),
                "Sisa Akhir Minggu": format_signed_rupiah(w.closing_rollover),
                "Selisih": format_signed_rupiah(w.variance),
                "Konsistensi": format_percentage(w.adherence_percentage, empty_label="-"),
                "Status": w.status_label,
            }
            for w in weekly
        ]
        st.dataframe(pd.DataFrame(w_rows), width="stretch", hide_index=True)
        st.caption(
            "Sisa Akhir Minggu adalah sisa bawaan di hari terakhir minggu itu (bukan penjumlahan harian)."
        )

    with st.expander("Lihat Rincian Harian Lengkap", expanded=False):
        d_rows = [
            {
                "Tanggal": d.target_date.isoformat(),
                "Hari": INDONESIAN_WEEKDAYS[d.target_date.weekday()],
                "Budget Dasar": format_rupiah(d.daily_base_budget),
                "Sisa Bawaan": format_signed_rupiah(d.opening_rollover),
                "Jatah Hari Ini": format_rupiah(d.effective_available_today if d.is_elapsed else d.daily_base_budget),
                "Terpakai": format_rupiah(d.actual_today) if d.is_elapsed else "-",
                "Reward ★": format_rupiah(d.reward_spending_today) if d.is_elapsed else "-",
                "Total Keluar": format_rupiah(d.total_cash_outflow_today) if d.is_elapsed else "-",
                "Sisa ke Besok": format_signed_rupiah(d.closing_rollover) if d.is_elapsed else "-",
                "Status": d.status_label,
            }
            for d in daily
        ]
        st.dataframe(pd.DataFrame(d_rows), width="stretch", hide_index=True)

    with st.expander("Acuan Rentang Status Indikator", expanded=False):
        t1, t2 = st.columns(2)
        with t1:
            st.markdown("**Rentang Laju Belanja**")
            st.dataframe(
                pd.DataFrame(
                    [
                        {"Rentang": f"<= {pacing_th.ahead_max}", "Status": pacing_th.label_ahead},
                        {"Rentang": f"{pacing_th.ahead_max} s/d {pacing_th.on_track_max}", "Status": pacing_th.label_on_track},
                        {"Rentang": f"{pacing_th.on_track_max} s/d {pacing_th.at_risk_max}", "Status": pacing_th.label_at_risk},
                        {"Rentang": f"> {pacing_th.at_risk_max}", "Status": pacing_th.label_off_track},
                    ]
                ),
                width="stretch",
                hide_index=True,
            )
        with t2:
            st.markdown("**Rentang Konsistensi Harian & Mingguan**")
            st.dataframe(
                pd.DataFrame(
                    [
                        {"Rentang": f">= {adh_th.excellent_min}%", "Status": adh_th.label_excellent},
                        {"Rentang": f"{adh_th.good_min}% s/d {adh_th.excellent_min}%", "Status": adh_th.label_good},
                        {"Rentang": f"{adh_th.monitor_min}% s/d {adh_th.good_min}%", "Status": adh_th.label_monitor},
                        {"Rentang": f"< {adh_th.monitor_min}%", "Status": adh_th.label_action_needed},
                    ]
                ),
                width="stretch",
                hide_index=True,
            )

# ==================================================================
# BAGIAN 2: EVALUASI REWARD & TUTUP PERIODE
# ==================================================================
else:
    st.markdown('<div class="pfa-section-title">Konfirmasi & Penutupan Akhir Bulan</div>', unsafe_allow_html=True)

    if period.period_closed:
        closed_at_str = period.closed_at.strftime("%Y-%m-%d %H:%M UTC") if period.closed_at else "-"
        st.markdown(
            note_html(
                f"Bulan {format_month_year(year, month)} sudah ditutup dan dikonfirmasi ({closed_at_str}). "
                "Catatan bulan ini dikunci biar hitungan reward tidak berubah.",
                "ok",
            ),
            unsafe_allow_html=True,
        )
        with st.expander("Perlu ubah transaksi bulan ini? Buka lagi periodenya", expanded=False):
            st.caption(
                "Kalau dibuka lagi, status reward otomatis terkunci ulang sampai periode dikonfirmasi lagi."
            )
            if st.button("Buka Lagi Periode Ini", type="secondary"):
                try:
                    service.reopen_budget_period(year, month)
                    queue_toast(f"Periode {format_month_year(year, month)} dibuka lagi.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(str(exc))
    else:
        if ms.period_status == "past":
            st.markdown(
                note_html(
                    f"Bulan {format_month_year(year, month)} sudah selesai, tapi belum ditutup. "
                    "Konfirmasi di bawah kalau catatan sudah lengkap biar jatah reward bisa dibuka.",
                    "info",
                ),
                unsafe_allow_html=True,
            )
            with st.form("close_period_form", border=True):
                confirm_all_recorded = st.checkbox(
                    "Saya mengonfirmasi bahwa seluruh transaksi untuk periode ini sudah dicatat.",
                    value=False,
                    help="Centang konfirmasi ini sebelum menutup bulan dan cek jatah reward.",
                )
                if st.form_submit_button("Tutup & Konfirmasi Periode", type="primary"):
                    try:
                        service.close_budget_period(
                            year,
                            month,
                            confirmed=bool(confirm_all_recorded),
                            as_of_date=ref_date,
                        )
                        queue_toast(f"Periode {format_month_year(year, month)} berhasil ditutup.")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(f"Belum bisa ditutup: {exc}")
        elif ms.period_status == "current":
            st.markdown(
                note_html(
                    f"Bulan {format_month_year(year, month)} masih jalan. "
                    "Penutupan baru bisa dilakukan setelah bulan ini selesai.",
                    "warn",
                ),
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                note_html(
                    f"Bulan {format_month_year(year, month)} belum mulai, jadi belum bisa ditutup.",
                    "info",
                ),
                unsafe_allow_html=True,
            )

    # Pembagian Penghematan & Reward (3 kartu di baris 1 + 2 kartu di baris 2 agar lega)
    st.markdown('<div class="pfa-section-title">Pembagian Sisa Budget & Reward</div>', unsafe_allow_html=True)
    r1, r2, r3 = st.columns(3)
    with r1:
        render_metric_card(
            rw.savings_label,
            format_rupiah(rw.verified_monthly_savings),
            "Target bulanan dikurangi terpakai",
            status_label=(
                "Terkonfirmasi"
                if period.period_closed and rw.verified_monthly_savings > 0
                else "Belum Dikonfirmasi"
                if not period.period_closed and rw.verified_monthly_savings > 0
                else "Tidak Ada Sisa"
            ),
            status_tone=(
                "green"
                if period.period_closed and rw.verified_monthly_savings > 0
                else "yellow"
                if not period.period_closed and rw.verified_monthly_savings > 0
                else "red"
            ),
        )
    with r2:
        render_metric_card(
            "Porsi Tabungan",
            format_rupiah(rw.savings_allocation),
            f"Target {rw.savings_percentage}% + sisa pembulatan/batas",
        )
    with r3:
        render_metric_card(
            "Jatah Reward",
            format_rupiah(rw.reward_allowance),
            f"Target {rw.reward_percentage}% (maks {format_rupiah(rw.maximum_reward)})",
            status_label=rw.status_label,
            status_tone=rw.status_tone,
        )

    r4, r5 = st.columns(2)
    with r4:
        render_metric_card(
            "Cadangan Bulan Depan",
            format_rupiah(rw.next_month_buffer),
            f"Target {rw.next_month_buffer_percentage}% dari sisa budget",
        )
    with r5:
        render_metric_card(
            "Batas Maksimal Reward",
            format_rupiah(rw.maximum_reward),
            "Batas maksimal berlaku" if rw.reward_cap_applied else "Batas reward per bulan",
            status_label="Batas Berlaku" if rw.reward_cap_applied else "Di Bawah Batas",
            status_tone="yellow" if rw.reward_cap_applied else "neutral",
        )

    if not rw.is_unlocked and rw.verified_monthly_savings > 0:
        with st.expander("Lihat perkiraan pembagian kalau bulan ini ditutup", expanded=False):
            st.dataframe(
                pd.DataFrame(
                    [
                        {"Bagian": "Porsi Tabungan", "Porsi": f"{rw.savings_percentage}% (+ sisa batas)", "Perkiraan": format_rupiah(rw.projected_savings_allocation)},
                        {"Bagian": "Jatah Reward", "Porsi": f"{rw.reward_percentage}% (maks {format_rupiah(rw.maximum_reward)})", "Perkiraan": format_rupiah(rw.projected_reward_allowance)},
                        {"Bagian": "Cadangan Bulan Depan", "Porsi": f"{rw.next_month_buffer_percentage}%", "Perkiraan": format_rupiah(rw.projected_next_month_buffer)},
                        {
                            "Bagian": f"Total (= {rw.savings_label})",
                            "Porsi": "100%",
                            "Perkiraan": format_rupiah(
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

    # Pindahkan ke Tabungan & Dompet Reward
    if period.period_closed and rw.is_unlocked:
        st.divider()
        st.subheader("Pindahkan ke Tabungan & Dompet Reward")
        if period.reward_disbursed_at is not None:
            disbursed_str = period.reward_disbursed_at.strftime("%Y-%m-%d %H:%M UTC")
            st.markdown(
                note_html(
                    f"Dana bulan ini sudah dipindahkan ({disbursed_str}): "
                    f"Tabungan {format_rupiah(rw.savings_allocation)} dan Reward {format_rupiah(rw.reward_allowance)}.",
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
                        "Pastikan akun harian (bank/e-wallet/tunai), Tabungan, dan Dompet Reward sudah aktif di menu Dompet & Saldo.",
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
                        sel_src = st.selectbox("Dari Akun", options=list(src_map.keys()))
                    with dc2:
                        sel_sav = st.selectbox("Ke Akun Tabungan", options=list(sav_map.keys())) if sav_map else None
                    with dc3:
                        sel_rew = st.selectbox("Ke Dompet Reward", options=list(rew_map.keys())) if rew_map else None
                    if st.form_submit_button("Pindahkan ke Tabungan & Dompet Reward", type="primary"):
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
                                f"Dana berhasil dipindahkan: Tabungan {format_rupiah(res.savings_amount)} dan "
                                f"Reward {format_rupiah(res.reward_amount)}."
                            )
                            st.rerun()
                        except ValidationError as exc:
                            st.error(f"Gagal memindahkan: {exc}")

    st.divider()
    ck_left, ck_right = st.columns(2)
    with ck_left:
        st.markdown('<div class="pfa-section-title">Yang Belum Terpenuhi</div>', unsafe_allow_html=True)
        if rw.lock_reasons:
            for reason in rw.lock_reasons:
                st.markdown(note_html(reason, "lock"), unsafe_allow_html=True)
        else:
            st.markdown(note_html("Semua syarat reward sudah terpenuhi.", "ok"), unsafe_allow_html=True)

    with ck_right:
        st.markdown('<div class="pfa-section-title">Syarat yang Sudah Terpenuhi</div>', unsafe_allow_html=True)
        if rw.passed_checks:
            for item in rw.passed_checks:
                st.markdown(note_html(item, "ok"), unsafe_allow_html=True)
        else:
            st.markdown(note_html("Belum ada syarat yang terpenuhi di bulan ini.", "info"), unsafe_allow_html=True)

    with st.expander("Cara Hitung Pembagian Sisa Budget", expanded=False):
        st.markdown(
            f"""
- **{rw.savings_label}**: `Target bulanan - Terpakai` = `{format_rupiah(ms.monthly_budget)} - {format_rupiah(ms.expenses_to_date)} = {format_rupiah(rw.verified_monthly_savings)}`
- **Jatah Reward**: `min((sisa x {rw.reward_percentage}) // 100, {format_rupiah(rw.maximum_reward)})`
- **Cadangan Bulan Depan**: `(sisa x {rw.next_month_buffer_percentage}) // 100`
- **Porsi Tabungan**: sisa setelah reward dan cadangan (termasuk sisa pembulatan atau kelebihan batas reward).
- **Syarat Konsistensi Harian**: minimal `{format_percentage(rw.min_adherence_required_pct, decimals=0)}` (saat ini `{format_percentage(rw.actual_daily_adherence_pct, empty_label='Belum mulai')}`).
"""
        )
