from datetime import datetime, timezone
from typing import Any, Dict, List
from sqlalchemy import Boolean, DateTime, ForeignKey, JSON, String
from sqlalchemy.orm import Mapped, mapped_column
from .base import Base


class RoomLiveState(Base):
    """Persisted collaborative room state: ready-state per user_id, live prep/proposal state, and synced invite settings."""

    __tablename__ = "room_live_states"

    event_id: Mapped[str] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), unique=True, index=True
    )
    invite_code: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    invite_policy: Mapped[str] = mapped_column(String(32), default="APPROVAL_REQUIRED")
    allow_guest_preview: Mapped[bool] = mapped_column(Boolean, default=True)
    ready_members_json: Mapped[Dict[str, bool]] = mapped_column(JSON, default=dict)
    prep_state_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    proposals_json: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list)
    plan_stage: Mapped[str] = mapped_column(String(32), default="empty")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
