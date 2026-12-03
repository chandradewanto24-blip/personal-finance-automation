"""Kalender Budget Bulanan (Senin s/d Minggu) dan Panel Detail Tanggal.

Desain 2 kolom bergaya aplikasi bank modern:
- Kolom kiri (sekitar 65%): ringkasan kepatuhan bulanan dan grid 7 kolom (Sen s/d Min) tanpa
  deretan 31 tombol berulang. Hari mendatang hanya menampilkan budget dasar agar tetap bersih.
- Kolom kanan (sekitar 35%): Panel Detail Tanggal yang otomatis terbuka di tanggal acuan
  (Hari Ini), berisi pemilih tanggal ringkas, ringkasan 2x2, daftar transaksi, dan form tambah cepat.

Fungsi murni tidak bergantung pada Streamlit sehingga mudah diuji secara unit.
"""

from __future__ import annotations

import calendar
import html
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from models.domain import DailyBudgetSummary
from utils.date_utils import INDONESIAN_WEEKDAYS, get_month_date_range
from utils.formatting import format_indonesian_date, format_month_year, format_rupiah

WEEKDAY_SHORT_LABELS: tuple[str, ...] = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")

# Hari dianggap "Mepet" bila pengeluaran sudah >= 85% dari jatah hari itu atau membawa minus
TIGHT_USAGE_THRESHOLD_PCT = 85

STATUS_HEMAT = ("Hemat", "hemat")
STATUS_NO_SPEND = ("Rp0", "nospend")
STATUS_TIGHT = ("Mepet", "tight")
STATUS_OVER = ("Lewat", "over")
STATUS_FUTURE = ("Nanti", "future")

STATUS_TOOLTIPS: dict[str, str] = {
    "hemat": "Belanja masih aman di bawah jatah hari ini.",
    "nospend": "Tidak ada pengeluaran budget hari ini.",
    "tight": "Belanja hampir kena batas harian (>= 85%) atau masih menutup minus.",
    "over": "Belanja hari ini lewat dari jatah harian.",
    "future": "Tanggal belum mulai.",
}


@dataclass(frozen=True)
class CalendarMonthStats:
    """Ringkasan jumlah hari per status untuk pill kepatuhan bulanan."""

    hemat_days: int
    mepet_days: int
    over_days: int
    no_spend_days: int
    upcoming_days: int
    reward_days: int
    adherent_days: int
    elapsed_days: int


def classify_calendar_day_status(day: DailyBudgetSummary) -> tuple[str, str]:
    """Mengklasifikasikan satu hari menjadi (label singkat, kode CSS)."""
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
    """Menghitung jumlah hari Hemat, Mepet, Lewat Batas, Tanpa Belanja, Belum Jalan, dan Reward."""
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
    """Menyusun minggu kalender Senin s/d Minggu (7 kolom) dengan padding kosong di awal/akhir bulan."""
    by_date = {d.target_date: d for d in daily_summaries}
    weeks: list[list[DailyBudgetSummary | None]] = []
    for week in calendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
        row: list[DailyBudgetSummary | None] = []
        for day_date in week:
            row.append(by_date.get(day_date) if day_date.month == month else None)
        weeks.append(row)
    return [w for w in weeks if any(cell is not None for cell in w)]


def format_rupiah_short(amount: int) -> str:
    """Format rupiah ringkas agar kotak kalender tidak pernah terpotong.

    Di bawah Rp1.000.000 tampil penuh (mis. `Rp75.000`, `Rp815.000`).
    Mulai Rp1.000.000 disingkat rapi (mis. `Rp1,25jt`, `Rp3jt`) sedangkan nominal
    penuh selalu tampil di tooltip dan Panel Detail Tanggal.
    """
    sign = "-" if amount < 0 else ""
    abs_val = abs(int(amount))
    if abs_val < 1_000_000:
        return f"{sign}{format_rupiah(abs_val)}"
    whole_jt = abs_val // 1_000_000
    rem_10k = (abs_val % 1_000_000) // 10_000
    if rem_10k == 0:
        return f"{sign}Rp{whole_jt}jt"
    frac = f"{rem_10k:02d}".rstrip("0")
    return f"{sign}Rp{whole_jt},{frac}jt"


