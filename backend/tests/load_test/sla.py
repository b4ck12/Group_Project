"""
Pure-Python SLA & Load Profile Helpers cho Locust Stress Test (TASK-414).
Tách riêng khỏi `locustfile.py` để pytest/asyncio import mà không kích hoạt
`gevent.monkey.patch_all()` của Locust trong cùng tiến trình.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
import uuid
from typing import List, Optional

# Ngưỡng nghiệm thu SLA (theo Technical Proposal Mục 5.2.2)
TARGET_MIN_CCU = 50
TARGET_MAX_CCU = 100
TARGET_MIN_ROOMS = 10
TARGET_MAX_ROOMS = 20
TARGET_MIN_RPS = 150.0
TARGET_MAX_RPS = 250.0
MAX_ERROR_RATE = 0.005  # < 0.5%
MAX_WORKER_MEMORY_MB = 512.0


def load_room_pool(default_count: int = 15) -> List[str]:
    """Đọc danh sách 10--20 phòng từ biến môi trường LOAD_TEST_EVENT_IDS hoặc sinh mặc định."""
    raw = os.getenv("LOAD_TEST_EVENT_IDS", "").strip()
    if raw:
        rooms = [item.strip() for item in raw.split(",") if item.strip()]
        if rooms:
            return rooms
    clamped = max(TARGET_MIN_ROOMS, min(TARGET_MAX_ROOMS, default_count))
    return [f"evt_load_room_{i:02d}" for i in range(1, clamped + 1)]


def build_traceparent_header() -> str:
    """Sinh W3C traceparent hợp lệ để kiểm chứng OpenTelemetry xuyên suốt bài load test."""
    trace_id = uuid.uuid4().hex
    span_id = uuid.uuid4().hex[:16]
    return f"00-{trace_id}-{span_id}-01"


@dataclass(frozen=True)
class LoadTestSLAResult:
    """Kết quả đánh giá SLA sau khi chạy stress test."""

    total_requests: int
    total_failures: int
    error_rate: float
    rps: float
    p95_ms: float
    worker_memory_mb: Optional[float]
    passed: bool
    reasons: List[str]


def evaluate_sla_metrics(
    *,
    total_requests: int,
    total_failures: int,
    rps: float,
    p95_ms: float,
    worker_memory_mb: Optional[float] = None,
    min_rps: float = TARGET_MIN_RPS,
) -> LoadTestSLAResult:
    """Đánh giá kết quả load test theo tiêu chí nghiệm thu của TASK-414."""
    error_rate = (total_failures / total_requests) if total_requests > 0 else 1.0
    reasons: List[str] = []

    if total_requests <= 0:
        reasons.append("Không có request nào được thực thi.")
    if error_rate >= MAX_ERROR_RATE:
        reasons.append(
            f"Tỷ lệ lỗi {error_rate * 100:.2f}% vượt ngưỡng cho phép (< {MAX_ERROR_RATE * 100:.1f}%)."
        )
    if rps < min_rps:
        reasons.append(f"Thông lượng {rps:.1f} req/s thấp hơn mục tiêu ({min_rps:.0f} req/s).")
    if worker_memory_mb is not None and worker_memory_mb > MAX_WORKER_MEMORY_MB:
        reasons.append(
            f"Bộ nhớ worker {worker_memory_mb:.1f} MB vượt giới hạn ({MAX_WORKER_MEMORY_MB:.0f} MB)."
        )

    return LoadTestSLAResult(
        total_requests=total_requests,
        total_failures=total_failures,
        error_rate=round(error_rate, 6),
        rps=round(rps, 2),
        p95_ms=round(p95_ms, 2),
        worker_memory_mb=worker_memory_mb,
        passed=len(reasons) == 0,
        reasons=reasons,
    )
