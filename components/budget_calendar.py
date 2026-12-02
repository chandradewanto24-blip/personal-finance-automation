"""Kalender Budget Bulanan Interaktif (Senin–Minggu) dengan drill-down transaksi per tanggal.

Terinspirasi Money Manager, Copilot Money, dan Daily Budget Original:
- Grid 7 kolom (`Sen` s/d `Min`) yang menampilkan setiap hari dalam periode budget aktif.
- Setiap sel: nomor hari, badge status (`Hemat`, `No-Spend`, `Mepet`, `Over`, `Mendatang`),
  Actual Terpakai (angka utama), Jatah Efektif, Closing Rollover (+/-), dan ikon `★` bila ada
  pengeluaran reward pada hari tersebut.
- Sorotan khusus untuk Hari Ini (As-of Date) dan tanggal yang sedang dipilih.

Fungsi murni (`classify_calendar_day_status`, `compute_calendar_month_stats`,
`build_calendar_weeks_grid`, `render_budget_calendar_html`) tidak bergantung pada Streamlit
sehingga dapat diuji unit secara penuh. Komponen ini hanya MEMBACA hasil `budget_engine`
(tidak mengubah aturan akuntansi apa pun).
"""

from __future__ import annotations

import calendar
import html
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from models.domain import DailyBudgetSummary
from utils.date_utils import get_month_date_range
from utils.formatting import format_month_year, format_rupiah

WEEKDAY_SHORT_LABELS: tuple[str, ...] = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")

# Hari dianggap "Mepet" bila actual sudah >= 85% dari jatah efektif (atau rollover penutupan negatif)
TIGHT_USAGE_THRESHOLD_PCT = 85

STATUS_HEMAT = ("Hemat", "hemat")
STATUS_NO_SPEND = ("No-Spend", "nospend")
STATUS_TIGHT = ("Mepet", "tight")
STATUS_OVER = ("Over", "over")
STATUS_FUTURE = ("Mendatang", "future")

STATUS_TOOLTIPS: dict[str, str] = {
    "hemat": "Pengeluaran budget utama di bawah jatah efektif dengan buffer aman.",
    "nospend": "Tidak ada pengeluaran budget utama pada hari ini.",
    "tight": "Pengeluaran mendekati jatah efektif (>= 85%) atau membawa defisit rollover.",
    "over": "Pengeluaran budget utama melebihi jatah efektif hari ini.",
    "future": "Hari belum berjalan sehingga belum dinilai.",
}


@dataclass(frozen=True)
class CalendarMonthStats:
    """Ringkasan jumlah hari per status untuk pill ringkasan kalender."""

    hemat_days: int
    mepet_days: int
    over_days: int
    no_spend_days: int
    upcoming_days: int
    reward_days: int
    adherent_days: int
    elapsed_days: int


def classify_calendar_day_status(day: DailyBudgetSummary) -> tuple[str, str]:
    """Mengklasifikasikan satu hari menjadi (label badge, kode status CSS).

    Urutan aturan:
    1. Hari belum berjalan -> `Mendatang`.
    2. Actual core > jatah efektif (tidak patuh) -> `Over`.
    3. Actual core = 0 -> `No-Spend`.
    4. Closing rollover negatif ATAU actual >= 85% jatah efektif -> `Mepet`.
    5. Selain itu -> `Hemat`.
    """
    if not day.is_elapsed:
        return STATUS_FUTURE

    adherent = (
        day.is_adherent
        if day.is_adherent is not None
        else day.actual_today <= day.effective_available_today
    )
    if not adherent:
        return STATUS_OVER
    if day.actual_today == 0:
        return STATUS_NO_SPEND
    if day.closing_rollover < 0:
        return STATUS_TIGHT
    if day.effective_available_today > 0 and (
        day.actual_today * 100 >= day.effective_available_today * TIGHT_USAGE_THRESHOLD_PCT
    ):
        return STATUS_TIGHT
    return STATUS_HEMAT


