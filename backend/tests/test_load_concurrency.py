"""Concurrency and Load Testing automated test suite."""
from __future__ import annotations

import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parents[1]
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from scripts.load_test import run_load_test


def test_concurrent_candidates_workflow():
    """Verify that multiple concurrent candidates can simultaneously execute the complete exam lifecycle without database locks or race conditions."""
    summary = run_load_test(num_users=15, concurrency=8, frames_per_user=1)
    
    assert summary.total_users == 15
    assert summary.total_requests >= 15 * 8  # at least 8 endpoints per user
    assert summary.failed_requests == 0, f"Encountered {summary.failed_requests} failed requests: {summary.errors}"
    assert summary.successful_requests == summary.total_requests
    assert summary.requests_per_sec > 0
    assert summary.avg < 1000.0  # average latency under 1 second
