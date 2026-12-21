"""
Packing Checklist CRUD API (TASK-318).
Owner: Ta Quang Huy (Backend Core Dev).
"""

import uuid
from datetime import datetime, timezone
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_event_membership, require_member
from app.core.database import get_db
from app.models.checklist import ChecklistItem
from app.models.event import Event, EventMember
from app.schemas.checklist import (
    ChecklistItemCreate,
    ChecklistItemResponse,
    ChecklistItemUpdate,
)
from app.services.room_socket_manager import room_socket_manager

router = APIRouter(tags=["checklist"])


async def   _ensure_event_exists(db: AsyncSession, event_id: str) -> None:
    res = await db.execute(select(Event.id).where(Event.id == event_id))
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Event room not found")


@router.get("/events/{event_id}/checklist", response_model=List[ChecklistItemResponse])
async def list_checklist_items(
    event_id: str,
    _member: EventMember = Depends(get_event_membership),
    db: AsyncSession = Depends(get_db),
):
    """Lấy danh sách đồ cần chuẩn bị của phòng (mọi thành viên trong phòng đều xem được)."""
    await _ensure_event_exists(db, event_id)
    res = await db.execute(
        select(ChecklistItem)
        .where(ChecklistItem.event_id == event_id)
        .order_by(ChecklistItem.created_at.asc())
    )
    return list(res.scalars().all())


@router.post(
    "/events/{event_id}/checklist",
    response_model=ChecklistItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_checklist_item(
    event_id: str,
    payload: ChecklistItemCreate,
    member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    """Thêm 1 món đồ mới vào checklist chuẩn bị của phòng."""
    await _ensure_event_exists(db, event_id)
    item = ChecklistItem(
        id=str(uuid.uuid4()),
        event_id=event_id,
        title=payload.title,
        category=payload.category,
        is_checked=False,
        assigned_to_user_id=payload.assigned_to_user_id,
        created_by_id=member.user_id,
        created_at=datetime.now(timezone.utc),
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    await room_socket_manager.broadcast_event(
        event_id, "checklist:updated", {"action": "created", "item_id": item.id}, user_id=member.user_id
    )
    return item


@router.patch(
    "/events/{event_id}/checklist/{item_id}",
    response_model=ChecklistItemResponse,
)
async def update_checklist_item(
    event_id: str,
    item_id: str,
    payload: ChecklistItemUpdate,
    _member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    """Cập nhật món đồ: tick/bỏ tick is_checked, đổi tên, hoặc phân công thành viên."""
    res = await db.execute(
        select(ChecklistItem).where(
            ChecklistItem.id == item_id, ChecklistItem.event_id == event_id
        )
    )
    item = res.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Checklist item not found")

    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(item, field, value)

    if update_data:
        await db.commit()
        await db.refresh(item)
        await room_socket_manager.broadcast_event(
            event_id, "checklist:updated", {"action": "updated", "item_id": item.id}
        )
    return item


@router.delete(
    "/events/{event_id}/checklist/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_checklist_item(
    event_id: str,
    item_id: str,
    _member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    """Xóa 1 món đồ khỏi checklist của phòng."""
    res = await db.execute(
        select(ChecklistItem).where(
            ChecklistItem.id == item_id, ChecklistItem.event_id == event_id
        )
    )
    item = res.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Checklist item not found")

    await db.delete(item)
    await db.commit()
    await room_socket_manager.broadcast_event(
        event_id, "checklist:updated", {"action": "deleted", "item_id": item_id}
    )

