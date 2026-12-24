from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Any, Dict, List, Optional
from datetime import datetime
from app.core.sanitization import MAX_CHAT_MESSAGE_LENGTH, sanitize_ai_prompt, sanitize_text
from app.models.enums import ChatRole, ChatMessageType


MAX_AI_CHAT_MESSAGE_LENGTH = 4000


class ChatMessageCreate(BaseModel):
    role: ChatRole = ChatRole.USER
    content: str = Field(..., min_length=1, max_length=MAX_AI_CHAT_MESSAGE_LENGTH)
    message_type: ChatMessageType = ChatMessageType.CHAT
    metadata_: Optional[Dict[str, Any]] = Field(None, alias="metadata")

    @model_validator(mode="after")
    def sanitize_and_guard_content(self) -> "ChatMessageCreate":
        if self.role == ChatRole.AI:
            self.content = sanitize_text(self.content, max_length=MAX_AI_CHAT_MESSAGE_LENGTH)
        else:
            self.content = sanitize_ai_prompt(self.content, max_length=MAX_CHAT_MESSAGE_LENGTH)
        return self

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
