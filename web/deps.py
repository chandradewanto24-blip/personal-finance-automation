"""Dependency, helper serialisasi, sanitasi bahasa, dan pengaman konkurensi FastAPI."""

from __future__ import annotations

import functools
import inspect
import re
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.routing import APIRoute

from config.settings import (
    ACCOUNT_TYPE_LABELS,
    APP_NAME,
    APP_VERSION,
    ASSET_GROUP_LABELS,
    DEFAULT_FIXED_ASSET_CATEGORIES,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_GOAL_CATEGORIES,
    DEFAULT_INCOME_SOURCES,
    DEFAULT_INVESTMENT_CATEGORIES,
    DEFAULT_LIABILITY_CATEGORIES,
    DEFAULT_LIQUID_ASSET_CATEGORIES,
    LIABILITY_GROUP_LABELS,
    LOCKED_POCKET_TYPE_LABELS,
    REIMBURSEMENT_DIRECTION_LABELS,
    get_app_pin,
    get_database_backend,
    get_database_path,
    get_gemini_model,
    is_production_env,
    is_receipt_scanner_configured,
    is_safe_dummy_db_path,
)
from database.bootstrap import ensure_clean_database_ready
from database.connection import SQLITE_WRITE_LOCK
from models.domain import (
    Account,
    AccountAutomationLog,
    AccountTransfer,
    BalanceReconciliation,
    BudgetPeriod,
    Category,
    CategoryKeyword,
    FinancialCheckupReport,
    FinancialGoal,
    FinancialGoalContribution,
    FinancialRatioResult,
    IncomeEntry,
    KpiMetric,
    LedgerSummary,
    LockedPocket,
    NetWorthSnapshot,
    ProjectionInsights,
    RecurringOccurrence,
    RecurringTransaction,
    ReimbursementEntry,
    ReimbursementPayment,
    SplitBill,
    Transaction,
    WealthAsset,
    WealthAssetMovement,
    WealthCustomCategory,
    WealthLiability,
    WealthLiabilityPayment,
)
from models.validators import ValidationError, validate_rupiah_amount
from services.account_automation import estimate_daily_interest_summary
from services.budget_service import BudgetControlService
from services.receipt_scanner import MAX_IMAGE_BYTES, format_split_bill_share_text
from utils.date_utils import (
    get_month_date_range,
    get_today_wib,
    resolve_active_days_count,
    resolve_period_date_range,
)
from utils.formatting import (
    MoneyAmount,
    format_indonesian_date,
    format_month_year,
    format_period_range_full,
    format_period_range_short,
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

# Mengamankan operasi tulis SQLite lintas endpoint web dan sinkronisasi Google Sheets.
# Hirarki lock ketat: SHEETS_SYNC_LOCK -> SQLITE_WRITE_LOCK (SANDBOX_LOCK) -> _QUEUE_LOCK.
SANDBOX_LOCK = SQLITE_WRITE_LOCK

_READ_ONLY_MUTATING_PATHS: frozenset[str] = frozenset(
    {
        "/api/transactions/parse-screenshot",
        "/api/transactions/csv/preview",
        "/api/quick-input/parse",
        "/api/split-bills/parse-receipt",
        "/api/split-bills/calculate",
    }
)


def wrap_router_write_routes(api_router: APIRouter) -> None:
    """Membungkus seluruh endpoint tulis sinkron /api/* pada APIRouter dengan SANDBOX_LOCK sebelum include_router."""
    for route in api_router.routes:
        if not isinstance(route, APIRoute):
            continue
        path = route.path
        if not path.startswith("/api/"):
            continue
        if path.startswith(("/api/auth/", "/api/sync/")):
            continue
        if path in _READ_ONLY_MUTATING_PATHS:
            continue
        if not (route.methods & {"POST", "PUT", "PATCH", "DELETE"}):
            continue
        orig_endpoint = route.endpoint
        if (
            not callable(orig_endpoint)
            or inspect.iscoroutinefunction(orig_endpoint)
            or getattr(orig_endpoint, "_pfa_write_locked", False)
        ):
            continue

        @functools.wraps(orig_endpoint)
        def _locked_endpoint(*args: Any, __orig: Any = orig_endpoint, **kwargs: Any) -> Any:
            with SANDBOX_LOCK:
                return __orig(*args, **kwargs)

        _locked_endpoint._pfa_write_locked = True  # type: ignore[attr-defined]
        route.endpoint = _locked_endpoint
        route.dependant.call = _locked_endpoint


MAX_IMAGE_UPLOAD_BYTES = MAX_IMAGE_BYTES  # 10 MB
MAX_CSV_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
_UPLOAD_CHUNK_BYTES = 64 * 1024


def _format_upload_limit_mb(max_bytes: int) -> str:
    mb = max_bytes / (1024 * 1024)
    if mb.is_integer():
        return f"{int(mb)} MB"
    return f"{mb:.1f} MB"


async def read_upload_file_limited(
    upload: UploadFile,
    *,
    max_bytes: int,
    label: str = "file",
    chunk_size: int = _UPLOAD_CHUNK_BYTES,
) -> bytes:
    """Membaca UploadFile secara bertahap dan langsung menolak HTTP 413 bila melewati batas."""
    limit_label = _format_upload_limit_mb(max_bytes)
    chunks: list[bytes] = []
    total_read = 0
    try:
        if upload.size is not None and upload.size > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"Ukuran {label} terlalu besar (maksimal {limit_label}).",
            )
        while True:
            chunk = await upload.read(chunk_size)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"Ukuran {label} terlalu besar (maksimal {limit_label}).",
                )
            chunks.append(chunk)
    finally:
        await upload.close()
    return b"".join(chunks)

