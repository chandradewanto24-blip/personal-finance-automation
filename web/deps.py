"""Dependency, helper serialisasi, sanitasi bahasa, dan pengaman konkurensi FastAPI."""

from __future__ import annotations

import re
import threading
from datetime import date, datetime
from typing import Any

from config.settings import (
    ACCOUNT_TYPE_LABELS,
    APP_NAME,
    APP_VERSION,
    ASSET_GROUP_LABELS,
    DEFAULT_FIXED_ASSET_CATEGORIES,
    DEFAULT_GOAL_CATEGORIES,
    DEFAULT_INCOME_SOURCES,
    DEFAULT_INVESTMENT_CATEGORIES,
    DEFAULT_LIABILITY_CATEGORIES,
    LIABILITY_GROUP_LABELS,
    REIMBURSEMENT_DIRECTION_LABELS,
    get_app_pin,
    get_database_backend,
    get_database_path,
    get_gemini_model,
    is_receipt_scanner_configured,
    is_safe_dummy_db_path,
)
from database.bootstrap import ensure_clean_database_ready
from models.domain import (
    Account,
    AccountTransfer,
    BalanceReconciliation,
    BudgetPeriod,
    Category,
    FinancialCheckupReport,
    FinancialGoal,
    FinancialRatioResult,
    IncomeEntry,
    KpiMetric,
    LedgerSummary,
    NetWorthSnapshot,
    ProjectionInsights,
    ReimbursementEntry,
    Transaction,
    WealthAsset,
    WealthLiability,
)
from models.validators import ValidationError, validate_rupiah_amount
from services.budget_service import BudgetControlService
from utils.formatting import (
    MoneyAmount,
    format_indonesian_date,
    format_month_year,
    format_rupiah,
    format_signed_rupiah,
    to_money_decimal,
    to_money_number,
)
from utils.period_selection import (
    build_period_options,
    format_period_option,
    resolve_default_active_period,
)

# Mengamankan operasi reset/seed SQLite agar tidak terjadi lock race saat request paralel.
SANDBOX_LOCK = threading.RLock()

QUICK_INPUT_SAMPLES: tuple[dict[str, str], ...] = (
    {"label": "Makan siang 35rb", "text": "makan siang 35rb"},
    {"label": "Kopi reward 45k", "text": "kopi 45k reward"},
    {"label": "Gaji masuk 8.5jt", "text": "gaji bulanan 8.5jt"},
    {"label": "Transfer + admin", "text": "tf bca ke gopay 200rb admin 2500"},
)

KPI_FRIENDLY_LABELS: dict[str, str] = {
    "budget_utilization": "Budget Terpakai",
    "time_elapsed": "Waktu Bulan Berjalan",
    "pacing_index": "Laju Belanja",
    "daily_adherence": "Konsistensi Harian",
    "weekly_adherence": "Konsistensi Mingguan",
    "forecast_variance": "Estimasi Sisa Akhir Bulan",
    "remaining_monthly_budget": "Sisa Budget Bulan Ini",
    "closing_rollover": "Sisa Bawaan Harian",
}

KPI_FRIENDLY_EXPLANATIONS: dict[str, str] = {
    "budget_utilization": "Persentase target budget bulanan yang sudah dipakai sampai tanggal acuan.",
    "time_elapsed": "Persentase hari yang sudah berjalan dalam bulan ini.",
    "pacing_index": "Perbandingan cepat-lambatnya belanja terhadap waktu bulan berjalan (di bawah 1,00x berarti lebih hemat).",
    "daily_adherence": "Persentase hari yang pengeluarannya tetap aman di bawah jatah harian.",
    "weekly_adherence": "Persentase minggu (Senin sampai Minggu) yang tetap patuh pada rencana budget.",
    "forecast_variance": "Perkiraan selisih sisa atau kurang di akhir bulan berdasarkan rata-rata belanja sejauh ini.",
    "remaining_monthly_budget": "Sisa kuota target budget bulanan yang masih tersedia.",
    "closing_rollover": "Akumulasi sisa hemat (+) atau minus (-) harian sampai tanggal acuan.",
}


