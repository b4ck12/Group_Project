from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Any, Dict, List, Optional
from datetime import datetime
from app.core.sanitization import MAX_CHAT_MESSAGE_LENGTH, sanitize_ai_prompt
from app.models.enums import ChatRole, ChatMessageType


class ChatMessageCreate(BaseModel):
    content: str = Field(..., min_length=1, max_length=MAX_CHAT_MESSAGE_LENGTH)
    role: ChatRole = ChatRole.USER
    message_type: ChatMessageType = ChatMessageType.CHAT
    metadata_: Optional[Dict[str, Any]] = Field(None, alias="metadata")

    @field_validator("content")
    @classmethod
    def sanitize_and_guard_content(cls, value: str) -> str:
        return sanitize_ai_prompt(value, max_length=MAX_CHAT_MESSAGE_LENGTH)

    model_config = ConfigDict(populate_by_name=True)


class ChatMessageResponse(BaseModel):
    id: str
    event_id: str
    user_id: Optional[str] = None
    role: ChatRole
    message_type: ChatMessageType = ChatMessageType.CHAT
    content: str
    metadata_: Optional[Dict[str, Any]] = Field(None, alias="metadata")
    created_at: datetime

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


class ChatMessageListResponse(BaseModel):
    messages: List[ChatMessageResponse] = Field(default_factory=list)
    total: int = Field(default=0, ge=0)
    has_more: bool = False

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)