QUICK_INPUT_SAMPLES: tuple[dict[str, str], ...] = ()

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
    if is_production_env():
        tokens = {part.strip().lower() for part in (reason or "").split(",") if part.strip()}
        if tokens & {"reset_zero", "load_demo"}:
            return None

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
    can_reset = (not is_production_env()) and is_safe_dummy_db_path(db_path)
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


def get_receipt_scanner_info(service: BudgetControlService | None = None) -> dict[str, Any]:
    """Status konfigurasi fitur Scan Struk / Screenshot Gemini Vision."""
    configured = is_receipt_scanner_configured()
    override = service.get_ai_model_override() if service is not None else ""
    model = get_gemini_model(override or None)
    return {
        "configured": configured,
        "model": model,
        "active_model": model,
        "model_override": override,
        "default_model": DEFAULT_GEMINI_MODEL,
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
    """Menentukan (year, month, reference_date) aktif dari query atau default periode berbasis WIB."""
    ref_date = parse_iso_date(as_of_date, fallback=get_today_wib(), field_name="Tanggal acuan")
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
    eff = getattr(period, "effective_start_date", None)
    eff_end = getattr(period, "effective_end_date", None)
    p_start, p_end = resolve_period_date_range(period.year, period.month, eff, eff_end)
    m_start, m_end = get_month_date_range(period.year, period.month)
    active_days = resolve_active_days_count(period.year, period.month, eff, eff_end)
    is_cross = p_start < m_start or p_end > m_end
    return {
        "id": period.id,
        "year": period.year,
        "month": period.month,
        "label": format_period_range_short(p_start, p_end),
        "range_label": format_period_range_full(p_start, p_end),
        "month_label": format_month_year(period.year, period.month),
        "start_date": p_start.isoformat(),
        "end_date": p_end.isoformat(),
        "active_days": active_days,
        "is_cross_month": is_cross,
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
        "effective_start_date": eff.isoformat() if eff else None,
        "effective_start_date_label": format_indonesian_date(eff) if eff else "",
        "effective_end_date": eff_end.isoformat() if eff_end else None,
        "effective_end_date_label": format_indonesian_date(eff_end) if eff_end else "",
        "period_closed": bool(period.period_closed),
        "closed_at": _iso_dt(period.closed_at),
        "reward_disbursed_at": _iso_dt(period.reward_disbursed_at),
    }


def serialize_category(cat: Category) -> dict[str, Any]:
    scope = "special" if getattr(cat, "budget_scope", "daily") == "special" else "daily"
    return {
        "id": cat.id,
        "name": cat.name,
        "transaction_type": cat.transaction_type,
        "is_active": bool(cat.is_active),
        "budget_scope": scope,
        "budget_scope_label": "Budget Khusus" if scope == "special" else "Harian",
    }


def serialize_category_keyword(kw: CategoryKeyword) -> dict[str, Any]:
    return {
        "id": kw.id,
        "keyword": kw.keyword,
        "category_id": kw.category_id,
        "category_name": sanitize_copy(kw.category_name or ""),
        "created_at": _iso_dt(kw.created_at),
        "updated_at": _iso_dt(kw.updated_at),
    }


def serialize_locked_pocket(pocket: LockedPocket) -> dict[str, Any]:
    alloc = to_money_number(pocket.allocated_amount)
    spent = to_money_number(pocket.spent_amount)
    rem = to_money_number(pocket.remaining_amount)
    return {
        "id": pocket.id,
        "name": sanitize_copy(pocket.name),
        "pocket_type": pocket.pocket_type,
        "pocket_type_label": LOCKED_POCKET_TYPE_LABELS.get(pocket.pocket_type, pocket.pocket_type),
        "allocated_amount": alloc,
        "allocated_amount_formatted": format_rupiah(alloc),
        "spent_amount": spent,
        "spent_amount_formatted": format_rupiah(spent),
        "remaining_amount": rem,
        "remaining_amount_formatted": format_rupiah(rem),
        "account_id": pocket.account_id,
        "account_name": sanitize_copy(pocket.account_name or ""),
        "notes": sanitize_copy(pocket.notes or ""),
        "is_active": bool(pocket.is_active),
    }


def serialize_account(acc: Account) -> dict[str, Any]:
    init_bal = to_money_number(acc.initial_balance)
    curr_bal = to_money_number(acc.current_balance)
    admin_fee_val = to_money_number(acc.monthly_admin_fee)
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
        "interest_enabled": bool(acc.interest_enabled),
        "interest_rate_pa": float(acc.interest_rate_pa or 0),
        "interest_frequency": acc.interest_frequency or "daily",
        "interest_day": int(acc.interest_day or 1),
        "interest_day_count": int(acc.interest_day_count or 365),
        "interest_rounding": acc.interest_rounding or "floor_rupiah",
        "interest_start_date": acc.interest_start_date.isoformat() if acc.interest_start_date else None,
        "interest_tax_mode": acc.interest_tax_mode or "auto_id_7_5m",
        "interest_tax_rate": float(acc.interest_tax_rate or 0),
        "admin_fee_enabled": bool(acc.admin_fee_enabled),
        "monthly_admin_fee": admin_fee_val,
        "monthly_admin_fee_formatted": format_rupiah(admin_fee_val),
        "admin_fee_day": int(acc.admin_fee_day or 1),
        "admin_fee_affects_budget": bool(acc.admin_fee_affects_budget),
        "interest_summary": estimate_daily_interest_summary(acc),
    }


