"""Pydantic schemas for Friends Network, Room Join-by-Code, Join Requests, and Guest Preview (TASK-216)."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.sanitization import sanitize_text


class FriendRequestCreate(BaseModel):
    target: Optional[str] = None
    name: Optional[str] = None
    email: Optional[str] = None

    @field_validator("target", "name", "email")
    @classmethod
    def sanitize_optional_fields(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return sanitize_text(value, max_length=255, allow_empty=True)


class FriendResponse(BaseModel):
    id: str
    name: str
    email: str
    avatar: Optional[str] = None
    status: str  # accepted | pending_in | pending_out | rejected
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class JoinByCodeRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=512)
    mode: Literal["instant", "approval", "guest_preview"] = "instant"
    message: Optional[str] = Field(None, max_length=500)

    @field_validator("code")
    @classmethod
    def sanitize_code(cls, value: str) -> str:
        return sanitize_text(value, max_length=512)

    @field_validator("message")
    @classmethod
    def sanitize_message(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return sanitize_text(value, max_length=500, allow_empty=True)


class JoinByCodeResponse(BaseModel):
    status: str  # joined | pending_approval | guest_preview
    event_id: str
    event_name: str
    role: Optional[str] = None
    request_id: Optional[str] = None
    allow_guest_preview: bool = False


class JoinRequestResponse(BaseModel):
    id: str
    event_id: str
    user_id: Optional[str] = None
    user_name: str
    user_email: Optional[str] = None
    message: Optional[str] = None
    status: str  # pending | approved | rejected
    reviewed_by: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class EventGuestPreviewResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    destination: Optional[str] = None
    location: Optional[str] = None
    scope: str
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    member_count: int = 0
    invite_policy: str
    allow_guest_preview: bool
    is_member: bool = False
    is_guest_preview: bool = False
    pending_request_status: Optional[str] = None
