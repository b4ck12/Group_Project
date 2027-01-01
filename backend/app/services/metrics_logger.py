"""
Token & Latency Metrics Logger for TASK-403.
Owner: Ta Quang Huy (Backend Core Dev).
"""

import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.log import AgentLog

logger = logging.getLogger(__name__)


class LatencyTracker:
    """
    Đồng hồ bấm giờ độ trễ cho mỗi lần gọi AI Agent:
    - mark_first_token(): ghi lại mốc ttft_ms (chỉ ghi ở token đầu tiên).
    - finish(): ghi lại mốc total_duration_ms khi AI trả lời xong hoàn toàn.
    """

    def __init__(self) -> None:
        self._start_perf: float = time.perf_counter()
        self.ttft_ms: Optional[int] = None
        self.total_duration_ms: int = 0

    def mark_first_token(self) -> int:
        """Ghi nhận thời điểm nhận token đầu tiên (Time To First Token, ms)."""
        if self.ttft_ms is None:
            elapsed = (time.perf_counter() - self._start_perf) * 1000
            self.ttft_ms = max(0, int(round(elapsed)))
        return self.ttft_ms

    def finish(self) -> int:
        """Chốt tổng thời gian xử lý của lượt gọi AI (ms)."""
        elapsed = (time.perf_counter() - self._start_perf) * 1000
        self.total_duration_ms = max(0, int(round(elapsed)))
        return self.total_duration_ms


class MetricsLogger:
    """Service ghi nhận và tổng hợp telemetry (tokens & latency) vào bảng core.agent_logs."""

    @staticmethod
    async def log_agent_metrics(
        db: AsyncSession,
        *,
        agent_name: str,
        input_tokens: int = 0,
        cached_input_tokens: int = 0,
        output_tokens: int = 0,
        llm_calls: int = 1,
        step_metrics: Optional[List[Dict[str, Any]]] = None,
        ttft_ms: Optional[int] = None,
        total_duration_ms: int = 0,
        status: str = "SUCCESS",
        user_id: Optional[str] = None,
        event_id: Optional[str] = None,
        plan_id: Optional[str] = None,
    ) -> Optional[AgentLog]:
        """
        Ghi 1 bản ghi telemetry vào bảng core.agent_logs.
        Bọc try/except để lỗi ghi log không bao giờ làm sập luồng trả lời AI chính.
        """
        safe_in = max(0, int(input_tokens))
        safe_cached = min(safe_in, max(0, int(cached_input_tokens)))
        safe_uncached = max(0, safe_in - safe_cached)
        cache_hit_pct = round((safe_cached / safe_in) * 100.0, 2) if safe_in > 0 else 0.0
        cache_miss_pct = round((safe_uncached / safe_in) * 100.0, 2) if safe_in > 0 else 0.0
        safe_out = max(0, int(output_tokens))
        safe_llm_calls = max(0, int(llm_calls))
        safe_ttft = max(0, int(ttft_ms)) if ttft_ms is not None else None
        safe_total = max(0, int(total_duration_ms))

        log_entry = AgentLog(
            id=str(uuid.uuid4()),
            agent_name=agent_name,
            user_id=user_id,
            event_id=event_id,
            plan_id=plan_id,
            llm_calls=safe_llm_calls,
            input_tokens=safe_in,
            cached_input_tokens=safe_cached,
            uncached_input_tokens=safe_uncached,
            cache_hit_pct=cache_hit_pct,
            cache_miss_pct=cache_miss_pct,
            output_tokens=safe_out,
            ttft_ms=safe_ttft,
            total_duration_ms=safe_total,
            duration_ms=safe_total,  # Đồng bộ với cột cũ để tương thích ngược
            step_metrics_json=step_metrics if step_metrics else None,
            status=status,
            created_at=datetime.now(timezone.utc),
        )

        try:
            db.add(log_entry)
            await db.commit()
            logger.info(
                "Recorded AI metrics: agent=%s status=%s calls=%d in=%d cached=%d (%.1f%%) "
                "out=%d ttft_ms=%s total_ms=%d",
                agent_name,
                status,
                safe_llm_calls,
                safe_in,
                safe_cached,
                cache_hit_pct,
                safe_out,
                safe_ttft,
                safe_total,
            )
            return log_entry
        except Exception as exc:
            logger.warning(f"Failed to persist AgentLog telemetry for '{agent_name}': {exc}")
            try:
                await db.rollback()
            except Exception:
                pass
            return None

    @staticmethod
    async def get_event_metrics_summary(
        db: AsyncSession,
        event_id: str,
    ) -> Dict[str, Any]:
        """Tổng hợp tổng số lần gọi AI, tổng token tiêu thụ, tỉ lệ KV cache và độ trễ trung bình của 1 phòng."""
        res = await db.execute(
            select(
                func.count(AgentLog.id),
                func.coalesce(func.sum(AgentLog.input_tokens), 0),
                func.coalesce(func.sum(AgentLog.cached_input_tokens), 0),
                func.coalesce(func.sum(AgentLog.output_tokens), 0),
                func.avg(AgentLog.ttft_ms),
                func.avg(AgentLog.total_duration_ms),
            ).where(AgentLog.event_id == event_id)
        )
        total_calls, sum_in, sum_cached, sum_out, avg_ttft, avg_total = res.one()
        total_in = int(sum_in or 0)
        total_cached = min(total_in, max(0, int(sum_cached or 0)))
        total_uncached = max(0, total_in - total_cached)
        weighted_hit_pct = round((total_cached / total_in) * 100.0, 2) if total_in > 0 else 0.0
        weighted_miss_pct = round((total_uncached / total_in) * 100.0, 2) if total_in > 0 else 0.0
        return {
            "event_id": event_id,
            "total_calls": int(total_calls or 0),
            "total_input_tokens": total_in,
            "total_cached_input_tokens": total_cached,
            "total_uncached_input_tokens": total_uncached,
            "cache_hit_pct": weighted_hit_pct,
            "cache_miss_pct": weighted_miss_pct,
            "total_output_tokens": int(sum_out or 0),
            "avg_ttft_ms": round(float(avg_ttft), 2) if avg_ttft is not None else None,
            "avg_total_duration_ms": round(float(avg_total), 2) if avg_total is not None else 0.0,
        }