def serialize_automation_log(log: AccountAutomationLog) -> dict[str, Any]:
    gross = to_money_number(log.gross_amount)
    tax = to_money_number(log.tax_amount)
    net = to_money_number(log.net_amount)
    base_b = to_money_number(log.base_balance)
    return {
        "id": log.id,
        "account_id": log.account_id,
        "account_name": sanitize_copy(log.account_name or f"Akun #{log.account_id}"),
        "rule_type": log.rule_type,
        "rule_type_label": "Bunga Otomatis" if log.rule_type == "interest" else "Biaya Admin Bulanan",
        "effective_date": log.effective_date.isoformat(),
        "date_label": format_indonesian_date(log.effective_date),
        "status": log.status,
        "base_balance": base_b,
        "base_balance_formatted": format_rupiah(base_b),
        "gross_amount": gross,
        "gross_amount_formatted": format_rupiah(gross),
        "tax_amount": tax,
        "tax_amount_formatted": format_rupiah(tax),
        "net_amount": net,
        "net_amount_formatted": format_signed_rupiah(net),
        "affects_budget": bool(log.affects_budget),
        "linked_transaction_id": log.linked_transaction_id,
        "notes": sanitize_copy(log.notes or ""),
    }


def serialize_recurring_template(tpl: RecurringTransaction) -> dict[str, Any]:
    amt = to_money_number(tpl.amount)
    type_labels = {
        "pengeluaran": "Pengeluaran",
        "pemasukan": "Pemasukan",
        "pos_terkunci": "Non-Harian",
    }
    return {
        "id": tpl.id,
        "name": sanitize_copy(tpl.name),
        "tx_type": tpl.tx_type,
        "tx_type_label": type_labels.get(tpl.tx_type, tpl.tx_type),
        "amount": amt,
        "amount_formatted": format_rupiah(amt),
        "category_id": tpl.category_id,
        "category_name": sanitize_copy(tpl.category_name or ""),
        "account_id": tpl.account_id,
        "account_name": sanitize_copy(tpl.account_name or ""),
        "locked_pocket_id": tpl.locked_pocket_id,
        "locked_pocket_name": sanitize_copy(tpl.locked_pocket_name or ""),
        "due_day": int(tpl.due_day),
        "income_source": sanitize_copy(tpl.income_source or "Lainnya"),
        "notes": sanitize_copy(tpl.notes or ""),
        "is_active": bool(tpl.is_active),
    }


