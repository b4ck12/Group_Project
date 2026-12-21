"""Pydantic schemas for Trip Memories & normalized Memory Comments (TASK-416)."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.sanitization import sanitize_text


class MemoryCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    content: str = Field("", max_length=5000)
    stop_name: Optional[str] = Field(None, max_length=255)
    image_url: Optional[str] = Field(None, max_length=2000)
    location_tag: Optional[str] = Field(None, max_length=255)
    rating: Optional[float] = Field(None, ge=1, le=5)

    @field_validator("title")
    @classmethod
    def sanitize_title(cls, value: str) -> str:
        return sanitize_text(value, max_length=255)

    @field_validator("content")
    @classmethod
    def sanitize_content(cls, value: str) -> str:
        return sanitize_text(value, max_length=5000, allow_empty=True)

    @field_validator("stop_name", "location_tag")
    @classmethod
    def sanitize_optional_tags(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return sanitize_text(value, max_length=255, allow_empty=True)


class MemoryUpdateRequest(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    content: Optional[str] = Field(None, max_length=5000)
    stop_name: Optional[str] = Field(None, max_length=255)
    image_url: Optional[str] = Field(None, max_length=2000)
    location_tag: Optional[str] = Field(None, max_length=255)
    rating: Optional[float] = Field(None, ge=1, le=5)

    @field_validator("title")
    @classmethod
    def sanitize_optional_title(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return sanitize_text(value, max_length=255)

    @field_validator("content")
    @classmethod
    def sanitize_optional_content(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return sanitize_text(value, max_length=5000, allow_empty=True)

    @field_validator("stop_name", "location_tag")
    @classmethod
    def sanitize_optional_tags(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return sanitize_text(value, max_length=255, allow_empty=True)


class MemoryCommentCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=1000)
    parent_comment_id: Optional[str] = None

    @field_validator("content")
    @classmethod
    def sanitize_comment_content(cls, value: str) -> str:
        return sanitize_text(value, max_length=1000)


class MemoryCommentResponse(BaseModel):
    id: str
    memory_id: str
    author_id: Optional[str] = None
    author_name: str
    parent_comment_id: Optional[str] = None
    content: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class MemoryResponse(BaseModel):
    id: str
    event_id: str
    author_id: Optional[str] = None
    author_name: str
    title: str
    content: str
    stop_name: Optional[str] = None
    image_url: Optional[str] = None
    location_tag: Optional[str] = None
    rating: Optional[float] = None
    likes: List[str] = Field(default_factory=list)
    comments: List[MemoryCommentResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)
