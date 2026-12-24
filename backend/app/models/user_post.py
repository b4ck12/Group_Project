from typing import Any, List, Optional
from sqlalchemy import ForeignKey, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class UserPost(Base):
    """Bài viết cá nhân trên trang hồ sơ người dùng (giống tường Facebook cá nhân)."""

    __tablename__ = "user_posts"

    user_id: Mapped[str] = mapped_column(
        String, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    image_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    location: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    likes_json: Mapped[Optional[List[Any]]] = mapped_column(JSON, nullable=True, default=list)