def sanitize_copy(text: str | None) -> str:
    """Membersihkan tanda strip panjang (em-dash / en-dash) agar teks UI 100% natural."""
    if not text:
        return ""
    cleaned = str(text)
    cleaned = cleaned.replace("Senin\u2013Minggu", "Senin sampai Minggu")
    cleaned = cleaned.replace("Senin\u2014Minggu", "Senin sampai Minggu")
    cleaned = cleaned.replace(" \u2014 ", ", ")
    cleaned = cleaned.replace(" \u2013 ", " - ")
    cleaned = cleaned.replace("\u2014", ", ")
    cleaned = cleaned.replace("\u2013", "-")
    cleaned = cleaned.replace("Daily adherence", "Konsistensi harian")
    return cleaned


def sanitize_payload(value: Any) -> Any:
    """Menyaring seluruh string dalam struktur JSON respons agar bebas tanda strip panjang."""
    if isinstance(value, str):
        return sanitize_copy(value)
    if isinstance(value, list):
        return [sanitize_payload(item) for item in value]
    if isinstance(value, tuple):
        return [sanitize_payload(item) for item in value]
    if isinstance(value, dict):
        return {k: sanitize_payload(v) for k, v in value.items()}
    return value


def ensure_web_database_ready() -> dict[str, Any]:
    """Menjamin skema database siap saat aplikasi menyala, lalu menarik data Google Sheets bila aktif."""
    from services.google_sheets_sync import is_sheets_sync_configured, pull_from_sheets

    backend = get_database_backend()
    if backend == "postgres":
        result: dict[str, Any] = {"backend": "postgres", "sandbox_mode": "cloud"}
    else:
        with SANDBOX_LOCK:
            info = ensure_clean_database_ready()
            result = {"backend": "sqlite", **info}

    if is_sheets_sync_configured():
        with SANDBOX_LOCK:
            sync_res = pull_from_sheets(refresh_derived_tabs=True)
            result["sheets_sync"] = sync_res
    return result


def trigger_sheets_sync_after_write(
    service: BudgetControlService | None = None,
    *,
    as_of_date: date | None = None,
    reason: str = "web_update",
) -> dict[str, Any] | None:
    """Menjadwalkan sinkronisasi non-blocking ke Google Sheets setelah aksi tulis di web."""
    from services.google_sheets_sync import trigger_sheets_sync_after_write as _enqueue_sync

    return _enqueue_sync(service, as_of_date=as_of_date, reason=reason)


def get_service() -> BudgetControlService:
    """Membuat instance `BudgetControlService` aktif sesuai environment."""
    return BudgetControlService.from_env()


def get_storage_info(service: BudgetControlService) -> dict[str, Any]:
    """Informasi ringkas penyimpanan aktif untuk badge di bar atas dan Pengaturan."""
    from services.google_sheets_sync import get_sync_status_payload

    sync_status = get_sync_status_payload()
    backend = get_database_backend()
    if backend == "postgres":
        return {
            "backend": "postgres",
            "mode_label": "Mode Cloud (PostgreSQL)",
            "badge_label": "Cloud DB",
            "description": "Data tersimpan langsung di database cloud PostgreSQL dan tetap aman saat aplikasi restart.",
            "can_reset_sandbox": False,
            "sandbox_mode": "cloud",
            "db_location": "DATABASE_URL (PostgreSQL)",
            "sheets_configured": sync_status["configured"],
            "sheets_connected": sync_status["connected"],
            "sheets_syncing": sync_status["syncing"],
        }

    db_path = get_database_path()
    can_reset = is_safe_dummy_db_path(db_path)
    sandbox_mode = service.get_sandbox_mode()

    if sync_status["configured"]:
        mode_label = (
            "Menyimpan ke Google Sheets..."
            if sync_status["syncing"]
            else (
                "Google Sheets (Mode Bersih)"
                if sandbox_mode == "clean"
                else "Google Sheets (Sinkron 2 Arah)"
            )
        )
        badge_label = sync_status["badge_label"]
        description = sync_status["description"]
    else:
        if sandbox_mode == "clean":
            mode_label = "Mode Bersih (Mulai dari 0)"
            badge_label = "SQLite Lokal"
        else:
            mode_label = "Mode Data Contoh (Simulasi)"
            badge_label = "SQLite Lokal"
        description = (
            "Data tersimpan di file SQLite lokal (mode fallback otomatis). "
            "Hubungkan Google Sheets lewat GOOGLE_SHEET_ID dan GOOGLE_SERVICE_ACCOUNT_JSON "
            "agar data tetap aman walau server Render tidur atau restart."
        )

    return {
        "backend": "sqlite",
        "mode_label": mode_label,
        "badge_label": badge_label,
        "description": description,
        "can_reset_sandbox": can_reset,
        "sandbox_mode": sandbox_mode,
        "db_location": db_path.name,
        "sheets_configured": sync_status["configured"],
        "sheets_connected": sync_status["connected"],
        "sheets_syncing": sync_status["syncing"],
    }


