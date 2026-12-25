"""Generator laporan Excel (.xlsx) 10 sheet dengan format Rupiah Indonesia.

Sheet yang dihasilkan:
1. Ringkasan Bulan
2. Rincian Harian
3. Pengeluaran
4. Pemasukan
5. Transfer
6. Saldo Dompet
7. Pos Terkunci
8. Utang & Piutang
9. Split Bill
10. Kekayaan
"""

from __future__ import annotations

import io
from datetime import date
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from config.settings import ACCOUNT_TYPE_LABELS, LOCKED_POCKET_TYPE_LABELS
from services.budget_service import BudgetControlService
from utils.budget_calendar import classify_calendar_day_status
from utils.date_utils import INDONESIAN_WEEKDAYS, get_month_date_range
from utils.formatting import format_month_year, to_money_decimal, to_money_number
from web.deps import KPI_FRIENDLY_LABELS, sanitize_copy

SHEET_NAMES: tuple[str, ...] = (
    "Ringkasan Bulan",
    "Rincian Harian",
    "Pengeluaran",
    "Pemasukan",
    "Transfer",
    "Saldo Dompet",
    "Pos Terkunci",
    "Utang & Piutang",
    "Split Bill",
    "Kekayaan",
)

RUPIAH_FMT = '"Rp"#,##0;-"Rp"#,##0;"Rp"0'
RUPIAH_DEC_FMT = '"Rp"#,##0.00;-"Rp"#,##0.00;"Rp"0'
SIGNED_RUPIAH_FMT = '+"Rp"#,##0;-"Rp"#,##0;"Rp"0'
SIGNED_RUPIAH_DEC_FMT = '+"Rp"#,##0.00;-"Rp"#,##0.00;"Rp"0'
PCT_FMT = "0.0%"


def _apply_money_format(cell: Any, value: Any, *, signed: bool = False) -> None:
    dec = to_money_decimal(value)
    has_cents = dec != dec.to_integral_value()
    if signed:
        cell.number_format = SIGNED_RUPIAH_DEC_FMT if has_cents else SIGNED_RUPIAH_FMT
    else:
        cell.number_format = RUPIAH_DEC_FMT if has_cents else RUPIAH_FMT


_NAVY_FILL = PatternFill("solid", fgColor="0B2A4A")
_SUBHEADER_FILL = PatternFill("solid", fgColor="EBF1F6")
_ZEBRA_FILL = PatternFill("solid", fgColor="F8FAFC")
_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_TITLE_FONT = Font(name="Calibri", size=13, bold=True, color="0B2A4A")
_SECTION_FONT = Font(name="Calibri", size=11, bold=True, color="0B2A4A")
_BOLD_FONT = Font(name="Calibri", size=10, bold=True, color="0F172A")
_BODY_FONT = Font(name="Calibri", size=10, color="0F172A")
_THIN_BORDER = Border(
    left=Side(style="thin", color="CBD5E1"),
    right=Side(style="thin", color="CBD5E1"),
    top=Side(style="thin", color="CBD5E1"),
    bottom=Side(style="thin", color="CBD5E1"),
)


def _style_header_row(ws: Any, row_idx: int, col_count: int) -> None:
    ws.row_dimensions[row_idx].height = 24
    for col in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.fill = _NAVY_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _THIN_BORDER


def _style_data_row(ws: Any, row_idx: int, col_count: int, *, zebra: bool = False) -> None:
    for col in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.font = _BODY_FONT
        cell.border = _THIN_BORDER
        if zebra:
            cell.fill = _ZEBRA_FILL


def _autofit_columns(ws: Any, min_width: int = 12, max_width: int = 44) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val = "" if cell.value is None else str(cell.value)
            max_len = max(max_len, len(val))
        ws.column_dimensions[col_letter].width = max(min_width, min(max_width, max_len + 4))


def _resolve_target_periods(
    service: BudgetControlService,
    *,
    scope: str,
    year: int,
    month: int,
) -> list[tuple[int, int, bool]]:
    """Menentukan daftar (year, month, exists) untuk diekspor."""
    saved = service.list_budget_periods()
    saved_map = {(p.year, p.month): p for p in saved}

    if scope == "all":
        pairs = sorted(saved_map.keys())
        if not pairs:
            return [(year, month, False)]
        return [(y, m, True) for y, m in pairs]

    return [(year, month, (year, month) in saved_map)]


