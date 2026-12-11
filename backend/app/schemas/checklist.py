"""
Pydantic schemas for Packing Checklist API (TASK-318).
Owner: Ta Quang Huy (Backend Core Dev).
"""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class ChecklistItemCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    category: Optional[str] = Field(default=None, max_length=100)
    assigned_to_user_id: Optional[str] = None


class ChecklistItemUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    category: Optional[str] = Field(default=None, max_length=100)
    is_checked: Optional[bool] = None
    assigned_to_user_id: Optional[str] = None


class ChecklistItemResponse(BaseModel):
    id: str
    event_id: str
    title: str
    category: Optional[str] = None
    is_checked: bool = False
    assigned_to_user_id: Optional[str] = None
    created_by_id: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
