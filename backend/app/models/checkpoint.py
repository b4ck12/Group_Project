"""SQLAlchemy model for typed AI agent JSONB checkpoints in schema `checkpoints` (TASK-309)."""

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class AgentCheckpoint(Base):
    """Versioned JSONB snapshot of `AgentState` persisted in `checkpoints.agent_checkpoints`."""

    __tablename__ = "agent_checkpoints"
    __table_args__ = (
        UniqueConstraint("event_id", "version", name="uq_agent_checkpoints_event_version"),
        Index(
            "ix_checkpoints_agent_checkpoints_event_latest",
            "event_id",
            "is_latest",
        ),
        {"schema": "checkpoints"},
    )

    event_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    phase: Mapped[str] = mapped_column(String(50), nullable=False)
    step_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    macro_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    final_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_latest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    state_payload: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
    )
    checkpoint_metadata: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
