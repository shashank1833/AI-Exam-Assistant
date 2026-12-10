"""High-concurrency Load Testing & Performance Benchmark Script.

Simulates realistic, concurrent candidates taking an exam simultaneously:
1. Registration & Authentication
2. Exam & Question discovery
3. Attempt initialization
4. Answering questions with autosave
5. Webcam frame proctoring stream
6. Submission & AI semantic grading
7. Result retrieval

Can run against an in-process FastAPI app (default) or a live HTTP server.
"""
from __future__ import annotations

import argparse
import base64
import concurrent.futures
import math
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parents[1]
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

# Synthetic valid JPEG for proctoring load test
def _generate_valid_frame_b64() -> str:
    try:
        import cv2
        import numpy as np

        img = np.zeros((120, 160, 3), dtype=np.uint8)
        ok, buf = cv2.imencode(".jpg", img)
        if ok:
            return base64.b64encode(buf).decode("ascii")
    except Exception:
        pass
    return (
        "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP////////////////////////////////////////////////"
        "//////////////////////////////////////wgALCAAPAA8BAREA/8QAFBABAAAAAAAAAAAAAAAAAAAA"
        "AP/aAAgBAQABPxA="
    )


_DUMMY_FRAME_B64 = _generate_valid_frame_b64()


@dataclass
class RequestMetric:
    endpoint: str
    method: str
    status_code: int
    duration_ms: float
    success: bool
    error: str | None = None


@dataclass
class LoadTestSummary:
    total_users: int
    concurrency: int
    total_requests: int
    successful_requests: int
    failed_requests: int
    total_duration_sec: float
    requests_per_sec: float
    latencies_ms: list[float] = field(default_factory=list)
    endpoint_metrics: dict[str, list[float]] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    @property
    def p50(self) -> float:
        return self._percentile(50)

    @property
    def p90(self) -> float:
        return self._percentile(90)

    @property
    def p95(self) -> float:
        return self._percentile(95)

    @property
    def p99(self) -> float:
        return self._percentile(99)

    @property
    def avg(self) -> float:
        return sum(self.latencies_ms) / len(self.latencies_ms) if self.latencies_ms else 0.0

    @property
    def min_latency(self) -> float:
        return min(self.latencies_ms) if self.latencies_ms else 0.0

    @property
    def max_latency(self) -> float:
        return max(self.latencies_ms) if self.latencies_ms else 0.0

    def _percentile(self, p: int) -> float:
        if not self.latencies_ms:
            return 0.0
        sorted_lat = sorted(self.latencies_ms)
        k = (len(sorted_lat) - 1) * (p / 100.0)
        f = math.floor(k)
        c = math.ceil(k)
        if f == c:
            return sorted_lat[int(k)]
        d0 = sorted_lat[int(f)] * (c - k)
        d1 = sorted_lat[int(c)] * (k - f)
        return d0 + d1


class CandidateSession:
    """Simulates a single candidate going through the entire examination workflow."""

    def __init__(self, user_index: int, client_factory, frames_count: int = 2) -> None:
        self.user_index = user_index
        self.client = client_factory()
        self.frames_count = frames_count
        self.email = f"load_user_{user_index}_{int(time.time()*1000)}@loadtest.org"
        self.password = "LoadPassword123!"
        self.name = f"Load Candidate {user_index}"
        self.token = ""
        self.metrics: list[RequestMetric] = []

    def _request(self, method: str, path: str, json_data: dict | None = None, headers: dict | None = None) -> dict | None:
        req_headers = dict(headers or {})
        if self.token and "Authorization" not in req_headers:
            req_headers["Authorization"] = f"Bearer {self.token}"

        t0 = time.perf_counter()
        status_code = 0
        err_msg = None
        success = False
        body = None

        try:
            if method == "POST":
                resp = self.client.post(path, json=json_data, headers=req_headers)
            elif method == "GET":
                resp = self.client.get(path, headers=req_headers)
            else:
                resp = self.client.request(method, path, json=json_data, headers=req_headers)

            status_code = resp.status_code
            duration_ms = (time.perf_counter() - t0) * 1000.0
            success = 200 <= status_code < 300
            try:
                body = resp.json()
            except Exception:
                body = {"raw": resp.text}

            if not success:
                err_msg = f"HTTP {status_code}: {resp.text[:120]}"
        except Exception as exc:
            duration_ms = (time.perf_counter() - t0) * 1000.0
            err_msg = str(exc)

        self.metrics.append(
            RequestMetric(
                endpoint=path,
                method=method,
                status_code=status_code,
                duration_ms=duration_ms,
                success=success,
                error=err_msg,
            )
        )
        return body if success else None

    def run(self) -> list[RequestMetric]:
        # 1. Register
        reg = self._request(
            "POST",
            "/api/auth/register",
            {"name": self.name, "email": self.email, "password": self.password},
        )
        if not reg:
            return self.metrics

        # 2. Login
        login_res = self._request(
            "POST",
            "/api/auth/login",
            {"email": self.email, "password": self.password},
        )
        if not login_res or "access_token" not in login_res:
            return self.metrics
        self.token = login_res["access_token"]

        # 3. Profile discovery
        self._request("GET", "/api/auth/me")

        # 4. List available exams
        exams = self._request("GET", "/api/exams")
        if not exams or not isinstance(exams, list) or len(exams) == 0:
            return self.metrics
        exam_id = exams[0]["id"]

        # 5. Start attempt
        attempt = self._request("POST", f"/api/exams/{exam_id}/start")
        if not attempt or "id" not in attempt:
            return self.metrics
        attempt_id = attempt["id"]

        # 6. Fetch questions
        questions = self._request("GET", f"/api/attempts/{attempt_id}/questions")
        if questions and isinstance(questions, list):
            # 7. Answer each question
            answers = [
                "Encapsulation is an OOP paradigm that binds data and functions together into a single unit and hides the internal representation.",
                "Inheritance is a mechanism where a new class derives properties and characteristics from an existing base class for code reusability.",
            ]
            for i, q in enumerate(questions):
                ans_text = answers[i % len(answers)]
                self._request(
                    "POST",
                    f"/api/attempts/{attempt_id}/answers",
                    {"question_id": q["id"], "answer_text": ans_text},
                )

        # 8. Send webcam monitoring frames
        for _ in range(self.frames_count):
            self._request(
                "POST",
                "/api/monitoring/frames",
                {"image_b64": _DUMMY_FRAME_B64, "attempt_id": attempt_id},
            )

        # 9. Submit attempt (triggers AI grading)
        self._request("POST", f"/api/attempts/{attempt_id}/submit")

        # 10. Fetch result breakdown
        self._request("GET", f"/api/results/{attempt_id}")

        return self.metrics


