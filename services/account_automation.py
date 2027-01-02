"""Mesin otomatisasi aturan dinamis rekening (bunga harian/bulanan & biaya admin bulanan).

Prinsip arsitektur:
- Berbasis zona waktu WIB (`Asia/Jakarta`).
- Seluruh kalkulasi nominal menggunakan `Decimal` agar bebas drift floating-point.
- Idempoten ketat pada kunci `(account_id, rule_type, effective_date)`:
  - Entri yang sudah `applied` tidak pernah digenerate ulang.
  - Entri yang sudah dihapus pengguna ditandai `skipped` dan tidak pernah digenerate ulang.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from typing import Any

from models.domain import Account, AccountAutomationLog, Transaction
from utils.date_utils import get_now_wib, get_today_wib
from utils.formatting import format_rupiah, to_money_decimal, to_money_number

AUTO_TAX_THRESHOLD_ID = Decimal("7500000.00")
AUTO_TAX_RATE_ID = Decimal("0.20")

_ROUNDING_LABELS = {
    "floor_rupiah": "Bulat ke bawah",
    "ceil_rupiah": "Bulat ke atas",
    "two_decimals": "2 desimal",
}


def _month_iter(start_d: date, end_d: date):
    """Iterasi pasangan (year, month) secara inklusif dari start_d sampai end_d."""
    y, m = start_d.year, start_d.month
    while (y, m) <= (end_d.year, end_d.month):
        yield y, m
        if m == 12:
            y += 1
            m = 1
        else:
            m += 1


def _resolve_tax_rate(account: Account, balance_d: Decimal) -> Decimal:
    mode = (account.interest_tax_mode or "auto_id_7_5m").strip().lower()
    if mode == "none":
        return Decimal("0")
    if mode == "custom_rate":
        rate_pct = Decimal(str(account.interest_tax_rate or 0))
        if rate_pct <= Decimal("0"):
            return Decimal("0")
        return rate_pct / Decimal("100")
    # Default: auto_id_7_5m -> 20% hanya jika saldo > Rp7.500.000, selain itu 0%
    if balance_d > AUTO_TAX_THRESHOLD_ID:
        return AUTO_TAX_RATE_ID
    return Decimal("0")


def _format_tax_status_label(account: Account, balance_d: Decimal) -> str:
    mode = (account.interest_tax_mode or "auto_id_7_5m").strip().lower()
    if mode == "none":
        return "Bebas pajak"
    if mode == "custom_rate":
        rate_pct = Decimal(str(account.interest_tax_rate or 0))
        rate_str = f"{float(rate_pct):g}".replace(".", ",")
        return f"Pajak khusus {rate_str}%"
    if balance_d > AUTO_TAX_THRESHOLD_ID:
        return "Pajak 20% (saldo > Rp7,5jt)"
    return "Bebas pajak (saldo <= Rp7,5jt)"


def compute_interest_amounts(
    account: Account,
    balance: Decimal,
    *,
    period: str = "daily",
) -> tuple[Decimal, Decimal, Decimal]:
    """Menghitung (gross, tax, net) bunga untuk basis saldo tertentu."""
    balance_d = to_money_decimal(balance)
    rate_pa = Decimal(str(account.interest_rate_pa or 0))
    if balance_d <= Decimal("0.00") or rate_pa <= Decimal("0"):
        return Decimal("0.00"), Decimal("0.00"), Decimal("0.00")

    rate_frac = rate_pa / Decimal("100")
    if period == "monthly":
        raw_gross = (balance_d * rate_frac) / Decimal("12")
    else:
        day_count = Decimal(str(max(360, int(account.interest_day_count or 365))))
        raw_gross = (balance_d * rate_frac) / day_count

    tax_frac = _resolve_tax_rate(account, balance_d)
    raw_tax = raw_gross * tax_frac
    raw_net = raw_gross - raw_tax

    rounding_mode = (account.interest_rounding or "floor_rupiah").strip().lower()
    if rounding_mode == "two_decimals":
        net_d = raw_net.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        gross_d = raw_gross.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        tax_d = (gross_d - net_d).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if tax_d < Decimal("0.00"):
            tax_d = Decimal("0.00")
    elif rounding_mode == "ceil_rupiah":
        if raw_net > Decimal("0"):
            net_d = raw_net.quantize(Decimal("1"), rounding=ROUND_CEILING).quantize(Decimal("0.01"))
        else:
            net_d = Decimal("0.00")
        gross_d = raw_gross.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        tax_d = raw_tax.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    else:
        # floor_rupiah: bulatkan ke bawah per Rp1
        net_d = raw_net.quantize(Decimal("1"), rounding=ROUND_FLOOR).quantize(Decimal("0.01"))
        gross_d = raw_gross.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        tax_d = raw_tax.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    if net_d <= Decimal("0.00"):
        return Decimal("0.00"), Decimal("0.00"), Decimal("0.00")
    return gross_d, tax_d, net_d


def estimate_daily_interest_summary(account: Account) -> dict[str, Any]:
    """Menghasilkan ringkasan singkat estimasi bunga harian/bulanan untuk kartu dompet."""
    rounding_mode = (account.interest_rounding or "floor_rupiah").strip().lower()
    if rounding_mode not in _ROUNDING_LABELS:
        rounding_mode = "floor_rupiah"
    rounding_label = _ROUNDING_LABELS[rounding_mode]
    if not account.interest_enabled or float(account.interest_rate_pa or 0) <= 0:
        return {
            "enabled": False,
            "estimated_daily_net": 0,
            "estimated_daily_net_formatted": "Rp0",
            "estimated_monthly_net": 0,
            "estimated_monthly_net_formatted": "Rp0",
            "effective_tax_pct": 0.0,
            "rounding_mode": rounding_mode,
            "rounding_label": rounding_label,
            "tax_status_label": "",
            "badge_text": "",
        }
    bal_d = to_money_decimal(account.current_balance)
    tax_frac = _resolve_tax_rate(account, bal_d)
    tax_pct = float((tax_frac * Decimal("100")).quantize(Decimal("0.01")))
    tax_status_label = _format_tax_status_label(account, bal_d)
    _, _, daily_net = compute_interest_amounts(account, bal_d, period="daily")
    _, _, monthly_net = compute_interest_amounts(account, bal_d, period="monthly")
    rate_str = f"{float(account.interest_rate_pa):g}".replace(".", ",")
    freq_label = "Harian" if account.interest_frequency == "daily" else "Bulanan"
    if account.interest_frequency == "daily":
        est_label = f"Est. +{format_rupiah(daily_net)}/hari"
    else:
        est_label = f"Est. +{format_rupiah(monthly_net)}/bln"
    return {
        "enabled": True,
        "estimated_daily_net": to_money_number(daily_net),
        "estimated_daily_net_formatted": format_rupiah(daily_net),
        "estimated_monthly_net": to_money_number(monthly_net),
        "estimated_monthly_net_formatted": format_rupiah(monthly_net),
        "effective_tax_pct": tax_pct,
        "rounding_mode": rounding_mode,
        "rounding_label": rounding_label,
        "tax_status_label": tax_status_label,
        "badge_text": f"Bunga {rate_str}%/thn ({freq_label}) | {est_label}",
    }


def _created_wib_date(account: Account, fallback_date: date) -> date:
    if account.created_at is not None:
        return get_now_wib(account.created_at).date()
    return fallback_date


def _add_delta(deltas: dict[date, Decimal], event_date: date | None, amount: Decimal) -> None:
    if event_date is None or amount == Decimal("0.00"):
        return
    deltas[event_date] = deltas.get(event_date, Decimal("0.00")) + amount


def _build_account_daily_deltas(service: Any, account_id: int) -> dict[date, Decimal]:
    """Mengumpulkan seluruh mutasi bertanggal per hari untuk satu rekening agar selaras dengan recalculate_balance."""
    deltas: dict[date, Decimal] = {}
    min_d = date(2000, 1, 1)
    max_d = date(2100, 12, 31)

    income_repo = getattr(service, "income_repo", None)
    if income_repo is not None:
        for inc in income_repo.list_by_date_range(min_d, max_d, include_deleted=False):
            if inc.account_id == account_id and not inc.is_deleted:
                _add_delta(deltas, inc.entry_date, to_money_decimal(inc.amount))

    tx_repo = getattr(service, "transaction_repo", None)
    if tx_repo is not None:
        for tx in tx_repo.list_by_date_range(min_d, max_d, include_deleted=False):
            if tx.account_id == account_id and tx.deleted_at is None and tx.transaction_type == "expense":
                _add_delta(deltas, tx.transaction_date, -to_money_decimal(tx.amount))

    transfer_repo = getattr(service, "transfer_repo", None)
    if transfer_repo is not None:
        for tr in transfer_repo.list_all():
            if tr.from_account_id == account_id:
                _add_delta(deltas, tr.transfer_date, -to_money_decimal(tr.amount))
                if tr.fee_transaction_id is None:
                    fee_d = to_money_decimal(tr.fee_amount)
                    if fee_d > Decimal("0.00"):
                        _add_delta(deltas, tr.transfer_date, -fee_d)
            if tr.to_account_id == account_id:
                _add_delta(deltas, tr.transfer_date, to_money_decimal(tr.amount))

    recon_repo = getattr(service, "reconciliation_repo", None)
    if recon_repo is not None:
        for rec in recon_repo.list_all(account_id=account_id):
            _add_delta(deltas, rec.reconciliation_date, to_money_decimal(rec.discrepancy_amount))

    automation_repo = getattr(service, "automation_repo", None)
    if automation_repo is not None:
        for log in automation_repo.list_logs(account_id=account_id, include_skipped=False):
            if log.status == "applied" and log.linked_transaction_id is None:
                _add_delta(deltas, log.effective_date, to_money_decimal(log.net_amount))

    reimb_repo = getattr(service, "reimbursement_repo", None)
    if reimb_repo is not None:
        for r in reimb_repo.list_all(include_deleted=False):
            if r.deleted_at is not None:
                continue
            reimb_amt = to_money_decimal(r.reimbursable_amount)
            if r.direction == "receivable" and r.account_id == account_id:
                _add_delta(deltas, r.transaction_date, -reimb_amt)
            elif r.direction == "payable" and r.split_bill_id is None and r.account_id == account_id:
                _add_delta(deltas, r.transaction_date, reimb_amt)
            for pay in getattr(r, "payments", []) or []:
                if pay.account_id != account_id:
                    continue
                p_amt = to_money_decimal(pay.amount)
                if r.direction == "receivable":
                    _add_delta(deltas, pay.payment_date, p_amt)
                elif r.direction == "payable":
                    _add_delta(deltas, pay.payment_date, -p_amt)

    wealth_repo = getattr(service, "wealth_repo", None)
    if wealth_repo is not None:
        fallback_dt = get_today_wib()
        for mv in wealth_repo.list_asset_movements():
            if mv.account_id != account_id:
                continue
            mv_dt = mv.movement_date or fallback_dt
            if mv.movement_type == "topup":
                _add_delta(deltas, mv_dt, -to_money_decimal(mv.amount))
            elif mv.movement_type == "withdraw":
                _add_delta(deltas, mv_dt, to_money_decimal(mv.amount))
        for gc in wealth_repo.list_goal_contributions():
            if gc.account_id == account_id:
                _add_delta(deltas, gc.contribution_date or fallback_dt, -to_money_decimal(gc.amount))
        for lp in wealth_repo.list_liability_payments():
            if lp.account_id == account_id:
                _add_delta(deltas, lp.payment_date or fallback_dt, -to_money_decimal(lp.amount))

    return deltas


def compute_account_end_of_day_balance(
    service: Any,
    account: Account,
    target_date: date,
    *,
    preloaded_deltas: dict[date, Decimal] | None = None,
) -> Decimal:
    """Menghitung saldo aktual akhir hari (`<= target_date`) secara deterministik."""
    assert account.id is not None
    deltas = (
        preloaded_deltas
        if preloaded_deltas is not None
        else _build_account_daily_deltas(service, int(account.id))
    )
    balance_d = to_money_decimal(account.initial_balance)
    for ev_date, delta in deltas.items():
        if ev_date <= target_date:
            balance_d += delta
    return balance_d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def process_account_automation(
    service: Any,
    *,
    as_of_date: date | None = None,
    account_id: int | None = None,
) -> dict[str, Any]:
    """Menjalankan aturan bunga otomatis (basis saldo H-1) dan biaya admin bulanan hingga `as_of_date` WIB."""
    if service.account_repo is None or service.automation_repo is None:
        return {
            "processed_date": (as_of_date or get_today_wib()).isoformat(),
            "interest_created": 0,
            "admin_fee_created": 0,
            "skipped_existing": 0,
            "created_logs": [],
            "touched_account_ids": [],
        }

    ref_date = as_of_date or get_today_wib()
    accounts = (
        [service.account_repo.get_by_id(account_id)]
        if account_id is not None
        else service.account_repo.list_all(active_only=True)
    )
    active_accounts = [a for a in accounts if a is not None and a.is_active and a.id is not None]

    existing_logs = service.automation_repo.list_logs(
        account_id=account_id,
        include_skipped=True,
    )
    seen_keys: set[tuple[int, str, date]] = {
        (int(l.account_id), str(l.rule_type), l.effective_date)
        for l in existing_logs
    }

    # Siapkan kategori fallback jika admin_fee_affects_budget = True
    fallback_cat_id: int | None = None
    if service.category_repo is not None:
        cats = service.category_repo.list_all(active_only=True)
        for preferred in ("Tagihan", "Lainnya", "Lain-lain"):
            match = next((c for c in cats if c.name.strip().lower() == preferred.lower()), None)
            if match is not None and match.id is not None:
                fallback_cat_id = int(match.id)
                break
        if fallback_cat_id is None and cats and cats[0].id is not None:
            fallback_cat_id = int(cats[0].id)

    interest_created = 0
    admin_fee_created = 0
    skipped_existing = 0
    created_logs: list[AccountAutomationLog] = []
    touched_account_ids: set[int] = set()

    for acc in active_accounts:
        assert acc.id is not None
        aid = int(acc.id)
        refreshed = service.account_repo.recalculate_balance(aid)
        daily_deltas = _build_account_daily_deltas(service, aid)

        # 1. Proses Biaya Admin Bulanan lebih dulu agar potongan tanggal `d` masuk ke basis H-1 tanggal `d+1`
        fee_d = to_money_decimal(refreshed.monthly_admin_fee)
        if refreshed.admin_fee_enabled and fee_d > Decimal("0.00"):
            created_d = _created_wib_date(refreshed, ref_date)
            fee_start = refreshed.interest_start_date or created_d
            min_guard = ref_date - timedelta(days=366)
            eff_fee_start = max(min(fee_start, created_d), min_guard)
            for y, m in _month_iter(eff_fee_start, ref_date):
                max_day = calendar.monthrange(y, m)[1]
                due_day = min(max(1, int(refreshed.admin_fee_day or 1)), max_day)
                eff_date = date(y, m, due_day)
                if eff_date < eff_fee_start or eff_date > ref_date:
                    continue
                key = (aid, "admin_fee", eff_date)
                if key in seen_keys:
                    skipped_existing += 1
                    continue

                base_bal = compute_account_end_of_day_balance(
                    service, refreshed, eff_date, preloaded_deltas=daily_deltas
                )
                linked_tx_id: int | None = None
                if refreshed.admin_fee_affects_budget and service.transaction_repo is not None:
                    fee_tx = service.transaction_repo.create(
                        Transaction(
                            id=None,
                            transaction_date=eff_date,
                            amount=to_money_number(fee_d),
                            category_id=fallback_cat_id,
                            description=f"Biaya Admin Bulanan ({refreshed.name})",
                            transaction_type="expense",
                            is_reward=False,
                            account_id=aid,
                        )
                    )
                    linked_tx_id = fee_tx.id

                saved_fee = service.automation_repo.upsert_log(
                    AccountAutomationLog(
                        id=None,
                        account_id=aid,
                        rule_type="admin_fee",
                        effective_date=eff_date,
                        status="applied",
                        base_balance=to_money_number(base_bal),
                        gross_amount=to_money_number(fee_d),
                        tax_amount=0,
                        net_amount=to_money_number(-fee_d),
                        affects_budget=bool(refreshed.admin_fee_affects_budget),
                        linked_transaction_id=linked_tx_id,
                        notes=f"Biaya Admin Bulanan {refreshed.name}",
                    )
                )
                created_logs.append(saved_fee)
                seen_keys.add(key)
                touched_account_ids.add(aid)
                admin_fee_created += 1
                _add_delta(daily_deltas, eff_date, -fee_d)

        # 2. Proses Bunga Otomatis berbasis saldo akhir hari sebelumnya (H-1)
        if refreshed.interest_enabled and float(refreshed.interest_rate_pa or 0) > 0:
            start_d = refreshed.interest_start_date or _created_wib_date(refreshed, ref_date)
            if start_d <= ref_date:
                # Batasi maksimal lookback agar tidak berlebihan bila user salah ketik tahun lampau (max 366 hari per run)
                min_guard = ref_date - timedelta(days=366)
                eff_start = max(start_d, min_guard)

                if refreshed.interest_frequency == "daily":
                    cursor_d = eff_start
                    while cursor_d <= ref_date:
                        key = (aid, "interest", cursor_d)
                        if key in seen_keys:
                            skipped_existing += 1
                        else:
                            basis_bal = compute_account_end_of_day_balance(
                                service,
                                refreshed,
                                cursor_d - timedelta(days=1),
                                preloaded_deltas=daily_deltas,
                            )
                            gross_d, tax_d, net_d = compute_interest_amounts(
                                refreshed, basis_bal, period="daily"
                            )
                            if net_d > Decimal("0.00"):
                                tax_label = (
                                    f"pajak {format_rupiah(tax_d)}"
                                    if tax_d > Decimal("0.00")
                                    else "bebas pajak"
                                )
                                rate_str = f"{float(refreshed.interest_rate_pa):g}".replace(".", ",")
                                note = (
                                    f"Bunga Harian {rate_str}% p.a. "
                                    f"(basis saldo {(cursor_d - timedelta(days=1)).isoformat()} {format_rupiah(basis_bal)}, {tax_label})"
                                )
                                saved = service.automation_repo.upsert_log(
                                    AccountAutomationLog(
                                        id=None,
                                        account_id=aid,
                                        rule_type="interest",
                                        effective_date=cursor_d,
                                        status="applied",
                                        base_balance=to_money_number(basis_bal),
                                        gross_amount=to_money_number(gross_d),
                                        tax_amount=to_money_number(tax_d),
                                        net_amount=to_money_number(net_d),
                                        affects_budget=False,
                                        linked_transaction_id=None,
                                        notes=note,
                                    )
                                )
                                created_logs.append(saved)
                                seen_keys.add(key)
                                touched_account_ids.add(aid)
                                interest_created += 1
                                _add_delta(daily_deltas, cursor_d, net_d)
                        cursor_d += timedelta(days=1)
                else:
                    # Bulanan
                    for y, m in _month_iter(eff_start, ref_date):
                        max_day = calendar.monthrange(y, m)[1]
                        due_day = min(max(1, int(refreshed.interest_day or 1)), max_day)
                        eff_date = date(y, m, due_day)
                        if eff_date < eff_start or eff_date > ref_date:
                            continue
                        key = (aid, "interest", eff_date)
                        if key in seen_keys:
                            skipped_existing += 1
                            continue
                        basis_bal = compute_account_end_of_day_balance(
                            service,
                            refreshed,
                            eff_date - timedelta(days=1),
                            preloaded_deltas=daily_deltas,
                        )
                        gross_d, tax_d, net_d = compute_interest_amounts(
                            refreshed, basis_bal, period="monthly"
                        )
                        if net_d > Decimal("0.00"):
                            tax_label = (
                                f"pajak {format_rupiah(tax_d)}"
                                if tax_d > Decimal("0.00")
                                else "bebas pajak"
                            )
                            rate_str = f"{float(refreshed.interest_rate_pa):g}".replace(".", ",")
                            note = (
                                f"Bunga Bulanan {rate_str}% p.a. "
                                f"(basis saldo {(eff_date - timedelta(days=1)).isoformat()} {format_rupiah(basis_bal)}, {tax_label})"
                            )
                            saved = service.automation_repo.upsert_log(
                                AccountAutomationLog(
                                    id=None,
                                    account_id=aid,
                                    rule_type="interest",
                                    effective_date=eff_date,
                                    status="applied",
                                    base_balance=to_money_number(basis_bal),
                                    gross_amount=to_money_number(gross_d),
                                    tax_amount=to_money_number(tax_d),
                                    net_amount=to_money_number(net_d),
                                    affects_budget=False,
                                    linked_transaction_id=None,
                                    notes=note,
                                )
                            )
                            created_logs.append(saved)
                            seen_keys.add(key)
                            touched_account_ids.add(aid)
                            interest_created += 1
                            _add_delta(daily_deltas, eff_date, net_d)

    if touched_account_ids:
        for aid in sorted(touched_account_ids):
            service.account_repo.recalculate_balance(aid)

    return {
        "processed_date": ref_date.isoformat(),
        "interest_created": interest_created,
        "admin_fee_created": admin_fee_created,
        "skipped_existing": skipped_existing,
        "created_logs": created_logs,
        "touched_account_ids": sorted(touched_account_ids),
    }
