"""Tes regresi keamanan produksi, hardening sesi PIN, header HTTP, upload streaming, dan logging."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from config.settings import get_app_env, is_production_env
from services.budget_service import BudgetControlService
from web.auth import (
    PIN_COOKIE_NAME,
    _build_session_token,
    _client_key,
    reset_pin_throttle_state,
    verify_session_token,
)
from web.deps import MAX_CSV_UPLOAD_BYTES, MAX_IMAGE_UPLOAD_BYTES, read_upload_file_limited
from web.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parent.parent

EXPECTED_SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
}


@pytest.fixture(autouse=True)
def _clean_security_env(monkeypatch: pytest.MonkeyPatch):
    reset_pin_throttle_state()
    for var in (
        "APP_ENV",
        "APP_PIN",
        "APP_SECRET_KEY",
        "DATABASE_URL",
        "GOOGLE_SHEET_ID",
        "GOOGLE_SERVICE_ACCOUNT_JSON",
        "SYNC_SECRET",
        "GEMINI_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)
    yield
    reset_pin_throttle_state()


def _legacy_static_pin_token(pin: str, issued_at: int) -> str:
    static_key = hashlib.sha256(f"pfa-pin-session-v1::{pin}".encode("utf-8")).digest()
    payload = f"v1.{issued_at}"
    sig = hmac.new(static_key, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def _assert_security_headers(resp) -> None:
    for name, expected in EXPECTED_SECURITY_HEADERS.items():
        assert resp.headers.get(name) == expected, f"Header {name} tidak sesuai: {resp.headers.get(name)}"


def test_app_env_helpers_default_and_production(monkeypatch: pytest.MonkeyPatch) -> None:
    assert get_app_env() == "development"
    assert is_production_env() is False

    monkeypatch.setenv("APP_ENV", "  Production ")
    assert get_app_env() == "production"
    assert is_production_env() is True

    monkeypatch.setenv("APP_ENV", "development")
    assert get_app_env() == "development"
    assert is_production_env() is False


def test_production_mode_blocks_reset_demo_docs_and_warns_without_pin(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Sengaja pakai nama file mengandung 'dummy' untuk membuktikan mode production tetap menolak 403.
    db_file = tmp_path / "dummy_prod_check.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.setenv("APP_ENV", "production")

    with caplog.at_level(logging.INFO):
        with TestClient(create_app()) as client:
            assert client.post("/api/settings/reset-zero").status_code == 403
            assert client.post("/api/settings/load-demo").status_code == 403

            meta = client.get("/api/meta").json()
            assert meta["storage"]["can_reset_sandbox"] is False

            settings_data = client.get("/api/settings").json()
            assert settings_data["storage"]["can_reset_sandbox"] is False

            assert client.get("/docs").status_code == 404
            assert client.get("/redoc").status_code == 404
            assert client.get("/openapi.json").status_code == 404

            auth_status = client.get("/api/auth/status").json()
            assert auth_status["pin_enabled"] is False
            assert auth_status["pin_recommended_warning"] is True

    assert any(
        rec.levelno == logging.WARNING and "APP_PIN" in rec.getMessage()
        for rec in caplog.records
    )


def test_production_mode_with_pin_clears_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "prod_with_pin_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_PIN", "135790")
    monkeypatch.setenv("APP_SECRET_KEY", "kunci-rahasia-produksi-test")

    with TestClient(create_app()) as client:
        auth_status = client.get("/api/auth/status").json()
        assert auth_status["pin_enabled"] is True
        assert auth_status["pin_recommended_warning"] is False


def test_development_mode_keeps_docs_reset_and_no_pin_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "dev_sandbox_test.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.setenv("APP_ENV", "development")

    with TestClient(create_app()) as client:
        assert client.get("/docs").status_code == 200
        assert client.get("/openapi.json").status_code == 200

        meta = client.get("/api/meta").json()
        assert meta["storage"]["can_reset_sandbox"] is True
        assert client.post("/api/settings/load-demo", json={"reference_date": "2026-11-15"}).status_code == 200
        assert client.post("/api/settings/reset-zero").status_code == 200

        auth_status = client.get("/api/auth/status").json()
        assert auth_status["pin_recommended_warning"] is False


def test_pin_hmac_uses_secret_key_and_invalidates_on_rotation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "pin_hmac_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    pin = "2468"
    issued_at = 1_760_000_000
    legacy = _legacy_static_pin_token(pin, issued_at)

    # Fallback acak per proses (tanpa APP_SECRET_KEY) tidak boleh sama dengan hash PIN statis.
    monkeypatch.delenv("APP_SECRET_KEY", raising=False)
    token_random = _build_session_token(pin, issued_at=issued_at)
    assert token_random != legacy

    # Dengan APP_SECRET_KEY juga tidak boleh sama dengan hash PIN statis.
    monkeypatch.setenv("APP_SECRET_KEY", "secret-alpha-123")
    token_alpha = _build_session_token(pin, issued_at=issued_at)
    assert token_alpha != legacy
    assert token_alpha != token_random

    # Cookie valid saat APP_SECRET_KEY dan APP_PIN tetap sama.
    monkeypatch.setenv("APP_PIN", pin)
    with TestClient(create_app()) as client:
        unlock = client.post("/api/auth/unlock", json={"pin": pin})
        assert unlock.status_code == 200
        cookie_val = unlock.cookies.get(PIN_COOKIE_NAME)
        assert cookie_val
        assert verify_session_token(cookie_val, pin) is True
        assert client.get("/api/meta").status_code == 200

        # Rotasi APP_SECRET_KEY langsung membatalkan cookie lama.
        monkeypatch.setenv("APP_SECRET_KEY", "secret-beta-456")
        assert verify_session_token(cookie_val, pin) is False
        assert client.get("/api/meta").status_code == 401

        # Kembalikan secret lama lalu rotasi APP_PIN -> cookie lama tetap tidak valid.
        monkeypatch.setenv("APP_SECRET_KEY", "secret-alpha-123")
        assert verify_session_token(cookie_val, pin) is True
        monkeypatch.setenv("APP_PIN", "9753")
        assert verify_session_token(cookie_val, "9753") is False
        assert client.get("/api/meta").status_code == 401


def test_pin_throttle_uses_rightmost_ip_and_logs_without_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    db_file = tmp_path / "pin_throttle_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    active_pin = "864209"
    wrong_pin = "112233"
    monkeypatch.setenv("APP_PIN", active_pin)
    monkeypatch.setenv("APP_SECRET_KEY", "super-secret-signing-key-value")

    with caplog.at_level(logging.WARNING):
        with TestClient(create_app()) as client:
            for i in range(5):
                resp = client.post(
                    "/api/auth/unlock",
                    json={"pin": wrong_pin},
                    headers={"X-Forwarded-For": f"10.0.0.{i + 1}, 203.0.113.5"},
                )
                assert resp.status_code == 401
                assert resp.json()["code"] == "PIN_INVALID"

            blocked = client.post(
                "/api/auth/unlock",
                json={"pin": wrong_pin},
                headers={"X-Forwarded-For": "10.0.0.99, 203.0.113.5"},
            )
            assert blocked.status_code == 429
            assert blocked.json()["code"] == "PIN_THROTTLED"

    # Pastikan log mencatat IP klien kanan dan tidak pernah membocorkan PIN atau secret.
    assert "203.0.113.5" in caplog.text
    assert wrong_pin not in caplog.text
    assert active_pin not in caplog.text
    assert "super-secret-signing-key-value" not in caplog.text


def test_client_key_fallback_on_malformed_forwarded_for() -> None:
    fake_req = SimpleNamespace(
        headers={"x-forwarded-for": "not-an-ip, spoofed-host"},
        client=SimpleNamespace(host="198.51.100.7"),
    )
    assert _client_key(fake_req) == "198.51.100.7"

    fake_req_mixed = SimpleNamespace(
        headers={"x-forwarded-for": "10.1.2.3, 192.0.2.42, garbage"},
        client=SimpleNamespace(host="198.51.100.7"),
    )
    assert _client_key(fake_req_mixed) == "192.0.2.42"


def test_security_headers_present_on_all_responses(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "headers_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.setenv("APP_PIN", "4321")

    with TestClient(create_app()) as client:
        for path, expected_status in (
            ("/", 200),
            ("/healthz", 200),
            ("/api/auth/status", 200),
            ("/api/meta", 401),
        ):
            resp = client.get(path)
            assert resp.status_code == expected_status
            _assert_security_headers(resp)


def test_upload_endpoints_reject_oversized_files_with_413(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "upload_limit_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    oversized_image = b"x" * (MAX_IMAGE_UPLOAD_BYTES + 1)
    oversized_csv = b"a" * (MAX_CSV_UPLOAD_BYTES + 1)

    with TestClient(create_app()) as client:
        r_receipt = client.post(
            "/api/transactions/parse-screenshot",
            files={"file": ("struk_besar.png", oversized_image, "image/png")},
        )
        assert r_receipt.status_code == 413
        detail_receipt = r_receipt.json()["detail"]
        assert "10 MB" in detail_receipt
        assert "\u2014" not in detail_receipt
        assert "\u2013" not in detail_receipt

        r_split = client.post(
            "/api/split-bills/parse-receipt",
            files={"file": ("split_besar.jpg", oversized_image, "image/jpeg")},
        )
        assert r_split.status_code == 413
        detail_split = r_split.json()["detail"]
        assert "10 MB" in detail_split
        assert "\u2014" not in detail_split
        assert "\u2013" not in detail_split

        r_csv = client.post(
            "/api/transactions/csv/preview",
            files={"file": ("mutasi_besar.csv", oversized_csv, "text/csv")},
        )
        assert r_csv.status_code == 413
        detail_csv = r_csv.json()["detail"]
        assert "5 MB" in detail_csv
        assert "\u2014" not in detail_csv
        assert "\u2013" not in detail_csv


def test_read_upload_file_limited_stops_reading_early() -> None:
    class _FakeChunkedUpload:
        def __init__(self, chunk_bytes: int, total_chunks: int) -> None:
            self.chunk_bytes = chunk_bytes
            self.total_chunks = total_chunks
            self.size = None
            self.reads = 0
            self.closed = False

        async def read(self, _n: int = -1) -> bytes:
            if self.reads >= self.total_chunks:
                return b""
            self.reads += 1
            return b"z" * self.chunk_bytes

        async def close(self) -> None:
            self.closed = True

    fake = _FakeChunkedUpload(chunk_bytes=40, total_chunks=10)
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(read_upload_file_limited(fake, max_bytes=100, label="file uji", chunk_size=40))

    assert exc_info.value.status_code == 413
    # Berhenti segera di chunk ke-3 (120 > 100), tidak menghabiskan seluruh 10 chunk.
    assert fake.reads == 3
    assert fake.closed is True


def test_startup_automation_failure_is_logged_without_leaking_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    db_file = tmp_path / "startup_log_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.setenv("APP_ENV", "production")

    secrets_map = {
        "APP_PIN": "987654",
        "APP_SECRET_KEY": "secret-session-value-xyz",
        "SYNC_SECRET": "sync-webhook-secret-xyz",
        "GEMINI_API_KEY": "gemini-api-key-secret-xyz",
        "GOOGLE_SERVICE_ACCOUNT_JSON": '{"type":"service_account","private_key":"sa-private-secret-xyz"}',
    }
    for key, val in secrets_map.items():
        monkeypatch.setenv(key, val)

    # Buat 1 akun dengan bunga aktif agar lifespan masuk ke run_account_automation().
    from database.bootstrap import ensure_clean_database_ready

    ensure_clean_database_ready()
    svc = BudgetControlService.from_env()
    acc = svc.create_account(
        name="Tabungan Uji",
        account_type="savings",
        initial_balance=1_000_000,
    )
    svc.update_account_automation_rules(
        acc.id,
        interest_enabled=True,
        interest_rate_pa=2.5,
    )

    def _boom(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(BudgetControlService, "run_account_automation", _boom)

    with caplog.at_level(logging.INFO):
        with TestClient(create_app()) as client:
            assert client.get("/healthz").status_code == 200

    assert any(
        rec.levelno >= logging.ERROR and ("boom" in rec.getMessage() or "automasi" in rec.getMessage().lower())
        for rec in caplog.records
    )
    assert "boom" in caplog.text
    for val in secrets_map.values():
        assert val not in caplog.text


def test_render_yaml_has_production_security_vars() -> None:
    render_text = (PROJECT_ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "key: APP_ENV" in render_text
    assert 'value: "production"' in render_text
    assert "key: PFA_DB_PATH" in render_text
    assert 'value: "/app/data/finance.db"' in render_text
    assert "dummy" not in render_text.split("key: PFA_DB_PATH", 1)[1].splitlines()[1].lower()
    assert "key: APP_SECRET_KEY" in render_text
    assert "generateValue: true" in render_text
