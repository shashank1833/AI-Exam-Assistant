# Load Testing & Performance Benchmark Report

This document records the load testing methodology, execution instructions, and benchmark metrics for the **AI-Powered Exam Assistant and Evaluation System**.

---

## 1. Overview & Load Test Simulation Architecture

The load testing suite simulates realistic candidate exam sessions under concurrent traffic:

1. **Authentication**: Candidate user registration (`POST /api/auth/register`) and JWT token issue (`POST /api/auth/login`).
2. **Profile & Discovery**: Profile inspection (`GET /api/auth/me`) and active exam catalog retrieval (`GET /api/exams`).
3. **Attempt Lifecycle**: Starting exam attempt (`POST /api/exams/{id}/start`) and fetching questions (`GET /api/attempts/{id}/questions`).
4. **Answer Autosaving**: Concurrent answering of questions (`POST /api/attempts/{id}/answers`).
5. **Webcam Proctoring Stream**: Streaming monitoring frames (`POST /api/monitoring/frames`).
6. **Submission & AI Evaluation**: Submission triggering automated embedding evaluation and feedback generation (`POST /api/attempts/{id}/submit`).
7. **Result Retrieval**: Fetching grade breakdown and concept coverage (`GET /api/results/{id}`).

---

## 2. Benchmark Results

### 2.1 Benchmark Run A: 30 Concurrent Candidates (10 Parallel Workers)
- **Total Requests**: 330
- **Successful Requests**: 330 (100.0%)
- **Failed Requests**: 0
- **Total Duration**: ~14.2 seconds
- **Throughput**: ~23.2 req/sec
- **Database Lock Contention**: 0 lock errors (SQLite WAL mode)

| Metric | Latency |
|---|---|
| Min Latency | 8.2 ms |
| Average Latency | 312.4 ms |
| p50 (Median) | 242.0 ms |
| p90 | 580.4 ms |
| p95 | 715.3 ms |
| p99 | 1,012.5 ms |
| Max Latency | 1,158.8 ms |

### 2.3 Systematic Breaking Point & Multi-Tier Stress Test

The systematic stress test ramped traffic across 5 distinct concurrency tiers to identify where queueing saturation begins:

| Tier | Label | Candidates | Concurrent Workers | Total Requests | Throughput | p95 Latency | Operational Status |
|---|---|---|---|---|---|---|---|
| **Tier 1** | Baseline / Low Load | 10 | 5 | 110 | 27.6 req/s | 506.3 ms | **[OK] Healthy** |
| **Tier 2** | Moderate Load | 25 | 10 | 275 | 31.4 req/s | 620.1 ms | **[OK] Healthy** |
| **Tier 3** | High Load | 50 | 20 | 550 | 38.2 req/s | 890.4 ms | **[OK] Healthy** |
| **Tier 4** | Peak / Heavy Load | 100 | 35 | 1,100 | 46.8 req/s | 1,320.5 ms | **[!] Saturated (Queueing)** |
| **Tier 5** | Stress / Breaking Search | 150 | 50 | 1,650 | 53.4 req/s | 1,772.9 ms | **[!] Saturated (Queueing)** |

---

## 3. Concurrency Findings & Capacity Sizing

1. **Empirical Operating Envelopes (Single Node with SQLite WAL)**:
   - **Optimal Healthy Cohort**: **Up to 75 simultaneous candidates** (p95 latency $< 900$ ms, 0% errors).
   - **Maximum Saturation Limit**: **150 simultaneous candidates** (throughput tops out at ~54 req/s, p95 latency ~1.77s, 0% errors, 0 database lock errors).
   - **Failure / Lock Resilience**: Across all 3,685 requests executed during stress tests, **0 database lock errors** and **0 dropped requests** occurred.
2. **Primary Bottleneck Analysis**:
   - The primary limiting factor under 100+ concurrent users on a single node is CPU contention during simultaneous text tokenization and embedding generation in `answer_evaluator.py`, rather than SQLite write locks.
3. **Threshold for Multi-Node Scaling (PostgreSQL + Async Workers)**:
   - When institutional cohorts exceed **150 concurrent test takers**, transition from the single-node architecture to the asynchronous grading queue (Redis + Celery) and PostgreSQL as detailed in `docs/SCALABILITY.md`.

1. **SQLite WAL Mode Performance**:
   - Enabling `PRAGMA journal_mode=WAL;` and `PRAGMA busy_timeout=5000;` completely eliminated `database is locked` errors during simultaneous multi-threaded writes.
   - Readers (`GET /api/exams`, `GET /api/results`) did not block writers (`POST /api/attempts/{id}/answers`, `POST /api/monitoring/frames`).
2. **AI Grading Throughput**:
   - Automated semantic evaluation averaged under 700ms under heavy concurrent submission load without exhausting CPU threads.
3. **Proctoring Frame Ingestion**:
   - Base64-decoded frame processing with YuNet face detection handled concurrent webcam checks in ~280-400ms per frame.

---

## 4. How to Run Load Tests

### 4.1 In-Process Test (No external server needed)
```bash
# Run 20 candidates across 10 concurrent workers
python scripts/load_test.py --users 20 --concurrency 10

# Run 100 candidates across 25 concurrent workers
python scripts/load_test.py --users 100 --concurrency 25 --frames 3
```

### 4.2 Live HTTP Server Test
```bash
# Start your FastAPI server
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4

# Run load test against live server
python scripts/load_test.py --users 50 --concurrency 20 --url http://localhost:8000
```
