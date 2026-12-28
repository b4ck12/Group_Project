"""
Trip Memories, Normalized Memory Comments & Search API Router (TASK-416).
"""

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.v1.dependencies import get_current_user_id
from app.core.database import get_db
from app.core.sanitization import escape_like
from app.models.enums import EventRole
from app.models.event import Event, EventMember
from app.models.memory import MemoryComment, TripMemory
from app.models.user import User
from app.schemas.memory import (
    MemoryCommentCreateRequest,
    MemoryCommentResponse,
    MemoryCreateRequest,
    MemoryResponse,
    MemoryUpdateRequest,
)
from app.services.room_socket_manager import room_socket_manager

router = APIRouter(tags=["memories"])


def _serialize_memory(m: TripMemory) -> MemoryResponse:
    comments = [
        MemoryCommentResponse(
            id=c.id,
            memory_id=c.memory_id,
            author_id=c.author_id,
            author_name=c.author_name,
            parent_comment_id=c.parent_comment_id,
            content=c.content,
            created_at=c.created_at,
        )
        for c in (m.comments or [])
    ]
    return MemoryResponse(
        id=m.id,
        event_id=m.event_id,
        author_id=m.author_id,
        author_name=m.author_name,
        title=m.title,
        content=m.content,
        stop_name=m.stop_name,
        image_url=m.image_url,
        location_tag=m.location_tag,
        rating=m.rating,
        likes=list(m.likes_json or []),
        comments=comments,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


async def _load_memory_with_comments(db: AsyncSession, memory_id: str) -> Optional[TripMemory]:
    stmt = (
        select(TripMemory)
        .options(selectinload(TripMemory.comments))
        .where(TripMemory.id == memory_id)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def _get_event_membership(
    db: AsyncSession, event_id: str, user_id: str
) -> Optional[EventMember]:
    return (
        await db.execute(
            select(EventMember).where(
                EventMember.event_id == event_id,
                EventMember.user_id == user_id,
            )
        )
    ).scalar_one_or_none()


async def _ensure_event_read_access(db: AsyncSession, event_id: str, user_id: str) -> Event:
    event = (await db.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy phòng chuyến đi.",
        )
    member = await _get_event_membership(db, event_id, user_id)
    if not member:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bạn không có quyền xem nhật ký của phòng này.",
        )
    return event


async def _ensure_event_write_access(db: AsyncSession, event_id: str, user_id: str) -> EventMember:
    event = (await db.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy phòng chuyến đi.",
        )
    member = await _get_event_membership(db, event_id, user_id)
    if not member or member.role not in (EventRole.HOST, EventRole.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ thành viên phòng mới có quyền thực hiện thao tác này.",
        )
    return member


@router.get(
    "/memories",
    response_model=List[MemoryResponse],
    summary="Tìm kiếm & lọc nhật ký từ các chuyến đi",
)
async def list_and_search_memories(
    q: Optional[str] = Query(
        None, description="Từ khóa tìm trong tiêu đề, nội dung, địa điểm, tác giả"
    ),
    trip_id: Optional[str] = Query(None, description="Lọc theo ID chuyến đi (event_id)"),
    location: Optional[str] = Query(None, description="Lọc theo địa điểm / điểm đến"),
    min_rating: Optional[float] = Query(
        None, ge=1, le=5, description="Lọc theo điểm đánh giá tối thiểu (1-5)"
    ),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(TripMemory)
        .join(Event, Event.id == TripMemory.event_id)
        .options(selectinload(TripMemory.comments))
    )

    if trip_id and trip_id.strip():
        target_trip_id = trip_id.strip()
        event = (
            await db.execute(select(Event).where(Event.id == target_trip_id))
        ).scalar_one_or_none()
        if not event:
            return []
        member = await _get_event_membership(db, target_trip_id, user_id)
        if not member:
            return []
        stmt = stmt.where(TripMemory.event_id == target_trip_id)
    else:
        member_event_ids = (
            (await db.execute(select(EventMember.event_id).where(EventMember.user_id == user_id)))
            .scalars()
            .all()
        )
        if not member_event_ids:
            return []
        stmt = stmt.where(TripMemory.event_id.in_(member_event_ids))

    if q and q.strip():
        pattern = f"%{escape_like(q.strip())}%"
        stmt = stmt.where(
            or_(
                TripMemory.title.ilike(pattern, escape="\\"),
                TripMemory.content.ilike(pattern, escape="\\"),
                TripMemory.location_tag.ilike(pattern, escape="\\"),
                TripMemory.stop_name.ilike(pattern, escape="\\"),
                TripMemory.author_name.ilike(pattern, escape="\\"),
            )
        )

    if location and location.strip():
        loc_pattern = f"%{escape_like(location.strip())}%"
        stmt = stmt.where(
            or_(
                TripMemory.location_tag.ilike(loc_pattern, escape="\\"),
                Event.destination.ilike(loc_pattern, escape="\\"),
                Event.location.ilike(loc_pattern, escape="\\"),
            )
        )

    if min_rating is not None:
        stmt = stmt.where(TripMemory.rating >= min_rating)

    stmt = stmt.order_by(TripMemory.created_at.desc()).offset(offset).limit(limit)
    rows = (await db.execute(stmt)).scalars().all()
    return [_serialize_memory(r) for r in rows]


@router.get(
    "/events/{event_id}/memories",
    response_model=List[MemoryResponse],
    summary="Danh sách nhật ký của một phòng chuyến đi",
)
async def list_event_memories(
    event_id: str,
    q: Optional[str] = Query(None),
    location: Optional[str] = Query(None),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_event_read_access(db, event_id, user_id)

    stmt = (
        select(TripMemory)
        .options(selectinload(TripMemory.comments))
        .where(TripMemory.event_id == event_id)
    )
    if q and q.strip():
        pattern = f"%{escape_like(q.strip())}%"
        stmt = stmt.where(
            or_(
                TripMemory.title.ilike(pattern, escape="\\"),
                TripMemory.content.ilike(pattern, escape="\\"),
                TripMemory.location_tag.ilike(pattern, escape="\\"),
                TripMemory.stop_name.ilike(pattern, escape="\\"),
                TripMemory.author_name.ilike(pattern, escape="\\"),
            )
        )
    if location and location.strip():
        stmt = stmt.where(
            TripMemory.location_tag.ilike(f"%{escape_like(location.strip())}%", escape="\\")
        )

    stmt = stmt.order_by(TripMemory.created_at.desc())
    rows = (await db.execute(stmt)).scalars().all()
    return [_serialize_memory(r) for r in rows]


@router.post(
    "/events/{event_id}/memories",
    response_model=MemoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Đăng bài kỷ niệm & đánh giá sao trong phòng chuyến đi",
)
async def create_event_memory(
    event_id: str,
    payload: MemoryCreateRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_event_write_access(db, event_id, user_id)

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    memory = TripMemory(
        event_id=event_id,
        author_id=user_id,
        author_name=user.full_name if user else "Thành viên",
        title=payload.title,
        content=payload.content,
        stop_name=payload.stop_name,
        image_url=payload.image_url,
        location_tag=payload.location_tag,
        rating=payload.rating,
        likes_json=[],
    )
    db.add(memory)
    await db.commit()

    loaded = await _load_memory_with_comments(db, memory.id)
    await room_socket_manager.broadcast_event(
        room_id=event_id,
        event_type="memories:updated",
        user_id=user_id,
        payload={"action": "created", "memory_id": memory.id},
    )
    member_ids = (
        (await db.execute(select(EventMember.user_id).where(EventMember.event_id == event_id)))
        .scalars()
        .all()
    )
    await room_socket_manager.push_to_users(
        list(member_ids),
        "user:memories_updated",
        {"event_id": event_id, "action": "created", "memory_id": memory.id},
    )
    return _serialize_memory(loaded)


@router.get(
    "/memories/{memory_id}",
    response_model=MemoryResponse,
    summary="Chi tiết một bài nhật ký kèm bình luận",
)
async def get_memory(
    memory_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    memory = await _load_memory_with_comments(db, memory_id)
    if not memory:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy bài nhật ký.",
        )
    await _ensure_event_read_access(db, memory.event_id, user_id)
    return _serialize_memory(memory)


@router.patch(
    "/memories/{memory_id}",
    response_model=MemoryResponse,
    summary="Chỉnh sửa bài nhật ký (tác giả hoặc Host phòng)",
)
async def update_memory(
    memory_id: str,
    payload: MemoryUpdateRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    memory = await _load_memory_with_comments(db, memory_id)
    if not memory:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy bài nhật ký.",
        )

    member = await _get_event_membership(db, memory.event_id, user_id)
    is_host = member is not None and member.role == EventRole.HOST
    if memory.author_id != user_id and not is_host:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ tác giả bài viết hoặc Host phòng mới có quyền chỉnh sửa.",
        )

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(memory, field, value)
    memory.updated_at = datetime.now(timezone.utc)
    await db.commit()

    loaded = await _load_memory_with_comments(db, memory.id)
    await room_socket_manager.broadcast_event(
        room_id=memory.event_id,
        event_type="memories:updated",
        user_id=user_id,
        payload={"action": "liked", "memory_id": memory.id},
    )
    member_ids = (
        (
            await db.execute(
                select(EventMember.user_id).where(EventMember.event_id == memory.event_id)
            )
        )
        .scalars()
        .all()
    )
    await room_socket_manager.push_to_users(
        list(member_ids),
        "user:memories_updated",
        {"event_id": memory.event_id, "action": "liked", "memory_id": memory.id},
    )
    return _serialize_memory(loaded)


@router.delete(
    "/memories/{memory_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Xóa bài nhật ký (tác giả hoặc Host phòng)",
)
async def delete_memory(
    memory_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    memory = (
        await db.execute(select(TripMemory).where(TripMemory.id == memory_id))
    ).scalar_one_or_none()
    if not memory:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy bài nhật ký.",
        )

    member = await _get_event_membership(db, memory.event_id, user_id)
    is_host = member is not None and member.role == EventRole.HOST
    if memory.author_id != user_id and not is_host:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ tác giả bài viết hoặc Host phòng mới có quyền xóa.",
        )

    event_id = memory.event_id
    await db.delete(memory)
    await db.commit()
    await room_socket_manager.broadcast_event(
        room_id=event_id,
        event_type="memories:updated",
        user_id=user_id,
        payload={"action": "deleted", "memory_id": memory_id},
    )
    member_ids = (
        (await db.execute(select(EventMember.user_id).where(EventMember.event_id == event_id)))
        .scalars()
        .all()
    )
    await room_socket_manager.push_to_users(
        list(member_ids),
        "user:memories_updated",
        {"event_id": event_id, "action": "deleted", "memory_id": memory_id},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/memories/{memory_id}/like",
    response_model=MemoryResponse,
    summary="Thích / bỏ thích bài nhật ký",
)
async def toggle_memory_like(
    memory_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    memory = await _load_memory_with_comments(db, memory_id)
    if not memory:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy bài nhật ký.",
        )
    await _ensure_event_write_access(db, memory.event_id, user_id)

    likes = list(memory.likes_json or [])
    if user_id in likes:
        likes.remove(user_id)
    else:
        likes.append(user_id)
    memory.likes_json = likes
    await db.commit()

    loaded = await _load_memory_with_comments(db, memory.id)
    await room_socket_manager.broadcast_event(
        room_id=memory.event_id,
        event_type="memories:updated",
        user_id=user_id,
        payload={"action": "liked", "memory_id": memory.id},
    )
    member_ids = (
        (
            await db.execute(
                select(EventMember.user_id).where(EventMember.event_id == memory.event_id)
            )
        )
        .scalars()
        .all()
    )
    await room_socket_manager.push_to_users(
        list(member_ids),
        "user:memories_updated",
        {"event_id": memory.event_id, "action": "liked", "memory_id": memory.id},
    )
    return _serialize_memory(loaded)


@router.post(
    "/memories/{memory_id}/comments",
    response_model=MemoryResponse,
    summary="Bình luận hoặc trả lời bình luận trên bài nhật ký",
)
async def add_memory_comment(
    memory_id: str,
    payload: MemoryCommentCreateRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    memory = (
        await db.execute(select(TripMemory).where(TripMemory.id == memory_id))
    ).scalar_one_or_none()
    if not memory:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy bài nhật ký.",
        )
    await _ensure_event_write_access(db, memory.event_id, user_id)

    if payload.parent_comment_id:
        parent = (
            await db.execute(
                select(MemoryComment).where(
                    MemoryComment.id == payload.parent_comment_id,
                    MemoryComment.memory_id == memory_id,
                )
            )
        ).scalar_one_or_none()
        if not parent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy bình luận gốc để trả lời.",
            )

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    comment = MemoryComment(
        memory_id=memory_id,
        author_id=user_id,
        author_name=user.full_name if user else "Thành viên",
        parent_comment_id=payload.parent_comment_id,
        content=payload.content,
    )
    db.add(comment)
    await db.commit()

    loaded = await _load_memory_with_comments(db, memory_id)
    await room_socket_manager.broadcast_event(
        room_id=memory.event_id,
        event_type="memories:updated",
        user_id=user_id,
        payload={"action": "commented", "memory_id": memory_id},
    )
    member_ids = (
        (
            await db.execute(
                select(EventMember.user_id).where(EventMember.event_id == memory.event_id)
            )
        )
        .scalars()
        .all()
    )
    await room_socket_manager.push_to_users(
        list(member_ids),
        "user:memories_updated",
        {"event_id": memory.event_id, "action": "commented", "memory_id": memory_id},
    )
    return _serialize_memory(loaded)


@router.delete(
    "/memories/{memory_id}/comments/{comment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Xóa bình luận (tác giả bình luận hoặc Host phòng)",
)
async def delete_memory_comment(
    memory_id: str,
    comment_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    memory = (
        await db.execute(select(TripMemory).where(TripMemory.id == memory_id))
    ).scalar_one_or_none()
    if not memory:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy bài nhật ký.",
        )
    comment = (
        await db.execute(
            select(MemoryComment).where(
                MemoryComment.id == comment_id,
                MemoryComment.memory_id == memory_id,
            )
        )
    ).scalar_one_or_none()
    if not comment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy bình luận.",
        )

    member = await _get_event_membership(db, memory.event_id, user_id)
    is_host = member is not None and member.role == EventRole.HOST
    if comment.author_id != user_id and not is_host:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ tác giả bình luận hoặc Host phòng mới có quyền xóa.",
        )

    await db.delete(comment)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
