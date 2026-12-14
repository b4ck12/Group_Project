from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import String, Integer, ForeignKey
from typing import Optional
from .base import Base

class AgentLog(Base):
    __tablename__ = "agent_logs"

    agent_name: Mapped[str] = mapped_column(String)
    user_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    event_id: Mapped[Optional[str]] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"), nullable=True)
    plan_id: Mapped[Optional[str]] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    # Thời gian chờ nhận token đầu tiên (Time To First Token, ms) — null nếu không streaming
    ttft_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Tổng thời gian xử lý của 1 lần gọi AI (ms)
    total_duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    # Giữ lại duration_ms đồng bộ với total_duration_ms để tương thích ngược
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String)