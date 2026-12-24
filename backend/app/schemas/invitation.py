from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, computed_field, field_validator

from app.core.config import get_settings
from app.models.enums import EventRole, InvitationStatus

class InvitationBase(BaseModel):
    email: Optional[EmailStr] = None

class InvitationCreate(InvitationBase):
    invited_user_id: Optional[str] = None
    role: EventRole = EventRole.MEMBER
    expires_in_hours: int = Field(default=72, ge=1, le=720)

    @field_validator("role")
    @classmethod
    def validate_invitable_role(cls, value: EventRole) -> EventRole:
        if value == EventRole.HOST:
            raise ValueError(
                "Cannot directly assign HOST role via invitation; promote member after joining."
            )
        return value

class InvitationUpdate(BaseModel):
    status: InvitationStatus

    model_config = ConfigDict(from_attributes=True)

class InvitationAcceptRequest(BaseModel):

    token: str = Field(..., min_length=1, max_length=512)

    @field_validator("token")
    @classmethod
    def normalize_token(cls, value: str) -> str:
        cleaned = value.strip()
        if "/invite/" in cleaned:
            cleaned = cleaned.split("/invite/", 1)[1].split("?", 1)[0].strip("/")
        if not cleaned or len(cleaned) > 128:
            raise ValueError("Invitation token is invalid.")
        return cleaned

class InvitationResponse(InvitationBase):
    id: str
    event_id: str
    invited_by: str
    invited_user_id: Optional[str] = None
    token: Optional[str] = None
    role: EventRole = EventRole.MEMBER
    status: InvitationStatus
    created_at: datetime
    expires_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)

    @computed_field
    @property
    def invite_link(self) -> Optional[str]:
        if not self.token:
            return None
        base_url = get_settings().FRONTEND_URL.rstrip("/")
        return f"{base_url}/invite/{self.token}"

class MemberRoleUpdate(BaseModel):

    role: EventRole


class EventMemberDetailResponse(BaseModel):

    id: str
    event_id: str
    user_id:str
    role: EventRole
    dietary_notes: Optional[str] = None
    created_at: datetime
    full_name: Optional[str] = None
    email: Optional[str] = None
    avatar_url: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class InvitationAcceptResponse(BaseModel):

    invitation: InvitationResponse
    member: EventMemberDetailResponse

    @computed_field
    @property
    def event_id(self) -> str:
        return self.invitation.event_id

    @computed_field
    @property
    def role(self) -> EventRole:
        return self.member.role