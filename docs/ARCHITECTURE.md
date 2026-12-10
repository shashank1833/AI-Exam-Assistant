# Architecture

## System overview

```
┌────────────────────────────┐         ┌──────────────────────────────┐
│  React SPA (Vite :5173)    │  /api   │  FastAPI backend (:8000)     │
│  · AuthContext + JWT       │ ──────► │  · routers under /api        │
│  · Exam-taking flow        │  proxy  │  · services layer            │
│  · Web Speech API (voice)  │         │  · AI pipeline               │
│  · Webcam → canvas frames  │         │  · SQLAlchemy ORM            │
└────────────────────────────┘         └──────────────┬───────────────┘
                                                      │
                                                     SQLite
                                              (backend/data/exam_assistant.db)
```

### Backend layers

| Layer | Location | Responsibility |
|-------|----------|----------------|
| API | `app/api/*.py` | HTTP contracts, auth dependency (`require_admin` / `get_current_user`), request/response (de)serialization |
| Service | `app/services/*.py` | Business logic: attempt lifecycle, evaluation orchestration, result aggregation, monitoring state machine |
| AI | `app/ai/*.py` | Text normalization, embedding providers, similarity math, semantic evaluator |
| Data | `app/db/` | SQLAlchemy models, Pydantic schemas, engine/session wiring |
| Core | `app/core/` | Pydantic-settings config, logging, security (JWT + bcrypt) |

## The AI evaluation pipeline

```
compose_result_response (submit)
        │
        ▼
evaluation_service.evaluate_and_save (per answer)
        │
        ├─ text_processor.normalize_text              lowercase, collapse whitespace/punctuation
        ├─ split into sentences (answer)              for fine-grained similarity scoring
        ├─ semantic_score = max pairwise cosine       answer sentences vs reference (0..1)
        │      embeddings via model_manager:
        │        EMBEDDING_BACKEND=auto →
        │          sentence-transformers (all-MiniLM-L6-v2) if installable
        │          else scikit TF-IDF fallback (deterministic, offline)
        ├─ concept_score   = weighted keyword hit rate  (extracted concepts vs answer)
        ├─ relevance_score = cosine of normalized text vectors + relative length factor
        └─ composite final = 0.60·semantic + 0.25·concept + 0.15·relevance
              (weights configurable via SEMANTIC_WEIGHT / CONCEPT_WEIGHT / RELEVANCE_WEIGHT)
        │
        ▼
feedback_service      → strengths / improvements lists  (rule-based, stored in evaluation metadata)
```

Scoring rules:

- `marks_awarded = round(final_score × max_marks, 2)`.
- Empty answers score 0 with feedback "No answer was submitted…" (status `unanswered`).
- Evaluation failures never abort submission — the question is marked `pending_review` and the whole attempt becomes `in_review`.

## Attempt & result flow

1. `POST /api/exams/{id}/start` creates an `Attempt` with `expires_at = now + duration`.
2. Answers are upserted per question (`POST /attempts/{id}/answers`); the SPA autosaves every keystroke (900 ms debounce).
3. `POST /attempts/{id}/submit` (or expiration via `attempt.is_expired`):
   - every question is evaluated,
   - the `Result` is built: totals, percentage, per-question scores, strengths/improvements, monitoring-event count,
   - `final_status` = `flagged` if events ≥ threshold, `in_review` if anything is pending, else `completed`.
4. `attempt.result` is assigned through the relationship (`attempt.result = Result()`) so both sides of the backref stay consistent.

## Monitoring design

- `FaceDetector` resolves the Haar cascade in this order: `FACE_CASCADE_PATH` → `cv2.data.haarcascades` (bundled with opencv-python < 5) → `models/haarcascade_frontalface_default.xml` in the repo.
- `POST /api/monitoring/frames` receives a **base64 JPEG**, decodes, downscales to grayscale, runs the detector, and returns a `FrameStatus`. Raw frames are analyzed in memory and discarded — footage is never persisted unless `RECORDING_ENABLED=true`.
- Event emission uses **grace periods + cooldown** to avoid noise:
  - face missing must persist ≥ `MONITORING_NO_FACE_GRACE_SECONDS`,
  - multiple faces ≥ `MONITORING_MULTI_FACE_GRACE_SECONDS`,
  - each event type has a `MONITORING_EVENT_COOLDOWN_SECONDS` window,
  - the frontend additionally reports `WINDOW_FOCUS_LOST` when the tab loses focus.
- Events are stored per attempt (`monitoring_events` / `event_metadata` column) and count toward the suspicion threshold.

## Speech pipeline

- In the browser: **Web Speech API** (if available) transcribes speech directly into the answer field.
- Server endpoints (`/api/speech/record`, `/api/speech/transcribe`) record via `sounddevice` at 16 kHz and transcribe with `SpeechRecognition` → Google Web Speech API (`SPEECH_PROVIDER=google`). A `mock` provider returns deterministic text for tests/offline environments.
- Every answer records its source (`typed` | `voice`) for examiner transparency.

## Data model (core entities)

`User` ← `Attempt` ← `Answer` → `Question` → `Exam`
       ↳  `MonitoringEvent` →  `attempt_id`
`Attempt` 1:1 `Result` (denormalized summary JSON)
`Answer` 1:1 `Evaluation` (scores + override state)

Notable mappings:

- `MonitoringEvent.event_metadata` maps to the SQL column `metadata` (SQLAlchemy reserves the name `metadata` on declarative models).
- `Evaluation.evaluation_metadata` stores feedback bundles (strengths/improvements) produced by the AI pipeline.
- Result fields are denormalized (`evaluation_summary` JSON) so candidate results and admin overviews are cheap reads.

## Security

- Passwords: bcrypt (`hash_password` / `verify_password`).
- Sessions: JWT (HS256) with configurable expiry; role embedded in the token.
- Sensitive data at rest: Fernet symmetric encryption helpers (`app/utils/encryption.py`) with a key auto-generated into `data/fernet.key` when `FERNET_KEY` is absent.
- Questions: reference answers are masked in candidate-visible responses.
- Monitoring input is size-limited (JPEG base64 capped) and frames are not retained.
- CORS is restricted to configured origins (`CORS_ORIGINS`).

## Frontend architecture

- `services/api.ts` — thin fetch wrapper injecting `Authorization`; throws `ApiError` with the FastAPI `detail` message.
- `context/AuthContext.tsx` — persists the token in `localStorage`, exposes `login/logout/register`, refreshes `/auth/me` on boot.
- `pages/ExamTaking.tsx` — the core SPA page: server-driven countdown, 900 ms autosave with "Saved ✓" indicator, question map, voice toggle, and a webcam panel posting a frame every 2 s (`FRAME_INTERVAL_MS`); on blur it logs `WINDOW_FOCUS_LOST` once per focus cycle.
- Admin pages: exam CRUD, question CRUD with reference answers, results table with status filters and search, per-attempt review (side-by-side answers, monitoring timeline, score override).

## Deployment

See `docker-compose.yml` (backend + frontend behind nginx). For production:

- set `ENVIRONMENT=production`, strong `SECRET_KEY` and a generated `FERNET_KEY`,
- switch `DATABASE_URL` to PostgreSQL,
- install `requirements-ai.txt` and pin `EMBEDDING_BACKEND=sentence-transformers`,
- terminate TLS at the reverse proxy.