def get_receipt_scanner_info() -> dict[str, Any]:
    """Status konfigurasi fitur Scan Struk / Screenshot Gemini Vision."""
    configured = is_receipt_scanner_configured()
    model = get_gemini_model()
    return {
        "configured": configured,
        "model": model,
        "status_label": f"Aktif ({model})" if configured else "Belum dipasang",
        "message": (
            f"Scan Struk AI aktif memakai model {model}."
            if configured
            else "Pasang GEMINI_API_KEY di pengaturan server agar fitur Scan Struk / Screenshot aktif."
        ),
    }


def parse_iso_date(raw: str | None, *, fallback: date | None = None, field_name: str = "Tanggal") -> date:
    """Mengurai tanggal format YYYY-MM-DD dengan pesan galat Bahasa Indonesia."""
    if raw is None or not str(raw).strip():
        if fallback is not None:
            return fallback
        raise ValidationError(f"{field_name} wajib diisi.")
    cleaned = str(raw).strip()
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValidationError(f"{field_name} harus berformat YYYY-MM-DD (contoh: 2026-11-15).") from exc


def parse_rupiah_input(
    raw: int | float | str | None,
    field_name: str,
    *,
    allow_zero: bool = True,
    allow_negative: bool = False,
) -> MoneyAmount:
    """Mengonversi input nominal rupiah (termasuk sen 2 desimal & format m-Banking) menjadi int|float eksak."""
    if raw is None:
        if allow_zero:
            return 0
        raise ValidationError(f"{field_name} wajib diisi.")
    if isinstance(raw, str) and not raw.strip():
        if allow_zero:
            return 0
        raise ValidationError(f"{field_name} wajib diisi.")
    return validate_rupiah_amount(
        raw,
        field_name,
        allow_zero=allow_zero,
        allow_negative=allow_negative,
    )


def parse_optional_rupiah_input(
    raw: int | float | str | None,
    field_name: str,
) -> MoneyAmount | None:
    """Mengurai input rupiah opsional (None atau string kosong berarti otomatis/tanpa override)."""
    if raw is None:
        return None
    if isinstance(raw, str) and not raw.strip():
        return None
    return parse_rupiah_input(raw, field_name, allow_zero=True)


def resolve_period_and_date(
    service: BudgetControlService,
    *,
    year: int | None = None,
    month: int | None = None,
    as_of_date: str | None = None,
) -> tuple[int, int, date]:
    """Menentukan (year, month, reference_date) aktif dari query atau default periode."""
    ref_date = parse_iso_date(as_of_date, fallback=date.today(), field_name="Tanggal acuan")
    if year is not None and month is not None:
        if year < 2000 or year > 2100 or month < 1 or month > 12:
            raise ValidationError("Periode tahun atau bulan tidak valid.")
        return int(year), int(month), ref_date

    periods = service.list_budget_periods()
    def_y, def_m = resolve_default_active_period(periods, ref_date)
    return (int(year) if year is not None else def_y), (int(month) if month is not None else def_m), ref_date


