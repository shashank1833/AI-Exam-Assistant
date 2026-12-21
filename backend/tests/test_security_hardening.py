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


def test_rate_limit_ignores_xff_spoofing_by_default(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """Verify attackers cannot bypass login rate limits by rotating X-Forwarded-For."""
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "false")
    reset_settings()
    limit = get_settings().RATE_LIMIT_LOGIN_PER_MINUTE

    for i in range(limit):
        resp = client.post(
            "/api/auth/login",
            headers={"X-Forwarded-For": f"10.0.0.{i + 1}"},
            json={"email": "wrong@example.com", "password": "wrongpassword"},
        )
        assert resp.status_code == 401

    blocked = client.post(
        "/api/auth/login",
        headers={"X-Forwarded-For": "10.0.0.99"},
        json={"email": "wrong@example.com", "password": "wrongpassword"},
    )
    assert blocked.status_code == 429
    reset_settings()


def test_production_rejects_default_secrets(monkeypatch: pytest.MonkeyPatch):
    """Verify production mode fails closed if default SECRET_KEY or ADMIN_PASSWORD is used."""
    from app.main import _validate_production_settings

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("SECRET_KEY", "dev-secret-key-change-me-in-production")
    reset_settings()
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        _validate_production_settings()

    monkeypatch.setenv("SECRET_KEY", "a-very-strong-random-production-secret-key-12345")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin123")
    reset_settings()
    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
        _validate_production_settings()
    reset_settings()


def test_token_rotation_and_logout_revocation(client: TestClient, candidate_headers: dict[str, str]):
    """Verify /auth/refresh rotates jti and revokes the old token, and /auth/logout revokes it."""
    refresh_resp = client.post("/api/auth/refresh", headers=candidate_headers)
    assert refresh_resp.status_code == 200
    new_token = refresh_resp.json()["access_token"]
    new_headers = {"Authorization": f"Bearer {new_token}"}

    # Old token must now be rejected
    old_me = client.get("/api/auth/me", headers=candidate_headers)
    assert old_me.status_code == 401

    # New token works, then logout revokes it
    assert client.get("/api/auth/me", headers=new_headers).status_code == 200
    assert client.post("/api/auth/logout", headers=new_headers).status_code == 204
    assert client.get("/api/auth/me", headers=new_headers).status_code == 401


def test_put_answer_blocked_after_submit(
    client: TestClient, candidate_headers: dict[str, str], admin_headers: dict[str, str]
):
    """Verify PUT /answers/{id} cannot modify an answer after the attempt is submitted."""
    exam = client.post(
        "/api/exams",
        headers=admin_headers,
        json={"title": "Sec Exam", "description": "desc", "duration_minutes": 15, "total_marks": 10},
    ).json()
    q = client.post(
        f"/api/exams/{exam['id']}/questions",
        headers=admin_headers,
        json={"question_text": "Explain security?", "reference_answer": "Security protects assets.", "marks": 10},
    ).json()
    attempt = client.post(f"/api/exams/{exam['id']}/start", headers=candidate_headers).json()
    ans = client.post(
        f"/api/attempts/{attempt['id']}/answers",
        headers=candidate_headers,
        json={"question_id": q["id"], "answer_text": "Initial answer", "answer_source": "typed"},
    ).json()
    assert client.post(f"/api/attempts/{attempt['id']}/submit", headers=candidate_headers).status_code == 200

    put_resp = client.put(
        f"/api/answers/{ans['id']}",
        headers=candidate_headers,
        json={"answer_text": "Tampered after submit", "answer_source": "typed"},
    )
    assert put_resp.status_code == 409


def test_sensitive_columns_encrypted_at_rest(
    client: TestClient, candidate_headers: dict[str, str], admin_headers: dict[str, str]
):
    """Verify reference_answer and answer_text are encrypted in the raw DB while readable via ORM."""
    from sqlalchemy import text
    from app.db import database

    secret_ref = "Confidential reference answer text 12345"
    secret_ans = "Confidential candidate answer text 67890"
    exam = client.post(
        "/api/exams",
        headers=admin_headers,
        json={"title": "Enc Exam", "description": "desc", "duration_minutes": 15, "total_marks": 10},
    ).json()
    q = client.post(
        f"/api/exams/{exam['id']}/questions",
        headers=admin_headers,
        json={"question_text": "Explain encryption?", "reference_answer": secret_ref, "marks": 10},
    ).json()
    attempt = client.post(f"/api/exams/{exam['id']}/start", headers=candidate_headers).json()
    ans = client.post(
        f"/api/attempts/{attempt['id']}/answers",
        headers=candidate_headers,
        json={"question_id": q["id"], "answer_text": secret_ans, "answer_source": "typed"},
    ).json()

    db = database.SessionLocal()
    try:
        raw_ref = db.execute(
            text("SELECT reference_answer FROM questions WHERE id = :id"), {"id": q["id"]}
        ).scalar_one()
        raw_ans = db.execute(
            text("SELECT answer_text FROM answers WHERE id = :id"), {"id": ans["id"]}
        ).scalar_one()
    finally:
        db.close()

    assert raw_ref != secret_ref and raw_ref.startswith("gAAAAA")
    assert raw_ans != secret_ans and raw_ans.startswith("gAAAAA")
    assert q["reference_answer"] == secret_ref
    assert ans["answer_text"] == secret_ans


