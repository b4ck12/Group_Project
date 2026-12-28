from datetime import datetime, timezone
import re
from typing import List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_current_user_id, get_event_membership, require_host
from app.core.database import get_db
from app.core.sanitization import escape_like
from app.models.enums import EventRole, InvitePolicy
from app.models.event import Event, EventMember
from app.models.friendship import EventJoinRequest, Friendship
from app.models.invitation import Invitation
from app.models.room_state import RoomLiveState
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
from app.services.invitation_service import InvitationService
from app.services.room_socket_manager import room_socket_manager

router = APIRouter(prefix="/events", tags=["events"])


def _extract_join_identifier(raw_input: str) -> Tuple[str, str, Optional[str]]:
    """Parse raw invite code, TM-XXXXXX fallback code, or full invite/join URL."""
    cleaned = raw_input.strip().strip("\"'<>")
    if not cleaned:
        return "", "code", None

    query_mode: Optional[str] = None
    candidate = cleaned

    if (
        "://" in cleaned
        or cleaned.startswith("/")
        or any(
            seg in cleaned.lower()
            for seg in ("/join/", "/invite/", "/rooms/", "/events/", "/trips/")
        )
    ):
        parsed = urlparse(
            cleaned if "://" in cleaned or cleaned.startswith("/") else f"https://local/{cleaned}"
        )
        qs = parse_qs(parsed.query)
        raw_mode = (qs.get("mode") or [None])[0]
        if raw_mode:
            norm_mode = raw_mode.strip().lower()
            if norm_mode == "approval":
                query_mode = "approval"
            elif norm_mode in ("open", "instant"):
                query_mode = "instant"

        path = unquote(parsed.path or "").strip("/")
        invite_match = re.search(r"(?:^|/)invite/([^/?#]+)", path, flags=re.IGNORECASE)
        if invite_match:
            return invite_match.group(1).strip(), "invite_token", query_mode

        join_match = re.search(
            r"(?:^|/)(?:join|rooms|events|trips)/([^/?#]+)", path, flags=re.IGNORECASE
        )
        if join_match:
            candidate = join_match.group(1).strip()

    return candidate, "code", query_mode