def format_rupiah_compact_sub(amount: int) -> str:
    """Format super ringkas untuk sub-label kalender (mis. `100rb`, `1,25jt`, `Rp0`)."""
    sign = "-" if amount < 0 else ""
    abs_val = abs(int(amount))
    if abs_val == 0:
        return "Rp0"
    if abs_val < 1_000:
        return f"{sign}Rp{abs_val}"
    if abs_val < 1_000_000:
        whole_rb = abs_val // 1_000
        rem_100 = (abs_val % 1_000) // 100
        if rem_100 == 0:
            return f"{sign}{whole_rb}rb"
        return f"{sign}{whole_rb},{rem_100}rb"
    whole_jt = abs_val // 1_000_000
    rem_10k = (abs_val % 1_000_000) // 10_000
    if rem_10k == 0:
        return f"{sign}{whole_jt}jt"
    frac = f"{rem_10k:02d}".rstrip("0")
    return f"{sign}{whole_jt},{frac}jt"


def format_signed_compact(amount: int) -> str:
    """Format sisa bawaan bertanda secara ringkas: `+Rp12.000`, `-Rp5.000`, atau `Rp0`."""
    if amount > 0:
        return f"+{format_rupiah_short(amount)}"
    if amount < 0:
        return format_rupiah_short(amount)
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
        if day.is_elapsed and day.reward_spending_today > 0
        else ""
    )
    today_tag = '<span class="pfa-cal-today-tag">Hari Ini</span>' if is_today else ""
    status = (
        f'<span class="pfa-cal-status" title="{html.escape(STATUS_TOOLTIPS[code])}">'
        f"{html.escape(label)}</span>"
    )

    if day.is_elapsed:
        actual_text = format_rupiah_short(day.actual_today)
        sub_text = f"Batas {format_rupiah_compact_sub(day.effective_available_today)}"
        roll = day.closing_rollover
        roll_class = "pfa-roll-pos" if roll > 0 else "pfa-roll-neg" if roll < 0 else "pfa-roll-zero"
        roll_html = f'<div class="pfa-cal-roll {roll_class}">{html.escape(format_signed_compact(roll))}</div>'
        tooltip = (
            f"{day.target_date.isoformat()} | Terpakai {format_rupiah(day.actual_today)} | "
            f"Jatah {format_rupiah(day.effective_available_today)} "
            f"(Dasar {format_rupiah(day.daily_base_budget)} + Sisa {format_signed_compact(day.usable_opening_rollover)}) | "
            f"Sisa besok {format_signed_compact(day.closing_rollover)}"
            + (f" | Reward {format_rupiah(day.reward_spending_today)}" if day.reward_spending_today > 0 else "")
        )
    else:
        # Hari mendatang: tampilkan budget dasar secara bersih tanpa proyeksi rollover jutaan
        actual_text = format_rupiah_short(day.daily_base_budget)
        sub_text = "Budget dasar"
        roll_html = '<div class="pfa-cal-roll pfa-roll-zero">Belum jalan</div>'
        tooltip = (
            f"{day.target_date.isoformat()} | Belum berjalan | "
            f"Budget dasar harian {format_rupiah(day.daily_base_budget)}"
        )

    return (
        f'<div class="{" ".join(classes)}" title="{html.escape(tooltip)}" data-date="{day.target_date.isoformat()}">'
        f'<div class="pfa-cal-top"><span class="pfa-cal-day">{day.target_date.day}{star}</span>{status}</div>'
        f"{today_tag}"
        f'<div class="pfa-cal-actual">{html.escape(actual_text)}</div>'
        f'<div class="pfa-cal-jatah">{html.escape(sub_text)}</div>'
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
        "<span><b>Angka utama</b> = Terpakai</span>"
        "<span><b>Batas</b> = Jatah hari itu</span>"
        '<span><b class="pfa-roll-pos">+</b> / <b class="pfa-roll-neg">-</b> = Sisa ke besok</span>'
        '<span><b class="pfa-cal-star">★</b> = Ada Reward</span>'
        "</div>"
    )
    return (
        f'<div class="pfa-cal-wrap" aria-label="Kalender Budget {html.escape(format_month_year(year, month))}">'
        f'<div class="pfa-cal">{head}{"".join(cells)}</div>{legend}</div>'
    )