def run_load_test(
    num_users: int = 20,
    concurrency: int = 10,
    target_url: str | None = None,
    frames_per_user: int = 2,
) -> LoadTestSummary:
    """Execute concurrent user sessions and aggregate performance metrics."""
    os.environ["RATE_LIMIT_ENABLED"] = "false"
    os.environ["EMBEDDING_BACKEND"] = "scikit"

    if target_url:
        import requests

        def client_factory():
            class HTTPClient:
                def __init__(self, base_url: str):
                    self.base = base_url.rstrip("/")
                    self.session = requests.Session()

                def post(self, path: str, json: dict | None = None, headers: dict | None = None):
                    return self.session.post(f"{self.base}{path}", json=json, headers=headers, timeout=30)

                def get(self, path: str, headers: dict | None = None):
                    return self.session.get(f"{self.base}{path}", headers=headers, timeout=30)

                def request(self, method: str, path: str, json: dict | None = None, headers: dict | None = None):
                    return self.session.request(method, f"{self.base}{path}", json=json, headers=headers, timeout=30)

            return HTTPClient(target_url)

    else:
        from fastapi.testclient import TestClient

        from app.db.database import create_tables
        from app.main import _seed_admin, _seed_demo_exam, app

        create_tables()
        _seed_admin()
        _seed_demo_exam()

        def client_factory():
            return TestClient(app)

    all_metrics: list[RequestMetric] = []
    t_start = time.perf_counter()

    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = [
            executor.submit(CandidateSession(i, client_factory, frames_per_user).run)
            for i in range(num_users)
        ]
        for f in concurrent.futures.as_completed(futures):
            try:
                res = f.result()
                all_metrics.extend(res)
            except Exception as exc:
                all_metrics.append(
                    RequestMetric("unknown", "UNKNOWN", 500, 0.0, False, str(exc))
                )

    total_duration = time.perf_counter() - t_start
    total_reqs = len(all_metrics)
    successful = sum(1 for m in all_metrics if m.success)
    failed = total_reqs - successful
    rps = total_reqs / total_duration if total_duration > 0 else 0.0
    latencies = [m.duration_ms for m in all_metrics if m.duration_ms > 0]

    endpoint_map: dict[str, list[float]] = {}
    errors: list[str] = []
    for m in all_metrics:
        key = f"{m.method} {m.endpoint}"
        endpoint_map.setdefault(key, []).append(m.duration_ms)
        if not m.success and m.error:
            errors.append(f"{key} -> {m.error}")

    return LoadTestSummary(
        total_users=num_users,
        concurrency=concurrency,
        total_requests=total_reqs,
        successful_requests=successful,
        failed_requests=failed,
        total_duration_sec=total_duration,
        requests_per_sec=rps,
        latencies_ms=latencies,
        endpoint_metrics=endpoint_map,
        errors=errors[:10],
    )


