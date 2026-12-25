from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from sqlalchemy import Boolean, String, Enum, DateTime, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base
from .enums import SystemRole, AuthProvider

if TYPE_CHECKING:
    from .event import EventMember

class User(Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String, unique=True, index=True)
    password_hash: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    full_name: Mapped[str] = mapped_column(String)
    avatar_url: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    dietary_preferences: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    app_settings: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    is_email_verified: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    provider: Mapped[AuthProvider] = mapped_column(Enum(AuthProvider), default=AuthProvider.LOCAL)
    role: Mapped[SystemRole] = mapped_column(Enum(SystemRole), default=SystemRole.USER)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    event_members: Mapped[List["EventMember"]] = relationship("EventMember", back_populates="user")
  