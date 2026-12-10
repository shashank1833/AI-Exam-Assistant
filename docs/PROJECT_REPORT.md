# Project Report — AI-Powered Exam Assistant and Evaluation System

## 1. Deliverable summary

A production-shaped full-stack examination platform that combines:

1. **Semantic answer evaluation** — subjective answers are scored against
   reference answers using embedding similarity, concept coverage and
   relevance, with explainable per-component scores and rule-based feedback.
2. **Speech-based answering** — voice input in the browser (Web Speech API)
   with server-side recording/transcription as a fallback; answers are tagged
   with their input source.
3. **Live webcam proctoring** — OpenCV Haar-cascade face detection with
   grace periods and cooldowns, multi-face and window-focus alerts, and
   automatic suspicion flagging.
4. **Full exam lifecycle** — candidate dashboards, countdown-timed attempts,
   autosaving answer drafts, submission, instant results, and an
   administrator review workflow with manual score overrides.

**Test coverage:** 58 pytest tests passing (auth, exams, attempts, evaluation,
speech, monitoring, encryption, results, full-API flows). Frontend passes a
strict TypeScript build (`noUnusedLocals`, strict null checks) and a
production Vite build.

## 2. Key design decisions

### 2.1 Evaluation engine: embeddings + concepts + relevance

Rather than a single similarity number, each answer is scored on three axes
and blended with configurable weights (0.60 / 0.25 / 0.15):

- **Semantic** — maximum pairwise cosine similarity between answer sentences
  and reference sentences. Sentence-level matching tolerates differences in
  phrasing and ordering.
- **Concept** — key concepts are extracted from the reference answer and the
  answer is scored by how many of them it covers (weighted hit rate). This
  catches the "good English, but wrong content" case.
- **Relevance** — cosine similarity of normalized aggregate vectors plus a mild
  length factor, penalizing irrelevant padding.

Every score is stored per answer so administrators can see exactly *why* a
mark was given, and overrides retain the original scores.

### 2.2 Embedding provider with graceful degradation

`sentence-transformers/all-MiniLM-L6-v2` produces the best quality, but
requires a multi-hundred-MB download. To keep the system immediately
runnable, `EMBEDDING_BACKEND=auto` prefers it when installable and otherwise
falls back to a deterministic scikit-learn TF-IDF provider built into the
repo (`requirements.txt`). The provider is hidden behind a `ModelManager`
facade, lazy-loaded on first use, and safely cached.

### 2.3 Resilience of the submission path

Submission must never fail because one answer could not be evaluated:

- empty answers are scored 0 with explicit feedback;
- infrastructure failures mark that question `pending_review` and the attempt
  `in_review` (visible to examiners) instead of aborting;
- submitting an already-submitted attempt is idempotent;
- expired attempts auto-submit on any subsequent access.

### 2.4 Monitoring that produces fewer false alarms

A naive "no face → alert" detector spams events when a candidate leans back.
The implementation requires a **grace period** (configurable, default 10 s)
before emitting, applies a **cooldown** per event type, and requires **two
consecutive detections** of the same condition before logging. The threshold
(`SUSPICIOUS_EVENT_THRESHOLD=3`) defines what constitutes a flagged attempt.

### 2.5 Privacy by default

`RECORDING_ENABLED=false`: frames are decoded, analyzed and discarded in
memory; only event metadata is persisted. The UI discloses this to
candidates ("Frames are analyzed and discarded — footage is never stored").

### 2.6 Service layer above the routers

Routers stay thin and the business logic lives in `app/services/`. This is why
tricky ORM issues (see below) were fixed in one place and the API surface
remained stable.

## 3. Notable bugs found and fixed during development

| Issue | Root cause | Fix |
|-------|-----------|-----|
| `ix_questions_exam_id already exists` | duplicate index declaration (explicit `Index` + `index=True`) | single index declaration per column set |
| New question invisible in exam | existing collection not refreshed | `exam.questions.append(q)` before recomputing totals |
| `Result.attempt_id` backref missing after submit | `Result(attempt_id=...)` construct didn't populate `attempt.result` | assign through relationship: `attempt.result = Result()` |
| Override not persisted | SQLAlchemy JSON equality detection skipped UPDATE for identical dicts | explicit Core `UPDATE` for the summary JSON |
| Sentence index bug in concept extraction | `sentence.index()` matched substrings inside words | word-boundary tokenization in `text_processor` |
| OpenCV 5 breaks face detection | v5 removed `CascadeClassifier` / `cv2.data` | pin `opencv-python<5`; cascade fallback chain to bundled/repo file |
| Monitoring cooldown ordering | first frame emitted immediately | two-frame grace: first frame seeds state, second emits |
| Admin stats showed 0 exams | counted distinct `exam_id` across attempts | count `Exam` rows |
| Frontend override failed (422) | UI sent `final_score`, API expects `marks_awarded` | align frontend payload with `EvaluationOverrideRequest` |
| Frontend build failure | multiple sibling JSX expressions inside `( )` in a ternary | wrap siblings in a React fragment `<>...</>` |

## 4. Security notes

- Passwords hashed with bcrypt; sessions via signed JWT with expiry and role claims.
- Keys: `SECRET_KEY` for JWT, Fernet key for symmetric encryption
  (auto-generated, stored in `data/fernet.key` — the format of generated
  secrets is documented in `.env.example`).
- Reference answers are never exposed to candidates.
- Registered role is hard-limited to `candidate`; admin must come from
  configuration seeding.
- Monitoring input size-capped; frame retention off by default.
- CORS allow-list configured; production guidance in ARCHITECTURE.md.

**Known limitations:** Haar cascades detect frontal faces in reasonable
lighting only (sufficient for a proctoring *deterrent + alert* system; a
purpose-built model would improve robustness); the mock speech provider is
deterministic; the Google speech provider requires network access; TF-IDF
fallback is less semantically rich than transformer embeddings; the system
does not (yet) support multiple-choice questions or image-based answers.

## 5. Running the system

```powershell
# backend (port 8000)
cd backend; .venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000

# frontend (port 5173)
cd frontend; npm run dev
```

Demo account: `admin@example.com` / `admin123` — taken from `.env.example`;
change it before deploying. A demo exam with two questions is seeded on a
fresh database. Tests: `cd backend; .venv\Scripts\python.exe -m pytest tests -q`
(58 passed).

## 6. How to extend

- **Better embeddings** — `pip install -r requirements-ai.txt`, set
  `EMBEDDING_BACKEND=sentence-transformers`, optionally point
  `EMBEDDING_MODEL` at a fine-tuned model.
- **LLM feedback** — `LLMEvaluator`/`HybridEvaluator` are declared in
  `app/ai/answer_evaluator.py`; wire a provider to generate natural-language
  per-answer feedback, merged via the existing `FeedbackBundle` structures.
- **Question types** — extend `QuestionType` + schemas and add branch logic
  in the evaluator (choice questions could bypass embeddings).
- **PostgreSQL** — set `DATABASE_URL` (SQLAlchemy-compatible) and re-run
  `create_tables`.
- **Proctoring model** — replace `FaceDetector` internals while keeping the
  `DetectionResult` contract (grace/cooldown logic is provider-agnostic).