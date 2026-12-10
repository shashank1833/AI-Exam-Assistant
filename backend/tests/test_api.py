"""Full workflow integration via the REST API.

Covered: exam creation, question creation, starting an attempt, autosave,
voice answers, submission, evaluation storage, and result retrieval.
"""


def test_full_candidate_workflow(client, admin_headers, candidate_headers, sample_exam):
    exam_id = sample_exam["id"]
    q1, q2 = sample_exam["questions"]

    # candidate sees exams but reference answers are masked
    questions = client.get(f"/api/exams/{exam_id}/questions", headers=candidate_headers)
    assert questions.status_code == 200
    for q in questions.json():
        assert q["reference_answer"] == ""

    # admin sees reference answers
    admin_questions = client.get(f"/api/exams/{exam_id}/questions", headers=admin_headers)
    assert all(q["reference_answer"] for q in admin_questions.json())

    start = client.post(f"/api/exams/{exam_id}/start", headers=candidate_headers)
    assert start.status_code == 200
    attempt = start.json()
    attempt_id = attempt["id"]
    assert attempt["status"] == "in_progress"
    assert attempt["duration_seconds"] == 30 * 60
    assert attempt["question_count"] == 2
    assert attempt["total_marks"] == 15

    # restarting returns the same attempt
    again = client.post(f"/api/exams/{exam_id}/start", headers=candidate_headers)
    assert again.json()["id"] == attempt_id

    # typed answer (autosave semantics: repeated POST upserts)
    answer = client.post(
        f"/api/attempts/{attempt_id}/answers",
        headers=candidate_headers,
        json={"question_id": q1["id"], "answer_text": "First draft", "answer_source": "typed"},
    )
    assert answer.status_code == 200
    updated = client.post(
        f"/api/attempts/{attempt_id}/answers",
        headers=candidate_headers,
        json={"question_id": q1["id"], "answer_text": "Encapsulation bundles data and methods together.", "answer_source": "typed"},
    )
    assert updated.status_code == 200
    assert updated.json()["id"] == answer.json()["id"]  # same row upserted
    assert updated.json()["answer_text"] == "Encapsulation bundles data and methods together."

    # voice answer
    voice = client.post(
        f"/api/attempts/{attempt_id}/answers",
        headers=candidate_headers,
        json={"question_id": q2["id"], "answer_text": "Inheritance lets a child class reuse behavior.", "answer_source": "voice"},
    )
    assert voice.status_code == 200
    assert voice.json()["answer_source"] == "voice"

    # list answers
    listed = client.get(f"/api/attempts/{attempt_id}/answers", headers=candidate_headers)
    assert len(listed.json()) == 2

    # another candidate cannot write to this attempt
    other = client.post(
        "/api/auth/register",
        json={"name": "Intruder", "email": "intruder@test.com", "password": "password123"},
    )
    other_headers = {"Authorization": f"Bearer {other.json()['access_token']}"}
    blocked = client.post(
        f"/api/attempts/{attempt_id}/answers",
        headers=other_headers,
        json={"question_id": q1["id"], "answer_text": "hacked", "answer_source": "typed"},
    )
    assert blocked.status_code == 403

    # submit
    submit = client.post(f"/api/attempts/{attempt_id}/submit", headers=candidate_headers)
    assert submit.status_code == 200
    result = submit.json()
    assert result["total_marks"] == 15.0
    assert 0.0 <= result["marks_obtained"] <= 15.0
    assert result["attempt_id"] == attempt_id
    assert len(result["question_scores"]) == 2
    assert result["question_scores"][0]["status"] == "evaluated"

    # attempt status flips to submitted
    status_resp = client.get(f"/api/attempts/{attempt_id}", headers=candidate_headers)
    assert status_resp.json()["status"] == "submitted"
    assert status_resp.json()["remaining_seconds"] == 0

    # double submission returns the same result
    resubmit = client.post(f"/api/attempts/{attempt_id}/submit", headers=candidate_headers)
    assert resubmit.json()["marks_obtained"] == result["marks_obtained"]

    # result retrieval
    result_resp = client.get(f"/api/results/{attempt_id}", headers=candidate_headers)
    assert result_resp.status_code == 200
    assert result_resp.json()["percentage"] is not None

    # evaluation detail is fetchable
    ev = result["question_scores"][0]
    answer_id = listed.json()[0]["id"]
    detail = client.get(f"/api/evaluation/answer/{answer_id}", headers=candidate_headers)
    assert detail.status_code == 200
    assert detail.json()["final_score"] is not None


def test_question_not_in_exam_rejected(client, candidate_headers, sample_exam):
    exam_id = sample_exam["id"]
    start = client.post(f"/api/exams/{exam_id}/start", headers=candidate_headers)
    attempt_id = start.json()["id"]
    response = client.post(
        f"/api/attempts/{attempt_id}/answers",
        headers=candidate_headers,
        json={"question_id": 99999, "answer_text": "x", "answer_source": "typed"},
    )
    assert response.status_code == 400


def test_answer_length_limited(client, candidate_headers, sample_exam):
    exam_id = sample_exam["id"]
    attempt_id = client.post(f"/api/exams/{exam_id}/start", headers=candidate_headers).json()["id"]
    response = client.post(
        f"/api/attempts/{attempt_id}/answers",
        headers=candidate_headers,
        json={
            "question_id": sample_exam["questions"][0]["id"],
            "answer_text": "x" * 25000,
            "answer_source": "typed",
        },
    )
    assert response.status_code == 422


def test_submit_without_answers_marks_zero(client, candidate_headers, sample_exam):
    exam_id = sample_exam["id"]
    attempt_id = client.post(f"/api/exams/{exam_id}/start", headers=candidate_headers).json()["id"]
    submit = client.post(f"/api/attempts/{attempt_id}/submit", headers=candidate_headers)
    assert submit.status_code == 200
    body = submit.json()
    assert body["marks_obtained"] == 0.0
    assert all(qs["status"] == "unanswered" for qs in body["question_scores"])


def test_exam_not_found(client, candidate_headers):
    assert client.post("/api/exams/999999/start", headers=candidate_headers).status_code == 404
    assert client.get("/api/exams/999999", headers=candidate_headers).status_code == 404


def test_reference_answer_hidden_in_attempt_questions(client, candidate_headers, sample_exam):
    exam_id = sample_exam["id"]
    attempt_id = client.post(f"/api/exams/{exam_id}/start", headers=candidate_headers).json()["id"]
    questions = client.get(f"/api/attempts/{attempt_id}/questions", headers=candidate_headers)
    assert questions.status_code == 200
    assert all(q["reference_answer"] == "" for q in questions.json())