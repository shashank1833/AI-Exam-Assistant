# Scalability & Production Architecture Guide

This document outlines the architectural roadmap and concrete deployment blueprint for scaling the **AI-Powered Exam Assistant and Evaluation System** to thousands of concurrent candidates.

---

## 1. High-Level Scalability Architecture

```
                                  [ Internet / Clients ]
                                             │
                                             ▼
                             ┌───────────────────────────────┐
                             │  Cloudflare / SSL Terminator  │
                             └───────────────┬───────────────┘
                                             │
                                             ▼
                             ┌───────────────────────────────┐
                             │    Load Balancer (Nginx)      │
                             └───────┬───────────────┬───────┘
                                     │               │
                    ┌────────────────┴──┐         ┌──┴────────────────┐
                    ▼                   ▼         ▼                   ▼
           ┌─────────────────┐ ┌─────────────────┐ ┌─────────────────┐
           │ FastAPI Node 1  │ │ FastAPI Node 2  │ │ FastAPI Node N  │
           └────────┬────────┘ └────────┬────────┘ └────────┬────────┘
                    │                   │                   │
        ┌───────────┴───────────────────┼───────────────────┴───────────┐
        │                               │                               │
        ▼                               ▼                               ▼
┌───────────────┐               ┌───────────────┐               ┌───────────────┐
│ Redis Cluster │               │   PgBouncer   │               │ S3 / GCS Blob │
│ · Rate Limits │               │  Conn Pooler  │               │ · Static UI   │
│ · Task Queue  │               └───────┬───────┘               │ · Model ONNX  │
└───────┬───────┘                       │                       └───────────────┘
        │                               ▼
        ▼                      ┌─────────────────┐
┌───────────────┐              │   PostgreSQL    │
│ Celery/ARQ    │              │ Primary + Read  │
│ Eval Workers  │              │    Replicas     │
└───────────────┘              └─────────────────┘
```

---

## 2. Horizontal Scaling Breakdown

### 2.1 Stateless FastAPI API Nodes
- **Containerization**: Backend packaged as a lightweight Docker container (`python:3.13-slim`).
- **Stateless Authentication**: JWT tokens (HS256 or RS256) encode user ID, role, and expiration timestamp. No session state is held in node memory.
- **In-Memory Rate Limiting -> Distributed Redis Limiter**: The sliding-window rate limiter in `app.core.rate_limiter` can seamlessly plug into a Redis backend (`redis-py` with atomic lua scripts) for multi-node deployments.

### 2.2 Asynchronous Background Evaluation (Deferred Grading)
When hundreds of candidates submit an exam simultaneously:
1. Candidate issues `POST /api/attempts/{id}/submit`.
2. Attempt is instantly marked `submitted`, timestamps recorded, and a job ID is enqueued to Redis.
3. Candidate receives an instant acknowledgement `{"status": "queued", "attempt_id": 123}`.
4. Dedicated **AI Evaluation Workers** (running on GPU/CPU worker nodes) consume jobs from the Redis queue, run embedding similarity and concept coverage, and persist `Result` rows to the database.
5. Candidate frontend polls or receives a WebSocket event when grading finishes.

### 2.3 Database Tier (PostgreSQL + PgBouncer)
- **Connection Pooling**: PgBouncer sits between API nodes and PostgreSQL in transaction pooling mode, supporting 10,000+ active client connections with ~50 backend Postgres connections.
- **Read/Write Splitting**:
  - `admin_overview`, `list_exams`, `stats` read from Read Replicas.
  - Active attempt autosaves (`save_answer`) and results writes go to the Primary DB.
- **Partitioning**: For high-volume institutions, partition `answers` and `monitoring_events` by `exam_id` or timestamp range.

---

## 3. Computer Vision & Frame Processing Optimization

- **Client-Side Throttling**: The frontend captures canvas frames at 2-second intervals (`FRAME_INTERVAL_MS = 2000`) and resizes to 320x240 before base64 encoding, consuming <15 KB bandwidth per request.
- **High-Performance DNN (YuNet)**:
  - Runs in ~4ms on CPU.
  - No GPU requirement for standard loads.
  - Memory footprint < 20 MB per worker process.
- **Edge Vision Alternative**: For massive scale (10,000+ simultaneous webcam streams), offload face bounding box detection to client-side WebAssembly / TensorFlow.js / OpenCV.js in the browser, transmitting only verified metadata and landmark vectors to the backend.

---

## 4. Embedding & NLP Pipeline Optimization

1. **Pre-computed Reference Answer Embeddings**:
   - Reference answer sentence embeddings and concept matrices are calculated once at question creation time and cached in memory or database.
   - During submission, only the candidate's answer is embedded on-the-fly (`1 embed call` instead of `N + 1`).
2. **Batch Embedding**:
   - In Celery/background workers, candidate answers across multiple questions or multiple candidates are batched into a single PyTorch / ONNX Runtime tensor operation for 10x throughput.
3. **ONNX Runtime Acceleration**:
   - Export `sentence-transformers/all-MiniLM-L6-v2` to ONNX and run with INT8 quantization, cutting memory by 75% and doubling inference speed.

---

## 5. Capacity & Sizing Benchmarks

| Metric | Single Node (SQLite / CPU) | Scaled Cluster (Postgres + 4 API + 4 Workers) |
|---|---|---|
| Concurrent Exam Takers | ~150 - 300 | 5,000 - 15,000 |
| Frame Processing Throughput | ~50 frames / sec | 1,000+ frames / sec |
| Grading Latency per Question | ~12ms (TF-IDF), ~80ms (MiniLM) | ~15ms (Batched ONNX) |
| Database Connections | 1 (WAL Mode) | 500+ via PgBouncer |
| Max Request Payload | 25 MB (enforced) | 25 MB (enforced) |