def compute_calendar_month_stats(daily_summaries: Sequence[DailyBudgetSummary]) -> CalendarMonthStats:
    """Menghitung jumlah hari Hemat, Mepet, Over, No-Spend, Mendatang, dan hari dengan reward."""
    counts = {"hemat": 0, "tight": 0, "over": 0, "nospend": 0, "future": 0}
    reward_days = 0
    adherent_days = 0
    elapsed_days = 0
    for day in daily_summaries:
        _, code = classify_calendar_day_status(day)
        counts[code] += 1
        if day.is_elapsed:
            elapsed_days += 1
            if code != "over":
                adherent_days += 1
            if day.reward_spending_today > 0:
                reward_days += 1
    return CalendarMonthStats(
        hemat_days=counts["hemat"],
        mepet_days=counts["tight"],
        over_days=counts["over"],
        no_spend_days=counts["nospend"],
        upcoming_days=counts["future"],
        reward_days=reward_days,
        adherent_days=adherent_days,
        elapsed_days=elapsed_days,
    )


def build_calendar_weeks_grid(
    year: int,
    month: int,
    daily_summaries: Sequence[DailyBudgetSummary],
) -> list[list[DailyBudgetSummary | None]]:
    """Menyusun minggu kalender Senin–Minggu (7 slot) dengan padding `None` di awal/akhir bulan."""
    by_date = {d.target_date: d for d in daily_summaries}
    weeks: list[list[DailyBudgetSummary | None]] = []
    for week in calendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
        row: list[DailyBudgetSummary | None] = []
        for day_date in week:
            row.append(by_date.get(day_date) if day_date.month == month else None)
        weeks.append(row)
    # Buang baris yang seluruhnya kosong (tidak terjadi pada data lengkap, tetapi aman)
    return [w for w in weeks if any(cell is not None for cell in w)]


def format_signed_compact(amount: int) -> str:
    """Format rollover bertanda: `+Rp12.000`, `-Rp5.000`, atau `Rp0`."""
    if amount > 0:
        return f"+{format_rupiah(amount)}"
    if amount < 0:
        return f"-{format_rupiah(abs(amount))}"
    return format_rupiah(0)


def _cell_html(
    day: DailyBudgetSummary,
    *,
    reference_date: date | None,
    selected_date: date | None,
) -> str:
    label, code = classify_calendar_day_status(day)
    classes = ["pfa-cal-cell", f"pfa-st-{code}"]
    is_today = reference_date is not None and day.target_date == reference_date
    if is_today:
        classes.append("pfa-today")
    if selected_date is not None and day.target_date == selected_date and not is_today:
        classes.append("pfa-selected")

    star = (
        '<span class="pfa-cal-star" title="Ada pengeluaran Reward">★</span>'
        if day.reward_spending_today > 0
        else ""
    )
    today_tag = '<span class="pfa-cal-today-tag">Hari Ini</span>' if is_today else ""
    status = (
        f'<span class="pfa-cal-status" title="{html.escape(STATUS_TOOLTIPS[code])}">'
        f"{html.escape(label)}</span>"
    )
    if day.is_elapsed:
        actual_text = format_rupiah(day.actual_today)
        roll = day.closing_rollover
        roll_class = "pfa-roll-pos" if roll > 0 else "pfa-roll-neg" if roll < 0 else "pfa-roll-zero"
        roll_html = f'<div class="pfa-cal-roll {roll_class}">{html.escape(format_signed_compact(roll))}</div>'
    else:
        actual_text = "—"
        roll_html = '<div class="pfa-cal-roll pfa-roll-zero">&nbsp;</div>'

    tooltip = (
        f"{day.target_date.isoformat()} | Terpakai {format_rupiah(day.actual_today)} | "
        f"Jatah {format_rupiah(day.effective_available_today)} "
        f"(Base {format_rupiah(day.daily_base_budget)} + Rollover {format_signed_compact(day.usable_opening_rollover)}) | "
        f"Closing {format_signed_compact(day.closing_rollover)}"
        + (f" | Reward {format_rupiah(day.reward_spending_today)}" if day.reward_spending_today > 0 else "")
    )
    return (
        f'<div class="{" ".join(classes)}" title="{html.escape(tooltip)}" data-date="{day.target_date.isoformat()}">'
        f'<div class="pfa-cal-top"><span class="pfa-cal-day">{day.target_date.day}{star}</span>{status}</div>'
        f"{today_tag}"
        f'<div class="pfa-cal-actual">{html.escape(actual_text)}</div>'
        f'<div class="pfa-cal-jatah">Jatah: {html.escape(format_rupiah(day.effective_available_today))}</div>'
        f"{roll_html}</div>"
    )


