"""Shared pytest fixtures.

Tests use a throwaway SQLite database and the lightweight scikit fallback
embedder so no large ML models are downloaded during the test run.
"""
from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path

import pytest

# Deterministic, offline configuration for the whole test session.
os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/test.db")
os.environ["EMBEDDING_BACKEND"] = "scikit"
os.environ["SPEECH_PROVIDER"] = "mock"
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["SECRET_KEY"] = "test-secret-key-32-bytes-minimum-security!!"
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ.setdefault("FERNET_KEY", "")
os.environ.setdefault("FERNET_KEY_FILE", str(Path(tempfile.mkdtemp()) / "fernet.key"))

logging.disable(logging.CRITICAL)

from app.core.config import reset_settings  # noqa: E402
from app.db.database import create_tables, reset_engine  # noqa: E402

reset_settings()


@pytest.fixture(scope="session")
def db_path(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("data") / "test.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{path}"
    reset_settings()
    reset_engine(f"sqlite:///{path}")
    return path


@pytest.fixture(scope="session")
def client(db_path):
    from fastapi.testclient import TestClient

    from app.main import _seed_admin, _seed_demo_exam, app

    create_tables()
    _seed_admin()
    _seed_demo_exam()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def admin_tokens(client) -> dict:
    """Return an access token for the seeded administrator."""
    response = client.post(
        "/api/auth/login",
        json={"email": "admin@example.com", "password": "admin123"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture()
def admin_headers(admin_tokens) -> dict:
    return dict(admin_tokens)


@pytest.fixture()
def candidate_headers(client) -> dict:
    """Register a throwaway candidate and return auth headers."""
    import random

    email = f"candidate_{random.randint(0, 10**6)}@test.com"
    response = client.post(
        "/api/auth/register",
        json={"name": "Test Candidate", "email": email, "password": "password123"},
    )
    assert response.status_code == 201, response.text
    return {
        "Authorization": f"Bearer {response.json()['access_token']}",
        "_email": email,
    }


@pytest.fixture()
def sample_exam(client, admin_headers) -> dict:
    """Admin-created exam with two subjective questions."""
    exam_resp = client.post(
        "/api/exams",
        headers=admin_headers,
        json={
            "title": "OOP Basics",
            "description": "Test exam",
            "duration_minutes": 30,
            "total_marks": 0,
        },
    )
    assert exam_resp.status_code == 201, exam_resp.text
    exam = exam_resp.json()

    q1 = client.post(
        f"/api/exams/{exam['id']}/questions",
        headers=admin_headers,
        json={
            "question_text": "Explain encapsulation in OOP.",
            "reference_answer": (
                "Encapsulation bundles data and methods together and restricts direct "
                "access to internal components."
            ),
            "marks": 10,
            "question_type": "subjective",
        },
    )
    q2 = client.post(
        f"/api/exams/{exam['id']}/questions",
        headers=admin_headers,
        json={
            "question_text": "What is inheritance in OOP?",
            "reference_answer": "Inheritance allows a child class to reuse behavior from a parent class.",
            "marks": 5,
            "question_type": "subjective",
        },
    )
    assert q1.status_code == 201, q1.text
    assert q2.status_code == 201, q2.text
    return {**exam, "questions": [q1.json(), q2.json()]}