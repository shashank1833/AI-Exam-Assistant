"""CORS and CSRF verification test suite.

Validates that cross-origin resource sharing policies and cross-site request
forgery mitigations are strictly enforced across all API endpoints.
"""
from __future__ import annotations

from fastapi.testclient import TestClient


def test_cors_allowed_origin_header(client: TestClient):
    """Whitelisted origin receives Access-Control-Allow-Origin and credentials headers."""
    response = client.get(
        "/api/health",
        headers={"Origin": "http://localhost:5173"},
    )
    assert response.status_code == 200
    assert response.headers.get("Access-Control-Allow-Origin") == "http://localhost:5173"
    assert response.headers.get("Access-Control-Allow-Credentials") == "true"


def test_cors_alternate_allowed_origin(client: TestClient):
    """Secondary whitelisted origin receives appropriate CORS headers."""
    response = client.get(
        "/api/health",
        headers={"Origin": "http://localhost:3000"},
    )
    assert response.status_code == 200
    assert response.headers.get("Access-Control-Allow-Origin") == "http://localhost:3000"


def test_cors_disallowed_origin_rejected(client: TestClient):
    """Untrusted cross-origin requests do NOT receive an allow-origin header matching the attacker."""
    response = client.get(
        "/api/health",
        headers={"Origin": "https://malicious-attacker.com"},
    )
    assert response.status_code == 200
    # Starlette CORSMiddleware will not set Access-Control-Allow-Origin for unauthorized origins
    assert response.headers.get("Access-Control-Allow-Origin") != "https://malicious-attacker.com"


def test_cors_preflight_options_request(client: TestClient):
    """Preflight OPTIONS request returns whitelisted methods and headers."""
    response = client.options(
        "/api/auth/login",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("Access-Control-Allow-Origin") == "http://localhost:5173"
    allow_methods = response.headers.get("Access-Control-Allow-Methods", "")
    assert "POST" in allow_methods
    assert "GET" in allow_methods
    assert "DELETE" in allow_methods
    allow_headers = response.headers.get("Access-Control-Allow-Headers", "")
    assert "authorization" in allow_headers.lower()
    assert "content-type" in allow_headers.lower()


def test_cors_exposed_rate_limit_headers(client: TestClient):
    """Actual cross-origin response exposes RateLimit and Retry-After headers to the frontend."""
    response = client.post(
        "/api/auth/login",
        json={"email": "wrong@example.com", "password": "wrongpassword"},
        headers={"Origin": "http://localhost:5173"},
    )
    expose_headers = response.headers.get("Access-Control-Expose-Headers", "").lower()
    assert "retry-after" in expose_headers
    assert "x-ratelimit-limit" in expose_headers


def test_csrf_token_based_architecture_guarantees(client: TestClient):
    """Verify that protected state-mutating endpoints reject unauthenticated or cookie-only requests.
    
    Because the API strictly utilizes Authorization: Bearer <JWT> headers rather than ambient
    browser cookies, CSRF attacks cannot succeed without the attacker stealing the in-memory token.
    """
    # Attempting to access protected resource with no Authorization header
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401
    assert "detail" in resp.json()

    # Attempting to mutate state (e.g. submit answer) with spoofed ambient cookies is rejected
    resp_mutate = client.post(
        "/api/attempts/1/answers",
        json={"question_id": 1, "answer_text": "forged CSRF payload"},
        cookies={"session_id": "forged-ambient-cookie"},
    )
    assert resp_mutate.status_code == 401
