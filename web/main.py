"""Entrypoint utama aplikasi web FastAPI Catatan Keuangan."""

from __future__ import annotations

import hashlib
import logging
import mimetypes
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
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
from web.deps import ensure_web_database_ready, sanitize_copy, wrap_router_write_routes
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

mimetypes.add_type("application/manifest+json", ".webmanifest")

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parent / "static"
ICONS_DIR = STATIC_DIR / "icons"

_STATIC_ASSET_ATTR_RE = re.compile(
    r'((?:href|src)="/static/(?:css/[^"]+\.css|js/app\.js))(?:\?v=[^"]*)?(")'
)


class NoCacheStaticFiles(StaticFiles):
    """StaticFiles dengan header validasi ulang otomatis untuk file .js dan .css."""

    async def get_response(self, path: str, scope) -> Response:
        response = await super().get_response(path, scope)
        if path.lower().endswith((".js", ".css")):
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response


def _compute_asset_version(static_dir: Path = STATIC_DIR) -> str:
    """Menghitung hash pendek 8 karakter dari seluruh file CSS & JS saat startup untuk cache-busting."""
    if not static_dir.exists():
        return APP_VERSION
    digest = hashlib.sha256()
    files = sorted(
        p for p in static_dir.rglob("*") if p.is_file() and p.suffix.lower() in {".css", ".js"}
    )
    if not files:
        return APP_VERSION
    for file_path in files:
        digest.update(str(file_path.relative_to(static_dir)).encode("utf-8"))
        digest.update(file_path.read_bytes())
    return digest.hexdigest()[:8]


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
    application.include_router(sync.router)
    for mod_router in (
        dashboard.router,
        calendar.router,
        transactions.router,
        wallets.router,
        locked_pockets.router,
        settings.router,
        planner.router,
        recurring.router,
        reimbursements.router,
        split_bills.router,
        wealth.router,
    ):
        wrap_router_write_routes(mod_router)
        application.include_router(mod_router)

    @application.get("/healthz", tags=["system"])
    def healthcheck() -> dict[str, str]:
        return {"status": "ok", "backend": get_database_backend()}

    asset_version = _compute_asset_version(STATIC_DIR)
    application.state.asset_version = asset_version

    if STATIC_DIR.exists():
        application.mount("/static", NoCacheStaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.get("/favicon.ico", include_in_schema=False)
    def serve_favicon() -> Response:
        icon_svg_path = ICONS_DIR / "icon.svg"
        if icon_svg_path.exists():
            return FileResponse(
                path=str(icon_svg_path),
                media_type="image/svg+xml",
                headers={"Cache-Control": "public, max-age=86400"},
            )
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">'
            '<rect width="512" height="512" rx="112" fill="#0F766E"/>'
            '<rect x="116" y="156" width="280" height="76" rx="38" fill="#F5F6F4"/>'
            '<rect x="116" y="280" width="184" height="76" rx="38" fill="#CCFBF1"/>'
            '<circle cx="358" cy="318" r="38" fill="#FBBF24"/></svg>'
        )
        return Response(content=svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})

    @application.get("/apple-touch-icon.png", include_in_schema=False)
    @application.get("/apple-touch-icon-precomposed.png", include_in_schema=False)
    def serve_apple_touch_icon() -> Response:
        touch_icon_path = ICONS_DIR / "apple-touch-icon.png"
        if touch_icon_path.exists():
            return FileResponse(
                path=str(touch_icon_path),
                media_type="image/png",
                headers={"Cache-Control": "public, max-age=86400"},
            )
        return Response(status_code=404)

    @application.get("/", include_in_schema=False)
    def serve_index() -> HTMLResponse:
        index_path = STATIC_DIR / "index.html"
        html = index_path.read_text(encoding="utf-8")
        versioned_html = _STATIC_ASSET_ATTR_RE.sub(rf"\1?v={asset_version}\2", html)
        return HTMLResponse(
            content=versioned_html,
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
        )

    return application


app = create_app()
