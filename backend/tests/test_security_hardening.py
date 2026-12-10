"""Tests for API security hardening (rate limiting, security headers, key storage, size limits)."""
from __future__ import annotations

import os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings, reset_settings
from app.core.rate_limiter import global_rate_limiter
from app.core.security import create_access_token
from app.db.models import User
from app.main import create_app
from app.utils.encryption import EncryptionService, generate_fernet_key


@pytest.fixture(autouse=True)
def _reset_limiter():
    global_rate_limiter.reset()
    yield
    global_rate_limiter.reset()


def test_security_headers_present(client: TestClient):
    """Verify that defensive HTTP headers are attached to all API responses."""
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("X-XSS-Protection") == "1; mode=block"
    assert "default-src 'self'" in resp.headers.get("Content-Security-Policy", "")
    assert "camera=(self)" in resp.headers.get("Permissions-Policy", "")


def test_rate_limiting_on_login(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """Verify that brute-forcing login triggers 429 Too Many Requests."""
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    reset_settings()
    settings = get_settings()
    limit = settings.RATE_LIMIT_LOGIN_PER_MINUTE

    # Perform requests up to the limit
    for _ in range(limit):
        resp = client.post("/api/auth/login", json={"email": "wrong@example.com", "password": "wrongpassword"})
        assert resp.status_code == 401

    # Next request must be rate limited
    blocked_resp = client.post("/api/auth/login", json={"email": "wrong@example.com", "password": "wrongpassword"})
    assert blocked_resp.status_code == 429
    assert "Too many requests" in blocked_resp.json()["detail"]
    assert "Retry-After" in blocked_resp.headers
    reset_settings()


def test_rate_limiting_on_register(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """Verify that rapid registrations trigger 429 Too Many Requests."""
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    reset_settings()
    settings = get_settings()
    limit = settings.RATE_LIMIT_REGISTER_PER_MINUTE

    for i in range(limit):
        resp = client.post(
            "/api/auth/register",
            json={"name": f"User {i}", "email": f"user{i}_{limit}@test.com", "password": "password123"},
        )
        assert resp.status_code == 201

    # Exceeded limit
    blocked = client.post(
        "/api/auth/register",
        json={"name": "Excess User", "email": "excess@test.com", "password": "password123"},
    )
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers
    reset_settings()


def test_request_size_limit_middleware(client: TestClient):
    """Verify that oversized payloads trigger HTTP 413."""
    # Send request with content-length header exceeding max limit
    headers = {"Content-Length": "30000000"}  # 30 MB > 25 MB limit
    resp = client.post("/api/monitoring/frames", headers=headers, json={"image_b64": "A" * 20})
    assert resp.status_code == 413
    assert "Payload too large" in resp.json()["detail"]


def test_fernet_key_generation_and_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Verify Fernet key is generated and saved to isolated secrets file."""
    key_file = tmp_path / "secrets" / "fernet.key"
    monkeypatch.setenv("FERNET_KEY_FILE", str(key_file))
    monkeypatch.setenv("FERNET_KEY", "")
    reset_settings()

    service = EncryptionService()
    secret_text = "Highly Confidential Exam Submission"
    encrypted = service.encrypt(secret_text)
    assert encrypted != secret_text

    assert key_file.exists()
    saved_key = key_file.read_text(encoding="utf-8").strip()
    assert len(saved_key) > 30

    decrypted = service.decrypt(encrypted)
    assert decrypted == secret_text
    reset_settings()
