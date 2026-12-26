"""Keamanan kunci PIN opsional berbasis env `APP_PIN` dan cookie bertanda tangan HMAC."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import secrets
import threading
import time
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware

from config.settings import get_app_pin, get_app_secret_key, is_production_env

logger = logging.getLogger(__name__)
_PROCESS_SECRET_KEY: bytes = secrets.token_bytes(32)

PIN_COOKIE_NAME = "pfa_pin_session"
PIN_SESSION_TTL_SECONDS = 7 * 24 * 3600
MAX_FAILED_ATTEMPTS = 5
THROTTLE_WINDOW_SECONDS = 300

_THROTTLE_LOCK = threading.Lock()
_FAILED_ATTEMPTS: dict[str, list[float]] = {}

EXEMPT_PATHS: set[str] = {
    "/",
    "/healthz",
    "/favicon.ico",
    "/apple-touch-icon.png",
    "/apple-touch-icon-precomposed.png",
    "/api/sync/sheets-webhook",
}
EXEMPT_PREFIXES: tuple[str, ...] = (
    "/static/",
    "/api/auth/",
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class PinUnlockRequest(BaseModel):
    pin: str = ""


def reset_pin_throttle_state() -> None:
    """Mengosongkan catatan percobaan PIN gagal (digunakan oleh pengujian unit)."""
    with _THROTTLE_LOCK:
        _FAILED_ATTEMPTS.clear()


def _resolve_secret_key_bytes() -> bytes:
    env_secret = get_app_secret_key()
    if env_secret:
        return env_secret.encode("utf-8")
    return _PROCESS_SECRET_KEY


def _signing_key(pin: str) -> bytes:
    return hmac.new(
        _resolve_secret_key_bytes(),
        f"pfa-pin-session-v1::{pin}".encode("utf-8"),
        hashlib.sha256,
    ).digest()


def _build_session_token(pin: str, issued_at: int | None = None) -> str:
    ts = int(time.time()) if issued_at is None else int(issued_at)
    payload = f"v1.{ts}"
    sig = hmac.new(_signing_key(pin), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_session_token(token: str | None, pin: str | None = None) -> bool:
    """Memvalidasi tanda tangan HMAC dan masa berlaku token sesi PIN."""
    active_pin = get_app_pin() if pin is None else pin
    if not active_pin:
        return True
    if not token or not isinstance(token, str):
        return False
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != "v1":
        return False
    try:
        ts = int(parts[1])
    except ValueError:
        return False
    now = int(time.time())
    if ts > now + 60 or (now - ts) > PIN_SESSION_TTL_SECONDS:
        return False
    expected = _build_session_token(active_pin, issued_at=ts)
    return hmac.compare_digest(token, expected)


def _client_key(request: Request) -> str:
    forwarded_raw = request.headers.get("x-forwarded-for", "")
    if forwarded_raw:
        parts = [part.strip() for part in forwarded_raw.split(",") if part.strip()]
        for candidate in reversed(parts):
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                continue
    return request.client.host if request.client else "local"


def _check_throttle(client_id: str) -> int:
    """Mengembalikan sisa detik blokir (> 0 bila terlalu banyak salah PIN), atau 0 bila aman."""
    now = time.monotonic()
    with _THROTTLE_LOCK:
        recent = [t for t in _FAILED_ATTEMPTS.get(client_id, []) if (now - t) < THROTTLE_WINDOW_SECONDS]
        _FAILED_ATTEMPTS[client_id] = recent
        if len(recent) >= MAX_FAILED_ATTEMPTS:
            oldest = recent[0]
            return max(1, int(THROTTLE_WINDOW_SECONDS - (now - oldest)))
    return 0


def _record_failed_attempt(client_id: str) -> int:
    now = time.monotonic()
    with _THROTTLE_LOCK:
        recent = [t for t in _FAILED_ATTEMPTS.get(client_id, []) if (now - t) < THROTTLE_WINDOW_SECONDS]
        recent.append(now)
        _FAILED_ATTEMPTS[client_id] = recent
        return max(0, MAX_FAILED_ATTEMPTS - len(recent))


def _clear_failed_attempts(client_id: str) -> None:
    with _THROTTLE_LOCK:
        _FAILED_ATTEMPTS.pop(client_id, None)


def _is_path_exempt(path: str) -> bool:
    if path in EXEMPT_PATHS:
        return True
    return any(path.startswith(prefix) for prefix in EXEMPT_PREFIXES)


class PinLockMiddleware(BaseHTTPMiddleware):
    """Memblokir endpoint `/api/*` saat `APP_PIN` aktif dan browser belum membuka kunci."""

    async def dispatch(self, request: Request, call_next):
        active_pin = get_app_pin()
        if not active_pin:
            return await call_next(request)

        path = request.url.path
        if _is_path_exempt(path) or not path.startswith("/api/"):
            return await call_next(request)

        cookie_val = request.cookies.get(PIN_COOKIE_NAME)
        if verify_session_token(cookie_val, active_pin):
            return await call_next(request)

        return JSONResponse(
            status_code=401,
            content={
                "detail": "Aplikasi sedang terkunci. Masukkan PIN untuk melanjutkan.",
                "code": "PIN_REQUIRED",
            },
        )


@router.get("/status")
def get_pin_status(request: Request) -> dict[str, Any]:
    active_pin = get_app_pin()
    if not active_pin:
        return {
            "pin_enabled": False,
            "unlocked": True,
            "pin_length": 0,
            "pin_recommended_warning": is_production_env(),
        }
    cookie_val = request.cookies.get(PIN_COOKIE_NAME)
    unlocked = verify_session_token(cookie_val, active_pin)
    return {
        "pin_enabled": True,
        "unlocked": unlocked,
        "pin_length": len(active_pin),
        "pin_recommended_warning": False,
    }


@router.post("/unlock")
def unlock_with_pin(
    body: PinUnlockRequest,
    request: Request,
    response: Response,
) -> Any:
    active_pin = get_app_pin()
    if not active_pin:
        return {"unlocked": True, "pin_enabled": False, "message": "Kunci PIN tidak diaktifkan."}

    client_id = _client_key(request)
    wait_seconds = _check_throttle(client_id)
    if wait_seconds > 0:
        logger.warning(
            "Percobaan buka kunci PIN diblokir sementara (client=%s, tunggu=%ss)",
            client_id,
            wait_seconds,
        )
        return JSONResponse(
            status_code=429,
            content={
                "detail": f"Terlalu banyak percobaan PIN salah. Coba lagi dalam {wait_seconds} detik.",
                "code": "PIN_THROTTLED",
            },
        )

    candidate = (body.pin or "").strip()
    if not candidate or not hmac.compare_digest(candidate, active_pin):
        remaining = _record_failed_attempt(client_id)
        logger.warning(
            "Percobaan PIN gagal (client=%s, sisa_percobaan=%s)",
            client_id,
            remaining,
        )
        hint = (
            f"PIN tidak cocok. Sisa {remaining} percobaan sebelum jeda sementara."
            if remaining > 0
            else "PIN tidak cocok. Tunggu beberapa menit sebelum mencoba lagi."
        )
        return JSONResponse(
            status_code=401,
            content={"detail": hint, "code": "PIN_INVALID"},
        )

    _clear_failed_attempts(client_id)
    token = _build_session_token(active_pin)
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        key=PIN_COOKIE_NAME,
        value=token,
        max_age=PIN_SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )
    return {"unlocked": True, "pin_enabled": True, "message": "PIN benar. Selamat datang kembali!"}


@router.post("/lock")
def lock_session(response: Response) -> dict[str, Any]:
    active_pin = get_app_pin()
    response.delete_cookie(key=PIN_COOKIE_NAME, path="/")
    return {
        "unlocked": not bool(active_pin),
        "pin_enabled": bool(active_pin),
        "message": "Aplikasi dikunci kembali." if active_pin else "Kunci PIN tidak diaktifkan.",
    }
