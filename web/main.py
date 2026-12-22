"""Entrypoint utama aplikasi web FastAPI Catatan Keuangan."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from config.settings import (
    APP_NAME,
    APP_VERSION,
    get_app_env,
    get_app_pin,
    get_app_secret_key,
    get_database_backend,
    is_production_env,
)
from models.validators import ValidationError
from web.auth import PinLockMiddleware
from web.auth import router as auth_router
from web.deps import ensure_web_database_ready, sanitize_copy
from web.routers import (
    calendar,
    dashboard,
    locked_pockets,
    planner,
    recurring,
    reimbursements,
    settings,
    split_bills,
    sync,
    transactions,
    wallets,
    wealth,
)

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parent / "static"


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Menambahkan header keamanan HTTP standar pada seluruh respons."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response


@asynccontextmanager
async def lifespan(_app: FastAPI):
    from services.google_sheets_sync import flush_pending_sheets_sync
    from web.deps import get_service

    prod_mode = is_production_env()
    has_pin = bool(get_app_pin())
    logger.info(
        "Memulai aplikasi (env=%s, backend=%s, pin_enabled=%s)",
        get_app_env(),
        get_database_backend(),
        has_pin,
    )
    if prod_mode and not has_pin:
        logger.warning(
            "APP_PIN belum diatur pada mode produksi. Sangat disarankan mengatur APP_PIN agar akses API terkunci."
        )
    if prod_mode and not get_app_secret_key():
        logger.warning(
            "APP_SECRET_KEY belum diatur pada mode produksi. Aplikasi memakai kunci acak per proses sehingga sesi PIN akan direset saat restart."
        )

    ensure_web_database_ready()
    try:
        svc = get_service()
        if any(a.interest_enabled or a.admin_fee_enabled for a in svc.list_accounts(active_only=True)):
            svc.run_account_automation()
    except Exception:
        logger.exception("Gagal menjalankan automasi bunga/biaya admin akun saat startup.")
    yield
    flush_pending_sheets_sync(timeout=5.0)


def create_app() -> FastAPI:
    """Factory aplikasi FastAPI untuk dijalankan via Uvicorn atau diuji lewat TestClient."""
    prod_mode = is_production_env()
    application = FastAPI(
        title=APP_NAME,
        version=APP_VERSION,
        lifespan=lifespan,
        docs_url=None if prod_mode else "/docs",
        redoc_url=None if prod_mode else "/redoc",
        openapi_url=None if prod_mode else "/openapi.json",
    )
    application.add_middleware(PinLockMiddleware)
    application.add_middleware(SecurityHeadersMiddleware)

    @application.exception_handler(ValidationError)
    async def validation_error_handler(_request: Request, exc: ValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": sanitize_copy(str(exc))})

    @application.exception_handler(PermissionError)
    async def permission_error_handler(_request: Request, exc: PermissionError) -> JSONResponse:
        return JSONResponse(status_code=403, content={"detail": sanitize_copy(str(exc))})

    @application.exception_handler(LookupError)
    async def lookup_error_handler(_request: Request, exc: LookupError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": sanitize_copy(str(exc))})

    @application.exception_handler(ValueError)
    async def value_error_handler(_request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": sanitize_copy(str(exc))})

    application.include_router(auth_router)
    application.include_router(dashboard.router)
    application.include_router(calendar.router)
    application.include_router(transactions.router)
    application.include_router(wallets.router)
    application.include_router(locked_pockets.router)
    application.include_router(settings.router)
    application.include_router(sync.router)
    application.include_router(planner.router)
    application.include_router(recurring.router)
    application.include_router(reimbursements.router)
    application.include_router(split_bills.router)
    application.include_router(wealth.router)

    @application.get("/healthz", tags=["system"])
    def healthcheck() -> dict[str, str]:
        return {"status": "ok", "backend": get_database_backend()}

    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.get("/favicon.ico", include_in_schema=False)
    def serve_favicon() -> Response:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 28 28">'
            '<rect width="28" height="28" rx="8" fill="#0F766E"/>'
            '<path d="M7 18l5-5 4 4 5-7" stroke="#ffffff" stroke-width="2.4" fill="none" '
            'stroke-linecap="round" stroke-linejoin="round"/></svg>'
        )
        return Response(content=svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})

    @application.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        index_path = STATIC_DIR / "index.html"
        return FileResponse(
            path=str(index_path),
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
        )

    return application


app = create_app()
