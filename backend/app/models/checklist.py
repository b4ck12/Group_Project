"""
Packing Checklist database model (TASK-318).
Owner: Ta Quang Huy (Backend Core Dev).
"""

from typing import Optional
from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class ChecklistItem(Base):
    """Bảng lưu danh sách đồ dùng cần chuẩn bị theo từng phòng (event_id)."""

    __tablename__ = "checklist_items"

    event_id: Mapped[str] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    is_checked: Mapped[bool] = mapped_column(Boolean, default=False)
    assigned_to_user_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_by_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