def serialize_recurring_status_item(item: dict[str, Any]) -> dict[str, Any]:
    tpl = item["template"]
    occ: RecurringOccurrence | None = item.get("occurrence")
    status_labels = {
        "pending": "Belum Dicatat",
        "recorded": "Tercatat",
        "skipped": "Dilewati",
    }
    urgency_labels = {
        "overdue": "Terlambat",
        "due_today": "Jatuh Tempo Hari Ini",
        "due_soon": "Segera Jatuh Tempo",
        "normal": "Terjadwal",
    }
    return {
        "template": serialize_recurring_template(tpl),
        "year": int(item["year"]),
        "month": int(item["month"]),
        "due_date": item["due_date"].isoformat(),
        "due_date_label": format_indonesian_date(item["due_date"]),
        "days_until_due": int(item["days_until_due"]),
        "status": item["status"],
        "status_label": status_labels.get(item["status"], item["status"]),
        "urgency": item["urgency"],
        "urgency_label": urgency_labels.get(item["urgency"], "Terjadwal"),
        "is_due_or_soon": bool(item["is_due_or_soon"]),
        "action_date": occ.action_date.isoformat() if occ and occ.action_date else None,
        "linked_transaction_id": occ.linked_transaction_id if occ else None,
        "linked_income_id": occ.linked_income_id if occ else None,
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
            "locked_savings_buffer_total": 0,
            "locked_savings_buffer_total_formatted": format_rupiah(0),
            "locked_obligation_total": 0,
            "locked_obligation_total_formatted": format_rupiah(0),
            "locked_other_total": 0,
            "locked_other_total_formatted": format_rupiah(0),
            "locked_pocket_total": 0,
            "locked_pocket_total_formatted": format_rupiah(0),
            "free_liquid_balance": 0,
            "free_liquid_balance_formatted": format_rupiah(0),
            "active_receivables_total": 0,
            "active_receivables_total_formatted": format_rupiah(0),
            "active_payables_total": 0,
            "active_payables_total_formatted": format_rupiah(0),
            "active_account_count": 0,
            "accounts": [],
        }
    tnw = to_money_number(summary.total_net_worth)
    liq = to_money_number(summary.liquid_balance)
    sav = to_money_number(summary.savings_balance)
    rew = to_money_number(summary.reward_wallet_balance)
    lsav = to_money_number(summary.locked_savings_buffer_total)
    lobl = to_money_number(summary.locked_obligation_total)
    loth = to_money_number(summary.locked_other_total)
    ltot = to_money_number(summary.locked_pocket_total)
    free_liq = to_money_number(summary.free_liquid_balance)
    act_rec = to_money_number(summary.active_receivables_total)
    act_pay = to_money_number(summary.active_payables_total)
    return {
        "total_net_worth": tnw,
        "total_net_worth_formatted": format_rupiah(tnw),
        "liquid_balance": liq,
        "liquid_balance_formatted": format_rupiah(liq),
        "savings_balance": sav,
        "savings_balance_formatted": format_rupiah(sav),
        "reward_wallet_balance": rew,
        "reward_wallet_balance_formatted": format_rupiah(rew),
        "locked_savings_buffer_total": lsav,
        "locked_savings_buffer_total_formatted": format_rupiah(lsav),
        "locked_obligation_total": lobl,
        "locked_obligation_total_formatted": format_rupiah(lobl),
        "locked_other_total": loth,
        "locked_other_total_formatted": format_rupiah(loth),
        "locked_pocket_total": ltot,
        "locked_pocket_total_formatted": format_rupiah(ltot),
        "free_liquid_balance": free_liq,
        "free_liquid_balance_formatted": format_rupiah(free_liq),
        "active_receivables_total": act_rec,
        "active_receivables_total_formatted": format_rupiah(act_rec),
        "active_payables_total": act_pay,
        "active_payables_total_formatted": format_rupiah(act_pay),
        "active_account_count": int(summary.active_account_count),
        "accounts": [serialize_account(a) for a in summary.accounts],
    }


