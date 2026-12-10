# API Reference

Base URL: `http://localhost:8000/api` — interactive docs at `/docs`.

All endpoints except `register`, `login` and `health` require:

```
Authorization: Bearer <access_token>
```

Admin-only endpoints return `403` for candidate tokens. Validation failures
return `422` with FastAPI detail; business failures return `4xx` with
`{"detail": "message"}`.

## Authentication

### POST /auth/register — create a candidate account

```json
{ "name": "Jane Doe", "email": "jane@example.com", "password": "secretpass1" }
```

`role` is fixed to `candidate` for public registration. Returns `TokenResponse` (201).

### POST /auth/login

```json
{ "email": "jane@example.com", "password": "secretpass1" }
```

Returns:

```json
{
  "access_token": "eyJhbGciOi...",
  "token_type": "bearer",
  "user": { "id": 1, "name": "Jane Doe", "email": "jane@example.com",
            "role": "candidate", "is_active": true, "created_at": "..." }
}
```

### GET /auth/me — current user

## Exams (admin manages, candidates list/start)

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | /exams | all | List exams (candidate view: no questions) |
| POST | /exams | admin | Create exam `{title, description, duration_minutes, total_marks}` |
| GET | /exams/{id} | all | Exam detail |
| PUT | /exams/{id} | admin | Update exam |
| DELETE | /exams/{id} | admin | Delete exam and questions |
| POST | /exams/{id}/start | candidate | Start an attempt; returns `AttemptStart` |

`AttemptStart`: `{id, exam_id, started_at, status, expires_at, duration_seconds, total_marks, question_count}`.

Starting an exam while an in-progress attempt exists continues that attempt
(instead of creating a second one).

## Questions

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | /exams/{exam_id}/questions | admin | Full list including reference answers |
| POST | /exams/{exam_id}/questions | admin | Add question `{question_text, reference_answer, marks, question_type}` |
| PUT | /questions/{id} | admin | Update question |
| DELETE | /questions/{id} | admin | Delete question |

Candidate-visible question lists (`GET /attempts/{id}/questions`) **mask**
`reference_answer`.

## Attempts

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | /attempts/{id} | owner | Status: `{status, remaining_seconds, is_expired, expires_at, ...}` |
| GET | /attempts/{id}/questions | owner | Questions for the attempt (no reference answers) |
| GET | /attempts/{id}/answers | owner | Saved answers |
| POST | /attempts/{id}/answers | owner | Upsert `{question_id, answer_text, answer_source: typed\|voice}` |
| POST | /attempts/{id}/submit | owner | Submit → evaluates all answers, creates Result |

Submitting an expired attempt is accepted (marked `expired`); submitting a
`submitted` attempt is idempotent.

## Evaluation

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| POST | /evaluation/{answer_id}/score | admin | Score a single answer immediately |
| GET | /evaluation/{answer_id} | owner/admin | Scores + feedback for one answer |
| PUT | /admin/evaluations/{id}/override | admin | Manual override |

Override payload:

```json
{ "marks_awarded": 7.0, "note": "Manual override by examiner" }
```

`marks_awarded` is required (`>= 0`); `note` is optional. The override updates
the Evaluation row (`overridden=true`) and the attempt's Result summary.

## Speech

| Method | Path | Description |
|--------|------|-------------|
| GET | /speech/status | `{provider, available, max_record_seconds}` |
| POST | /speech/transcribe | `{audio_b64}` → `{transcript, confidence, provider}` |
| POST | /speech/record | `{duration_seconds}` records from the microphone → `{transcript, ...}` |

The `mock` provider returns a fixed transcript (used by tests and offline
environments). The web UI prefers the browser's Web Speech API and only calls
these endpoints as a fallback.

## Monitoring

| Method | Path | Description |
|--------|------|-------------|
| POST | /monitoring/frames | Analyze one webcam frame |
| POST | /monitoring/events | Log events: `[\{"event_type", "confidence", "metadata"\}]` |
| GET | /monitoring/events | List events (current attempt) |
| GET | /attempts/{id}/monitoring-events | Owner/admin: events for a specific attempt |

`POST /monitoring/frames` body:

```json
{ "image_b64": "<base64 JPEG>", "attempt_id": 1 }
```

Response:

```json
{
  "analyzed": true,
  "face_detected": false,
  "face_count": 0,
  "confidence": 0.0,
  "alert": null,
  "message": "No face detected."
}
```

Event types: `FACE_DETECTED`, `FACE_NOT_DETECTED`, `MULTIPLE_FACES`,
`CAMERA_INTERRUPTION`, `WINDOW_FOCUS_LOST`, `SUSPICIOUS_MOVEMENT`.

## Results

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | /results/{attempt_id} | owner | Full result: totals, per-question scores, strengths/improvements |
| GET | /admin/results | admin | Overview table (filterable by `final_status`, `q`) |
| GET | /admin/stats | admin | Aggregates: exams, candidates, completed, avg score, suspicious events, flagged |
| GET | /admin/attempts/{attempt_id} | admin | Detail: evaluations side-by-side + monitoring timeline |

`GET /results/{id}` highlights:

```json
{
  "attempt_id": 1,
  "exam_title": "Object-Oriented Programming Concepts",
  "total_marks": 20.0,
  "marks_obtained": 15.5,
  "percentage": 77.5,
  "final_status": "completed",
  "suspicious_event_count": 0,
  "evaluation_status": "completed",
  "question_scores": [
    { "question_id": 1, "question_text": "...", "marks_awarded": 8.0, "max_marks": 10.0,
      "semantic_score": 0.72, "concept_score": 0.65, "relevance_score": 0.8,
      "feedback": "...", "status": "evaluated" }
  ],
  "strengths": ["Clear and structured explanation."],
  "improvements": ["Elaborate on the distinction between encapsulation and abstraction."]
}
```

## System

### GET /health

```json
{ "status": "ok", "app": "AI Exam Assistant", "version": "1.0.0" }
```