def calendar_summary_pills_html(stats: CalendarMonthStats) -> str:
    """Pill ringkasan kepatuhan bulanan dengan bahasa natural."""
    from utils.ui_theme import badge_html

    pills = [
        badge_html(f"Hari Hemat: {stats.hemat_days}", "green", title=STATUS_TOOLTIPS["hemat"]),
        badge_html(f"Tanpa Belanja: {stats.no_spend_days}", "teal", title=STATUS_TOOLTIPS["nospend"]),
        badge_html(f"Mepet: {stats.mepet_days}", "yellow", title=STATUS_TOOLTIPS["tight"]),
        badge_html(f"Lewat Batas: {stats.over_days}", "red", title=STATUS_TOOLTIPS["over"]),
    ]
    if stats.reward_days > 0:
        pills.append(badge_html(f"Hari Reward ★: {stats.reward_days}", "amber", icon=False))
    return f'<div class="pfa-cal-pills">{"".join(pills)}</div>'


def resolve_default_calendar_date(
    year: int,
    month: int,
    reference_date: date,
    focus_date: date | None = None,
) -> date:
    """Tanggal awal Panel Detail: Hari Ini (tanggal acuan) bila di dalam bulan, lalu hari fokus."""
    start, end = get_month_date_range(year, month)
    if start <= reference_date <= end:
        return reference_date
    if focus_date is not None and start <= focus_date <= end:
        return focus_date
    return end if reference_date > end else start


# ---------------------------------------------------------------------------
# Renderer Streamlit untuk Tata Letak 2 Kolom (65% Kalender / 35% Detail)
# ---------------------------------------------------------------------------
def render_budget_calendar_panel(
    snapshot,
    *,
    year: int,
    month: int,
    reference_date: date,
    selected_date: date | None,
    is_trial_zero: bool = False,
) -> None:
    """Merender Kalender Budget Bulanan untuk kolom kiri (65%) tanpa deretan 31 tombol."""
    import streamlit as st

    from utils.ui_theme import badge_html, note_html

    daily = list(snapshot.daily_summaries)
    if is_trial_zero:
        st.markdown(
            '<div class="pfa-section-title">'
            f"<span>Kalender Budget {html.escape(format_month_year(year, month))}</span>"
            f"{badge_html('Target Rp0 (Belum Diatur)', 'yellow')}"
            "</div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            note_html(
                "Kalender harian akan otomatis terisi setelah kamu klik 'Ubah Target Budget' di atas.",
                "info",
            ),
            unsafe_allow_html=True,
        )
        return

    stats = compute_calendar_month_stats(daily)

    adherence_text = (
        f"{stats.adherent_days} dari {stats.elapsed_days} hari sesuai budget"
        if stats.elapsed_days
        else "Belum ada hari berjalan"
    )
    st.markdown(
        '<div class="pfa-section-title">'
        f"<span>Kalender Budget {html.escape(format_month_year(year, month))}</span>"
        f"{badge_html(adherence_text, 'green' if stats.over_days == 0 else 'yellow')}"
        "</div>",
        unsafe_allow_html=True,
    )
    st.markdown(calendar_summary_pills_html(stats), unsafe_allow_html=True)
    st.markdown(
        render_budget_calendar_html(
            year,
            month,
            daily,
            reference_date=reference_date,
            selected_date=selected_date,
        ),
        unsafe_allow_html=True,
    )


