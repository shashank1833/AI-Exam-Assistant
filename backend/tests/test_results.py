"""Admin results/review endpoints and examiner override tests."""


def _submit_exam(client, candidate_headers, sample_exam, answers=None):
    exam_id = sample_exam["id"]
    attempt = client.post(f"/api/exams/{exam_id}/start", headers=candidate_headers).json()
    q1, q2 = sample_exam["questions"]
    default = {
        q1["id"]: "Encapsulation bundles data and methods and controls access to internals.",
        q2["id"]: "Inheritance allows code reuse through parent-child class relationships.",
    }
    for qid, text in (answers or default).items():
        client.post(
            f"/api/attempts/{attempt['id']}/answers",
            headers=candidate_headers,
            json={"question_id": qid, "answer_text": text, "answer_source": "typed"},
        )
    result = client.post(f"/api/attempts/{attempt['id']}/submit", headers=candidate_headers)
    assert result.status_code == 200, result.text
    return attempt, result.json()


def test_admin_results_overview(client, admin_headers, candidate_headers, sample_exam):
    _submit_exam(client, candidate_headers, sample_exam)
    response = client.get("/api/admin/results", headers=admin_headers)
    assert response.status_code == 200
    rows = response.json()
    assert len(rows) >= 1
    row = rows[0]
    assert row["candidate_email"]
    assert row["exam_title"] == sample_exam["title"]
    assert row["total_marks"] == 15.0
    assert row["percentage"] is not None
    assert row["final_status"] in {"submitted", "expired", "completed", "flagged", "in_review"}
    assert row["suspicious_event_count"] >= 0


def test_admin_attempt_detail_shows_evaluations(
    client, admin_headers, candidate_headers, sample_exam
):
    attempt, _ = _submit_exam(client, candidate_headers, sample_exam)
    detail = client.get(f"/api/admin/attempts/{attempt['id']}", headers=admin_headers)
    assert detail.status_code == 200
    body = detail.json()
    assert len(body["evaluations"]) == 2
    assert body["monitoring_events"] == []
    for ev in body["evaluations"]:
        assert ev["reference_answer"]  # admin sees the reference answer
        assert ev["candidate_answer"]
        assert ev["evaluation"] is not None
        e = ev["evaluation"]
        assert 0.0 <= e["semantic_score"] <= 1.0
        assert e["feedback"]


def test_candidate_cannot_read_admin_endpoints(client, candidate_headers):
    assert client.get("/api/admin/results", headers=candidate_headers).status_code == 403
    assert client.get("/api/admin/stats", headers=candidate_headers).status_code == 403
    assert client.get("/api/admin/attempts/1", headers=candidate_headers).status_code == 403


def test_admin_stats_endpoint(client, admin_headers, candidate_headers, sample_exam):
    _submit_exam(client, candidate_headers, sample_exam)
    response = client.get("/api/admin/stats", headers=admin_headers)
    assert response.status_code == 200
    stats = response.json()
    assert stats["total_exams"] >= 1
    assert stats["total_candidates"] >= 1
    assert stats["completed_attempts"] >= 1
    assert stats["average_score"] is not None
    assert stats["suspicious_events"] >= 0


def test_examiner_override_updates_result(client, admin_headers, candidate_headers, sample_exam):
    attempt, result = _submit_exam(client, candidate_headers, sample_exam)
    first_score = result["question_scores"][0]
    assert first_score["status"] == "evaluated"

    qid = first_score["question_id"]
    detail = client.get(f"/api/admin/attempts/{attempt['id']}", headers=admin_headers).json()
    evaluation_id = next(
        ev["evaluation"]["id"] for ev in detail["evaluations"] if ev["question_id"] == qid
    )

    override = client.put(
        f"/api/admin/evaluations/{evaluation_id}/override",
        headers=admin_headers,
        json={"marks_awarded": 9.5, "note": "Examiner review: substantial coverage."},
    )
    assert override.status_code == 200
    assert override.json()["overridden"] is True
    assert override.json()["marks_awarded"] == 9.5

    refreshed = client.get(f"/api/results/{attempt['id']}", headers=candidate_headers).json()
    assert refreshed["question_scores"][0]["marks_awarded"] == 9.5
    assert refreshed["question_scores"][0]["status"] == "overridden"


def test_monitoring_events_flow(client, admin_headers, candidate_headers, sample_exam):
    exam_id = sample_exam["id"]
    attempt_id = client.post(f"/api/exams/{exam_id}/start", headers=candidate_headers).json()["id"]

    # client-side focus events
    reported = client.post(
        "/api/monitoring/events",
        headers=candidate_headers,
        json=[{"event_type": "WINDOW_FOCUS_LOST", "confidence": 0.9, "metadata": {"window": "browser"}}],
    )
    assert reported.status_code == 200
    assert reported.json()[0]["event_type"] == "WINDOW_FOCUS_LOST"

    # server-side frame analysis (synthetic black frame -> no face)
    import base64

    import cv2
    import numpy as np

    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    ok, encoded = cv2.imencode(".jpg", frame)
    assert ok
    b64 = base64.b64encode(encoded.tobytes()).decode("ascii")
    analyzed = client.post(
        "/api/monitoring/frames",
        headers=candidate_headers,
        json={"image_b64": b64, "attempt_id": attempt_id},
    )
    assert analyzed.status_code == 200
    assert analyzed.json()["face_detected"] is False
    assert analyzed.json()["analyzed"] is True

    # invalid event types rejected
    invalid = client.post(
        "/api/monitoring/events",
        headers=candidate_headers,
        json=[{"event_type": "PROVEN_CHEATING", "confidence": 1.0}],
    )
    assert invalid.status_code == 422

    # admin review shows the events
    events = client.get(f"/api/attempts/{attempt_id}/monitoring-events", headers=admin_headers)
    assert events.status_code == 200
    types = {e["event_type"] for e in events.json()}
    assert "WINDOW_FOCUS_LOST" in types


def test_flagged_when_many_suspicious_events(client, admin_headers, candidate_headers, sample_exam):
    from app.db import database
    from app.db.models import MonitoringEvent

    exam_id = sample_exam["id"]
    attempt_id = client.post(f"/api/exams/{exam_id}/start", headers=candidate_headers).json()["id"]
    db = database.SessionLocal()
    try:
        for _ in range(5):
            db.add(
                MonitoringEvent(
                    attempt_id=attempt_id,
                    event_type="NO_FACE",
                    confidence=0.9,
                    event_metadata={"source": "server", "verified": True},
                )
            )
        db.commit()
    finally:
        db.close()
    q1, q2 = sample_exam["questions"]
    for qid in (q1["id"], q2["id"]):
        client.post(
            f"/api/attempts/{attempt_id}/answers",
            headers=candidate_headers,
            json={"question_id": qid, "answer_text": "Some answer given for this question.", "answer_source": "typed"},
        )
    result = client.post(f"/api/attempts/{attempt_id}/submit", headers=candidate_headers).json()
    admin_view = client.get(f"/api/admin/results", headers=admin_headers).json()
    row = next(r for r in admin_view if r["attempt_id"] == attempt_id)
    assert row["suspicious_event_count"] >= 5
    assert result["final_status"] == "flagged"