def build_excel_workbook_bytes(
    service: BudgetControlService,
    *,
    year: int,
    month: int,
    as_of_date: date,
    scope: str = "active",
) -> tuple[bytes, str]:
    """Menghasilkan bytes file `.xlsx` 10 sheet dan nama file unduhan yang rapi."""
    normalized_scope = "all" if scope == "all" else "active"
    target_periods = _resolve_target_periods(
        service,
        scope=normalized_scope,
        year=year,
        month=month,
    )

    wb = Workbook()
    ws_summary = wb.active
    ws_summary.title = SHEET_NAMES[0]
    ws_daily = wb.create_sheet(title=SHEET_NAMES[1])
    ws_expenses = wb.create_sheet(title=SHEET_NAMES[2])
    ws_incomes = wb.create_sheet(title=SHEET_NAMES[3])
    ws_transfers = wb.create_sheet(title=SHEET_NAMES[4])
    ws_wallets = wb.create_sheet(title=SHEET_NAMES[5])
    ws_pockets = wb.create_sheet(title=SHEET_NAMES[6])
    ws_debts = wb.create_sheet(title=SHEET_NAMES[7])
    ws_splits = wb.create_sheet(title=SHEET_NAMES[8])
    ws_wealth = wb.create_sheet(title=SHEET_NAMES[9])

    # ------------------------------------------------------------------
    # Sheet 1: Ringkasan Bulan
    # ------------------------------------------------------------------
    ws_summary["A1"] = "Laporan Catatan Keuangan - Ringkasan Bulan"
    ws_summary["A1"].font = _TITLE_FONT
    ws_summary["A2"] = (
        f"Ruang lingkup: {'Semua Bulan Tersimpan' if normalized_scope == 'all' else format_month_year(year, month)} "
        f"| Tanggal acuan: {as_of_date.isoformat()}"
    )
    ws_summary["A2"].font = _BODY_FONT

    sum_headers = [
        "Periode",
        "Status Periode",
        "Target Budget Bulanan",
        "Budget Dasar Harian",
        "Terpakai dari Budget",
        "Pengeluaran Reward",
        "Total Uang Keluar",
        "Total Pemasukan",
        "Arus Kas Bersih",
        "Sisa Budget",
        "Konsistensi Harian",
        "Konsistensi Mingguan",
        "Status Reward",
        "Jatah Tabungan",
        "Jatah Reward",
        "Cadangan Bulan Depan",
    ]
    ws_summary.append([])
    header_row_sum = 4
    for idx, h in enumerate(sum_headers, start=1):
        ws_summary.cell(row=header_row_sum, column=idx, value=h)
    _style_header_row(ws_summary, header_row_sum, len(sum_headers))

    # ------------------------------------------------------------------
    # Headers untuk Sheet 2..5
    # ------------------------------------------------------------------
    daily_headers = [
        "Periode",
        "Tanggal",
        "Hari",
        "Status",
        "Budget Dasar",
        "Sisa Bawaan Terpakai",
        "Jatah Hari Ini",
        "Terpakai Budget",
        "Pengeluaran Reward",
        "Total Keluar",
        "Sisa ke Besok",
    ]
    for idx, h in enumerate(daily_headers, start=1):
        ws_daily.cell(row=1, column=idx, value=h)
    _style_header_row(ws_daily, 1, len(daily_headers))

    exp_headers = [
        "ID",
        "Periode",
        "Tanggal",
        "Deskripsi",
        "Kategori",
        "Akun",
        "Jenis",
        "Nominal",
    ]
    for idx, h in enumerate(exp_headers, start=1):
        ws_expenses.cell(row=1, column=idx, value=h)
    _style_header_row(ws_expenses, 1, len(exp_headers))

    inc_headers = [
        "ID",
        "Periode",
        "Tanggal",
        "Sumber Pemasukan",
        "Akun Tujuan",
        "Catatan",
        "Nominal",
    ]
    for idx, h in enumerate(inc_headers, start=1):
        ws_incomes.cell(row=1, column=idx, value=h)
    _style_header_row(ws_incomes, 1, len(inc_headers))

    tr_headers = [
        "ID",
        "Tanggal",
        "Dari Akun",
        "Ke Akun",
        "Nominal Transfer",
        "Biaya Admin",
        "Catatan",
    ]
    for idx, h in enumerate(tr_headers, start=1):
        ws_transfers.cell(row=1, column=idx, value=h)
    _style_header_row(ws_transfers, 1, len(tr_headers))

    sum_row = header_row_sum + 1
    daily_row = 2
    exp_row = 2
    inc_row = 2

    last_snapshot = None
    last_exists = False

    for y, m, exists in target_periods:
        snap = service.get_dashboard_snapshot(y, m, as_of_date=as_of_date)
        last_snapshot = snap
        last_exists = exists
        period_label = format_month_year(y, m)
        ms = snap.monthly_summary
        rw = snap.reward_evaluation

        target_monthly = to_money_number(ms.monthly_budget) if exists else 0
        target_daily = to_money_number(ms.default_daily_budget) if exists else 0
        remaining_bgt = to_money_number(ms.remaining_budget) if exists else 0
        status_p = (
            "Belum Diatur"
            if not exists
            else ("Tertutup" if snap.budget_period.period_closed else "Terbuka")
        )

        values = [
            period_label,
            status_p,
            target_monthly,
            target_daily,
            to_money_number(ms.core_budget_expense),
            to_money_number(ms.reward_expense),
            to_money_number(ms.total_cash_outflow),
            to_money_number(ms.total_cash_inflow),
            to_money_number(ms.net_cash_flow),
            remaining_bgt,
            (ms.daily_adherence_pct / 100.0) if (exists and ms.daily_adherence_pct is not None) else 0.0,
            (ms.weekly_adherence_pct / 100.0) if (exists and ms.weekly_adherence_pct is not None) else 0.0,
            "Belum Diatur" if not exists else sanitize_copy(rw.status_label),
            to_money_number(rw.savings_allocation) if exists else 0,
            to_money_number(rw.reward_allowance) if exists else 0,
            to_money_number(rw.next_month_buffer) if exists else 0,
        ]
        for col_i, val in enumerate(values, start=1):
            cell = ws_summary.cell(row=sum_row, column=col_i, value=val)
            if col_i in (3, 4, 5, 6, 7, 8, 9, 10, 14, 15, 16):
                _apply_money_format(cell, val)
            elif col_i in (11, 12):
                cell.number_format = PCT_FMT
        _style_data_row(ws_summary, sum_row, len(sum_headers), zebra=(sum_row % 2 == 1))
        sum_row += 1

        # Rincian Harian
        for day in snap.daily_summaries:
            st_label, _ = classify_calendar_day_status(day)
            weekday_name = INDONESIAN_WEEKDAYS[day.target_date.weekday()]
            d_vals = [
                period_label,
                day.target_date.isoformat(),
                weekday_name,
                "Belum Diatur" if not exists else st_label,
                to_money_number(day.daily_base_budget) if exists else 0,
                to_money_number(day.usable_opening_rollover) if (exists and day.is_elapsed) else 0,
                to_money_number(day.effective_available_today) if (exists and day.is_elapsed) else 0,
                to_money_number(day.actual_today),
                to_money_number(day.reward_spending_today),
                to_money_number(day.total_cash_outflow_today),
                to_money_number(day.closing_rollover) if (exists and day.is_elapsed) else 0,
            ]
            for col_i, val in enumerate(d_vals, start=1):
                cell = ws_daily.cell(row=daily_row, column=col_i, value=val)
                if col_i in (5, 7, 8, 9, 10):
                    _apply_money_format(cell, val)
                elif col_i in (6, 11):
                    _apply_money_format(cell, val, signed=True)
            _style_data_row(ws_daily, daily_row, len(daily_headers), zebra=(daily_row % 2 == 1))
            daily_row += 1

        # Pengeluaran
        for tx in snap.transactions:
            e_vals = [
                tx.id or 0,
                period_label,
                tx.transaction_date.isoformat(),
                sanitize_copy(tx.description or "-"),
                sanitize_copy(tx.category_name or "Tanpa Kategori"),
                sanitize_copy(tx.account_name or "Tanpa Akun"),
                "Reward"
                if tx.is_reward
                else (
                    f"Pos Terkunci ({sanitize_copy(tx.locked_pocket_name or 'Khusus')})"
                    if tx.locked_pocket_id
                    else "Budget Harian"
                ),
                to_money_number(tx.amount),
            ]
            for col_i, val in enumerate(e_vals, start=1):
                cell = ws_expenses.cell(row=exp_row, column=col_i, value=val)
                if col_i == 8:
                    _apply_money_format(cell, val)
            _style_data_row(ws_expenses, exp_row, len(exp_headers), zebra=(exp_row % 2 == 1))
            exp_row += 1

        # Pemasukan
        for inc in snap.incomes:
            i_vals = [
                inc.id or 0,
                period_label,
                inc.entry_date.isoformat(),
                sanitize_copy(inc.source),
                sanitize_copy(inc.account_name or "Tanpa Akun"),
                sanitize_copy(inc.notes or "-"),
                to_money_number(inc.amount),
            ]
            for col_i, val in enumerate(i_vals, start=1):
                cell = ws_incomes.cell(row=inc_row, column=col_i, value=val)
                if col_i == 7:
                    _apply_money_format(cell, val)
            _style_data_row(ws_incomes, inc_row, len(inc_headers), zebra=(inc_row % 2 == 1))
            inc_row += 1

    # Tambahkan blok 8 Indikator Kesehatan Budget untuk periode fokus di Sheet 1
    if last_snapshot is not None:
        kpi_start = sum_row + 2
        ws_summary.cell(
            row=kpi_start,
            column=1,
            value=f"Indikator Kesehatan Budget ({format_month_year(last_snapshot.budget_period.year, last_snapshot.budget_period.month)})",
        ).font = _SECTION_FONT
        kpi_headers = ["Indikator", "Nilai", "Status", "Catatan"]
        for col_i, h in enumerate(kpi_headers, start=1):
            ws_summary.cell(row=kpi_start + 1, column=col_i, value=h)
        _style_header_row(ws_summary, kpi_start + 1, len(kpi_headers))
        kr = kpi_start + 2
        for metric in last_snapshot.kpi_report.as_list():
            ws_summary.cell(
                row=kr,
                column=1,
                value=KPI_FRIENDLY_LABELS.get(metric.key, sanitize_copy(metric.label)),
            )
            ws_summary.cell(
                row=kr,
                column=2,
                value="Rp0" if not last_exists else sanitize_copy(metric.formatted_value),
            )
            ws_summary.cell(
                row=kr,
                column=3,
                value="Belum Diatur" if not last_exists else sanitize_copy(metric.status_label),
            )
            ws_summary.cell(row=kr, column=4, value=sanitize_copy(metric.explanation))
            _style_data_row(ws_summary, kr, len(kpi_headers), zebra=(kr % 2 == 1))
            kr += 1

    # ------------------------------------------------------------------
    # Sheet 5: Transfer
    # ------------------------------------------------------------------
    if normalized_scope == "all":
        transfers = service.list_transfers()
    else:
        start_d, end_d = service.get_period_date_range(year, month)
        transfers = service.list_transfers(start_date=start_d, end_date=end_d)

    tr_row = 2
    for tr in transfers:
        t_vals = [
            tr.id or 0,
            tr.transfer_date.isoformat(),
            sanitize_copy(tr.from_account_name or f"Akun #{tr.from_account_id}"),
            sanitize_copy(tr.to_account_name or f"Akun #{tr.to_account_id}"),
            to_money_number(tr.amount),
            to_money_number(tr.fee_amount),
            sanitize_copy(tr.notes or "-"),
        ]
        for col_i, val in enumerate(t_vals, start=1):
            cell = ws_transfers.cell(row=tr_row, column=col_i, value=val)
            if col_i in (5, 6):
                _apply_money_format(cell, val)
        _style_data_row(ws_transfers, tr_row, len(tr_headers), zebra=(tr_row % 2 == 1))
        tr_row += 1

    # ------------------------------------------------------------------
    # Sheet 6: Saldo Dompet
    # ------------------------------------------------------------------
    ledger = service.get_ledger_summary()
    all_accounts = service.list_accounts(active_only=False)
    recons = service.list_reconciliations()

    ws_wallets["A1"] = "Ringkasan Saldo Dompet & Rekening"
    ws_wallets["A1"].font = _TITLE_FONT

    summary_pairs = [
        ("Total Kekayaan Bersih", to_money_number(ledger.total_net_worth)),
        ("Dana Cair (Bank, E-Wallet, Tunai)", to_money_number(ledger.liquid_balance)),
        ("Saldo Tabungan", to_money_number(ledger.savings_balance)),
        ("Dompet Reward", to_money_number(ledger.reward_wallet_balance)),
    ]
    ws_wallets.cell(row=3, column=1, value="Ringkasan").font = _HEADER_FONT
    ws_wallets.cell(row=3, column=2, value="Total Saldo").font = _HEADER_FONT
    _style_header_row(ws_wallets, 3, 2)
    for offset, (lbl, val) in enumerate(summary_pairs, start=4):
        ws_wallets.cell(row=offset, column=1, value=lbl)
        c_val = ws_wallets.cell(row=offset, column=2, value=val)
        _apply_money_format(c_val, val)
        _style_data_row(ws_wallets, offset, 2, zebra=(offset % 2 == 1))

    acc_start = 10
    ws_wallets.cell(row=acc_start - 1, column=1, value="Daftar Akun Keuangan").font = _SECTION_FONT
    acc_headers = ["ID", "Nama Akun", "Jenis Akun", "Status", "Saldo Awal", "Saldo Saat Ini"]
    for col_i, h in enumerate(acc_headers, start=1):
        ws_wallets.cell(row=acc_start, column=col_i, value=h)
    _style_header_row(ws_wallets, acc_start, len(acc_headers))

    ar = acc_start + 1
    for acc in all_accounts:
        a_vals = [
            acc.id or 0,
            sanitize_copy(acc.name),
            ACCOUNT_TYPE_LABELS.get(acc.account_type, acc.account_type),
            "Aktif" if acc.is_active else "Nonaktif",
            to_money_number(acc.initial_balance),
            to_money_number(acc.current_balance),
        ]
        for col_i, val in enumerate(a_vals, start=1):
            cell = ws_wallets.cell(row=ar, column=col_i, value=val)
            if col_i in (5, 6):
                _apply_money_format(cell, val)
        _style_data_row(ws_wallets, ar, len(acc_headers), zebra=(ar % 2 == 1))
        ar += 1

    if recons:
        rec_start = ar + 2
        ws_wallets.cell(row=rec_start - 1, column=1, value="Riwayat Cocokkan Saldo").font = _SECTION_FONT
        rec_headers = ["Tanggal", "Akun", "Saldo Catatan", "Saldo Asli", "Selisih", "Catatan"]
        for col_i, h in enumerate(rec_headers, start=1):
            ws_wallets.cell(row=rec_start, column=col_i, value=h)
        _style_header_row(ws_wallets, rec_start, len(rec_headers))
        rr = rec_start + 1
        for rec in recons:
            r_vals = [
                rec.reconciliation_date.isoformat(),
                sanitize_copy(rec.account_name or f"Akun #{rec.account_id}"),
                to_money_number(rec.system_balance),
                to_money_number(rec.actual_balance),
                to_money_number(rec.discrepancy_amount),
                sanitize_copy(rec.notes or "-"),
            ]
            for col_i, val in enumerate(r_vals, start=1):
                cell = ws_wallets.cell(row=rr, column=col_i, value=val)
                if col_i in (3, 4):
                    _apply_money_format(cell, val)
                elif col_i == 5:
                    _apply_money_format(cell, val, signed=True)
            _style_data_row(ws_wallets, rr, len(rec_headers), zebra=(rr % 2 == 1))
            rr += 1

    # ------------------------------------------------------------------
    # Sheet 7: Pos Terkunci
    # ------------------------------------------------------------------
    pockets = service.list_locked_pockets(active_only=False)
    pocket_headers = ["Nama Pos", "Tipe", "Rekening Acuan", "Target Terkunci", "Terpakai", "Sisa", "Status", "Catatan"]
    for col_i, h in enumerate(pocket_headers, start=1):
        ws_pockets.cell(row=1, column=col_i, value=h)
    _style_header_row(ws_pockets, 1, len(pocket_headers))
    pr = 2
    for p in pockets:
        raw_p_rem = getattr(p, "remaining_amount", None)
        if raw_p_rem is None:
            diff_p = to_money_decimal(p.allocated_amount) - to_money_decimal(p.spent_amount)
            p_rem = to_money_number(diff_p) if diff_p > 0 else 0
        else:
            p_rem = to_money_number(raw_p_rem)
        p_vals = [
            sanitize_copy(p.name),
            LOCKED_POCKET_TYPE_LABELS.get(p.pocket_type, p.pocket_type),
            sanitize_copy(p.account_name or "Tanpa Rekening"),
            to_money_number(p.allocated_amount),
            to_money_number(p.spent_amount),
            p_rem,
            "Aktif" if p.is_active else "Nonaktif",
            sanitize_copy(p.notes or "-"),
        ]
        for col_i, val in enumerate(p_vals, start=1):
            cell = ws_pockets.cell(row=pr, column=col_i, value=val)
            if col_i in (4, 5, 6):
                _apply_money_format(cell, val)
        _style_data_row(ws_pockets, pr, len(pocket_headers), zebra=(pr % 2 == 1))
        pr += 1

    # ------------------------------------------------------------------
    # Sheet 8: Utang & Piutang
    # ------------------------------------------------------------------
    reimbs = service.list_reimbursements()
    debt_headers = [
        "Tanggal",
        "Arah",
        "Pihak",
        "Kategori",
        "Keterangan",
        "Nominal Tagihan",
        "Sudah Dibayar",
        "Sisa",
        "Jatuh Tempo",
        "Status",
        "Akun Sumber",
        "Akun Pelunasan",
    ]
    for col_i, h in enumerate(debt_headers, start=1):
        ws_debts.cell(row=1, column=col_i, value=h)
    _style_header_row(ws_debts, 1, len(debt_headers))
    dr = 2
    for r in reimbs:
        st_lbl = "Lunas" if r.status == "settled" else ("Sebagian" if r.status == "partial" else "Belum Lunas")
        diff_rem = to_money_decimal(r.reimbursable_amount) - to_money_decimal(r.paid_amount)
        rem_amt = to_money_number(diff_rem) if diff_rem > 0 else 0
        d_vals = [
            r.transaction_date.isoformat(),
            "Piutang (Orang Berutang)" if r.direction == "receivable" else "Utang (Saya Berutang)",
            sanitize_copy(r.counterparty),
            sanitize_copy(r.debt_category or r.category_name or "-"),
            sanitize_copy(r.description or "-"),
            to_money_number(r.reimbursable_amount),
            to_money_number(r.paid_amount),
            rem_amt,
            r.due_date.isoformat() if r.due_date else "-",
            st_lbl,
            sanitize_copy(r.account_name or "-"),
            (
                "Impas/Kompensasi"
                if r.status == "settled" and r.settlement_account_id is None
                else sanitize_copy(r.settlement_account_name or "-")
            ),
        ]
        for col_i, val in enumerate(d_vals, start=1):
            cell = ws_debts.cell(row=dr, column=col_i, value=val)
            if col_i in (6, 7, 8):
                _apply_money_format(cell, val)
        _style_data_row(ws_debts, dr, len(debt_headers), zebra=(dr % 2 == 1))
        dr += 1

    person_ledger = service.get_person_ledger(reimbursements=reimbs)
    dr += 1
    ws_debts.cell(row=dr, column=1, value="Ringkasan Saldo Bersih per Orang").font = _SECTION_FONT
    dr += 1
    net_headers = [
        "Nama Orang",
        "Total Piutang Aktif",
        "Total Utang Aktif",
        "Saldo Bersih",
        "Status",
        "Item Aktif",
        "Alias",
    ]
    for col_i, h in enumerate(net_headers, start=1):
        ws_debts.cell(row=dr, column=col_i, value=h)
    _style_header_row(ws_debts, dr, len(net_headers))
    dr += 1
    for grp in person_ledger["people"]:
        n_vals = [
            sanitize_copy(grp["display_name"]),
            grp["total_piutang_aktif"],
            grp["total_utang_aktif"],
            grp["saldo_bersih"],
            sanitize_copy(grp["status_label"]),
            grp["active_item_count"],
            sanitize_copy(", ".join(grp.get("aliases", [])) or "-"),
        ]
        for col_i, val in enumerate(n_vals, start=1):
            cell = ws_debts.cell(row=dr, column=col_i, value=val)
            if col_i in (2, 3):
                _apply_money_format(cell, val)
            elif col_i == 4:
                _apply_money_format(cell, val, signed=True)
        _style_data_row(ws_debts, dr, len(net_headers), zebra=(dr % 2 == 1))
        dr += 1

    export_profiles = service.list_person_profiles()
    if export_profiles:
        dr += 1
        ws_debts.cell(row=dr, column=1, value="Daftar Profil Orang & Alias").font = _SECTION_FONT
        dr += 1
        prof_headers = ["Nama Utama", "Alias", "Catatan"]
        for col_i, h in enumerate(prof_headers, start=1):
            ws_debts.cell(row=dr, column=col_i, value=h)
        _style_header_row(ws_debts, dr, len(prof_headers))
        dr += 1
        for prof in export_profiles:
            for col_i, val in enumerate(
                [
                    sanitize_copy(prof.canonical_name),
                    sanitize_copy(", ".join(prof.aliases) or "-"),
                    sanitize_copy(prof.notes or "-"),
                ],
                start=1,
            ):
                ws_debts.cell(row=dr, column=col_i, value=val)
            _style_data_row(ws_debts, dr, len(prof_headers), zebra=(dr % 2 == 1))
            dr += 1

    # ------------------------------------------------------------------
    # Sheet 9: Split Bill
    # ------------------------------------------------------------------
    split_bills = service.list_split_bills()
    sb_headers = [
        "Tanggal",
        "Merchant",
        "Dibayar Oleh",
        "Akun Sumber",
        "Mode Bagi",
        "Subtotal",
        "Pajak",
        "Layanan",
        "Biaya Lain",
        "Diskon",
        "Total Tagihan",
        "Porsi Saya",
        "Partisipan",
        "Catatan",
    ]
    for col_i, h in enumerate(sb_headers, start=1):
        ws_splits.cell(row=1, column=col_i, value=h)
    _style_header_row(ws_splits, 1, len(sb_headers))
    sr = 2
    for sb in split_bills:
        s_vals = [
            sb.transaction_date.isoformat(),
            sanitize_copy(sb.merchant),
            sanitize_copy(sb.payer_name),
            sanitize_copy(sb.account_name or "-"),
            "Proporsional" if sb.distribution_mode == "proportional" else "Bagi Rata",
            to_money_number(sb.subtotal),
            to_money_number(sb.tax_amount),
            to_money_number(sb.service_amount),
            to_money_number(sb.fee_amount),
            to_money_number(sb.discount_amount),
            to_money_number(sb.grand_total),
            to_money_number(sb.personal_share),
            sanitize_copy(", ".join(sb.participants)),
            sanitize_copy(sb.notes or "-"),
        ]
        for col_i, val in enumerate(s_vals, start=1):
            cell = ws_splits.cell(row=sr, column=col_i, value=val)
            if col_i in (6, 7, 8, 9, 10, 11, 12):
                _apply_money_format(cell, val)
        _style_data_row(ws_splits, sr, len(sb_headers), zebra=(sr % 2 == 1))
        sr += 1

    # ------------------------------------------------------------------
    # Sheet 10: Kekayaan
    # ------------------------------------------------------------------
    wealth_ov = service.get_wealth_overview(year, month, as_of_date=as_of_date)
    nw = wealth_ov["net_worth"]
    ws_wealth["A1"] = "Ringkasan Kekayaan Bersih, Aset, Utang & Target Finansial"
    ws_wealth["A1"].font = _TITLE_FONT
    nw_pairs = [
        ("Total Kekayaan Bersih (Net Worth)", to_money_number(nw["net_worth"])),
        ("Total Aset (Dompet + Aset + Piutang)", to_money_number(nw["total_assets"])),
        ("Total Kewajiban (Utang)", to_money_number(nw["total_liabilities"])),
        ("Piutang Aktif", to_money_number(nw.get("active_receivables", 0))),
        ("Utang Aktif (Buku Utang)", to_money_number(nw.get("active_payables", 0))),
    ]
    ws_wealth.cell(row=3, column=1, value="Komponen Net Worth")
    ws_wealth.cell(row=3, column=2, value="Nominal")
    _style_header_row(ws_wealth, 3, 2)
    wr = 4
    for lbl, val in nw_pairs:
        ws_wealth.cell(row=wr, column=1, value=lbl)
        c_nw = ws_wealth.cell(row=wr, column=2, value=val)
        _apply_money_format(c_nw, val, signed=(wr == 4))
        _style_data_row(ws_wealth, wr, 2, zebra=(wr % 2 == 1))
        wr += 1

    wr += 1
    ws_wealth.cell(row=wr, column=1, value="Daftar Aset Mode Kekayaan").font = _SECTION_FONT
    wr += 1
    wa_headers = ["Grup", "Kategori", "Nama Aset", "Nilai Sekarang", "Nilai Perolehan", "Selisih", "Tanggal Update", "Catatan"]
    for col_i, h in enumerate(wa_headers, start=1):
        ws_wealth.cell(row=wr, column=col_i, value=h)
    _style_header_row(ws_wealth, wr, len(wa_headers))
    wr += 1
    for a in wealth_ov["assets"]:
        grp_lbl = "Kas Likuid" if a.asset_group == "liquid" else ("Investasi" if a.asset_group == "investment" else "Aset Tetap")
        delta_val = to_money_number(to_money_decimal(a.current_value) - to_money_decimal(a.acquisition_value))
        a_row_vals = [
            grp_lbl,
            sanitize_copy(a.category),
            sanitize_copy(a.name),
            to_money_number(a.current_value),
            to_money_number(a.acquisition_value),
            delta_val,
            a.updated_date.isoformat() if a.updated_date else "-",
            sanitize_copy(a.notes or "-"),
        ]
        for col_i, val in enumerate(a_row_vals, start=1):
            cell = ws_wealth.cell(row=wr, column=col_i, value=val)
            if col_i in (4, 5):
                _apply_money_format(cell, val)
            elif col_i == 6:
                _apply_money_format(cell, val, signed=True)
        _style_data_row(ws_wealth, wr, len(wa_headers), zebra=(wr % 2 == 1))
        wr += 1

    wr += 1
    ws_wealth.cell(row=wr, column=1, value="Daftar Utang & Cicilan").font = _SECTION_FONT
    wr += 1
    wl_headers = ["Grup", "Kategori", "Nama Utang", "Sisa Utang", "Cicilan Bulanan", "Jatuh Tempo", "Catatan"]
    for col_i, h in enumerate(wl_headers, start=1):
        ws_wealth.cell(row=wr, column=col_i, value=h)
    _style_header_row(ws_wealth, wr, len(wl_headers))
    wr += 1
    for l_item in wealth_ov["liabilities"]:
        l_row_vals = [
            "Jangka Pendek" if l_item.liability_group == "short_term" else "Jangka Panjang",
            sanitize_copy(l_item.category),
            sanitize_copy(l_item.name),
            to_money_number(l_item.remaining_amount),
            to_money_number(l_item.monthly_installment),
            l_item.due_date.isoformat() if l_item.due_date else "-",
            sanitize_copy(l_item.notes or "-"),
        ]
        for col_i, val in enumerate(l_row_vals, start=1):
            cell = ws_wealth.cell(row=wr, column=col_i, value=val)
            if col_i in (4, 5):
                _apply_money_format(cell, val)
        _style_data_row(ws_wealth, wr, len(wl_headers), zebra=(wr % 2 == 1))
        wr += 1

    wr += 1
    ws_wealth.cell(row=wr, column=1, value="Target Finansial").font = _SECTION_FONT
    wr += 1
    wg_headers = ["Nama Target", "Kategori", "Target Nominal", "Dana Efektif", "Setoran Bulanan", "Target Tanggal", "Tautan"]
    for col_i, h in enumerate(wg_headers, start=1):
        ws_wealth.cell(row=wr, column=col_i, value=h)
    _style_header_row(ws_wealth, wr, len(wg_headers))
    wr += 1
    for g in wealth_ov["goals"]:
        tautan = g.get("linked_source_label") or "-"
        g_row_vals = [
            sanitize_copy(g.get("name", "")),
            sanitize_copy(g.get("category", "")),
            to_money_number(g.get("target_amount", 0)),
            to_money_number(g.get("effective_current_amount", g.get("current_amount", 0))),
            to_money_number(g.get("monthly_contribution", 0)),
            g.get("target_date") or "-",
            sanitize_copy(tautan),
        ]
        for col_i, val in enumerate(g_row_vals, start=1):
            cell = ws_wealth.cell(row=wr, column=col_i, value=val)
            if col_i in (3, 4, 5):
                _apply_money_format(cell, val)
        _style_data_row(ws_wealth, wr, len(wg_headers), zebra=(wr % 2 == 1))
        wr += 1

    if wealth_ov["custom_categories"]:
        wr += 1
        ws_wealth.cell(row=wr, column=1, value="Kategori Custom Mode Kekayaan").font = _SECTION_FONT
        wr += 1
        wc_headers = ["Tipe", "Nama Kategori", "Grup Induk"]
        for col_i, h in enumerate(wc_headers, start=1):
            ws_wealth.cell(row=wr, column=col_i, value=h)
        _style_header_row(ws_wealth, wr, len(wc_headers))
        wr += 1
        for cc in wealth_ov["custom_categories"]:
            c_vals = [
                "Aset" if cc.entity_type == "asset" else ("Utang" if cc.entity_type == "liability" else "Target"),
                sanitize_copy(cc.name),
                sanitize_copy(cc.parent_group or "-"),
            ]
            for col_i, val in enumerate(c_vals, start=1):
                ws_wealth.cell(row=wr, column=col_i, value=val)
            _style_data_row(ws_wealth, wr, len(wc_headers), zebra=(wr % 2 == 1))
            wr += 1

    # Freeze header rows & autofit columns across all 10 sheets
    ws_summary.freeze_panes = "A5"
    ws_daily.freeze_panes = "A2"
    ws_expenses.freeze_panes = "A2"
    ws_incomes.freeze_panes = "A2"
    ws_transfers.freeze_panes = "A2"
    ws_wallets.freeze_panes = "A4"
    ws_pockets.freeze_panes = "A2"
    ws_debts.freeze_panes = "A2"
    ws_splits.freeze_panes = "A2"
    ws_wealth.freeze_panes = "A4"

    for sheet in wb.worksheets:
        _autofit_columns(sheet)

    buffer = io.BytesIO()
    wb.save(buffer)
    filename = (
        f"laporan_keuangan_semua_bulan_{as_of_date.isoformat()}.xlsx"
        if normalized_scope == "all"
        else f"laporan_keuangan_{year}_{month:02d}.xlsx"
    )
    return buffer.getvalue(), filename
