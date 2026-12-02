"""Halaman Evaluasi Reward — Konfirmasi Penutupan Periode, Kelayakan, dan Alokasi Reward."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components.metrics import render_metric_card, render_page_header
from components.sidebar import get_active_context
from models.validators import ValidationError
from utils.formatting import format_month_year, format_percentage, format_rupiah

service, year, month, ref_date = get_active_context()
snapshot = service.get_dashboard_snapshot(year, month, as_of_date=ref_date)
rw = snapshot.reward_evaluation
ms = snapshot.monthly_summary
period = snapshot.budget_period

render_page_header(
    f"Evaluasi Reward Bulanan — {format_month_year(year, month)}",
    "Reward hanya terbuka setelah bulan berakhir, pengguna menutup & mengonfirmasi periode secara eksplisit, dan seluruh syarat disiplin terpenuhi.",
)

if "period_action_feedback" in st.session_state:
    kind, message = st.session_state.pop("period_action_feedback")
    if kind == "success":
        st.success(message)
    else:
        st.warning(message)

# ------------------------------------------------------------------
# Panel Konfirmasi & Penutupan Periode Akhir Bulan
# ------------------------------------------------------------------
st.subheader("Status Penutupan & Konfirmasi Akhir Bulan")

if period.period_closed:
    closed_at_str = (
        period.closed_at.strftime("%Y-%m-%d %H:%M UTC")
        if period.closed_at is not None
        else "-"
    )
    st.success(
        f"**Periode Tertutup & Terkonfirmasi** (ditutup pada `{closed_at_str}`). "
        "Penambahan, pengubahan, penghapusan lembut, dan pemulihan transaksi pada periode ini "
        "dikunci untuk menjaga integritas perhitungan reward."
    )
    with st.expander("Perlu mengubah transaksi pada periode ini? Buka Kembali Periode", expanded=False):
        st.warning(
            "**Perhatian:** Membuka kembali periode (`reopen`) akan mengubah status menjadi **Terbuka**, "
            "mengunci kembali reward bulanan hingga periode ditutup ulang, dan menghitung ulang kelayakan reward."
        )
        if st.button("Buka Kembali Periode (Reopen)", type="secondary"):
            try:
                service.reopen_budget_period(year, month)
                st.session_state["period_action_feedback"] = (
                    "warning",
                    f"Periode {format_month_year(year, month)} telah dibuka kembali. "
                    "Reward kini kembali terkunci hingga periode dikonfirmasi dan ditutup ulang.",
                )
                st.rerun()
            except ValidationError as exc:
                st.error(str(exc))
else:
    if ms.period_status == "past":
        st.info(
            f"Periode **{format_month_year(year, month)}** sudah berakhir, namun statusnya masih **Terbuka**. "
            "Selama periode masih terbuka, reward tetap **Terkunci** dan surplus disebut sebagai "
            "**Surplus berdasarkan transaksi tercatat**."
        )
        with st.form("close_period_form"):
            confirm_all_recorded = st.checkbox(
                "Saya mengonfirmasi bahwa seluruh transaksi untuk periode ini sudah dicatat.",
                value=False,
            )
            submit_close = st.form_submit_button("Tutup & Konfirmasi Periode", type="primary")
            if submit_close:
                try:
                    service.close_budget_period(
                        year,
                        month,
                        confirmed=bool(confirm_all_recorded),
                        as_of_date=ref_date,
                    )
                    st.session_state["period_action_feedback"] = (
                        "success",
                        f"Periode {format_month_year(year, month)} berhasil ditutup dan dikonfirmasi. "
                        "Kelayakan reward telah dihitung ulang.",
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Penutupan periode ditolak: {exc}")
    elif ms.period_status == "current":
        st.warning(
            f"Periode **{format_month_year(year, month)}** masih berjalan (**Terbuka**). "
            "Penutupan dan konfirmasi akhir bulan hanya dapat dilakukan setelah bulan berakhir sepenuhnya."
        )
    else:
        st.warning(
            f"Periode **{format_month_year(year, month)}** berada di masa depan (**Terbuka**) "
            "sehingga belum dapat ditutup."
        )

st.divider()

# ------------------------------------------------------------------
# Banner status utama reward
# ------------------------------------------------------------------
if rw.is_unlocked:
    st.success(
        f"**Reward Terbuka (Eligible)!** Anda berhak atas reward allowance sebesar "
        f"**{format_rupiah(rw.reward_allowance)}** dari **{rw.savings_label.lower()}** sebesar "
        f"**{format_rupiah(rw.verified_monthly_savings)}**."
    )
else:
    st.warning(
        "**Reward Terkunci.** Reward allowance aktual adalah **Rp0** hingga seluruh syarat kelayakan "
        "(termasuk penutupan & konfirmasi periode akhir bulan) terpenuhi."
    )

# Kartu komponen terpisah sesuai spesifikasi produk
c1, c2, c3, c4, c5 = st.columns(5)
with c1:
    render_metric_card(
        rw.savings_label,
        format_rupiah(rw.verified_monthly_savings),
        "monthly_budget - pengeluaran budget utama",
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
        f"Target {rw.next_month_buffer_percentage}% dari {rw.savings_label.lower()}",
    )
with c5:
    render_metric_card(
        "Maksimum Reward",
        format_rupiah(rw.maximum_reward),
        "Cap bulanan berlaku" if rw.reward_cap_applied else "Batas maksimum per bulan",
        status_label="Cap Aktif" if rw.reward_cap_applied else "Di Bawah Cap",
        status_tone="yellow" if rw.reward_cap_applied else "neutral",
    )

# Jika terkunci tetapi surplus positif, tampilkan simulasi terpisah agar transparan
if not rw.is_unlocked and rw.verified_monthly_savings > 0:
    st.subheader("Simulasi Alokasi jika Periode Ditutup & Seluruh Syarat Terpenuhi")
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
                "Komponen": f"Total Alokasi (Wajib = {rw.savings_label})",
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

# ------------------------------------------------------------------
# Panel Penyaluran Alokasi Tabungan & Dompet Reward (Phase 2 Ledger)
# ------------------------------------------------------------------
if period.period_closed and rw.is_unlocked:
    st.divider()
    st.subheader("Penyaluran Alokasi ke Akun Tabungan & Dompet Reward")
    if period.reward_disbursed_at is not None:
        disbursed_str = period.reward_disbursed_at.strftime("%Y-%m-%d %H:%M UTC")
        st.success(
            f"**Alokasi periode ini sudah disalurkan pada `{disbursed_str}`.** "
            f"Tabungan ({format_rupiah(rw.savings_allocation)}) dan Reward Allowance "
            f"({format_rupiah(rw.reward_allowance)}) telah dipindahkan ke akun tujuan."
        )
    else:
        st.info(
            "Periode sudah ditutup dan reward berstatus **Terbuka**. Anda dapat langsung memindahkan "
            f"**Tabungan ({format_rupiah(rw.savings_allocation)})** ke akun Tabungan dan "
            f"**Reward Allowance ({format_rupiah(rw.reward_allowance)})** ke akun Dompet Reward "
            "melalui transfer internal bebas biaya admin."
        )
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

        if not source_candidates or (rw.savings_allocation > 0 and not savings_candidates) or (
            rw.reward_allowance > 0 and not reward_candidates
        ):
            st.warning(
                "Pastikan tersedia akun sumber operasional (Bank/E-Wallet/Tunai), akun bertipe **Tabungan (`savings`)**, "
                "dan akun bertipe **Dompet Reward (`reward_wallet`)** di menu **Akun & Saldo**."
            )
        else:
            with st.form("disburse_reward_form"):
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
                        st.session_state["period_action_feedback"] = (
                            "success",
                            f"Penyaluran berhasil: Tabungan {format_rupiah(res.savings_amount)} dan "
                            f"Reward {format_rupiah(res.reward_amount)} telah dipindahkan ke akun tujuan.",
                        )
                        st.rerun()
                    except ValidationError as exc:
                        st.error(f"Penyaluran gagal: {exc}")

st.divider()
left_col, right_col = st.columns(2)

with left_col:
    st.subheader("Alasan Reward Terkunci")
    if rw.lock_reasons:
        for reason in rw.lock_reasons:
            st.error(f"✕ {reason}")
    else:
        st.success("✓ Tidak ada pengunci. Seluruh syarat kelayakan reward telah terpenuhi.")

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
        - **{rw.savings_label}** = `monthly_budget - core_budget_expense` = `{format_rupiah(ms.monthly_budget)} - {format_rupiah(ms.expenses_to_date)} = {format_rupiah(rw.verified_monthly_savings)}`
        - **Reward Allowance (jika terbuka)** = `min((amount × {rw.reward_percentage}) // 100, {format_rupiah(rw.maximum_reward)})`
        - **Next-Month Buffer (jika terbuka)** = `(amount × {rw.next_month_buffer_percentage}) // 100`
        - **Savings Allocation** = `amount - reward_allowance - next_month_buffer`
        - **Metode Pembulatan**: Pembulatan integer langsung (`amount * percentage // 100`, tidak dibulatkan ke kelipatan Rp100). Sisa rupiah pembulatan (*residual rounding*) dan kelebihan di atas cap maksimum otomatis masuk ke **Savings Allocation** sehingga total selalu tepat sama dengan penghematan terkonfirmasi.
        - **Syarat Adherence Minimal**: `{format_percentage(rw.min_adherence_required_pct, decimals=0)}` (saat ini: `{format_percentage(rw.actual_daily_adherence_pct, empty_label='Belum Dimulai')}`).
        - **Penggunaan Reward Expense**: Transaksi dengan `is_reward = True` tercatat terpisah (`{format_rupiah(ms.reward_expenses_to_date)}` pada bulan ini) dan masuk dalam **Total Arus Kas Keluar**, sementara reward yang belum dipakai tidak dihitung sebagai actual expense.
        """
    )