def render_budget_calendar_html(
    year: int,
    month: int,
    daily_summaries: Sequence[DailyBudgetSummary],
    *,
    reference_date: date | None = None,
    selected_date: date | None = None,
) -> str:
    """Menghasilkan HTML grid kalender 7 kolom (tanpa indentasi agar aman untuk CommonMark)."""
    head = "".join(f'<div class="pfa-cal-head">{label}</div>' for label in WEEKDAY_SHORT_LABELS)
    cells: list[str] = []
    for week in build_calendar_weeks_grid(year, month, daily_summaries):
        for cell in week:
            if cell is None:
                cells.append('<div class="pfa-cal-empty"></div>')
            else:
                cells.append(
                    _cell_html(cell, reference_date=reference_date, selected_date=selected_date)
                )
    legend = (
        '<div class="pfa-cal-legend">'
        "<span><b>Angka besar</b> = Actual Terpakai (core)</span>"
        "<span><b>Jatah</b> = Jatah Efektif (Base + Rollover dilepas)</span>"
        '<span><b class="pfa-roll-pos">+Rp</b> / <b class="pfa-roll-neg">-Rp</b> = Closing Rollover</span>'
        '<span><b class="pfa-cal-star">★</b> = ada pengeluaran Reward</span>'
        "</div>"
    )
    return (
        f'<div class="pfa-cal-wrap" aria-label="Kalender Budget {html.escape(format_month_year(year, month))}">'
        f'<div class="pfa-cal">{head}{"".join(cells)}</div>{legend}</div>'
    )


def calendar_summary_pills_html(stats: CalendarMonthStats) -> str:
    """Pill ringkasan kepatuhan bulanan (Hari Hemat, Over-Budget, No-Spend, Reward)."""
    from utils.ui_theme import badge_html

    pills = [
        badge_html(f"Hari Hemat: {stats.hemat_days}", "green", title=STATUS_TOOLTIPS["hemat"]),
        badge_html(f"Mepet: {stats.mepet_days}", "yellow", title=STATUS_TOOLTIPS["tight"]),
        badge_html(f"Hari Over-Budget: {stats.over_days}", "red", title=STATUS_TOOLTIPS["over"]),
        badge_html(f"No-Spend Days: {stats.no_spend_days}", "teal", title=STATUS_TOOLTIPS["nospend"]),
        badge_html(f"Hari Reward ★: {stats.reward_days}", "amber", icon=False),
        badge_html(f"Mendatang: {stats.upcoming_days}", "neutral"),
    ]
    return f'<div class="pfa-cal-pills">{"".join(pills)}</div>'


def resolve_default_calendar_date(
    year: int,
    month: int,
    reference_date: date,
    focus_date: date | None = None,
) -> date:
    """Tanggal awal drill-down: As-of Date bila di dalam bulan, lalu hari fokus, lalu tanggal 1."""
    start, end = get_month_date_range(year, month)
    if start <= reference_date <= end:
        return reference_date
    if focus_date is not None and start <= focus_date <= end:
        return focus_date
    return end if reference_date > end else start


