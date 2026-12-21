"""Tests for operational readiness: health/metrics, request logging, migrations, and DB backup/restore."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.db.migrations import applied_versions, downgrade, upgrade
from scripts.backup_db import backup_sqlite, restore_sqlite


def test_health_reports_database_status_and_request_id(client: TestClient):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database"] == "connected"
    assert resp.headers.get("X-Request-ID")


def test_metrics_requires_admin_and_tracks_requests(
    client: TestClient, candidate_headers: dict[str, str], admin_headers: dict[str, str]
):
    assert client.get("/api/metrics", headers=candidate_headers).status_code == 403
    client.get("/api/health")
    resp = client.get("/api/metrics", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_requests"] >= 2
    assert "avg_latency_ms" in data
    assert "status_counts" in data


def test_database_migrations_upgrade_and_downgrade(tmp_path: Path):
    db_file = tmp_path / "mig_test.db"
    eng = create_engine(f"sqlite:///{db_file}")
    try:
        assert applied_versions(eng) == []
        assert upgrade(eng) == [1]
        assert applied_versions(eng) == [1]
        # Idempotent re-run
        assert upgrade(eng) == []
        assert downgrade(eng, target=0) == [1]
        assert applied_versions(eng) == []
    finally:
        eng.dispose()


def test_sqlite_online_backup_and_restore(tmp_path: Path):
    src_db = tmp_path / "live.db"
    backup_dir = tmp_path / "backups"
    with sqlite3.connect(str(src_db)) as conn:
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO items (name) VALUES ('exam-1')")
        conn.commit()

    snap = backup_sqlite(src_db, backup_dir)
    assert snap.exists()

    # Mutate live DB, then restore from snapshot
    with sqlite3.connect(str(src_db)) as conn:
        conn.execute("DELETE FROM items")
        conn.commit()

    restore_sqlite(snap, src_db)
    with sqlite3.connect(str(src_db)) as conn:
        rows = conn.execute("SELECT name FROM items").fetchall()
    assert rows == [("exam-1",)]
