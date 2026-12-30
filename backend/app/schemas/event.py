from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Optional, List
from datetime import datetime
from decimal import Decimal
from app.core.sanitization import (
    MAX_EVENT_DESCRIPTION_LENGTH,
    clean_optional_text,
    sanitize_text,
)
from app.models.enums import EventType, EventRole, EventScope, BudgetTier, InvitePolicy


class EventBase(BaseModel):
    name: str
    description: Optional[str] = None
    type: EventType = EventType.TRAVEL
    scope: EventScope = EventScope.VACATION
    destination: Optional[str] = None
    location: Optional[str] = None
    budget_tier: Optional[BudgetTier] = None
    total_budget: Optional[Decimal] = Field(None, ge=0)
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    invite_policy: InvitePolicy = InvitePolicy.INSTANT
    allow_guest_preview: bool = False

    @field_validator("name")
    @classmethod
    def sanitize_name(cls, value: str) -> str:
        return sanitize_text(value, max_length=255)

    @field_validator("description")
    @classmethod
    def sanitize_description(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return sanitize_text(value, max_length=MAX_EVENT_DESCRIPTION_LENGTH, allow_empty=True)

    @field_validator("destination", "location")
    @classmethod
    def sanitize_location_fields(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        sanitized = sanitize_text(value, max_length=255, allow_empty=True)
        return clean_optional_text(sanitized)


class EventCreate(EventBase):
    pass


class EventUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    type: Optional[EventType] = None
    scope: Optional[EventScope] = None
    destination: Optional[str] = None
    location: Optional[str] = None
    budget_tier: Optional[BudgetTier] = None
    total_budget: Optional[Decimal] = Field(None, ge=0)
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    macro_locked: Optional[bool] = None
    final_locked: Optional[bool] = None
    invite_policy: Optional[InvitePolicy] = None
    allow_guest_preview: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def sanitize_optional_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return sanitize_text(value, max_length=255)

    @field_validator("description")
    @classmethod
    def sanitize_optional_description(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return sanitize_text(value, max_length=MAX_EVENT_DESCRIPTION_LENGTH, allow_empty=True)

    @field_validator("destination", "location")
    @classmethod
    def sanitize_optional_location_fields(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        sanitized = sanitize_text(value, max_length=255, allow_empty=True)
        return clean_optional_text(sanitized)

    model_config = ConfigDict(from_attributes=True)


class EventResponse(EventBase):
    id: str
    invite_code: Optional[str] = None
    invite_policy: InvitePolicy = InvitePolicy.INSTANT
    allow_guest_preview: bool = False
    macro_locked: bool = False
    final_locked: bool = False
    created_by: Optional[str] = None
    my_role: Optional[EventRole] = None
    member_count: Optional[int] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    @field_validator("invite_policy", mode="before")
    @classmethod
    def default_invite_policy_if_none(cls, value):
        return InvitePolicy.INSTANT if value is None else value

    @field_validator("allow_guest_preview", mode="before")
    @classmethod
    def default_allow_guest_preview_if_none(cls, value):
        return False if value is None else value

    model_config = ConfigDict(from_attributes=True)


class EventMemberResponse(BaseModel):
    id: str
    event_id: str
    user_id: str
    role: EventRole
    dietary_notes: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class EventDetailResponse(EventResponse):
    members: List[EventMemberResponse] = []

    model_config = ConfigDict(from_attributes=True)