async def _find_event_by_code(db: AsyncSession, code: str) -> Optional[Event]:
    """Resolve an Event from invite_code, RoomLiveState.invite_code, UUID, or TM-XXXXXX fallback."""
    if not code:
        return None
    upper_code = code.upper()

    stmt = select(Event).where(or_(Event.id == code, func.upper(Event.invite_code) == upper_code))
    event = (await db.execute(stmt)).scalar_one_or_none()
    if event:
        return event

    # Fallback 1: check RoomLiveState.invite_code (in case room_live_states has a synced code)
    state_event_id = (
        await db.execute(
            select(RoomLiveState.event_id).where(
                func.upper(RoomLiveState.invite_code) == upper_code
            )
        )
    ).scalar_one_or_none()
    if state_event_id:
        event = (
            await db.execute(select(Event).where(Event.id == state_event_id))
        ).scalar_one_or_none()
        if event:
            return event

    # Fallback 2: support legacy frontend fallback code format TM-<6+ hex chars of UUID>
    if upper_code.startswith("TM-") and len(upper_code) >= 9:
        hex_prefix = re.sub(r"[^A-Z0-9]", "", upper_code[3:])
        if len(hex_prefix) >= 6:
            event = (
                await db.execute(
                    select(Event)
                    .where(func.upper(func.replace(Event.id, "-", "")).like(f"{hex_prefix}%"))
                    .limit(1)
                )
            ).scalar_one_or_none()
            if event:
                return event

    # Fallback 3: Event.id prefix (with or without dashes)
    compact_upper = re.sub(r"[^A-Z0-9]", "", upper_code)
    if len(compact_upper) >= 6:
        escaped_code = escape_like(code)
        escaped_compact = escape_like(compact_upper)
        conditions = [
            Event.id.ilike(f"{escaped_code}%", escape="\\"),
            func.upper(func.replace(Event.id, "-", "")).like(f"{escaped_compact}%", escape="\\"),
        ]
        event = (
            await db.execute(select(Event).where(or_(*conditions)).limit(1))
        ).scalar_one_or_none()

    return event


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
    code, identifier_kind, query_mode = _extract_join_identifier(payload.code)
    effective_mode = payload.mode
    if payload.mode == "instant" and query_mode in ("approval", "guest_preview"):
        effective_mode = query_mode

    # If user pasted an /invite/<token> link, or a raw Invitation.token, accept via InvitationService
    event = None if identifier_kind == "invite_token" else await _find_event_by_code(db, code)

    if not event and code:
        matched_invitation = (
            await db.execute(select(Invitation).where(Invitation.token == code))
        ).scalar_one_or_none()
        if matched_invitation is not None:
            accept_result = await InvitationService.accept_by_token(
                db=db, token=code, user_id=user_id
            )
            inv_event = (
                await db.execute(select(Event).where(Event.id == accept_result.invitation.event_id))
            ).scalar_one_or_none()
            await room_socket_manager.broadcast_event(
                room_id=accept_result.invitation.event_id,
                event_type="room:members_updated",
                user_id=user_id,
                payload={"action": "joined", "user_id": user_id},
            )
            return JoinByCodeResponse(
                status="joined",
                event_id=accept_result.invitation.event_id,
                event_name=inv_event.name if inv_event else "Phòng chuyến đi",
                role=accept_result.member.role.value,
                allow_guest_preview=bool(inv_event.allow_guest_preview) if inv_event else False,
            )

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

    # Chế độ Khách xem qua đã bị tắt — bắt buộc tham gia thành viên
    if effective_mode == "guest_preview":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chế độ khách xem qua lịch trình đã bị tắt. Vui lòng gửi yêu cầu tham gia phòng.",
        )

    # Không cho phép bypass APPROVAL_REQUIRED bằng mode="instant"
    policy_val = (
        event.invite_policy.value
        if isinstance(event.invite_policy, InvitePolicy)
        else str(event.invite_policy or InvitePolicy.APPROVAL_REQUIRED.value)
    ).upper()

    requires_approval = False
    if policy_val == InvitePolicy.APPROVAL_REQUIRED.value or effective_mode == "approval":
        requires_approval = True
    elif policy_val == InvitePolicy.FRIENDS_AUTO.value:
        member_rows = (
            (await db.execute(select(EventMember.user_id).where(EventMember.event_id == event.id)))
            .scalars()
            .all()
        )
        room_member_ids = {uid for uid in member_rows if uid}
        if event.created_by:
            room_member_ids.add(event.created_by)
        is_room_friend = False
        if room_member_ids:
            accepted_fr = (
                await db.execute(
                    select(Friendship.id)
                    .where(
                        Friendship.status == "accepted",
                        or_(
                            and_(
                                Friendship.requester_id == user_id,
                                Friendship.addressee_id.in_(room_member_ids),
                            ),
                            and_(
                                Friendship.addressee_id == user_id,
                                Friendship.requester_id.in_(room_member_ids),
                            ),
                        ),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            is_room_friend = accepted_fr is not None
        requires_approval = not is_room_friend

    if requires_approval:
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
        host_rows = (
            (
                await db.execute(
                    select(EventMember.user_id).where(
                        EventMember.event_id == event.id,
                        EventMember.role == EventRole.HOST,
                    )
                )
            )
            .scalars()
            .all()
        )
        await room_socket_manager.push_to_users(
            list(host_rows),
            "user:join_requests_updated",
            {"event_id": event.id, "request_id": req.id, "action": "join_requested"},
        )
        await room_socket_manager.push_to_user(
            user_id,
            "user:my_requests_updated",
            {"event_id": event.id, "status": "pending"},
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
    member_ids = (
        (await db.execute(select(EventMember.user_id).where(EventMember.event_id == event.id)))
        .scalars()
        .all()
    )
    await room_socket_manager.push_to_users(
        list(member_ids),
        "user:trips_updated",
        {"event_id": event.id, "action": "joined"},
    )
    return JoinByCodeResponse(
        status="joined",
        event_id=event.id,
        event_name=event.name,
        role=EventRole.MEMBER.value,
        allow_guest_preview=bool(event.allow_guest_preview),
    )


@router.get(
    "/my-join-requests",
    summary="Danh sách các phòng mà người dùng hiện tại đang gửi yêu cầu chờ duyệt",
)
async def list_my_join_requests(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(
            select(EventJoinRequest, Event)
            .join(Event, Event.id == EventJoinRequest.event_id)
            .where(EventJoinRequest.user_id == user_id)
            .order_by(EventJoinRequest.created_at.desc())
        )
    ).all()

    seen_events: set[str] = set()
    items = []
    for req, ev in rows:
        if req.event_id in seen_events:
            continue
        seen_events.add(req.event_id)
        is_member = (
            await db.execute(
                select(EventMember.id).where(
                    EventMember.event_id == req.event_id,
                    EventMember.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if is_member:
            continue
        items.append(
            {
                "id": req.id,
                "event_id": req.event_id,
                "event_name": ev.name,
                "destination": ev.destination or ev.location or "Chưa chốt điểm đến",
                "invite_code": ev.invite_code,
                "allow_guest_preview": bool(ev.allow_guest_preview),
                "message": req.message,
                "status": req.status,
                "created_at": req.created_at.isoformat(),
            }
        )
    return items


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

    if not member:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ thành viên phòng mới có quyền xem thông tin phòng.",
        )

    member_count = (
        await db.execute(select(func.count(EventMember.id)).where(EventMember.event_id == event_id))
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
    # Deduplicate pending requests per user_id so concurrent double-submits never show twice
    seen_pending_users: set[str] = set()
    deduped_rows = []
    for r in rows:
        if r.status == "pending" and r.user_id:
            if r.user_id in seen_pending_users:
                continue
            seen_pending_users.add(r.user_id)
        deduped_rows.append(r)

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
        for r in deduped_rows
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
        # Also resolve any duplicate pending requests from the same user for this event
        dup_reqs = (
            (
                await db.execute(
                    select(EventJoinRequest).where(
                        EventJoinRequest.event_id == event_id,
                        EventJoinRequest.user_id == req.user_id,
                        EventJoinRequest.status == "pending",
                        EventJoinRequest.id != req.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        for dup in dup_reqs:
            dup.status = "approved"
            dup.reviewed_by = host_member.user_id
            dup.updated_at = datetime.now(timezone.utc)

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
    await room_socket_manager.push_to_users(
        [req.user_id, host_member.user_id],
        "user:trips_updated",
        {"event_id": event_id, "action": "request_approved"},
    )
    await room_socket_manager.push_to_user(
        req.user_id,
        "user:my_requests_updated",
        {"event_id": event_id, "status": "approved"},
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
    await room_socket_manager.push_to_users(
        [req.user_id, host_member.user_id],
        "user:trips_updated",
        {"event_id": event_id, "action": "request_approved"},
    )
    await room_socket_manager.push_to_user(
        req.user_id,
        "user:my_requests_updated",
        {"event_id": event_id, "status": "approved"},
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


@router.post(
    "/{event_id}/leave",
    summary="Thành viên hoặc Trưởng nhóm rời khỏi phòng chuyến đi",
)
async def leave_event(
    event_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Cho phép cả Thành viên lẫn Trưởng nhóm (Host) rời phòng:
    - Nếu là Thành viên: xóa tư cách thành viên & dọn trạng thái Ready.
    - Nếu là Host và còn người khác: tự động chuyển quyền HOST cho thành viên vào sớm nhất.
    - Nếu là Host và là người cuối cùng: tự động giải tán (xóa) phòng trống.
    """
    member = (
        await db.execute(
            select(EventMember).where(
                EventMember.event_id == event_id,
                EventMember.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    if not member:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Bạn không phải thành viên của phòng này.",
        )

    other_members = (
        (
            await db.execute(
                select(EventMember)
                .where(
                    EventMember.event_id == event_id,
                    EventMember.user_id != user_id,
                )
                .order_by(EventMember.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    other_user_ids = [m.user_id for m in other_members]

    # Clean up leaving user from RoomLiveState.ready_members_json if present
    from app.models.room_state import RoomLiveState

    live_state = (
        await db.execute(select(RoomLiveState).where(RoomLiveState.event_id == event_id))
    ).scalar_one_or_none()
    if (
        live_state
        and isinstance(live_state.ready_members_json, dict)
        and user_id in live_state.ready_members_json
    ):
        next_ready = dict(live_state.ready_members_json)
        next_ready.pop(user_id, None)
        live_state.ready_members_json = next_ready

    if not other_members:
        # Last person in the room (Host or Member) -> delete empty room cleanly
        event_obj = (
            await db.execute(select(Event).where(Event.id == event_id))
        ).scalar_one_or_none()
        if event_obj:
            await db.delete(event_obj)
        else:
            await db.delete(member)
        await db.commit()
        await room_socket_manager.push_to_user(
            user_id,
            "user:trips_updated",
            {"event_id": event_id, "action": "left_and_deleted"},
        )
        return {
            "status": "left",
            "event_id": event_id,
            "room_deleted": True,
            "new_host_id": None,
        }

    new_host_id: Optional[str] = None
    if member.role == EventRole.HOST:
        # Only promote if no other HOST already exists
        existing_other_host = next((m for m in other_members if m.role == EventRole.HOST), None)
        if existing_other_host:
            new_host_id = existing_other_host.user_id
        else:
            successor = other_members[0]
            successor.role = EventRole.HOST
            new_host_id = successor.user_id

    await db.delete(member)
    await db.commit()

    await room_socket_manager.broadcast_event(
        room_id=event_id,
        event_type="room:members_updated",
        user_id=user_id,
        payload={"action": "left", "user_id": user_id, "new_host_id": new_host_id},
    )
    await room_socket_manager.push_to_users(
        [user_id, *other_user_ids],
        "user:trips_updated",
        {"event_id": event_id, "action": "left", "new_host_id": new_host_id},
    )
    return {
        "status": "left",
        "event_id": event_id,
        "room_deleted": False,
        "new_host_id": new_host_id,
    }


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
    try:
        member_ids = (
            (await db.execute(select(EventMember.user_id).where(EventMember.event_id == event_id)))
            .scalars()
            .all()
        )
    except Exception:
        member_ids = []
    await EventService.delete_event(db, event_id)
    if member_ids:
        await room_socket_manager.push_to_users(
            list(member_ids),
            "user:trips_updated",
            {"event_id": event_id, "action": "deleted"},
        )
    return {"message": "Đã xóa phòng thành công", "event_id": event_id}


class InviteFriendToEventPayload(BaseModel):
    friend_id: Optional[str] = None
    email: Optional[str] = None
    name: Optional[str] = None


@router.post("/{event_id}/invite-friend")
async def invite_friend_to_event(
    event_id: str,
    payload: InviteFriendToEventPayload,
    member: EventMember = Depends(get_event_membership),
    db: AsyncSession = Depends(get_db),
):
    """
    Mời bạn bè vào phòng chuyến đi:
    - Nếu người mời là HOST: thêm thẳng bạn bè vào phòng (EventMember).
    - Nếu người mời là thành viên thường (không phải HOST): tạo yêu cầu chờ Trưởng nhóm duyệt (EventJoinRequest).
    """
    target_user: Optional[User] = None

    if payload.friend_id:
        fr = (
            await db.execute(select(Friendship).where(Friendship.id == payload.friend_id))
        ).scalar_one_or_none()
        if fr is not None:
            other_id = fr.addressee_id if fr.requester_id == member.user_id else fr.requester_id
            if other_id:
                target_user = (
                    await db.execute(select(User).where(User.id == other_id))
                ).scalar_one_or_none()
            elif fr.target_email:
                target_user = (
                    await db.execute(select(User).where(User.email == fr.target_email.lower()))
                ).scalar_one_or_none()

    if target_user is None and payload.email:
        target_user = (
            await db.execute(select(User).where(User.email == payload.email.strip().lower()))
        ).scalar_one_or_none()

    if target_user is None and payload.name:
        escaped_name = escape_like(payload.name.strip())
        target_user = (
            await db.execute(
                select(User).where(User.full_name.ilike(f"%{escaped_name}%", escape="\\")).limit(1)
            )
        ).scalar_one_or_none()

    if target_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tài khoản bạn bè để mời vào phòng.",
        )

    existing_member = (
        await db.execute(
            select(EventMember).where(
                EventMember.event_id == event_id,
                EventMember.user_id == target_user.id,
            )
        )
    ).scalar_one_or_none()
    if existing_member is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{target_user.full_name} đã là thành viên trong phòng này.",
        )

    inviter = (await db.execute(select(User).where(User.id == member.user_id))).scalar_one_or_none()
    inviter_name = inviter.full_name if inviter else "Thành viên"

    if member.role == EventRole.HOST:
        new_member = EventMember(
            event_id=event_id,
            user_id=target_user.id,
            role=EventRole.MEMBER,
        )
        db.add(new_member)
        await db.commit()
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="room:members_updated",
            user_id=member.user_id,
            payload={"action": "joined", "user_id": target_user.id},
        )
        member_ids = (
            (await db.execute(select(EventMember.user_id).where(EventMember.event_id == event_id)))
            .scalars()
            .all()
        )
        await room_socket_manager.push_to_users(
            list(member_ids),
            "user:trips_updated",
            {"event_id": event_id, "action": "joined"},
        )
        return {
            "status": "added",
            "event_id": event_id,
            "user_id": target_user.id,
            "user_name": target_user.full_name,
            "message": f"Đã thêm {target_user.full_name} vào phòng.",
        }

    # Thành viên thường (không phải HOST) mời bạn -> luôn tạo yêu cầu chờ Trưởng nhóm duyệt
    existing_req = (
        await db.execute(
            select(EventJoinRequest).where(
                EventJoinRequest.event_id == event_id,
                EventJoinRequest.user_id == target_user.id,
                EventJoinRequest.status == "pending",
            )
        )
    ).scalar_one_or_none()
    if existing_req is not None:
        return {
            "status": "pending_approval",
            "event_id": event_id,
            "request_id": existing_req.id,
            "user_id": target_user.id,
            "user_name": target_user.full_name,
            "message": f"Đã gửi đề xuất mời {target_user.full_name} — đang chờ Trưởng nhóm duyệt.",
        }

    req = EventJoinRequest(
        event_id=event_id,
        user_id=target_user.id,
        user_name=target_user.full_name,
        user_email=target_user.email,
        message=f"Được {inviter_name} mời vào phòng",
        status="pending",
    )
    db.add(req)
    await db.commit()
    await db.refresh(req)

    await room_socket_manager.broadcast_event(
        room_id=event_id,
        event_type="room:members_updated",
        user_id=member.user_id,
        payload={"action": "join_requested", "request_id": req.id},
    )
    host_rows = (
        (
            await db.execute(
                select(EventMember.user_id).where(
                    EventMember.event_id == event_id,
                    EventMember.role == EventRole.HOST,
                )
            )
        )
        .scalars()
        .all()
    )
    await room_socket_manager.push_to_users(
        list(host_rows),
        "user:join_requests_updated",
        {"event_id": event_id, "request_id": req.id, "action": "join_requested"},
    )
    await room_socket_manager.push_to_user(
        target_user.id,
        "user:my_requests_updated",
        {"event_id": event_id, "status": "pending"},
    )
    return {
        "status": "pending_approval",
        "event_id": event_id,
        "request_id": req.id,
        "user_id": target_user.id,
        "user_name": target_user.full_name,
        "message": f"Đã gửi đề xuất mời {target_user.full_name} — đang chờ Trưởng nhóm duyệt.",
    }
