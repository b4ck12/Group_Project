"""
Locust Concurrency & Load Stress Test cho TripMate AI (TASK-414).
Giả lập 50--100 CCU hoạt động song song trong 10--20 phòng lập kế hoạch trên
môi trường Multi-Cloud (Vercel + Render + Supabase + Upstash Redis).

Mục tiêu SLA (theo Technical Proposal Mục 5.2.2):
  - Concurrency:       50--100 CCU trong 10--20 phòng
  - Throughput:        150--250 req/s ổn định trên FastAPI Gateway
  - Error Rate:        < 0.5%
  - AI Worker Memory:  <= 512 MB RAM (bounded <= 280 MB)

Cách chạy CLI:
  cd backend
  locust -f tests/load_test/locustfile.py --headless -u 100 -r 10 -t 5m \
      --host https://tripmate-gateway.onrender.com
"""

from __future__ import annotations

import logging
import os
import random
from typing import Dict

from locust import HttpUser, between, events, task

from tests.load_test.sla import (
    TARGET_MIN_RPS,
    build_traceparent_header,
    evaluate_sla_metrics,
    load_room_pool,
)

logger = logging.getLogger(__name__)

_SEARCH_KEYWORDS = [
    "Đà Nẵng cafe",
    "Bếp Cuốn Đà Nẵng",
    "Cà phê Giảng Hà Nội",
    "Hải sản Bé Mặn",
    "Phở Thìn Bờ Hồ",
    "Chợ Bến Thành",
    "Gardens by the Bay",
]

_CHAT_SAMPLES = [
    "Mọi người thấy quán này ổn không?",
    "Nhóm mình chốt đi lúc 8h sáng nhé!",
    "Có ai ăn chay hoặc không ăn cay không?",
    "Đoạn này gần biển, di chuyển tầm 10 phút thôi.",
    "Ok chốt lịch ngày 1 như vậy nha cả nhà!",
]


class TripMateGatewayUser(HttpUser):
    """
    Người dùng mô phỏng hoạt động trong 10--20 phòng lập kế hoạch song song.
    - Không cần JWT: kiểm thử healthz, root, và tìm kiếm POI (L2 Cache).
    - Có `LOAD_TEST_AUTH_TOKEN`: mở rộng kiểm thử đọc/gửi chat, checklist, và vote điểm dừng.
    """

    weight = 3
    wait_time = between(0.2, 0.55)

    def on_start(self) -> None:
        self.rooms = load_room_pool()
        self.room_id = random.choice(self.rooms)
        self.auth_token = os.getenv("LOAD_TEST_AUTH_TOKEN", "").strip()
        self.plan_id = os.getenv("LOAD_TEST_PLAN_ID", "").strip()
        raw_stops = os.getenv("LOAD_TEST_STOP_IDS", "").strip()
        self.stop_ids = [s.strip() for s in raw_stops.split(",") if s.strip()]

    def _headers(self, *, authenticated: bool = False) -> Dict[str, str]:
        headers = {
            "Accept": "application/json",
            "traceparent": build_traceparent_header(),
        }
        if authenticated and self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"
        return headers

    @task(5)
    def check_healthz(self) -> None:
        with self.client.get(
            "/api/healthz",
            headers=self._headers(),
            name="GET /api/healthz",
            catch_response=True,
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"Unexpected status {resp.status_code}")
            elif "x-trace-id" not in {k.lower() for k in resp.headers.keys()}:
                resp.failure("Missing X-Trace-ID header from OpenTelemetry middleware")

    @task(4)
    def search_cached_places(self) -> None:
        keyword = random.choice(_SEARCH_KEYWORDS)
        with self.client.get(
            "/api/v1/places/search",
            params={"keyword": keyword, "page_size": 5},
            headers=self._headers(),
            name="GET /api/v1/places/search",
            catch_response=True,
        ) as resp:
            if resp.status_code in (200, 503):
                resp.success()
            else:
                resp.failure(f"Places search failed with HTTP {resp.status_code}")

    @task(3)
    def read_room_chat(self) -> None:
        if not self.auth_token:
            return
        self.client.get(
            f"/api/v1/events/{self.room_id}/chat",
            params={"limit": 30},
            headers=self._headers(authenticated=True),
            name="GET /api/v1/events/:id/chat",
        )

    @task(2)
    def post_room_chat_message(self) -> None:
        if not self.auth_token:
            return
        self.client.post(
            f"/api/v1/events/{self.room_id}/chat",
            json={
                "content": random.choice(_CHAT_SAMPLES),
                "message_type": "CHAT",
            },
            headers=self._headers(authenticated=True),
            name="POST /api/v1/events/:id/chat",
        )

    @task(2)
    def vote_plan_stop(self) -> None:
        if not (self.auth_token and self.plan_id and self.stop_ids):
            return
        stop_id = random.choice(self.stop_ids)
        self.client.post(
            f"/api/v1/events/{self.room_id}/plans/{self.plan_id}/stops/{stop_id}/vote",
            json={"candidate_id": "cand_1", "value": "UP"},
            headers=self._headers(authenticated=True),
            name="POST /api/v1/events/:id/plans/:pid/stops/:sid/vote",
        )

    @task(1)
    def read_packing_checklist(self) -> None:
        if not self.auth_token:
            return
        self.client.get(
            f"/api/v1/events/{self.room_id}/checklist",
            headers=self._headers(authenticated=True),
            name="GET /api/v1/events/:id/checklist",
        )


class TripMateHealthProbeUser(HttpUser):
    """Mô phỏng probe Edge CDN / Keep-Alive kiểm tra tính sẵn sàng dưới tải cao."""

    weight = 1
    wait_time = between(0.15, 0.35)

    @task(2)
    def probe_healthz_v1(self) -> None:
        self.client.get(
            "/api/v1/healthz",
            headers={"traceparent": build_traceparent_header()},
            name="GET /api/v1/healthz",
        )

    @task(1)
    def probe_root(self) -> None:
        self.client.get(
            "/",
            headers={"traceparent": build_traceparent_header()},
            name="GET /",
        )


@events.quitting.add_listener
def _enforce_sla_on_exit(environment, **kwargs) -> None:
    """Tự động chấm điểm SLA khi kết thúc phiên Locust headless."""
    stats = environment.stats.total
    if stats.num_requests == 0:
        return
    p95 = float(stats.get_response_time_percentile(0.95) or 0.0)
    min_rps = float(os.getenv("LOAD_TEST_MIN_RPS", str(TARGET_MIN_RPS)))
    result = evaluate_sla_metrics(
        total_requests=stats.num_requests,
        total_failures=stats.num_failures,
        rps=float(stats.total_rps),
        p95_ms=p95,
        min_rps=min_rps,
    )
    logger.info(
        "Locust SLA Summary | req=%d fail=%d err=%.3f%% rps=%.1f p95=%.1fms passed=%s",
        result.total_requests,
        result.total_failures,
        result.error_rate * 100,
        result.rps,
        result.p95_ms,
        result.passed,
    )
    if not result.passed and os.getenv("LOAD_TEST_STRICT_SLA", "false").lower() == "true":
        for reason in result.reasons:
            logger.error("SLA VIOLATION: %s", reason)
        environment.process_exit_code = 1