# ---------------------------------------------------------------------------
# Renderer Streamlit (interaktif)
# ---------------------------------------------------------------------------
def render_interactive_budget_calendar(
    snapshot,  # DashboardSnapshot
    service,  # BudgetControlService
    *,
    year: int,
    month: int,
    reference_date: date,
    categories: Sequence,
    accounts: Sequence,
) -> date:
    """Menampilkan kalender budget, pemilih tanggal klik-cepat, dan panel drill-down per tanggal.

    Mengembalikan tanggal yang sedang dipilih (berguna untuk pengujian/komposisi).
    """
    import pandas as pd
    import streamlit as st

    from models.validators import ValidationError
    from utils.formatting import format_indonesian_date
    from utils.ui_theme import badge_html, stat_strip_html

    daily = list(snapshot.daily_summaries)
    stats = compute_calendar_month_stats(daily)
    period_closed = bool(snapshot.budget_period.period_closed)

    head_l, head_r = st.columns([3, 2], vertical_alignment="center")
    with head_l:
        st.markdown(
            f'<div class="pfa-section-title">Kalender Budget — {html.escape(format_month_year(year, month))}</div>',
            unsafe_allow_html=True,
        )
    with head_r:
        adherence_text = (
            f"{stats.adherent_days}/{stats.elapsed_days} hari patuh" if stats.elapsed_days else "Belum ada hari berjalan"
        )
        st.markdown(
            '<div style="text-align:right">'
            + badge_html(adherence_text, "green" if stats.over_days == 0 else "yellow")
            + (" " + badge_html("Periode Tertutup", "neutral") if period_closed else "")
            + "</div>",
            unsafe_allow_html=True,
        )
    st.markdown(calendar_summary_pills_html(stats), unsafe_allow_html=True)

    # Pemilih tanggal disinkronkan per (tahun, bulan) di session_state
    pick_key = f"cal_pick_{year}_{month:02d}"
    date_options = [d.target_date for d in daily]
    focus_date = snapshot.focus_day.target_date if snapshot.focus_day is not None else None
    default_date = resolve_default_calendar_date(year, month, reference_date, focus_date)
    if st.session_state.get(pick_key) not in date_options:
        st.session_state[pick_key] = default_date
    selected_date: date = st.session_state[pick_key]

    reward_dates = {d.target_date for d in daily if d.reward_spending_today > 0}
    calendar_slot = st.container()
    selected_value = st.pills(
        "Klik tanggal untuk melihat rincian transaksi",
        options=date_options,
        format_func=lambda d: f"{d.day} ★" if d in reward_dates else str(d.day),
        key=pick_key,
        required=True,
        help="Pilih tanggal mana pun untuk drill-down transaksi dan tambah pengeluaran pada tanggal itu.",
    )
    if isinstance(selected_value, date):
        selected_date = selected_value
    with calendar_slot:
        st.markdown(
            render_budget_calendar_html(
                year, month, daily, reference_date=reference_date, selected_date=selected_date
            ),
            unsafe_allow_html=True,
        )

    # ------------------------------------------------------------------
    # Panel drill-down tanggal terpilih
    # ------------------------------------------------------------------
    day = next((d for d in daily if d.target_date == selected_date), None)
    if day is None:
        return selected_date

    label, code = classify_calendar_day_status(day)
    tone = {"hemat": "green", "nospend": "teal", "tight": "yellow", "over": "red", "future": "neutral"}[code]
    st.markdown(
        '<div class="pfa-section-title">'
        f"Rincian {html.escape(format_indonesian_date(selected_date, include_weekday=True))} "
        f"{badge_html(label, tone)}</div>",
        unsafe_allow_html=True,
    )
    st.markdown(
        stat_strip_html(
            [
                ("Jatah Efektif", format_rupiah(day.effective_available_today), "Base + Rollover dilepas", "teal"),
                ("Actual Core", format_rupiah(day.actual_today), "Masuk penilaian budget", "red" if code == "over" else ""),
                ("Reward ★", format_rupiah(day.reward_spending_today), "Terpisah dari core", "amber" if day.reward_spending_today else ""),
                ("Total Kas Keluar", format_rupiah(day.total_cash_outflow_today), "Core + Reward", ""),
                (
                    "Closing Rollover",
                    format_signed_compact(day.closing_rollover) if day.is_elapsed else "—",
                    "Dibawa ke hari berikutnya",
                    "green" if day.closing_rollover > 0 else "red" if day.closing_rollover < 0 else "",
                ),
            ]
        ),
        unsafe_allow_html=True,
    )

    left, right = st.columns([1.35, 1.0], gap="medium")
    day_txs = [t for t in snapshot.transactions if t.transaction_date == selected_date]
    day_incomes = [i for i in snapshot.incomes if i.entry_date == selected_date]
    with left:
        if day_txs:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Kategori": t.category_name or "Tanpa Kategori",
                            "Akun": t.account_name or "-",
                            "Deskripsi": t.description or "-",
                            "Nominal": format_rupiah(t.amount),
                            "Jenis": "★ Reward" if t.is_reward else "Core",
                        }
                        for t in day_txs
                    ]
                ),
                width="stretch",
                hide_index=True,
            )
        else:
            st.caption("Belum ada pengeluaran tercatat pada tanggal ini.")
        if day_incomes:
            st.caption(
                "Pemasukan tanggal ini: "
                + ", ".join(f"{i.source} {format_rupiah(i.amount)} → {i.account_name or '-'}" for i in day_incomes)
            )

    with right:
        cat_map = {c.name: int(c.id) for c in categories if c.id is not None}
        acc_map = {a.name: int(a.id) for a in accounts if a.id is not None}
        with st.form(f"cal_add_expense_{selected_date.isoformat()}", clear_on_submit=True, border=True):
            st.markdown(f"**Tambah Pengeluaran pada {selected_date.day} {format_month_year(year, month)}**")
            if period_closed:
                from utils.ui_theme import note_html

                st.markdown(
                    note_html("Periode tertutup — buka kembali di Analitik & Reward untuk menambah.", "lock"),
                    unsafe_allow_html=True,
                )
            a1, a2 = st.columns(2)
            with a1:
                amount_text = st.text_input("Nominal (Rp)", placeholder="35000", disabled=period_closed)
            with a2:
                cat_name = st.selectbox("Kategori", options=list(cat_map.keys()) or ["-"], disabled=period_closed)
            b1, b2 = st.columns(2)
            with b1:
                acc_name = st.selectbox(
                    "Akun", options=["(Tanpa Akun)"] + list(acc_map.keys()), disabled=period_closed
                )
            with b2:
                desc = st.text_input("Deskripsi", placeholder="Makan siang", disabled=period_closed)
            is_reward = st.checkbox(
                "★ Pengeluaran Reward",
                disabled=period_closed,
                help="Reward dicatat terpisah dari core budget, tetapi tetap masuk Total Arus Kas Keluar.",
            )
            submitted = st.form_submit_button(
                "Simpan ke Tanggal Ini", type="primary", disabled=period_closed, width="stretch"
            )
            if submitted:
                try:
                    if cat_name not in cat_map:
                        raise ValidationError("Kategori pengeluaran wajib dipilih.")
                    if not str(amount_text).strip():
                        raise ValidationError("Nominal wajib diisi (bilangan bulat rupiah).")
                    saved = service.record_expense(
                        transaction_date=selected_date,
                        amount=amount_text,
                        category_id=cat_map[cat_name],
                        description=desc,
                        is_reward=bool(is_reward),
                        is_complete=True,
                        account_id=acc_map.get(acc_name),
                    )
                    st.session_state["pfa_toast"] = (
                        f"Pengeluaran {format_rupiah(saved.amount)} tersimpan pada "
                        f"{format_indonesian_date(saved.transaction_date)}."
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal menyimpan: {exc}")
    return selected_date
