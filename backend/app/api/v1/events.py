from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_current_user_id, require_host
from app.core.database import get_db
from app.models.enums import EventRole, InvitePolicy
from app.models.event import Event, EventMember
from app.models.friendship import EventJoinRequest
from app.models.user import User
from app.schemas.event import (
    EventCreate,
    EventDetailResponse,
    EventResponse,
    EventUpdate,
)
from app.schemas.friendship import (
    EventGuestPreviewResponse,
    JoinByCodeRequest,
    JoinByCodeResponse,
    JoinRequestResponse,
)
from app.services.event_service import EventService
from app.services.room_socket_manager import room_socket_manager

router = APIRouter(prefix="/events", tags=["events"])


@router.get("", response_model=List[EventResponse])
async def list_events(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Lấy danh sách các phòng kế hoạch chuyến đi của người dùng hiện tại (TASK-202).
    """
    return await EventService.list_user_events(db, user_id)


@router.post("", response_model=EventResponse, status_code=status.HTTP_201_CREATED)
async def create_event(
    event: EventCreate,
    creator_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Tạo phòng kế hoạch mới (Day Hangout hoặc Vacation) (TASK-202).
    Hệ thống sẽ tự động gán người tạo phòng làm HOST trong event_members.
    """
    return await EventService.create_event(db, event, creator_id)


@router.post(
    "/join-by-code",
    response_model=JoinByCodeResponse,
    summary="Tham gia phòng chuyến đi bằng mã mời, ID phòng hoặc chế độ Khách xem qua",
)
async def join_event_by_code(
    payload: JoinByCodeRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    code = payload.code.strip()
    upper_code = code.upper()

    # Truy vấn theo chỉ mục (tránh full-table scan)
    stmt = select(Event).where(or_(Event.id == code, Event.invite_code == upper_code))
    event = (await db.execute(stmt)).scalar_one_or_none()

    if not event and len(code) >= 6:
        event = (
            await db.execute(
                select(Event).where(Event.id.ilike(f"{code}%")).limit(1)
            )
        ).scalar_one_or_none()

    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy phòng chuyến đi với mã này.",
        )

    existing_member = (
        await db.execute(
            select(EventMember).where(
                EventMember.event_id == event.id,
                EventMember.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    if existing_member:
        return JoinByCodeResponse(
            status="joined",
            event_id=event.id,
            event_name=event.name,
            role=existing_member.role.value,
            allow_guest_preview=bool(event.allow_guest_preview),
        )

    # Chế độ Khách xem qua (read-only)
    if payload.mode == "guest_preview":
        if not event.allow_guest_preview:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Phòng này không bật chế độ Khách xem qua.",
            )
        return JoinByCodeResponse(
            status="guest_preview",
            event_id=event.id,
            event_name=event.name,
            role=EventRole.VIEWER.value,
            allow_guest_preview=True,
        )

    # Không cho phép bypass APPROVAL_REQUIRED bằng mode="instant"
    policy_val = (
        event.invite_policy.value
        if isinstance(event.invite_policy, InvitePolicy)
        else str(event.invite_policy or InvitePolicy.INSTANT.value)
    ).upper()

    if policy_val == InvitePolicy.APPROVAL_REQUIRED.value or payload.mode == "approval":
        existing_req = (
            await db.execute(
                select(EventJoinRequest).where(
                    EventJoinRequest.event_id == event.id,
                    EventJoinRequest.user_id == user_id,
                    EventJoinRequest.status == "pending",
                )
            )
        ).scalar_one_or_none()
        if existing_req:
            return JoinByCodeResponse(
                status="pending_approval",
                event_id=event.id,
                event_name=event.name,
                request_id=existing_req.id,
                allow_guest_preview=bool(event.allow_guest_preview),
            )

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
        await room_socket_manager.broadcast_event(
            room_id=event.id,
            event_type="room:members_updated",
            user_id=user_id,
            payload={"action": "join_requested", "request_id": req.id},
        )
        return JoinByCodeResponse(
            status="pending_approval",
            event_id=event.id,
            event_name=event.name,
            request_id=req.id,
            allow_guest_preview=bool(event.allow_guest_preview),
        )

    new_member = EventMember(event_id=event.id, user_id=user_id, role=EventRole.MEMBER)
    db.add(new_member)
    await db.commit()
    await room_socket_manager.broadcast_event(
        room_id=event.id,
        event_type="room:members_updated",
        user_id=user_id,
        payload={"action": "joined"},
    )
    return JoinByCodeResponse(
        status="joined",
        event_id=event.id,
        event_name=event.name,
        role=EventRole.MEMBER.value,
        allow_guest_preview=bool(event.allow_guest_preview),
    )


@router.get("/{event_id}", response_model=EventDetailResponse)
async def get_event(
    event_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Lấy thông tin chi tiết phòng chuyến đi kèm danh sách thành viên (TASK-202).
    """
    return await EventService.get_event_by_id(db, event_id)


@router.get(
    "/{event_id}/preview",
    response_model=EventGuestPreviewResponse,
    summary="Xem trước thông tin phòng ở chế độ Khách xem qua (allow_guest_preview)",
)
async def preview_event(
    event_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    event = await EventService.get_event_by_id(db, event_id)

    member = (
        await db.execute(
            select(EventMember).where(
                EventMember.event_id == event_id,
                EventMember.user_id == user_id,
            )
        )
    ).scalar_one_or_none()

    if not member and not event.allow_guest_preview:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Phòng này không bật chế độ Khách xem qua.",
        )

    member_count = (
        await db.execute(
            select(func.count(EventMember.id)).where(EventMember.event_id == event_id)
        )
    ).scalar() or 0

    latest_req = None
    if not member:
        latest_req = (
            await db.execute(
                select(EventJoinRequest)
                .where(
                    EventJoinRequest.event_id == event_id,
                    EventJoinRequest.user_id == user_id,
                )
                .order_by(EventJoinRequest.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    policy_val = (
        event.invite_policy.value
        if isinstance(event.invite_policy, InvitePolicy)
        else str(event.invite_policy or InvitePolicy.INSTANT.value)
    )
    scope_val = event.scope.value if hasattr(event.scope, "value") else str(event.scope)

    return EventGuestPreviewResponse(
        id=event.id,
        name=event.name,
        description=event.description,
        destination=event.destination,
        location=event.location,
        scope=scope_val,
        start_date=event.start_date,
        end_date=event.end_date,
        member_count=member_count,
        invite_policy=policy_val,
        allow_guest_preview=bool(event.allow_guest_preview),
        is_member=member is not None,
        is_guest_preview=member is None and bool(event.allow_guest_preview),
        pending_request_status=latest_req.status if latest_req else None,
    )


@router.get(
    "/{event_id}/join-requests",
    response_model=List[JoinRequestResponse],
    summary="Danh sách yêu cầu xin tham gia phòng (chỉ Host)",
)
async def list_join_requests(
    event_id: str,
    status_filter: Optional[str] = Query(
        None,
        alias="status",
        description="Lọc trạng thái: pending | approved | rejected",
    ),
    _: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(EventJoinRequest).where(EventJoinRequest.event_id == event_id)
    if status_filter and status_filter.strip():
        stmt = stmt.where(EventJoinRequest.status == status_filter.strip().lower())
    stmt = stmt.order_by(EventJoinRequest.created_at.desc())
    rows = (await db.execute(stmt)).scalars().all()
    return [
        JoinRequestResponse(
            id=r.id,
            event_id=r.event_id,
            user_id=r.user_id,
            user_name=r.user_name,
            user_email=r.user_email,
            message=r.message,
            status=r.status,
            reviewed_by=r.reviewed_by,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post(
    "/{event_id}/join-requests/{req_id}/approve",
    response_model=JoinRequestResponse,
    summary="Host duyệt yêu cầu tham gia phòng",
)
async def approve_join_request(
    event_id: str,
    req_id: str,
    host_member: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    req = (
        await db.execute(
            select(EventJoinRequest).where(
                EventJoinRequest.id == req_id,
                EventJoinRequest.event_id == event_id,
            )
        )
    ).scalar_one_or_none()
    if not req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy yêu cầu tham gia.",
        )

    if req.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Yêu cầu tham gia đã được xử lý trước đó.",
        )

    req.status = "approved"
    req.reviewed_by = host_member.user_id
    req.updated_at = datetime.now(timezone.utc)

    if req.user_id:
        existing = (
            await db.execute(
                select(EventMember).where(
                    EventMember.event_id == event_id,
                    EventMember.user_id == req.user_id,
                )
            )
        ).scalar_one_or_none()
        if not existing:
            db.add(EventMember(event_id=event_id, user_id=req.user_id, role=EventRole.MEMBER))

    await db.commit()
    await db.refresh(req)
    await room_socket_manager.broadcast_event(
        room_id=event_id,
        event_type="room:members_updated",
        user_id=host_member.user_id,
        payload={"action": "request_approved", "request_id": req.id},
    )
    return JoinRequestResponse(
        id=req.id,
        event_id=req.event_id,
        user_id=req.user_id,
        user_name=req.user_name,
        user_email=req.user_email,
        message=req.message,
        status=req.status,
        reviewed_by=req.reviewed_by,
        created_at=req.created_at,
    )


@router.post(
    "/{event_id}/join-requests/{req_id}/reject",
    response_model=JoinRequestResponse,
    summary="Host từ chối yêu cầu tham gia phòng",
)
async def reject_join_request(
    event_id: str,
    req_id: str,
    host_member: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    req = (
        await db.execute(
            select(EventJoinRequest).where(
                EventJoinRequest.id == req_id,
                EventJoinRequest.event_id == event_id,
            )
        )
    ).scalar_one_or_none()
    if not req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy yêu cầu tham gia.",
        )

    if req.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Yêu cầu tham gia đã được xử lý trước đó.",
        )

    req.status = "rejected"
    req.reviewed_by = host_member.user_id
    req.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(req)
    await room_socket_manager.broadcast_event(
        room_id=event_id,
        event_type="room:members_updated",
        user_id=host_member.user_id,
        payload={"action": "request_approved", "request_id": req.id},
    )
    return JoinRequestResponse(
        id=req.id,
        event_id=req.event_id,
        user_id=req.user_id,
        user_name=req.user_name,
        user_email=req.user_email,
        message=req.message,
        status=req.status,
        reviewed_by=req.reviewed_by,
        created_at=req.created_at,
    )


@router.patch("/{event_id}", response_model=EventResponse)
async def update_event(
    event_id: str,
    event_update: EventUpdate,
    _host: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    """
    Cập nhật thông tin phòng chuyến đi (tên, ngày đi, ngân sách, invite_policy, allow_guest_preview,...) (TASK-202, TASK-216).
    RolesGuard: Chỉ Trưởng nhóm (HOST) mới có quyền cập nhật (TASK-204).
    """
    return await EventService.update_event(db, event_id, event_update)


@router.delete("/{event_id}")
async def delete_event(
    event_id: str,
    _host: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    """
    Xóa phòng kế hoạch (TASK-202).
    RolesGuard: Chỉ Trưởng nhóm (HOST) mới có quyền xóa phòng (TASK-204).
    """
    await EventService.delete_event(db, event_id)
    return {"message": "Đã xóa phòng thành công", "event_id": event_id}
