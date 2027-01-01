from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import String, Integer, Float, JSON, ForeignKey
from typing import Any, Dict, List, Optional
from .base import Base


class AgentLog(Base):
    __tablename__ = "agent_logs"

    agent_name: Mapped[str] = mapped_column(String)
    user_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    event_id: Mapped[Optional[str]] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"), nullable=True)
    plan_id: Mapped[Optional[str]] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"), nullable=True)
    llm_calls: Mapped[int] = mapped_column(Integer, default=1)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cached_input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    uncached_input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_hit_pct: Mapped[float] = mapped_column(Float, default=0.0)
    cache_miss_pct: Mapped[float] = mapped_column(Float, default=0.0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    # Thời gian chờ nhận token đầu tiên (Time To First Token, ms) — null nếu không streaming
    ttft_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Tổng thời gian xử lý của 1 lần gọi AI (ms)
    total_duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    # Giữ lại duration_ms đồng bộ với total_duration_ms để tương thích ngược
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    step_metrics_json: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String)
