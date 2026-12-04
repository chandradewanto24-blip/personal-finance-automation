"""Router REST API untuk sinkronisasi dua arah Google Sheets dan webhook Apps Script."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from services.budget_service import BudgetControlService
from services.google_sheets_sync import (
    READ_ONLY_TABS,
    cancel_pending_sheets_sync,
    get_sync_status_payload,
    is_sheets_sync_configured,
    pull_from_sheets,
    push_to_sheets,
    verify_webhook_secret,
)
from web.deps import (
    SANDBOX_LOCK,
    build_meta_payload,
    get_service,
    parse_iso_date,
    sanitize_payload,
)
from web.schemas import SheetsSyncNowRequest, SheetsWebhookRequest

router = APIRouter(prefix="/api/sync", tags=["sync"])


@router.get("/status")
def get_sync_status(request: Request) -> dict:
    base_url = str(request.base_url).rstrip("/")
    return sanitize_payload(get_sync_status_payload(base_url=base_url))


@router.post("/now")
def sync_now(
    request: Request,
    body: SheetsSyncNowRequest | None = None,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    if not is_sheets_sync_configured():
        status_info = get_sync_status_payload(base_url=str(request.base_url).rstrip("/"))
        detail = (
            status_info.get("config_error")
            or "Google Sheets belum dihubungkan. Pasang GOOGLE_SHEET_ID dan GOOGLE_SERVICE_ACCOUNT_JSON dulu."
        )
        raise HTTPException(status_code=422, detail=detail)

    direction = (body.direction if body else "pull").strip().lower()
    ref_date = (
        parse_iso_date(body.as_of_date, fallback=None, field_name="Tanggal acuan")
        if (body and body.as_of_date)
        else None
    )

    with SANDBOX_LOCK:
        if direction == "push":
            cancel_pending_sheets_sync()
            result = push_to_sheets(service, as_of_date=ref_date, reason="manual_push")
        else:
            # Default ("pull" atau "both"): tarik perubahan terbaru dari Sheets lalu segarkan tab ringkasan & saldo
            result = pull_from_sheets(
                service,
                as_of_date=ref_date,
                refresh_derived_tabs=True,
            )
        refreshed_svc = get_service()
        meta = build_meta_payload(refreshed_svc, as_of_date=ref_date)
        sync_status = get_sync_status_payload(base_url=str(request.base_url).rstrip("/"))

    if not result.get("synced"):
        raise HTTPException(
            status_code=502,
            detail=result.get("error") or result.get("message") or "Sinkronisasi Google Sheets gagal.",
        )

    return sanitize_payload(
        {
            "result": result,
            "sync_status": sync_status,
            "meta": meta,
            "message": result.get("message") or "Sinkronisasi Google Sheets berhasil.",
        }
    )


@router.post("/sheets-webhook")
def sheets_webhook(
    request: Request,
    body: SheetsWebhookRequest | None = None,
    x_sync_secret: str | None = Header(default=None, alias="X-Sync-Secret"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict:
    """Endpoint webhook real-time yang dipanggil Google Apps Script (onEditSync)."""
    token = x_sync_secret
    if not token and authorization:
        parts = authorization.strip().split(" ", 1)
        token = parts[1].strip() if len(parts) == 2 and parts[0].lower() == "bearer" else authorization.strip()
    if not token and body and body.secret:
        token = body.secret

    ok, status_code, reason = verify_webhook_secret(token)
    if not ok:
        raise HTTPException(status_code=status_code, detail=reason)

    sheet_name = (body.sheet_name or "").strip() if body else ""
    if sheet_name and sheet_name in READ_ONLY_TABS:
        return sanitize_payload(
            {
                "status": "ignored",
                "sheet_name": sheet_name,
                "message": f"Edit pada tab '{sheet_name}' diabaikan karena tab ini otomatis dihitung dari web.",
            }
        )

    if not is_sheets_sync_configured():
        return sanitize_payload(
            {
                "status": "fallback",
                "message": "Google Sheets belum dihubungkan di server, webhook dilewati tanpa error.",
            }
        )

    with SANDBOX_LOCK:
        result = pull_from_sheets(refresh_derived_tabs=True)
        sync_status = get_sync_status_payload(base_url=str(request.base_url).rstrip("/"))

    if not result.get("synced"):
        raise HTTPException(
            status_code=502,
            detail=result.get("error") or "Gagal memproses pembaruan dari Google Sheets.",
        )

    return sanitize_payload(
        {
            "status": "synced",
            "sheet_name": sheet_name or None,
            "result": result,
            "sync_status": sync_status,
            "message": result.get("message") or "Data terbaru dari Google Sheets sudah diterapkan ke web.",
        }
    )
