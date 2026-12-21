from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base


class TripMemory(Base):
    __tablename__ = "trip_memories"

    event_id: Mapped[str] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    author_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    author_name: Mapped[str] = mapped_column(String(255), default="Thành viên")
    title: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text, default="")
    stop_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    image_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    location_tag: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    rating: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    likes_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    comments: Mapped[List["MemoryComment"]] = relationship(
        "MemoryComment",
        back_populates="memory",
        cascade="all, delete-orphan",
        order_by="MemoryComment.created_at.asc()",
    )

    __table_args__ = (
        CheckConstraint(
            "rating IS NULL OR (rating >= 1 AND rating <= 5)",
            name="ck_trip_memories_rating_range",
        ),
    )


class MemoryComment(Base):
    __tablename__ = "memory_comments"

    memory_id: Mapped[str] = mapped_column(
        ForeignKey("trip_memories.id", ondelete="CASCADE"), index=True
    )
    author_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    author_name: Mapped[str] = mapped_column(String(255), default="Thành viên")
    parent_comment_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("memory_comments.id", ondelete="SET NULL"), nullable=True
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)

    memory: Mapped["TripMemory"] = relationship("TripMemory", back_populates="comments")