def print_summary(summary: LoadTestSummary) -> None:
    """Print formatted benchmark report to stdout."""
    print("\n" + "=" * 70)
    print("           AI EXAM ASSISTANT - LOAD TEST BENCHMARK REPORT           ")
    print("=" * 70)
    print(f" Simulated Candidates : {summary.total_users}")
    print(f" Concurrency (Workers): {summary.concurrency}")
    print(f" Total Requests Exec  : {summary.total_requests}")
    print(f" Successful Requests  : {summary.successful_requests} ({summary.successful_requests/max(1, summary.total_requests)*100:.1f}%)")
    print(f" Failed Requests      : {summary.failed_requests}")
    print(f" Total Duration       : {summary.total_duration_sec:.2f} seconds")
    print(f" Throughput (RPS)     : {summary.requests_per_sec:.2f} req/sec")
    print("-" * 70)
    print(" LATENCY DISTRIBUTION (All Endpoints):")
    print(f"   Min      : {summary.min_latency:.2f} ms")
    print(f"   Average  : {summary.avg:.2f} ms")
    print(f"   p50 (Med): {summary.p50:.2f} ms")
    print(f"   p90      : {summary.p90:.2f} ms")
    print(f"   p95      : {summary.p95:.2f} ms")
    print(f"   p99      : {summary.p99:.2f} ms")
    print(f"   Max      : {summary.max_latency:.2f} ms")
    print("-" * 70)
    print(" PER-ENDPOINT LATENCIES (Average / p95 / Total Calls):")
    for ep, lats in sorted(summary.endpoint_metrics.items()):
        avg_ep = sum(lats) / len(lats) if lats else 0
        sorted_l = sorted(lats)
        p95_ep = sorted_l[int(len(sorted_l) * 0.95)] if sorted_l else 0
        print(f"   {ep:<42} | avg: {avg_ep:>6.2f}ms | p95: {p95_ep:>6.2f}ms | n={len(lats)}")

    if summary.errors:
        print("-" * 70)
        print(" SAMPLE ERRORS:")
        for err in summary.errors[:5]:
            print(f"   ! {err}")
    print("=" * 70 + "\n")


def run_breaking_point_stress_test(target_url: str | None = None) -> list[LoadTestSummary]:
    """Ramps through increasing concurrency tiers until degradation is observed."""
    tiers = [
        (10, 5, 1, "Baseline / Low Load"),
        (25, 10, 1, "Moderate Load"),
        (50, 20, 1, "High Load"),
        (100, 35, 1, "Peak / Heavy Load"),
        (150, 50, 1, "Stress / Breaking Point Search"),
    ]

    print("\n" + "#" * 78)
    print("        SYSTEMATIC BREAKING POINT & CAPACITY CEILING STRESS TEST       ")
    print("#" * 78)
    print(f"{'Tier':<6} | {'Label':<28} | {'Users':<6} | {'Workers':<7} | {'Total Req':<9} | {'RPS':<8} | {'p95 Lat':<9} | {'Status'}")
    print("-" * 95)

    results: list[LoadTestSummary] = []

    for idx, (users, workers, frames, label) in enumerate(tiers, 1):
        summary = run_load_test(
            num_users=users,
            concurrency=workers,
            target_url=target_url,
            frames_per_user=frames,
        )
        results.append(summary)

        # Health status evaluation
        if summary.failed_requests == 0 and summary.p95 < 800.0:
            status_str = "[OK] Healthy"
        elif summary.failed_requests == 0 and summary.p95 < 2000.0:
            status_str = "[!] Saturated"
        elif summary.failed_requests == 0:
            status_str = "[!] High Latency"
        else:
            status_str = f"[X] Degraded ({summary.failed_requests} err)"

        print(
            f"Tier {idx:<2} | {label:<28} | {users:<6} | {workers:<7} | "
            f"{summary.total_requests:<9} | {summary.requests_per_sec:>6.1f}/s | "
            f"{summary.p95:>7.1f}ms | {status_str}"
        )

    print("-" * 95)
    print("\nSUMMARY & CAPACITY SIZING RECOMMENDATION:")
    healthy_tiers = [r for r in results if r.failed_requests == 0 and r.p95 < 1000.0]
    max_healthy = healthy_tiers[-1] if healthy_tiers else results[0]
    print(f" * Maximum Optimal Concurrency (Single-Node SQLite WAL): ~{max_healthy.total_users} simultaneous candidates ({max_healthy.concurrency} concurrent workers).")
    print(f" * Maximum Sustainable Throughput: ~{max_healthy.requests_per_sec:.1f} requests/second with p95 latency under {max_healthy.p95:.1f}ms.")
    print(" * For cohorts > 150 concurrent users: Migrate from SQLite to PostgreSQL + Celery async evaluation workers.")
    print("#" * 78 + "\n")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AI Exam Assistant Load Testing Tool")
    parser.add_argument("--users", type=int, default=20, help="Number of simulated candidates")
    parser.add_argument("--concurrency", type=int, default=10, help="Concurrent worker threads")
    parser.add_argument("--url", type=str, default=None, help="Target live server URL (e.g. http://localhost:8000)")
    parser.add_argument("--frames", type=int, default=2, help="Proctoring frames sent per candidate")
    parser.add_argument("--stress-test", action="store_true", help="Run multi-tier systematic breaking point test")
    args = parser.parse_args()

    if args.stress_test:
        run_breaking_point_stress_test(target_url=args.url)
    else:
        print(f"Launching load test: {args.users} candidates @ concurrency={args.concurrency}...")
        report = run_load_test(
            num_users=args.users,
            concurrency=args.concurrency,
            target_url=args.url,
            frames_per_user=args.frames,
        )
        print_summary(report)
