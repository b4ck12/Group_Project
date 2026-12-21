"""
Social, Memories & Join-Request API Router (Friends, Trip Memories, Room Join Requests).
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_current_user_id, require_host
from app.core.database import get_db
from app.models.enums import EventRole
from app.models.event import Event, EventMember
from app.models.social import EventJoinRequest, Friendship, TripMemory
from app.models.user import User

router = APIRouter(tags=["social"])


# =====================================================================
# Schemas
# =====================================================================

class FriendRequestCreate(BaseModel):
    target: Optional[str] = None
    name: Optional[str] = None
    email: Optional[str] = None


class FriendResponse(BaseModel):
    id: str
    name: str
    email: str
    avatar: Optional[str] = None
    status: str  # accepted | pending_in | pending_out
    created_at: datetime


class MemoryCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    content: str = ""
    image_url: Optional[str] = None
    location_tag: Optional[str] = None
    rating: Optional[float] = None


class MemoryCommentCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=1000)


class MemoryResponse(BaseModel):
    id: str
    event_id: str
    author_id: Optional[str] = None
    author_name: str
    title: str
    content: str
    image_url: Optional[str] = None
    location_tag: Optional[str] = None
    rating: Optional[float] = None
    likes: List[str] = Field(default_factory=list)
    comments: List[Dict[str, Any]] = Field(default_factory=list)
    created_at: datetime


class JoinByCodeRequest(BaseModel):
    code: str = Field(..., min_length=1)
    mode: Optional[str] = "instant"  # instant | approval
    message: Optional[str] = None


class JoinRequestResponse(BaseModel):
    id: str
    event_id: str
    user_id: Optional[str] = None
    user_name: str
    user_email: Optional[str] = None
    message: Optional[str] = None
    status: str
    created_at: datetime


# =====================================================================
# Friends Endpoints
# =====================================================================

@router.get("/friends", response_model=List[FriendResponse], summary="Danh sách bạn bè và lời mời kết bạn")
async def list_friends(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Friendship).where(
        or_(Friendship.requester_id == user_id, Friendship.addressee_id == user_id)
    ).order_by(Friendship.created_at.desc())
    rows = (await db.execute(stmt)).scalars().all()

    other_ids = {
        row.addressee_id if row.requester_id == user_id else row.requester_id
        for row in rows
        if (row.addressee_id if row.requester_id == user_id else row.requester_id)
    }
    users_by_id: Dict[str, User] = {}
    if other_ids:
        u_rows = (await db.execute(select(User).where(User.id.in_(other_ids)))).scalars().all()
        users_by_id = {u.id: u for u in u_rows}

    result: List[FriendResponse] = []
    for row in rows:
        is_requester = row.requester_id == user_id
        other_id = row.addressee_id if is_requester else row.requester_id
        other_user = users_by_id.get(other_id) if other_id else None
        if row.status == "accepted":
            ui_status = "accepted"
        else:
            ui_status = "pending_out" if is_requester else "pending_in"

        result.append(
            FriendResponse(
                id=row.id,
                name=(other_user.full_name if other_user else row.target_name) or "Bạn bè",
                email=(other_user.email if other_user else row.target_email) or "",
                avatar=other_user.avatar_url if other_user else None,
                status=ui_status,
                created_at=row.created_at,
            )
        )
    return result


@router.post("/friends/requests", response_model=FriendResponse, status_code=status.HTTP_201_CREATED)
async def create_friend_request(
    payload: FriendRequestCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    raw_target = (payload.email or payload.target or payload.name or "").strip()
    if not raw_target:
        raise HTTPException(status_code=422, detail="Vui lòng nhập email hoặc tên bạn bè.")

    target_user: Optional[User] = None
    if "@" in raw_target:
        target_user = (
            await db.execute(select(User).where(User.email == raw_target.lower()))
        ).scalar_one_or_none()
    else:
        target_user = (
            await db.execute(select(User).where(User.full_name.ilike(f"%{raw_target}%")).limit(1))
        ).scalar_one_or_none()

    if target_user and target_user.id == user_id:
        raise HTTPException(status_code=400, detail="Không thể tự kết bạn với chính mình.")

    friendship = Friendship(
        requester_id=user_id,
        addressee_id=target_user.id if target_user else None,
        target_name=target_user.full_name if target_user else (payload.name or raw_target.split("@")[0]),
        target_email=target_user.email if target_user else (raw_target if "@" in raw_target else None),
        status="pending" if target_user else "accepted",
    )
    db.add(friendship)
    await db.commit()
    await db.refresh(friendship)

    return FriendResponse(
        id=friendship.id,
        name=friendship.target_name,
        email=friendship.target_email or "",
        avatar=target_user.avatar_url if target_user else None,
        status="pending_out" if friendship.status == "pending" else "accepted",
        created_at=friendship.created_at,
    )


@router.post("/friends/requests/{friendship_id}/accept", response_model=FriendResponse)
async def accept_friend_request(
    friendship_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    friendship = (
        await db.execute(select(Friendship).where(Friendship.id == friendship_id))
    ).scalar_one_or_none()
    if not friendship:
        raise HTTPException(status_code=404, detail="Không tìm thấy lời mời kết bạn.")
    if friendship.addressee_id and friendship.addressee_id != user_id and friendship.requester_id != user_id:
        raise HTTPException(status_code=403, detail="Bạn không có quyền chấp nhận lời mời này.")

    friendship.status = "accepted"
    friendship.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(friendship)

    other_id = friendship.requester_id if friendship.addressee_id == user_id else friendship.addressee_id
    other_user = (
        (await db.execute(select(User).where(User.id == other_id))).scalar_one_or_none()
        if other_id
        else None
    )
    return FriendResponse(
        id=friendship.id,
        name=(other_user.full_name if other_user else friendship.target_name) or "Bạn bè",
        email=(other_user.email if other_user else friendship.target_email) or "",
        avatar=other_user.avatar_url if other_user else None,
        status="accepted",
        created_at=friendship.created_at,
    )


@router.delete("/friends/{friendship_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_friend(
    friendship_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    friendship = (
        await db.execute(select(Friendship).where(Friendship.id == friendship_id))
    ).scalar_one_or_none()
    if not friendship:
        raise HTTPException(status_code=404, detail="Không tìm thấy bạn bè.")
    if friendship.requester_id != user_id and friendship.addressee_id != user_id:
        raise HTTPException(status_code=403, detail="Bạn không có quyền xóa liên kết bạn bè này.")

    await db.delete(friendship)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =====================================================================
# Memories Endpoints
# =====================================================================

def _serialize_memory(m: TripMemory) -> MemoryResponse:
    return MemoryResponse(
        id=m.id,
        event_id=m.event_id,
        author_id=m.author_id,
        author_name=m.author_name,
        title=m.title,
        content=m.content,
        image_url=m.image_url,
        location_tag=m.location_tag,
        rating=m.rating,
        likes=list(m.likes_json or []),
        comments=list(m.comments_json or []),
        created_at=m.created_at,
    )


@router.get("/memories", response_model=List[MemoryResponse], summary="Tất cả nhật ký từ các chuyến đi của tôi")
async def list_all_my_memories(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    member_event_ids = (
        await db.execute(select(EventMember.event_id).where(EventMember.user_id == user_id))
    ).scalars().all()
    if not member_event_ids:
        return []
    rows = (
        await db.execute(
            select(TripMemory)
            .where(TripMemory.event_id.in_(member_event_ids))
            .order_by(TripMemory.created_at.desc())
        )
    ).scalars().all()
    return [_serialize_memory(r) for r in rows]


@router.get("/events/{event_id}/memories", response_model=List[MemoryResponse])
async def list_event_memories(
    event_id: str,
    _: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(
            select(TripMemory)
            .where(TripMemory.event_id == event_id)
            .order_by(TripMemory.created_at.desc())
        )
    ).scalars().all()
    return [_serialize_memory(r) for r in rows]


@router.post("/events/{event_id}/memories", response_model=MemoryResponse, status_code=status.HTTP_201_CREATED)
async def create_event_memory(
    event_id: str,
    payload: MemoryCreateRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    event = (await db.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Không tìm thấy phòng chuyến đi.")

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    memory = TripMemory(
        event_id=event_id,
        author_id=user_id,
        author_name=user.full_name if user else "Thành viên",
        title=payload.title.strip(),
        content=payload.content.strip(),
        image_url=payload.image_url,
        location_tag=payload.location_tag,
        rating=payload.rating,
        likes_json=[],
        comments_json=[],
    )
    db.add(memory)
    await db.commit()
    await db.refresh(memory)
    return _serialize_memory(memory)


@router.post("/memories/{memory_id}/like", response_model=MemoryResponse)
async def toggle_memory_like(
    memory_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    memory = (await db.execute(select(TripMemory).where(TripMemory.id == memory_id))).scalar_one_or_none()
    if not memory:
        raise HTTPException(status_code=404, detail="Không tìm thấy bài nhật ký.")
    likes = list(memory.likes_json or [])
    if user_id in likes:
        likes.remove(user_id)
    else:
        likes.append(user_id)
    memory.likes_json = likes
    await db.commit()
    await db.refresh(memory)
    return _serialize_memory(memory)


@router.post("/memories/{memory_id}/comments", response_model=MemoryResponse)
async def add_memory_comment(
    memory_id: str,
    payload: MemoryCommentCreateRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    memory = (await db.execute(select(TripMemory).where(TripMemory.id == memory_id))).scalar_one_or_none()
    if not memory:
        raise HTTPException(status_code=404, detail="Không tìm thấy bài nhật ký.")
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    comments = list(memory.comments_json or [])
    comments.append(
        {
            "id": str(uuid.uuid4()),
            "author_id": user_id,
            "author_name": user.full_name if user else "Thành viên",
            "content": payload.content.strip(),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    memory.comments_json = comments
    await db.commit()
    await db.refresh(memory)
    return _serialize_memory(memory)


# =====================================================================
# Join-by-Code & Room Join Requests (Room Admin / Host management)
# =====================================================================

@router.post("/events/join-by-code", summary="Tham gia phòng chuyến đi bằng mã phòng hoặc link mời")
async def join_event_by_code(
    payload: JoinByCodeRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    code = payload.code.strip()
    event = (await db.execute(select(Event).where(Event.id == code))).scalar_one_or_none()
    if not event:
        # Cho phép tìm theo tiền tố UUID (8 ký tự đầu mã mời) hoặc tên phòng
        all_events = (await db.execute(select(Event))).scalars().all()
        low = code.lower()
        for candidate in all_events:
            if candidate.id.lower().startswith(low) or low in (candidate.name or "").lower():
                event = candidate
                break

    if not event:
        raise HTTPException(status_code=404, detail="Không tìm thấy phòng chuyến đi với mã này.")

    existing_member = (
        await db.execute(
            select(EventMember).where(EventMember.event_id == event.id, EventMember.user_id == user_id)
        )
    ).scalar_one_or_none()
    if existing_member:
        return {
            "status": "joined",
            "event_id": event.id,
            "event_name": event.name,
            "role": existing_member.role.value,
        }

    if payload.mode == "approval":
        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        req = EventJoinRequest(
            event_id=event.id,
            user_id=user_id,
            user_name=user.full_name if user else "Thành viên mới",
            user_email=user.email if user else None,
            message=payload.message,
            status="pending",
        )
        db.add(req)
        await db.commit()
        await db.refresh(req)
        return {
            "status": "pending_approval",
            "event_id": event.id,
            "event_name": event.name,
            "request_id": req.id,
        }

    new_member = EventMember(event_id=event.id, user_id=user_id, role=EventRole.MEMBER)
    db.add(new_member)
    await db.commit()
    return {
        "status": "joined",
        "event_id": event.id,
        "event_name": event.name,
        "role": EventRole.MEMBER.value,
    }


@router.get("/events/{event_id}/join-requests", response_model=List[JoinRequestResponse])
async def list_join_requests(
    event_id: str,
    _: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(
            select(EventJoinRequest)
            .where(EventJoinRequest.event_id == event_id)
            .order_by(EventJoinRequest.created_at.desc())
        )
    ).scalars().all()
    return [
        JoinRequestResponse(
            id=r.id,
            event_id=r.event_id,
            user_id=r.user_id,
            user_name=r.user_name,
            user_email=r.user_email,
            message=r.message,
            status=r.status,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post("/events/{event_id}/join-requests/{req_id}/approve", response_model=JoinRequestResponse)
async def approve_join_request(
    event_id: str,
    req_id: str,
    host_member: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    req = (
        await db.execute(
            select(EventJoinRequest).where(
                EventJoinRequest.id == req_id, EventJoinRequest.event_id == event_id
            )
        )
    ).scalar_one_or_none()
    if not req:
        raise HTTPException(status_code=404, detail="Không tìm thấy yêu cầu tham gia.")

    req.status = "approved"
    req.reviewed_by = host_member.user_id
    req.updated_at = datetime.now(timezone.utc)

    if req.user_id:
        existing = (
            await db.execute(
                select(EventMember).where(
                    EventMember.event_id == event_id, EventMember.user_id == req.user_id
                )
            )
        ).scalar_one_or_none()
        if not existing:
            db.add(EventMember(event_id=event_id, user_id=req.user_id, role=EventRole.MEMBER))

    await db.commit()
    await db.refresh(req)
    return JoinRequestResponse(
        id=req.id,
        event_id=req.event_id,
        user_id=req.user_id,
        user_name=req.user_name,
        user_email=req.user_email,
        message=req.message,
        status=req.status,
        created_at=req.created_at,
    )


@router.post("/events/{event_id}/join-requests/{req_id}/reject", response_model=JoinRequestResponse)
async def reject_join_request(
    event_id: str,
    req_id: str,
    host_member: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    req = (
        await db.execute(
            select(EventJoinRequest).where(
                EventJoinRequest.id == req_id, EventJoinRequest.event_id == event_id
            )
        )
    ).scalar_one_or_none()
    if not req:
        raise HTTPException(status_code=404, detail="Không tìm thấy yêu cầu tham gia.")

    req.status = "rejected"
    req.reviewed_by = host_member.user_id
    req.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(req)
    return JoinRequestResponse(
        id=req.id,
        event_id=req.event_id,
        user_id=req.user_id,
        user_name=req.user_name,
        user_email=req.user_email,
        message=req.message,
        status=req.status,
        created_at=req.created_at,
    )
