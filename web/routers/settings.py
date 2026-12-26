"""Router REST API untuk Pengaturan, Target Budget, Kategori, Reset ke 0, Data Contoh, dan Ekspor Excel."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from config.settings import (
    DEFAULT_BUDGET_CONFIG,
    REWARD_POLICY,
    get_database_backend,
    get_database_path,
    is_production_env,
    is_safe_dummy_db_path,
)
from database.bootstrap import load_demo_sandbox, reset_to_clean_zero
from services.budget_service import BudgetControlService
from services.google_sheets_sync import flush_pending_sheets_sync, get_sync_status_payload
from utils.formatting import format_month_year, parse_nominal_decimal, to_money_number
from web.deps import (
    SANDBOX_LOCK,
    build_meta_payload,
    get_receipt_scanner_info,
    get_service,
    get_storage_info,
    parse_iso_date,
    parse_rupiah_input,
    resolve_period_and_date,
    sanitize_copy,
    sanitize_payload,
    serialize_category,
    serialize_category_keyword,
    serialize_period,
    trigger_sheets_sync_after_write,
)
from services.budget_service import _KEEP_EXISTING
from web.excel_export import build_excel_workbook_bytes
from web.schemas import (
    AiConfigSaveRequest,
    BudgetPeriodSaveRequest,
    CategoryCreateRequest,
    CategoryKeywordSaveRequest,
    CategoryUpdateRequest,
    LoadDemoRequest,
    SystemDefaultsSaveRequest,
)

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _safe_money_setting(raw: str | None, fallback: int | float) -> int | float:
    if raw is None or not str(raw).strip():
        return to_money_number(fallback)
    try:
        return to_money_number(
            parse_nominal_decimal(raw, allow_zero=True, allow_negative=False, round_extra_decimals=True)
        )
    except ValueError:
        return to_money_number(fallback)


@router.get("")
def get_settings(
    request: Request,
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    y, m, _ = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    active_period, period_exists = service.get_or_default_budget_period(y, m)

    saved_periods = sorted(
        service.list_budget_periods(),
        key=lambda p: (p.year, p.month),
        reverse=True,
    )

    raw_settings = service.list_settings()
    smap = {s.key: s.value for s in raw_settings}
    defaults = {
        "default_monthly_budget": _safe_money_setting(
            smap.get("default_monthly_budget"), DEFAULT_BUDGET_CONFIG.monthly_budget
        ),
        "default_daily_budget": _safe_money_setting(
            smap.get("default_daily_budget"), DEFAULT_BUDGET_CONFIG.default_daily_budget
        ),
        "default_savings_percentage": int(
            smap.get("default_savings_percentage", DEFAULT_BUDGET_CONFIG.savings_percentage)
        ),
        "default_reward_percentage": int(
            smap.get("default_reward_percentage", DEFAULT_BUDGET_CONFIG.reward_percentage)
        ),
        "default_next_month_buffer_percentage": int(
            smap.get("default_next_month_buffer_percentage", DEFAULT_BUDGET_CONFIG.next_month_buffer_percentage)
        ),
        "default_maximum_reward": _safe_money_setting(
            smap.get("default_maximum_reward"), DEFAULT_BUDGET_CONFIG.maximum_reward
        ),
        "reward_min_adherence_pct": float(
            smap.get("reward_min_adherence_pct", str(REWARD_POLICY.min_daily_adherence_pct))
        ),
        "default_rollover_release_percentage": int(
            smap.get("default_rollover_release_percentage", DEFAULT_BUDGET_CONFIG.rollover_release_percentage)
        ),
        "default_max_daily_rollover_cap": _safe_money_setting(
            smap.get("default_max_daily_rollover_cap"), DEFAULT_BUDGET_CONFIG.max_daily_rollover_cap
        ),
        "default_protected_savings_buffer": _safe_money_setting(
            smap.get("default_protected_savings_buffer"), DEFAULT_BUDGET_CONFIG.protected_savings_buffer
        ),
    }

    all_categories = service.list_categories(active_only=False)
    categories_payload = []
    for cat in all_categories:
        item = serialize_category(cat)
        usage = service.category_repo.count_usage(cat.id) if cat.id is not None else 0
        item["usage_count"] = int(usage)
        item["can_delete"] = usage == 0
        categories_payload.append(item)

    base_url = str(request.base_url).rstrip("/")
    from config.settings import get_app_pin

    return sanitize_payload(
        {
            "year": y,
            "month": m,
            "period_exists": period_exists,
            "active_period": serialize_period(active_period, exists=period_exists),
            "periods": [serialize_period(p, exists=True) for p in saved_periods],
            "defaults": defaults,
            "categories": categories_payload,
            "category_keywords": [
                serialize_category_keyword(k) for k in service.list_category_keywords()
            ],
            "storage": get_storage_info(service),
            "sync_status": get_sync_status_payload(base_url=base_url),
            "receipt_scanner": get_receipt_scanner_info(service),
            "ai_config": {
                "model_override": service.get_ai_model_override(),
                "active_model": service.get_active_ai_model(),
            },
            "pin_enabled": bool(get_app_pin()),
            "raw_settings": [
                {
                    "key": s.key,
                    "value": s.value,
                    "description": sanitize_copy(s.description),
                }
                for s in raw_settings
            ],
        }
    )


@router.put("/ai-config")
def save_ai_config(
    body: AiConfigSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    saved_config = service.set_ai_model_override(body.model_override)
    trigger_sheets_sync_after_write(service, reason="ai_config")
    return sanitize_payload(
        {
            "ai_config": saved_config,
            "receipt_scanner": get_receipt_scanner_info(service),
            "message": "Pengaturan model AI berhasil disimpan.",
        }
    )


@router.put("/periods/{year}/{month}")
def save_budget_period(
    year: int,
    month: int,
    body: BudgetPeriodSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    monthly_val = parse_rupiah_input(body.monthly_budget, "Target budget bulanan", allow_zero=False)
    daily_val = parse_rupiah_input(body.default_daily_budget, "Budget dasar harian", allow_zero=False)
    max_rew = parse_rupiah_input(body.maximum_reward, "Batas maksimal reward", allow_zero=True)
    cap_val = (
        parse_rupiah_input(body.max_daily_rollover_cap, "Batas maksimal rollover harian", allow_zero=True)
        if body.max_daily_rollover_cap not in (None, "", 0, "0")
        else None
    )
    prot_buf = parse_rupiah_input(body.protected_savings_buffer, "Dana tabungan dikunci", allow_zero=True)
    effective_start_arg = _KEEP_EXISTING
    if body.update_effective_start_date or body.effective_start_date is not None:
        raw_effective = (body.effective_start_date or "").strip()
        effective_start_arg = (
            parse_iso_date(raw_effective, field_name="Tanggal mulai efektif")
            if raw_effective
            else None
        )

    effective_end_arg = _KEEP_EXISTING
    if body.update_effective_end_date or body.effective_end_date is not None:
        raw_effective_end = (body.effective_end_date or "").strip()
        effective_end_arg = (
            parse_iso_date(raw_effective_end, field_name="Tanggal akhir efektif")
            if raw_effective_end
            else None
        )

    saved = service.save_budget_period(
        year=year,
        month=month,
        monthly_budget=monthly_val,
        default_daily_budget=daily_val,
        savings_percentage=int(body.savings_percentage),
        reward_percentage=int(body.reward_percentage),
        next_month_buffer_percentage=int(body.next_month_buffer_percentage),
        maximum_reward=max_rew,
        rollover_release_percentage=int(body.rollover_release_percentage),
        max_daily_rollover_cap=cap_val,
        protected_savings_buffer=prot_buf,
        effective_start_date=effective_start_arg,
        effective_end_date=effective_end_arg,
    )
    trigger_sheets_sync_after_write(service, reason="save_budget_period")
    return sanitize_payload(
        {
            "period": serialize_period(saved, exists=True),
            "message": f"Target budget {format_month_year(year, month)} berhasil disimpan.",
        }
    )


@router.delete("/periods/{year}/{month}")
def delete_budget_period(
    year: int,
    month: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.delete_budget_period(year, month)
    if not deleted:
        raise HTTPException(status_code=404, detail="Target budget tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="delete_budget_period")
    return sanitize_payload(
        {
            "deleted": True,
            "year": year,
            "month": month,
            "message": f"Target budget {format_month_year(year, month)} berhasil dihapus.",
        }
    )


@router.put("/defaults")
def save_system_defaults(
    body: SystemDefaultsSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    service.update_system_defaults(
        default_monthly_budget=parse_rupiah_input(
            body.default_monthly_budget, "Budget bulanan bawaan", allow_zero=False
        ),
        default_daily_budget=parse_rupiah_input(
            body.default_daily_budget, "Budget harian bawaan", allow_zero=False
        ),
        default_savings_percentage=int(body.default_savings_percentage),
        default_reward_percentage=int(body.default_reward_percentage),
        default_next_month_buffer_percentage=int(body.default_next_month_buffer_percentage),
        default_maximum_reward=parse_rupiah_input(
            body.default_maximum_reward, "Maksimal reward bawaan", allow_zero=True
        ),
        reward_min_adherence_pct=float(body.reward_min_adherence_pct),
        default_rollover_release_percentage=int(body.default_rollover_release_percentage),
        default_max_daily_rollover_cap=parse_rupiah_input(
            body.default_max_daily_rollover_cap, "Maksimal rollover harian bawaan", allow_zero=True
        ),
        default_protected_savings_buffer=parse_rupiah_input(
            body.default_protected_savings_buffer, "Dana tabungan dikunci bawaan", allow_zero=True
        ),
    )
    trigger_sheets_sync_after_write(service, reason="save_defaults")
    return sanitize_payload({"saved": True, "message": "Pengaturan bawaan untuk bulan baru berhasil diperbarui."})


@router.post("/categories")
def create_category(
    body: CategoryCreateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    created = service.create_category(body.name, budget_scope=body.budget_scope)
    trigger_sheets_sync_after_write(service, reason="create_category")
    return sanitize_payload(
        {
            "category": serialize_category(created),
            "message": f"Kategori '{created.name}' berhasil ditambahkan.",
        }
    )


@router.put("/categories/{category_id}")
def update_category(
    category_id: int,
    body: CategoryUpdateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    updated = service.update_category(
        category_id,
        name=body.name,
        is_active=body.is_active,
        budget_scope=body.budget_scope,
    )
    trigger_sheets_sync_after_write(service, reason="update_category")
    return sanitize_payload(
        {
            "category": serialize_category(updated),
            "message": f"Kategori '{updated.name}' berhasil diperbarui.",
        }
    )


@router.delete("/categories/{category_id}")
def delete_category(
    category_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    with SANDBOX_LOCK:
        deleted = service.delete_category(category_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Kategori tidak ditemukan.")
        trigger_sheets_sync_after_write(service, reason="delete_category")
    flush_pending_sheets_sync(timeout=8.0)
    return sanitize_payload(
        {
            "deleted": True,
            "id": category_id,
            "message": "Kategori berhasil dihapus permanen.",
        }
    )


delete_category._pfa_write_locked = True  # type: ignore[attr-defined]


@router.get("/keywords")
def list_category_keywords(
    service: BudgetControlService = Depends(get_service),
) -> dict:
    items = service.list_category_keywords()
    return sanitize_payload(
        {
            "keywords": [serialize_category_keyword(k) for k in items],
        }
    )


@router.post("/keywords")
def save_category_keyword(
    body: CategoryKeywordSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    saved = service.save_category_keyword(body.keyword, body.category_id)
    trigger_sheets_sync_after_write(service, reason="category_keywords")
    return sanitize_payload(
        {
            "keyword": serialize_category_keyword(saved),
            "message": f"Kamus keyword '{saved.keyword}' -> '{saved.category_name}' berhasil disimpan.",
        }
    )


@router.delete("/keywords/{keyword_id}")
def delete_category_keyword(
    keyword_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.delete_category_keyword(keyword_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Aturan keyword tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="category_keywords")
    return sanitize_payload(
        {
            "deleted": True,
            "id": keyword_id,
            "message": "Aturan kamus keyword berhasil dihapus.",
        }
    )


@router.post("/reset-zero")
def reset_zero() -> dict:
    if is_production_env():
        raise HTTPException(
            status_code=403,
            detail="Reset ke 0 dinonaktifkan pada mode produksi demi keamanan data.",
        )
    if get_database_backend() != "sqlite":
        raise HTTPException(
            status_code=403,
            detail="Reset ke 0 otomatis hanya tersedia pada mode SQLite lokal.",
        )
    db_path = get_database_path()
    if not is_safe_dummy_db_path(db_path):
        raise HTTPException(
            status_code=403,
            detail="Reset dibatalkan demi keamanan karena lokasi database bukan file lokal yang diizinkan.",
        )
    with SANDBOX_LOCK:
        result = reset_to_clean_zero(db_path)
        svc = get_service()
        trigger_sheets_sync_after_write(svc, reason="reset_zero")
        meta = build_meta_payload(svc)
    return sanitize_payload(
        {
            "result": result,
            "meta": meta,
            "message": "Semua data berhasil direset ke 0. Halaman tetap kosong saat di-refresh.",
        }
    )


@router.post("/load-demo")
def load_demo(body: LoadDemoRequest | None = None) -> dict:
    if is_production_env():
        raise HTTPException(
            status_code=403,
            detail="Muat data contoh dinonaktifkan pada mode produksi demi keamanan data.",
        )
    if get_database_backend() != "sqlite":
        raise HTTPException(
            status_code=403,
            detail="Muat data contoh hanya tersedia pada mode SQLite lokal.",
        )
    db_path = get_database_path()
    if not is_safe_dummy_db_path(db_path):
        raise HTTPException(
            status_code=403,
            detail="Muat data contoh dibatalkan demi keamanan lokasi database.",
        )
    ref_dt = (
        parse_iso_date(body.reference_date, fallback=None, field_name="Tanggal acuan")
        if (body is not None and body.reference_date)
        else None
    )
    with SANDBOX_LOCK:
        result = load_demo_sandbox(db_path, reference_date=ref_dt)
        svc = get_service()
        trigger_sheets_sync_after_write(svc, as_of_date=ref_dt, reason="load_demo")
        meta = build_meta_payload(svc, as_of_date=ref_dt)
    return sanitize_payload(
        {
            "result": result,
            "meta": meta,
            "message": "Data contoh simulasi berhasil dimuat (4 bulan lengkap dengan transaksi & dompet).",
        }
    )


@router.get("/export/excel")
def export_excel(
    scope: str = Query(default="active"),
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> Response:
    y, m, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    xlsx_bytes, filename = build_excel_workbook_bytes(
        service,
        year=y,
        month=m,
        as_of_date=ref_date,
        scope=scope,
    )
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