def test_encrypted_text_fails_clearly_on_corrupt_ciphertext():
    """Verify EncryptedText raises ValueError on corrupted Fernet tokens instead of returning ciphertext."""
    from app.db.models import EncryptedText

    col = EncryptedText()
    with pytest.raises(ValueError):
        col.process_result_value("gAAAAABcorrupted_invalid_fernet_token", None)
    # Legacy unencrypted values still pass through
    assert col.process_result_value("legacy plain text", None) == "legacy plain text"


def test_client_monitoring_events_untrusted_and_cannot_auto_flag(
    client: TestClient, candidate_headers: dict[str, str], admin_headers: dict[str, str]
):
    """Verify client events reject server-only types and cannot alone trigger automatic flagging."""
    exam = client.post(
        "/api/exams",
        headers=admin_headers,
        json={"title": "Flag Exam", "description": "desc", "duration_minutes": 15, "total_marks": 10},
    ).json()
    q = client.post(
        f"/api/exams/{exam['id']}/questions",
        headers=admin_headers,
        json={"question_text": "Explain flags?", "reference_answer": "Flags mark suspicious runs.", "marks": 10},
    ).json()
    attempt = client.post(f"/api/exams/{exam['id']}/start", headers=candidate_headers).json()

    # Server-only event type must be rejected
    bad_ev = client.post(
        "/api/monitoring/events",
        headers=candidate_headers,
        json=[{"event_type": "NO_FACE", "confidence": 0.99}],
    )
    assert bad_ev.status_code in (400, 422)

    # Allowed client events are stored as unverified and do not auto-flag
    for _ in range(4):
        ok_ev = client.post(
            "/api/monitoring/events",
            headers=candidate_headers,
            json=[{"event_type": "WINDOW_FOCUS_LOST", "confidence": 1.0}],
        )
        assert ok_ev.status_code == 200
        assert ok_ev.json()[0]["metadata"]["verified"] is False

    client.post(
        f"/api/attempts/{attempt['id']}/answers",
        headers=candidate_headers,
        json={"question_id": q["id"], "answer_text": "Flags mark suspicious runs.", "answer_source": "typed"},
    )
    res = client.post(f"/api/attempts/{attempt['id']}/submit", headers=candidate_headers).json()
    assert res["suspicious_event_count"] == 0
    assert res["final_status"] == "completed"


def test_exam_locked_during_active_attempt_and_override_bounded(
    client: TestClient, candidate_headers: dict[str, str], admin_headers: dict[str, str]
):
    """Verify exam edits are blocked during in-progress attempts and overrides cannot exceed max_marks."""
    exam = client.post(
        "/api/exams",
        headers=admin_headers,
        json={"title": "Locked Exam", "description": "desc", "duration_minutes": 20, "total_marks": 10},
    ).json()
    q = client.post(
        f"/api/exams/{exam['id']}/questions",
        headers=admin_headers,
        json={"question_text": "What is locking?", "reference_answer": "Locking prevents concurrent edits.", "marks": 10},
    ).json()
    attempt = client.post(f"/api/exams/{exam['id']}/start", headers=candidate_headers).json()

    # Admin cannot modify exam or add questions while attempt is in_progress
    assert (
        client.put(f"/api/exams/{exam['id']}", headers=admin_headers, json={"duration_minutes": 5}).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/exams/{exam['id']}/questions",
            headers=admin_headers,
            json={"question_text": "Extra?", "reference_answer": "Extra.", "marks": 5},
        ).status_code
        == 409
    )

    client.post(
        f"/api/attempts/{attempt['id']}/answers",
        headers=candidate_headers,
        json={"question_id": q["id"], "answer_text": "Locking prevents concurrent edits.", "answer_source": "typed"},
    )
    client.post(f"/api/attempts/{attempt['id']}/submit", headers=candidate_headers)

    detail = client.get(f"/api/admin/attempts/{attempt['id']}", headers=admin_headers).json()
    ev_id = detail["evaluations"][0]["evaluation"]["id"]
    over_resp = client.put(
        f"/api/admin/evaluations/{ev_id}/override",
        headers=admin_headers,
        json={"marks_awarded": 15.0, "note": "Too high"},
    )
    assert over_resp.status_code == 400


def test_revoked_token_persists_across_memory_clear(client: TestClient, candidate_headers: dict[str, str]):
    """Verify logout revocation is persisted in DB even if in-memory cache is cleared."""
    from app.core.security import _REVOKED_LOCK, _REVOKED_TOKENS

    assert client.post("/api/auth/logout", headers=candidate_headers).status_code == 204
    with _REVOKED_LOCK:
        _REVOKED_TOKENS.clear()
    assert client.get("/api/auth/me", headers=candidate_headers).status_code == 401
