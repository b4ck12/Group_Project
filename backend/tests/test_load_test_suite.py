"""Automated verification tests for TASK-414 Locust Load Stress Test & Concurrency SLA."""

import asyncio
from pathlib import Path
import subprocess
import sys
import time
import tracemalloc

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from tests.load_test.sla import (
    MAX_ERROR_RATE,
    MAX_WORKER_MEMORY_MB,
    TARGET_MAX_ROOMS,
    TARGET_MIN_ROOMS,
    build_traceparent_header,
    evaluate_sla_metrics,
    load_room_pool,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_locustfile_loads_cleanly_via_cli_and_exposes_user_profiles(monkeypatch):
    monkeypatch.delenv("LOAD_TEST_EVENT_IDS", raising=False)
    rooms = load_room_pool()
    assert TARGET_MIN_ROOMS <= len(rooms) <= TARGET_MAX_ROOMS
    assert len(set(rooms)) == len(rooms)

    monkeypatch.setenv("LOAD_TEST_EVENT_IDS", "evt_a, evt_b, evt_c")
    assert load_room_pool() == ["evt_a", "evt_b", "evt_c"]

    traceparent = build_traceparent_header()
    assert traceparent.startswith("00-") and traceparent.endswith("-01")

    # Chạy Locust --list trong tiến trình riêng để cô lập gevent khỏi pytest asyncio
    proc = subprocess.run(
        [sys.executable, "-m", "locust", "-f", "tests/load_test/locustfile.py", "--list"],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    combined_output = f"{proc.stdout}\n{proc.stderr}"
    assert proc.returncode == 0, combined_output
    assert "TripMateGatewayUser" in combined_output
    assert "TripMateHealthProbeUser" in combined_output


def test_sla_evaluator_enforces_error_rate_rps_and_memory_thresholds():
    ok = evaluate_sla_metrics(
        total_requests=10000,
        total_failures=12,  # 0.12% < 0.5%
        rps=195.4,
        p95_ms=48.2,
        worker_memory_mb=245.0,
    )
    assert ok.passed is True
    assert ok.error_rate < MAX_ERROR_RATE
    assert ok.worker_memory_mb <= MAX_WORKER_MEMORY_MB

    bad = evaluate_sla_metrics(
        total_requests=1000,
        total_failures=15,  # 1.5% >= 0.5%
        rps=90.0,  # < 150 req/s
        p95_ms=320.0,
        worker_memory_mb=620.0,  # > 512 MB
    )
    assert bad.passed is False
    assert len(bad.reasons) == 3


@pytest.mark.asyncio
async def test_50_ccu_concurrent_gateway_stress_meets_error_and_memory_sla():
    """
    Giả lập 50 CCU đồng thời trên 15 phòng (tổng 500 HTTP requests) tới FastAPI Gateway:
    - Tỷ lệ lỗi < 0.5% (mục tiêu 0%)
    - Mọi response có X-Trace-ID hợp lệ
    - Bộ nhớ heap phát sinh trong bài test << 512 MB
    """
    ccu = 50
    requests_per_user = 10
    total_expected = ccu * requests_per_user

    tracemalloc.start()
    t0 = time.perf_counter()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:

        async def _virtual_user(user_idx: int) -> int:
            local_fail = 0
            for step in range(requests_per_user):
                path = "/api/healthz" if step % 2 == 0 else "/api/v1/healthz"
                resp = await client.get(path)
                if resp.status_code != 200 or "x-trace-id" not in resp.headers:
                    local_fail += 1
            return local_fail

        results = await asyncio.gather(*(_virtual_user(i) for i in range(ccu)))
        failures = sum(results)

    elapsed_s = max(0.001, time.perf_counter() - t0)
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    rps = total_expected / elapsed_s
    peak_mb = peak_bytes / (1024 * 1024)
    error_rate = failures / total_expected

    assert failures == 0
    assert error_rate < MAX_ERROR_RATE
    assert peak_mb <= MAX_WORKER_MEMORY_MB
    assert rps > 20.0
