# AI-Powered Exam Assistant and Evaluation System

A full-stack online examination platform with automatic **semantic evaluation of subjective answers**, **speech-to-text answers**, **real-time webcam proctoring**, and an **administrator review console**.

- **Backend** — FastAPI (Python 3.13), SQLAlchemy 2, Pydantic v2, JWT auth, scikit-learn / sentence-transformers NLP, OpenCV face detection, speech recognition.
- **Frontend** — React 18 + TypeScript + Vite, exam-taking flow with autosave, in-browser voice input (Web Speech API) and live camera monitoring.
- **Tests** — 58 pytest tests covering auth, exams, attempts, evaluation, speech, monitoring, encryption and results.

---

## Quick start

### 1. Backend

```powershell
cd backend
py -3.13 -m venv .venv        # or: python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env          # optional: adjust settings
.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

On first startup the application:

- creates the SQLite database (`backend/data/exam_assistant.db`),
- seeds an administrator account,
- seeds a demo exam ("Object-Oriented Programming Concepts", 2 questions).

> **Optional AI packages** — install `requirements-ai.txt` to enable the
> `sentence-transformers` embedding backend. Without it the system automatically
> falls back to a scikit-learn (TF-IDF) embedding provider, so everything
> works out of the box:

```powershell
pip install -r requirements-ai.txt
# then, optionally, in .env: EMBEDDING_BACKEND=sentence-transformers
```

Interactive API docs: <http://localhost:8000/docs>

### 2. Frontend

```powershell
cd frontend
npm install
npm run dev        # starts on http://localhost:5173 (proxies /api to :8000)
npm run build      # production build into dist/
```

### 3. Default accounts

| Role      | Email               | Password  |
|-----------|---------------------|-----------|
| Admin     | `admin@example.com` | `admin123`|
| Candidate | register your own, or use the seeded data | changes |

> Change `ADMIN_EMAIL` / `ADMIN_PASSWORD` via `.env` **before** first startup.

---

## Feature overview

| Area | What it does |
|------|--------------|
| Authentication | Register / login, JWT bearer tokens, role-based access (admin vs candidate) |
| Exam management | Create/edit exams, add subjective questions with reference answers (admin) |
| Attempt lifecycle | Start exam → server-side countdown → autosaved answers → submit (or auto-expire) |
| Semantic evaluation | Per-question similarity (`semantic`), concept coverage (`concept`) and relevance scores; weighted composite; rule-based feedback with strengths/improvements |
| Speech input | Record microphone audio, transcribe (Google Speech Recognition or mock provider); answers stored with an `answer_source` of `typed` or `voice` |
| Proctoring | Webcam frames analyzed in real time with OpenCV Haar cascades — face present count, multi-face alerts, window-focus-loss events; raw frames are **never stored** (`RECORDING_ENABLED=false` by default) |
| Suspicion handling | Attempts with ≥ `SUSPICIOUS_EVENT_THRESHOLD` (default 3) monitoring events are flagged for review |
| Results | Auto-computed marks, percentage, per-question scores and feedback for candidates |
| Admin review | Overview table with filters, per-attempt detail (answers side-by-side with reference), monitoring timeline, manual score overrides |

---

## Project layout

```
exam/
├── backend/
│   ├── app/
│   │   ├── main.py            # FastAPI app, seeding, router wiring
│   │   ├── api/               # routers: auth, exams, questions, attempts,
│   │   │                      # answers, evaluation, speech, monitoring, results
│   │   ├── core/              # config, logging, security (JWT/bcrypt)
│   │   ├── db/                # SQLAlchemy models, schemas, engine
│   │   ├── services/          # business logic + AI orchestration
│   │   ├── ai/                # text processing, embeddings, evaluators
│   │   └── utils/             # validators, helpers, Fernet encryption
│   ├── tests/                 # 58 pytest tests
│   ├── requirements*.txt
│   └── .env.example
├── frontend/
│   └── src/
│       ├── pages/             # Login, Register, Dashboard, ExamTaking, Results
│       ├── pages/admin/       # Dashboard, Exams, ExamDetail, Results, AttemptDetail
│       ├── components/        # Layout, UI primitives
│       ├── context/           # AuthContext
│       ├── services/          # API client
│       └── types/             # shared TypeScript interfaces
├── models/                    # Haar cascade fallback for face detection
├── docs/                      # ARCHITECTURE.md, API.md, PROJECT_REPORT.md
└── docker-compose.yml
```

## Tests

```powershell
cd backend
.venv\Scripts\python.exe -m pytest tests -q
```

58 tests pass. The test suite forces offline-friendly settings
(`EMBEDDING_BACKEND=scikit`, `SPEECH_PROVIDER=mock`) and uses a temporary
database.

## Documentation

- [Architecture](docs/ARCHITECTURE.md) — components, AI pipeline, monitoring design, data model
- [API reference](docs/API.md) — all endpoints with request/response examples
- [Project report](docs/PROJECT_REPORT.md) — decisions, trade-offs, limitations, security notes
- [Docker](docker-compose.yml) — backend + frontend containers for deployment