def _iso_dt(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def serialize_period(period: BudgetPeriod, *, exists: bool = True) -> dict[str, Any]:
    mb = to_money_number(period.monthly_budget)
    db = to_money_number(period.default_daily_budget)
    mr = to_money_number(period.maximum_reward)
    cap = to_money_number(period.max_daily_rollover_cap) if period.max_daily_rollover_cap else 0
    psb = to_money_number(period.protected_savings_buffer)
    return {
        "id": period.id,
        "year": period.year,
        "month": period.month,
        "label": format_month_year(period.year, period.month),
        "exists": exists,
        "monthly_budget": mb,
        "monthly_budget_formatted": format_rupiah(mb),
        "default_daily_budget": db,
        "default_daily_budget_formatted": format_rupiah(db),
        "savings_percentage": int(period.savings_percentage),
        "reward_percentage": int(period.reward_percentage),
        "next_month_buffer_percentage": int(period.next_month_buffer_percentage),
        "maximum_reward": mr,
        "maximum_reward_formatted": format_rupiah(mr),
        "rollover_release_percentage": int(period.rollover_release_percentage),
        "max_daily_rollover_cap": cap,
        "max_daily_rollover_cap_formatted": format_rupiah(cap) if cap else "Tanpa batas",
        "protected_savings_buffer": psb,
        "protected_savings_buffer_formatted": format_rupiah(psb),
        "funding_mode": period.funding_mode,
        "period_closed": bool(period.period_closed),
        "closed_at": _iso_dt(period.closed_at),
        "reward_disbursed_at": _iso_dt(period.reward_disbursed_at),
    }


def serialize_category(cat: Category) -> dict[str, Any]:
    return {
        "id": cat.id,
        "name": cat.name,
        "transaction_type": cat.transaction_type,
        "is_active": bool(cat.is_active),
    }


def serialize_account(acc: Account) -> dict[str, Any]:
    init_bal = to_money_number(acc.initial_balance)
    curr_bal = to_money_number(acc.current_balance)
    return {
        "id": acc.id,
        "name": acc.name,
        "account_type": acc.account_type,
        "account_type_label": ACCOUNT_TYPE_LABELS.get(acc.account_type, acc.account_type),
        "initial_balance": init_bal,
        "initial_balance_formatted": format_rupiah(init_bal),
        "current_balance": curr_bal,
        "current_balance_formatted": format_rupiah(curr_bal),
        "is_active": bool(acc.is_active),
    }


def serialize_ledger_summary(summary: LedgerSummary | None) -> dict[str, Any]:
    if summary is None:
        return {
            "total_net_worth": 0,
            "total_net_worth_formatted": format_rupiah(0),
            "liquid_balance": 0,
            "liquid_balance_formatted": format_rupiah(0),
            "savings_balance": 0,
            "savings_balance_formatted": format_rupiah(0),
            "reward_wallet_balance": 0,
            "reward_wallet_balance_formatted": format_rupiah(0),
            "active_account_count": 0,
            "accounts": [],
        }
    tnw = to_money_number(summary.total_net_worth)
    liq = to_money_number(summary.liquid_balance)
    sav = to_money_number(summary.savings_balance)
    rew = to_money_number(summary.reward_wallet_balance)
    return {
        "total_net_worth": tnw,
        "total_net_worth_formatted": format_rupiah(tnw),
        "liquid_balance": liq,
        "liquid_balance_formatted": format_rupiah(liq),
        "savings_balance": sav,
        "savings_balance_formatted": format_rupiah(sav),
        "reward_wallet_balance": rew,
        "reward_wallet_balance_formatted": format_rupiah(rew),
        "active_account_count": int(summary.active_account_count),
        "accounts": [serialize_account(a) for a in summary.accounts],
    }


def serialize_transaction(tx: Transaction) -> dict[str, Any]:
    amt = to_money_number(tx.amount)
    return {
        "id": tx.id,
        "transaction_date": tx.transaction_date.isoformat(),
        "date_label": format_indonesian_date(tx.transaction_date),
        "amount": amt,
        "amount_formatted": format_rupiah(amt),
        "category_id": tx.category_id,
        "category_name": tx.category_name or "Tanpa Kategori",
        "account_id": tx.account_id,
        "account_name": tx.account_name or "Tanpa Akun",
        "description": tx.description or "",
        "is_reward": bool(tx.is_reward),
        "is_complete": bool(tx.is_complete),
        "is_deleted": tx.deleted_at is not None,
        "deleted_at": _iso_dt(tx.deleted_at),
    }


def serialize_income(inc: IncomeEntry) -> dict[str, Any]:
    amt = to_money_number(inc.amount)
    return {
        "id": inc.id,
        "account_id": inc.account_id,
        "account_name": inc.account_name or "Tanpa Akun",
        "entry_date": inc.entry_date.isoformat(),
        "date_label": format_indonesian_date(inc.entry_date),
        "amount": amt,
        "amount_formatted": format_rupiah(amt),
        "source": inc.source,
        "notes": inc.notes or "",
        "is_deleted": bool(inc.is_deleted),
    }


def serialize_transfer(tr: AccountTransfer) -> dict[str, Any]:
    amt = to_money_number(tr.amount)
    fee = to_money_number(tr.fee_amount)
    return {
        "id": tr.id,
        "from_account_id": tr.from_account_id,
        "from_account_name": tr.from_account_name or f"Akun #{tr.from_account_id}",
        "to_account_id": tr.to_account_id,
        "to_account_name": tr.to_account_name or f"Akun #{tr.to_account_id}",
        "transfer_date": tr.transfer_date.isoformat(),
        "date_label": format_indonesian_date(tr.transfer_date),
        "amount": amt,
        "amount_formatted": format_rupiah(amt),
        "fee_amount": fee,
        "fee_amount_formatted": format_rupiah(fee),
        "notes": tr.notes or "",
    }


def serialize_reconciliation(rec: BalanceReconciliation) -> dict[str, Any]:
    sys_b = to_money_number(rec.system_balance)
    act_b = to_money_number(rec.actual_balance)
    disc = to_money_number(rec.discrepancy_amount)
    return {
        "id": rec.id,
        "account_id": rec.account_id,
        "account_name": rec.account_name or f"Akun #{rec.account_id}",
        "reconciliation_date": rec.reconciliation_date.isoformat(),
        "date_label": format_indonesian_date(rec.reconciliation_date),
        "system_balance": sys_b,
        "system_balance_formatted": format_rupiah(sys_b),
        "actual_balance": act_b,
        "actual_balance_formatted": format_rupiah(act_b),
        "discrepancy_amount": disc,
        "discrepancy_formatted": format_signed_rupiah(disc),
        "notes": rec.notes or "",
    }


def serialize_kpi(metric: KpiMetric) -> dict[str, Any]:
    return {
        "key": metric.key,
        "label": KPI_FRIENDLY_LABELS.get(metric.key, sanitize_copy(metric.label)),
        "raw_value": metric.raw_value,
        "formatted_value": sanitize_copy(metric.formatted_value),
        "status_label": sanitize_copy(metric.status_label),
        "status_tone": metric.status_tone,
        "explanation": KPI_FRIENDLY_EXPLANATIONS.get(metric.key, sanitize_copy(metric.explanation)),
        "formula": sanitize_copy(metric.formula),
    }


def _tone_to_checkup_status(tone: str) -> str:
    if tone == "green":
        return "healthy"
    if tone == "yellow":
        return "warning"
    if tone == "red":
        return "critical"
    return "neutral"


def serialize_projection(proj: ProjectionInsights, *, period_exists: bool = True) -> dict[str, Any]:
    if not period_exists:
        return {
            "adaptive_daily_limit": 0,
            "adaptive_daily_limit_formatted": "Rp0",
            "burn_rate_daily": 0,
            "burn_rate_daily_formatted": "Rp0/hari",
            "burn_rate_pct_of_daily_budget": 0.0,
            "days_remaining_including_today": int(proj.remaining_days),
            "estimated_depletion_date": None,
            "estimated_depletion_label": None,
            "projected_end_balance": 0,
            "projected_end_balance_formatted": "Rp0",
            "headline": "Atur target budget dulu biar proyeksi otomatis aktif.",
            "detail_text": "Buka Budget Planner untuk menentukan target bulanan atau menarik persentase saldo dari dompet.",
            "status_tone": "neutral",
        }
    adapt = to_money_number(proj.adaptive_daily_safe_limit)
    burn = to_money_number(proj.burn_rate_daily)
    proj_bal = to_money_number(proj.projected_end_balance)
    return {
        "adaptive_daily_limit": adapt,
        "adaptive_daily_limit_formatted": format_rupiah(adapt),
        "burn_rate_daily": burn,
        "burn_rate_daily_formatted": f"{format_rupiah(burn)}/hari",
        "burn_rate_pct_of_daily_budget": round(float(proj.burn_rate_pct_of_base), 1),
        "days_remaining_including_today": int(proj.remaining_days),
        "estimated_depletion_date": proj.estimated_depletion_date.isoformat() if proj.estimated_depletion_date else None,
        "estimated_depletion_label": (
            format_indonesian_date(proj.estimated_depletion_date) if proj.estimated_depletion_date else None
        ),
        "projected_end_balance": proj_bal,
        "projected_end_balance_formatted": format_signed_rupiah(proj_bal),
        "headline": sanitize_copy(proj.headline),
        "detail_text": sanitize_copy(proj.detail),
        "status_tone": proj.outcome_tone,
    }


def serialize_reimbursement(item: ReimbursementEntry) -> dict[str, Any]:
    tot = to_money_number(item.total_amount)
    pers = to_money_number(item.personal_share)
    reimb = to_money_number(item.reimbursable_amount)
    return {
        "id": item.id,
        "direction": item.direction,
        "direction_label": REIMBURSEMENT_DIRECTION_LABELS.get(item.direction, item.direction),
        "transaction_date": item.transaction_date.isoformat(),
        "date_label": format_indonesian_date(item.transaction_date),
        "counterparty": sanitize_copy(item.counterparty),
        "description": sanitize_copy(item.description or ""),
        "category_id": item.category_id,
        "category_name": sanitize_copy(item.category_name or "Tanpa Kategori"),
        "total_amount": tot,
        "total_amount_formatted": format_rupiah(tot),
        "personal_share": pers,
        "personal_share_formatted": format_rupiah(pers),
        "reimbursable_amount": reimb,
        "reimbursable_amount_formatted": format_rupiah(reimb),
        "split_count": int(item.split_count),
        "account_id": item.account_id,
        "account_name": sanitize_copy(item.account_name or "Tanpa Akun"),
        "linked_transaction_id": item.linked_transaction_id,
        "status": item.status,
        "status_label": "Lunas" if item.status == "settled" else "Belum Lunas",
        "settlement_account_id": item.settlement_account_id,
        "settlement_account_name": sanitize_copy(item.settlement_account_name or ""),
        "settlement_date": item.settlement_date.isoformat() if item.settlement_date else None,
        "settlement_date_label": format_indonesian_date(item.settlement_date) if item.settlement_date else "",
        "settled_at": _iso_dt(item.settled_at),
    }


def serialize_wealth_asset(item: WealthAsset) -> dict[str, Any]:
    curr = to_money_number(item.current_value)
    acq = to_money_number(item.acquisition_value)
    gain = to_money_number(to_money_decimal(curr) - to_money_decimal(acq)) if acq > 0 else 0
    return {
        "id": item.id,
        "asset_group": item.asset_group,
        "asset_group_label": ASSET_GROUP_LABELS.get(item.asset_group, item.asset_group),
        "category": sanitize_copy(item.category),
        "name": sanitize_copy(item.name),
        "current_value": curr,
        "current_value_formatted": format_rupiah(curr),
        "acquisition_value": acq,
        "acquisition_value_formatted": format_rupiah(acq),
        "unrealized_gain": gain,
        "unrealized_gain_formatted": format_signed_rupiah(gain),
        "updated_date": item.updated_date.isoformat() if item.updated_date else "",
        "updated_date_label": format_indonesian_date(item.updated_date) if item.updated_date else "-",
        "notes": sanitize_copy(item.notes or ""),
    }


def serialize_wealth_liability(item: WealthLiability) -> dict[str, Any]:
    rem = to_money_number(item.remaining_amount)
    inst = to_money_number(item.monthly_installment)
    return {
        "id": item.id,
        "liability_group": item.liability_group,
        "liability_group_label": LIABILITY_GROUP_LABELS.get(item.liability_group, item.liability_group),
        "category": sanitize_copy(item.category),
        "name": sanitize_copy(item.name),
        "remaining_amount": rem,
        "remaining_amount_formatted": format_rupiah(rem),
        "monthly_installment": inst,
        "monthly_installment_formatted": format_rupiah(inst),
        "due_date": item.due_date.isoformat() if item.due_date else None,
        "due_date_label": format_indonesian_date(item.due_date) if item.due_date else "",
        "notes": sanitize_copy(item.notes or ""),
    }


def serialize_net_worth_snapshot(item: NetWorthSnapshot) -> dict[str, Any]:
    cash = to_money_number(item.cash_assets)
    inv = to_money_number(item.investment_assets)
    fix = to_money_number(item.fixed_assets)
    tot_a = to_money_number(item.total_assets)
    st = to_money_number(item.short_term_liabilities)
    lt = to_money_number(item.long_term_liabilities)
    tot_l = to_money_number(item.total_liabilities)
    nw = to_money_number(item.net_worth)
    return {
        "id": item.id,
        "year": int(item.year),
        "month": int(item.month),
        "label": format_month_year(item.year, item.month),
        "snapshot_date": item.snapshot_date.isoformat(),
        "snapshot_date_label": format_indonesian_date(item.snapshot_date),
        "cash_assets": cash,
        "cash_assets_formatted": format_rupiah(cash),
        "investment_assets": inv,
        "investment_assets_formatted": format_rupiah(inv),
        "fixed_assets": fix,
        "fixed_assets_formatted": format_rupiah(fix),
        "total_assets": tot_a,
        "total_assets_formatted": format_rupiah(tot_a),
        "short_term_liabilities": st,
        "short_term_liabilities_formatted": format_rupiah(st),
        "long_term_liabilities": lt,
        "long_term_liabilities_formatted": format_rupiah(lt),
        "total_liabilities": tot_l,
        "total_liabilities_formatted": format_rupiah(tot_l),
        "net_worth": nw,
        "net_worth_formatted": format_rupiah(nw),
        "notes": sanitize_copy(item.notes or ""),
    }


def serialize_financial_goal(item: FinancialGoal) -> dict[str, Any]:
    target = to_money_number(item.target_amount)
    curr = to_money_number(item.current_amount)
    monthly = to_money_number(item.monthly_contribution)
    remaining = to_money_number(max(to_money_decimal(0), to_money_decimal(target) - to_money_decimal(curr)))
    progress_pct = round(min(100.0, (float(curr) / float(target)) * 100.0), 1) if target > 0 else 0.0
    return {
        "id": item.id,
        "name": sanitize_copy(item.name),
        "category": sanitize_copy(item.category),
        "target_amount": target,
        "target_amount_formatted": format_rupiah(target),
        "current_amount": curr,
        "current_amount_formatted": format_rupiah(curr),
        "remaining_amount": remaining,
        "remaining_amount_formatted": format_rupiah(remaining),
        "monthly_contribution": monthly,
        "monthly_contribution_formatted": format_rupiah(monthly),
        "progress_pct": progress_pct,
        "is_completed": to_money_decimal(curr) >= to_money_decimal(target),
        "target_date": item.target_date.isoformat() if item.target_date else None,
        "target_date_label": format_indonesian_date(item.target_date) if item.target_date else "",
        "notes": sanitize_copy(item.notes or ""),
    }


def serialize_financial_ratio(r: FinancialRatioResult) -> dict[str, Any]:
    return {
        "key": r.key,
        "title": sanitize_copy(r.label),
        "value_display": sanitize_copy(r.formatted_value),
        "raw_value": r.raw_value,
        "target_label": sanitize_copy(r.target_label),
        "status": _tone_to_checkup_status(r.status_tone),
        "status_label": sanitize_copy(r.status_label),
        "score": int(r.score or 0),
        "explanation": sanitize_copy(r.summary),
        "advice": sanitize_copy(r.tip),
    }


def serialize_financial_checkup(
    report: FinancialCheckupReport,
    *,
    assumptions: dict[str, MoneyAmount | None] | None = None,
) -> dict[str, Any]:
    asm = assumptions or {}
    overall_status = _tone_to_checkup_status(report.overall_status_tone)
    if report.overall_status_tone == "green":
        summary_text = (
            f"Kondisi keuanganmu tergolong Sehat dengan skor {report.overall_score}/100. "
            "Pertahankan ritme menabung, dana darurat, dan porsi biaya hidup ini."
        )
    elif report.overall_status_tone == "yellow":
        summary_text = (
            f"Skor kesehatan keuanganmu {report.overall_score}/100 (Waspada). "
            "Ada beberapa rasio yang bisa diperkuat lewat panel cek di bawah."
        )
    elif report.overall_status_tone == "red":
        summary_text = (
            f"Skor kesehatan keuanganmu {report.overall_score}/100 (Perlu Perbaikan). "
            "Fokus benahi rasio bertanda merah terlebih dulu atau cek asumsi bulanan."
        )
    else:
        summary_text = "Catat pemasukan, pengeluaran, atau isi panel asumsi di bawah untuk mulai menilai 6 rasio keuanganmu."

    inc = to_money_number(report.monthly_income)
    exp = to_money_number(report.monthly_living_expense)
    debt = to_money_number(report.monthly_debt_payment)
    sav = to_money_number(report.monthly_saving_investment)
    ncf = to_money_number(report.net_cash_flow)
    ef = to_money_number(report.emergency_fund_balance)

    return {
        "overall_score": int(report.overall_score),
        "overall_status": overall_status,
        "overall_label": sanitize_copy(report.overall_status_label),
        "summary_text": sanitize_copy(summary_text),
        "monthly_income": inc,
        "monthly_income_formatted": format_rupiah(inc),
        "monthly_expense": exp,
        "monthly_expense_formatted": format_rupiah(exp),
        "monthly_debt_payment": debt,
        "monthly_debt_payment_formatted": format_rupiah(debt),
        "monthly_saving_investment": sav,
        "monthly_saving_investment_formatted": format_rupiah(sav),
        "net_cash_flow": ncf,
        "net_cash_flow_formatted": format_signed_rupiah(ncf),
        "emergency_fund_amount": ef,
        "emergency_fund_formatted": format_rupiah(ef),
        "using_emergency_override": asm.get("emergency_fund_override") is not None,
        "using_income_override": asm.get("monthly_income_override") is not None,
        "using_saving_override": asm.get("monthly_saving_override") is not None,
        "using_expense_override": asm.get("monthly_expense_override") is not None,
        "ratios": [serialize_financial_ratio(r) for r in report.ratios],
    }


def build_meta_payload(service: BudgetControlService, *, as_of_date: date | None = None) -> dict[str, Any]:
    """Menyusun metadata shell global untuk header, pemilih periode, dan form dropdown."""
    today = as_of_date or date.today()
    periods = service.list_budget_periods()
    def_y, def_m = resolve_default_active_period(periods, today)
    period_options = build_period_options(periods, today)
    by_ym = {(p.year, p.month): p for p in periods}

    serialized_periods = []
    for y, m in period_options:
        p = by_ym.get((y, m))
        serialized_periods.append(
            {
                "year": y,
                "month": m,
                "value": f"{y}-{m:02d}",
                "label": format_period_option((y, m), periods, today),
                "month_label": format_month_year(y, m),
                "exists": p is not None,
                "period_closed": bool(p.period_closed) if p is not None else False,
            }
        )

    categories_active = service.list_categories(active_only=True)
    accounts_active = service.list_accounts(active_only=True)
    open_reimbursements = service.list_reimbursements(status="open")
    storage = get_storage_info(service)

    return sanitize_payload(
        {
            "app_name": APP_NAME,
            "version": APP_VERSION,
            "today": today.isoformat(),
            "today_label": format_indonesian_date(today, include_weekday=True),
            "default_period": {
                "year": def_y,
                "month": def_m,
                "value": f"{def_y}-{def_m:02d}",
                "label": format_month_year(def_y, def_m),
            },
            "periods": serialized_periods,
            "categories": [serialize_category(c) for c in categories_active],
            "accounts": [serialize_account(a) for a in accounts_active],
            "account_types": [
                {"value": k, "label": v} for k, v in ACCOUNT_TYPE_LABELS.items()
            ],
            "income_sources": list(DEFAULT_INCOME_SOURCES),
            "quick_samples": list(QUICK_INPUT_SAMPLES),
            "open_reimbursements_count": len(open_reimbursements),
            "pin_enabled": bool(get_app_pin()),
            "receipt_scanner": get_receipt_scanner_info(),
            "asset_categories": {
                "investment": list(DEFAULT_INVESTMENT_CATEGORIES),
                "fixed": list(DEFAULT_FIXED_ASSET_CATEGORIES),
            },
            "liability_categories": list(DEFAULT_LIABILITY_CATEGORIES),
            "goal_categories": list(DEFAULT_GOAL_CATEGORIES),
            "reimbursement_directions": [
                {"value": k, "label": v} for k, v in REIMBURSEMENT_DIRECTION_LABELS.items()
            ],
            "storage": storage,
        }
    )
