"""Entrypoint utama aplikasi web FastAPI Catatan Keuangan."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from config.settings import APP_NAME, APP_VERSION, get_database_backend
from models.validators import ValidationError
from web.auth import PinLockMiddleware
from web.auth import router as auth_router
from web.deps import ensure_web_database_ready, sanitize_copy
from web.routers import (
    calendar,
    dashboard,
    planner,
    reimbursements,
    settings,
    sync,
    transactions,
    wallets,
    wealth,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    from services.google_sheets_sync import flush_pending_sheets_sync

    ensure_web_database_ready()
    yield
    flush_pending_sheets_sync(timeout=5.0)


def create_app() -> FastAPI:
    """Factory aplikasi FastAPI untuk dijalankan via Uvicorn atau diuji lewat TestClient."""
    application = FastAPI(
        title=APP_NAME,
        version=APP_VERSION,
        lifespan=lifespan,
    )
    application.add_middleware(PinLockMiddleware)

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
    application.include_router(settings.router)
    application.include_router(sync.router)
    application.include_router(planner.router)
    application.include_router(reimbursements.router)
    application.include_router(wealth.router)

    @application.get("/healthz", tags=["system"])
    def healthcheck() -> dict[str, str]:
        return {"status": "ok", "backend": get_database_backend()}

    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        index_path = STATIC_DIR / "index.html"
        return FileResponse(
            path=str(index_path),
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
        )

    return application


app = create_app()