def render_date_detail_panel(
    snapshot,
    service,
    *,
    year: int,
    month: int,
    reference_date: date,
    categories: Sequence,
    accounts: Sequence,
    is_trial_zero: bool = False,
) -> date:
    """Merender Panel Detail Tanggal untuk kolom kanan (35%), otomatis terbuka di Hari Ini."""
    import streamlit as st

    from models.validators import ValidationError
    from utils.ui_theme import badge_html, note_html, stat_strip_html, tx_list_item_html

    daily = list(snapshot.daily_summaries)
    date_options = [d.target_date for d in daily]
    focus_date = snapshot.focus_day.target_date if snapshot.focus_day is not None else None
    default_date = resolve_default_calendar_date(year, month, reference_date, focus_date)
    pick_key = f"cal_pick_{year}_{month:02d}"

    if st.session_state.get(pick_key) not in date_options:
        st.session_state[pick_key] = default_date

    reward_dates = {d.target_date for d in daily if d.is_elapsed and d.reward_spending_today > 0}
    tx_count_by_date: dict[date, int] = {}
    for tx in snapshot.transactions:
        tx_count_by_date[tx.transaction_date] = tx_count_by_date.get(tx.transaction_date, 0) + 1

    def _format_option(d: date) -> str:
        wd = INDONESIAN_WEEKDAYS[d.weekday()][:3]
        parts = [f"{wd}, {d.day} {format_month_year(d.year, d.month)}"]
        if d == reference_date:
            parts.append("(Hari Ini)")
        if d in reward_dates:
            parts.append("★")
        cnt = tx_count_by_date.get(d, 0)
        if cnt > 0:
            parts.append(f"({cnt})")
        return " ".join(parts)

    st.markdown('<div class="pfa-section-title">Detail Tanggal</div>', unsafe_allow_html=True)

    month_start, month_end = get_month_date_range(year, month)
    in_month_today = month_start <= reference_date <= month_end
    if in_month_today and st.session_state.get(pick_key) != reference_date:
        sel_col, today_col = st.columns([3.0, 1.1], vertical_alignment="bottom")
        with sel_col:
            selected_date = st.selectbox(
                "Pilih Tanggal",
                options=date_options,
                format_func=_format_option,
                key=pick_key,
                label_visibility="collapsed",
            )
        with today_col:
            if st.button("Hari Ini", key=f"jump_today_{year}_{month:02d}", width="stretch"):
                st.session_state[pick_key] = reference_date
                st.rerun()
    else:
        selected_date = st.selectbox(
            "Pilih Tanggal",
            options=date_options,
            format_func=_format_option,
            key=pick_key,
            label_visibility="collapsed",
        )

    day = next((d for d in daily if d.target_date == selected_date), None)
    if day is None:
        return selected_date

    label, code = classify_calendar_day_status(day)
    tone = {"hemat": "green", "nospend": "teal", "tight": "yellow", "over": "red", "future": "neutral"}[code]
    period_closed = bool(snapshot.budget_period.period_closed)

    st.markdown(
        '<div class="pfa-detail-head">'
        f'<div class="pfa-detail-date">{html.escape(format_indonesian_date(selected_date, include_weekday=True))}</div>'
        f"<div>{badge_html('Belum Diatur', 'yellow') if is_trial_zero else badge_html(label, tone)}"
        + (" " + badge_html("Hari Ini", "teal", icon=False) if selected_date == reference_date else "")
        + (" " + badge_html("Periode Tertutup", "neutral") if period_closed else "")
        + "</div></div>",
        unsafe_allow_html=True,
    )

    if is_trial_zero:
        tiles = [
            ("Jatah Hari Ini", format_rupiah(0), "Target belum diatur", "teal"),
            ("Terpakai", format_rupiah(day.actual_today), "Dari budget harian", ""),
            ("Pengeluaran Reward", format_rupiah(day.reward_spending_today), "Di luar budget harian", ""),
            ("Sisa ke Besok", format_rupiah(0), "Target belum diatur", ""),
        ]
    elif day.is_elapsed:
        tiles = [
            ("Jatah Hari Ini", format_rupiah(day.effective_available_today), "Dasar + sisa kemarin", "teal"),
            ("Terpakai", format_rupiah(day.actual_today), "Dari budget harian", "red" if code == "over" else ""),
            ("Pengeluaran Reward", format_rupiah(day.reward_spending_today), "Di luar budget harian", "amber" if day.reward_spending_today else ""),
            (
                "Sisa ke Besok",
                format_signed_compact(day.closing_rollover),
                "Dibawa ke hari berikut",
                "green" if day.closing_rollover > 0 else "red" if day.closing_rollover < 0 else "",
            ),
        ]
    else:
        tiles = [
            ("Budget Dasar", format_rupiah(day.daily_base_budget), "Jatah standar harian", "teal"),
            ("Status", "Belum mulai", "Belum ada transaksi", ""),
        ]
    st.markdown(stat_strip_html(tiles, columns=2), unsafe_allow_html=True)

    # Daftar transaksi pada tanggal ini (format kartu agar tidak terpotong)
    day_txs = [t for t in snapshot.transactions if t.transaction_date == selected_date]
    day_incomes = [i for i in snapshot.incomes if i.entry_date == selected_date]

    st.markdown("**Transaksi Tanggal Ini**")
    if day_txs:
        items_html = "".join(
            tx_list_item_html(
                title=tx.description or (tx.category_name or "Pengeluaran"),
                subtitle=f"{tx.category_name or 'Tanpa Kategori'} | {tx.account_name or 'Tanpa Akun'}",
                amount_text=format_rupiah(tx.amount),
                is_reward=tx.is_reward,
            )
            for tx in day_txs
        )
        st.markdown(items_html, unsafe_allow_html=True)
    else:
        st.caption("Belum ada pengeluaran di tanggal ini.")

    if day_incomes:
        for inc in day_incomes:
            st.caption(f"Pemasukan: {inc.source} {format_rupiah(inc.amount)} ke {inc.account_name or '-'}")

    # Form tambah pengeluaran cepat di tanggal terpilih
    cat_map = {c.name: int(c.id) for c in categories if c.id is not None}
    acc_map = {a.name: int(a.id) for a in accounts if a.id is not None}
    with st.form(f"cal_add_expense_{selected_date.isoformat()}", clear_on_submit=True, border=True):
        st.markdown(f"**Tambah di {selected_date.day} {format_month_year(year, month)}**")
        if period_closed:
            st.markdown(
                note_html("Bulan ini sudah ditutup. Buka lagi di Analitik & Reward kalau mau tambah transaksi.", "lock"),
                unsafe_allow_html=True,
            )
        amount_text = st.text_input("Nominal (Rp)", placeholder="Contoh: 35000", disabled=period_closed)
        cat_name = st.selectbox("Kategori", options=list(cat_map.keys()) or ["-"], disabled=period_closed)
        acc_name = st.selectbox(
            "Akun", options=["(Tanpa Akun)"] + list(acc_map.keys()), disabled=period_closed
        )
        desc = st.text_input("Catatan", placeholder="Contoh: Makan siang", disabled=period_closed)
        is_reward = st.checkbox(
            "★ Pakai dana Reward",
            disabled=period_closed,
            help="Dicatat terpisah dari budget harian biar target harian tetap terjaga.",
        )
        submitted = st.form_submit_button(
            "Simpan Pengeluaran", type="primary", disabled=period_closed, width="stretch"
        )
        if submitted:
            try:
                if cat_name not in cat_map:
                    raise ValidationError("Pilih kategori dulu.")
                if not str(amount_text).strip():
                    raise ValidationError("Isi nominal pakai angka rupiah bulat.")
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
                    f"Pengeluaran {format_rupiah(saved.amount)} tersimpan untuk "
                    f"{format_indonesian_date(saved.transaction_date)}."
                )
                st.rerun()
            except ValidationError as exc:
                st.error(f"Belum bisa disimpan: {exc}")

    return selected_date


def render_interactive_budget_calendar(
    snapshot,
    service,
    *,
    year: int,
    month: int,
    reference_date: date,
    categories: Sequence,
    accounts: Sequence,
) -> date:
    """Wrapper gabungan kalender dan panel detail tanggal (kompatibel dengan versi sebelumnya)."""
    import streamlit as st

    cal_col, detail_col = st.columns([2.05, 1.0], gap="medium")
    with detail_col:
        selected = render_date_detail_panel(
            snapshot,
            service,
            year=year,
            month=month,
            reference_date=reference_date,
            categories=categories,
            accounts=accounts,
        )
    with cal_col:
        render_budget_calendar_panel(
            snapshot,
            year=year,
            month=month,
            reference_date=reference_date,
            selected_date=selected,
        )
    return selected