def attach_account_cash_breakdown(
    serialized_accounts: list[dict[str, Any]],
    cash_layers: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Menambahkan rincian `Terkunci RpX | Bebas RpY` pada setiap objek akun terserialisasi."""
    breakdown_map = (cash_layers or {}).get("account_breakdown") or {}
    enriched: list[dict[str, Any]] = []
    for item in serialized_accounts:
        acc_id = item.get("id")
        bal = to_money_number(item.get("current_balance", 0))
        info = breakdown_map.get(acc_id) or {}
        locked_v = to_money_number(info.get("locked_amount", 0))
        free_v = to_money_number(info.get("free_amount", bal - locked_v))
        enriched.append(
            {
                **item,
                "locked_amount": locked_v,
                "locked_amount_formatted": info.get("locked_amount_formatted") or format_rupiah(locked_v),
                "free_amount": free_v,
                "free_amount_formatted": info.get("free_amount_formatted") or (
                    format_signed_rupiah(free_v) if free_v < 0 else format_rupiah(free_v)
                ),
                "linked_pocket_count": int(info.get("linked_pocket_count", 0)),
                "is_free_deficit": bool(info.get("is_deficit", free_v < 0)),
            }
        )
    return enriched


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
        "category_budget_scope": "special" if getattr(tx, "category_budget_scope", "daily") == "special" else "daily",
        "account_id": tx.account_id,
        "account_name": tx.account_name or "Tanpa Akun",
        "locked_pocket_id": getattr(tx, "locked_pocket_id", None),
        "locked_pocket_name": sanitize_copy(getattr(tx, "locked_pocket_name", None) or ""),
        "split_bill_id": getattr(tx, "split_bill_id", None),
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


def serialize_reimbursement_payment(p: ReimbursementPayment) -> dict[str, Any]:
    amt = to_money_number(p.amount)
    is_offset = p.account_id is None
    return {
        "id": p.id,
        "reimbursement_id": p.reimbursement_id,
        "account_id": p.account_id,
        "account_name": "Impas/Kompensasi" if is_offset else sanitize_copy(p.account_name or ""),
        "is_offset": is_offset,
        "payment_date": p.payment_date.isoformat(),
        "date_label": format_indonesian_date(p.payment_date),
        "amount": amt,
        "amount_formatted": format_rupiah(amt),
        "notes": sanitize_copy(p.notes or ""),
    }


def serialize_reimbursement(item: ReimbursementEntry) -> dict[str, Any]:
    tot = to_money_number(item.total_amount)
    pers = to_money_number(item.personal_share)
    reimb = to_money_number(item.reimbursable_amount)
    paid = to_money_number(getattr(item, "paid_amount", 0))
    rem = to_money_number(max(to_money_decimal(0), to_money_decimal(reimb) - to_money_decimal(paid)))
    due_dt = getattr(item, "due_date", None)
    payments = list(getattr(item, "payments", []) or [])
    status_lbl = (
        "Lunas"
        if item.status == "settled"
        else ("Sebagian" if item.status == "partial" else "Belum Lunas")
    )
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
        "paid_amount": paid,
        "paid_amount_formatted": format_rupiah(paid),
        "remaining_amount": rem,
        "remaining_amount_formatted": format_rupiah(rem),
        "split_count": int(item.split_count),
        "account_id": item.account_id,
        "account_name": sanitize_copy(item.account_name or "Tanpa Akun"),
        "linked_transaction_id": item.linked_transaction_id,
        "due_date": due_dt.isoformat() if due_dt else None,
        "due_date_label": format_indonesian_date(due_dt) if due_dt else "",
        "debt_category": sanitize_copy(getattr(item, "debt_category", "") or ""),
        "split_bill_id": getattr(item, "split_bill_id", None),
        "status": item.status,
        "status_label": status_lbl,
        "settlement_account_id": item.settlement_account_id,
        "settlement_account_name": (
            "Impas/Kompensasi"
            if item.status == "settled" and item.settlement_account_id is None
            else sanitize_copy(item.settlement_account_name or "")
        ),
        "settlement_date": item.settlement_date.isoformat() if item.settlement_date else None,
        "settlement_date_label": format_indonesian_date(item.settlement_date) if item.settlement_date else "",
        "settled_at": _iso_dt(item.settled_at),
        "payments": [serialize_reimbursement_payment(p) for p in payments],
    }


def serialize_person_profile(profile: Any) -> dict[str, Any]:
    return {
        "id": profile.id,
        "canonical_name": sanitize_copy(profile.canonical_name),
        "person_key": profile.normalized_key,
        "aliases": [sanitize_copy(a) for a in profile.aliases],
        "notes": sanitize_copy(profile.notes or ""),
    }


def serialize_person_ledger_group(group: dict[str, Any]) -> dict[str, Any]:
    """Serialisasi grup saldo bersih per orang untuk JSON (item diurutkan kronologis)."""
    items = sorted(
        group["items"],
        key=lambda r: (r.transaction_date, r.id or 0),
    )
    latest = group.get("latest_activity_date")
    out: dict[str, Any] = {
        k: v
        for k, v in group.items()
        if k not in ("items", "latest_activity_date", "display_name", "aliases", "raw_variants", "notes")
    }
    out["display_name"] = sanitize_copy(group["display_name"])
    out["aliases"] = [sanitize_copy(a) for a in group.get("aliases", [])]
    out["raw_variants"] = [sanitize_copy(a) for a in group.get("raw_variants", [])]
    out["notes"] = sanitize_copy(group.get("notes") or "")
    out["latest_activity_date"] = latest.isoformat() if hasattr(latest, "isoformat") else latest
    out["items"] = [serialize_reimbursement(r) for r in items]
    return out


def serialize_split_bill(sb: SplitBill) -> dict[str, Any]:
    sub = to_money_number(sb.subtotal)
    tax = to_money_number(sb.tax_amount)
    srv = to_money_number(sb.service_amount)
    fee = to_money_number(sb.fee_amount)
    disc = to_money_number(sb.discount_amount)
    gt = to_money_number(sb.grand_total)
    pers = to_money_number(sb.personal_share)
    share_payload = {
        "merchant": sb.merchant,
        "transaction_date": sb.transaction_date.isoformat(),
        "payer_type": sb.payer_type,
        "payer_name": sb.payer_name,
        "account_name": sb.account_name or "",
        "destination_account_info": sb.destination_account_info or "",
        "subtotal": sub,
        "tax_amount": tax,
        "service_amount": srv,
        "fee_amount": fee,
        "discount_amount": disc,
        "grand_total": gt,
        "shares": sb.shares,
        "notes": sb.notes or "",
    }
    return {
        "id": sb.id,
        "transaction_date": sb.transaction_date.isoformat(),
        "date_label": format_indonesian_date(sb.transaction_date),
        "merchant": sanitize_copy(sb.merchant),
        "category_id": sb.category_id,
        "category_name": sanitize_copy(sb.category_name or "Tanpa Kategori"),
        "payer_type": sb.payer_type,
        "payer_name": sanitize_copy(sb.payer_name),
        "account_id": sb.account_id,
        "account_name": sanitize_copy(sb.account_name or ""),
        "subtotal": sub,
        "subtotal_formatted": format_rupiah(sub),
        "tax_amount": tax,
        "tax_amount_formatted": format_rupiah(tax),
        "service_amount": srv,
        "service_amount_formatted": format_rupiah(srv),
        "fee_amount": fee,
        "fee_amount_formatted": format_rupiah(fee),
        "discount_amount": disc,
        "discount_amount_formatted": format_rupiah(disc),
        "grand_total": gt,
        "grand_total_formatted": format_rupiah(gt),
        "personal_share": pers,
        "personal_share_formatted": format_rupiah(pers),
        "distribution_mode": sb.distribution_mode,
        "participants": list(sb.participants),
        "shares": list(sb.shares),
        "items": [
            {
                "id": it.id,
                "item_name": sanitize_copy(it.item_name),
                "qty": float(it.qty),
                "unit_price": to_money_number(it.unit_price),
                "unit_price_formatted": format_rupiah(it.unit_price),
                "subtotal": to_money_number(it.subtotal),
                "subtotal_formatted": format_rupiah(it.subtotal),
                "assignments": list(it.assignments),
            }
            for it in sb.items
        ],
        "linked_transaction_id": sb.linked_transaction_id,
        "destination_account_info": sanitize_copy(sb.destination_account_info or ""),
        "notes": sanitize_copy(sb.notes or ""),
        "share_text": format_split_bill_share_text(share_payload),
    }


def serialize_wealth_custom_category(cat: WealthCustomCategory) -> dict[str, Any]:
    parent_label = (
        ASSET_GROUP_LABELS.get(cat.parent_group)
        or LIABILITY_GROUP_LABELS.get(cat.parent_group)
        or "Target Finansial"
    )
    return {
        "id": cat.id,
        "entity_type": cat.entity_type,
        "name": sanitize_copy(cat.name),
        "parent_group": cat.parent_group,
        "parent_group_label": parent_label,
        "is_active": bool(cat.is_active),
    }


def serialize_wealth_asset_movement(mv: WealthAssetMovement) -> dict[str, Any]:
    amt = to_money_number(mv.amount)
    prev_v = to_money_number(mv.previous_value)
    new_v = to_money_number(mv.new_value)
    delta = to_money_number(mv.delta_value)
    type_labels = {
        "topup": "Top Up",
        "withdraw": "Tarik Dana",
        "revalue": "Update Nilai Pasar",
    }
    return {
        "id": mv.id,
        "asset_id": mv.asset_id,
        "movement_type": mv.movement_type,
        "movement_type_label": type_labels.get(mv.movement_type, mv.movement_type),
        "amount": amt,
        "amount_formatted": format_rupiah(amt),
        "previous_value": prev_v,
        "previous_value_formatted": format_rupiah(prev_v),
        "new_value": new_v,
        "new_value_formatted": format_rupiah(new_v),
        "delta_value": delta,
        "delta_value_formatted": format_signed_rupiah(delta),
        "account_id": mv.account_id,
        "account_name": sanitize_copy(mv.account_name or ""),
        "movement_date": mv.movement_date.isoformat() if mv.movement_date else "",
        "date_label": format_indonesian_date(mv.movement_date) if mv.movement_date else "",
        "notes": sanitize_copy(mv.notes or ""),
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


def serialize_wealth_liability_payment(p: WealthLiabilityPayment) -> dict[str, Any]:
    amt = to_money_number(p.amount)
    return {
        "id": p.id,
        "liability_id": p.liability_id,
        "liability_name": sanitize_copy(p.liability_name or ""),
        "amount": amt,
        "amount_formatted": format_rupiah(amt),
        "account_id": p.account_id,
        "account_name": sanitize_copy(p.account_name or ""),
        "payment_date": p.payment_date.isoformat() if p.payment_date else "",
        "date_label": format_indonesian_date(p.payment_date) if p.payment_date else "",
        "notes": sanitize_copy(p.notes or ""),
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
        "linked_account_id": getattr(item, "linked_account_id", None),
        "linked_pocket_id": getattr(item, "linked_pocket_id", None),
        "linked_asset_id": getattr(item, "linked_asset_id", None),
    }


def serialize_goal_contribution(c: FinancialGoalContribution) -> dict[str, Any]:
    amt = to_money_number(c.amount)
    return {
        "id": c.id,
        "goal_id": c.goal_id,
        "amount": amt,
        "amount_formatted": format_rupiah(amt),
        "account_id": c.account_id,
        "account_name": sanitize_copy(c.account_name or ""),
        "contribution_date": c.contribution_date.isoformat() if c.contribution_date else "",
        "date_label": format_indonesian_date(c.contribution_date) if c.contribution_date else "",
        "notes": sanitize_copy(c.notes or ""),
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
    today = as_of_date or get_today_wib()
    periods = service.list_budget_periods()
    def_y, def_m = resolve_default_active_period(periods, today)
    period_options = build_period_options(periods, today)
    by_ym = {(p.year, p.month): p for p in periods}

    serialized_periods = []
    for y, m in period_options:
        p = by_ym.get((y, m))
        eff_s = getattr(p, "effective_start_date", None) if p is not None else None
        eff_e = getattr(p, "effective_end_date", None) if p is not None else None
        p_start, p_end = resolve_period_date_range(y, m, eff_s, eff_e)
        m_start, m_end = get_month_date_range(y, m)
        is_cross = p_start < m_start or p_end > m_end
        serialized_periods.append(
            {
                "year": y,
                "month": m,
                "value": f"{y}-{m:02d}",
                "label": format_period_option((y, m), periods, today),
                "month_label": format_month_year(y, m),
                "range_label": format_period_range_full(p_start, p_end),
                "start_date": p_start.isoformat(),
                "end_date": p_end.isoformat(),
                "active_days": resolve_active_days_count(y, m, eff_s, eff_e),
                "is_cross_month": is_cross,
                "monthly_budget": to_money_number(p.monthly_budget) if p is not None else 0,
                "exists": p is not None,
                "period_closed": bool(p.period_closed) if p is not None else False,
            }
        )

    def_p = by_ym.get((def_y, def_m))
    def_s, def_e = resolve_period_date_range(
        def_y,
        def_m,
        getattr(def_p, "effective_start_date", None) if def_p is not None else None,
        getattr(def_p, "effective_end_date", None) if def_p is not None else None,
    )
    def_ms, def_me = get_month_date_range(def_y, def_m)

    categories_active = service.list_categories(active_only=True)
    accounts_active = service.list_accounts(active_only=True)
    locked_pockets_active = service.list_locked_pockets(active_only=True)
    all_reimbursements = service.list_reimbursements()
    person_ledger = service.get_person_ledger(reimbursements=all_reimbursements)
    person_summary = person_ledger["summary"]
    wealth_custom_cats = service.list_wealth_custom_categories()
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
                "label": format_period_range_short(def_s, def_e),
                "range_label": format_period_range_full(def_s, def_e),
                "start_date": def_s.isoformat(),
                "end_date": def_e.isoformat(),
                "active_days": resolve_active_days_count(
                    def_y,
                    def_m,
                    getattr(def_p, "effective_start_date", None) if def_p is not None else None,
                    getattr(def_p, "effective_end_date", None) if def_p is not None else None,
                ),
                "is_cross_month": def_s < def_ms or def_e > def_me,
            },
            "periods": serialized_periods,
            "categories": [serialize_category(c) for c in categories_active],
            "category_keywords": [
                serialize_category_keyword(k) for k in service.list_category_keywords()
            ],
            "accounts": [serialize_account(a) for a in accounts_active],
            "locked_pockets": [serialize_locked_pocket(p) for p in locked_pockets_active],
            "locked_pocket_types": [
                {"value": k, "label": v} for k, v in LOCKED_POCKET_TYPE_LABELS.items()
            ],
            "account_types": [
                {"value": k, "label": v} for k, v in ACCOUNT_TYPE_LABELS.items()
            ],
            "income_sources": list(DEFAULT_INCOME_SOURCES),
            "quick_samples": [],
            "open_reimbursements_count": int(person_summary["net_active_person_count"]),
            "active_people_count": int(person_summary["active_person_count"]),
            "even_people_count": int(person_summary["even_person_count"]),
            "recurring_reminders_count": int(
                service.get_recurring_status(today.year, today.month, as_of_date=today).get("pending_count", 0)
            ),
            "known_people": [
                {
                    "person_key": p["person_key"],
                    "display_name": sanitize_copy(p["display_name"]),
                    "aliases": [sanitize_copy(a) for a in p["aliases"]],
                }
                for p in service.list_known_people()
            ],
            "pin_enabled": bool(get_app_pin()),
            "receipt_scanner": get_receipt_scanner_info(service),
            "asset_categories": {
                "liquid": list(DEFAULT_LIQUID_ASSET_CATEGORIES),
                "investment": list(DEFAULT_INVESTMENT_CATEGORIES),
                "fixed": list(DEFAULT_FIXED_ASSET_CATEGORIES),
            },
            "liability_categories": list(DEFAULT_LIABILITY_CATEGORIES),
            "goal_categories": list(DEFAULT_GOAL_CATEGORIES),
            "wealth_custom_categories": [
                serialize_wealth_custom_category(c) for c in wealth_custom_cats
            ],
            "reimbursement_directions": [
                {"value": k, "label": v} for k, v in REIMBURSEMENT_DIRECTION_LABELS.items()
            ],
            "storage": storage,
        }
    )
