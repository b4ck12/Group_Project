"""
Platform / System Admin API Router (Quản trị viên toàn hệ thống - SystemRole.ADMIN).
Phân biệt rõ với Room Admin (Host - EventRole.HOST quản lý từng phòng chuyến đi).
"""

from datetime import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import require_system_admin
from app.core.config import settings
from app.core.database import get_db
from app.models.chat_message import ChatMessage
from app.models.enums import SystemRole
from app.models.event import Event, EventMember
from app.models.log import AgentLog
from app.models.plan import Plan
from app.models.social import TripMemory
from app.models.user import User
from app.services.room_socket_manager import room_socket_manager

router = APIRouter(prefix="/admin", tags=["system-admin"])


class AdminDashboardStats(BaseModel):
    total_users: int
    admin_users: int
    total_events: int
    active_ws_rooms: int
    online_users: int
    total_plans: int
    total_messages: int
    total_memories: int
    total_ai_calls: int
    total_input_tokens: int
    total_output_tokens: int
    avg_latency_ms: float
    environment: str


class AdminUserItem(BaseModel):
    id: str
    email: str
    full_name: str
    role: SystemRole
    provider: str
    avatar_url: Optional[str] = None
    event_count: int
    created_at: datetime


class AdminUserRoleUpdate(BaseModel):
    role: SystemRole


class AdminEventItem(BaseModel):
    id: str
    name: str
    destination: Optional[str] = None
    scope: str
    member_count: int
    macro_locked: bool
    final_locked: bool
    creator_email: Optional[str] = None
    created_at: datetime


class AgentUsageSummary(BaseModel):
    agent_name: str
    call_count: int
    input_tokens: int
    output_tokens: int
    avg_duration_ms: float


class RecentAgentLogItem(BaseModel):
    id: str
    agent_name: str
    event_id: Optional[str] = None
    input_tokens: int
    output_tokens: int
    duration_ms: int
    status: str
    created_at: datetime


class AdminTokenUsageResponse(BaseModel):
    total_calls: int
    total_input_tokens: int
    total_output_tokens: int
    by_agent: List[AgentUsageSummary]
    recent_logs: List[RecentAgentLogItem]


@router.get(
    "/dashboard/stats",
    response_model=AdminDashboardStats,
    summary="Thống kê tổng quan toàn hệ thống (System Admin)",
)
async def get_admin_dashboard_stats(
    _: User = Depends(require_system_admin),
    db: AsyncSession = Depends(get_db),
):
    total_users = (await db.execute(select(func.count(User.id)))).scalar() or 0
    admin_users = (
        await db.execute(select(func.count(User.id)).where(User.role == SystemRole.ADMIN))
    ).scalar() or 0
    total_events = (await db.execute(select(func.count(Event.id)))).scalar() or 0
    total_plans = (await db.execute(select(func.count(Plan.id)))).scalar() or 0
    total_messages = (await db.execute(select(func.count(ChatMessage.id)))).scalar() or 0
    total_memories = (await db.execute(select(func.count(TripMemory.id)))).scalar() or 0

    ai_row = (
        await db.execute(
            select(
                func.count(AgentLog.id),
                func.coalesce(func.sum(AgentLog.input_tokens), 0),
                func.coalesce(func.sum(AgentLog.output_tokens), 0),
                func.coalesce(func.avg(AgentLog.total_duration_ms), 0.0),
            )
        )
    ).one()

    active_rooms_map = getattr(room_socket_manager, "_rooms", {}) or {}
    active_ws_rooms = len(active_rooms_map)
    online_users = sum(len(conns) for conns in active_rooms_map.values())

    return AdminDashboardStats(
        total_users=int(total_users),
        admin_users=int(admin_users),
        total_events=int(total_events),
        active_ws_rooms=int(active_ws_rooms),
        online_users=int(online_users),
        total_plans=int(total_plans),
        total_messages=int(total_messages),
        total_memories=int(total_memories),
        total_ai_calls=int(ai_row[0] or 0),
        total_input_tokens=int(ai_row[1] or 0),
        total_output_tokens=int(ai_row[2] or 0),
        avg_latency_ms=round(float(ai_row[3] or 0.0), 1),
        environment=settings.ENVIRONMENT,
    )


@router.get(
    "/users",
    response_model=List[AdminUserItem],
    summary="Danh sách toàn bộ người dùng hệ thống (System Admin)",
)
async def list_all_users(
    _: User = Depends(require_system_admin),
    db: AsyncSession = Depends(get_db),
):
    users = (await db.execute(select(User).order_by(User.created_at.desc()))).scalars().all()
    counts_rows = (
        await db.execute(
            select(EventMember.user_id, func.count(EventMember.id)).group_by(EventMember.user_id)
        )
    ).all()
    counts_by_user: Dict[str, int] = {uid: int(cnt) for uid, cnt in counts_rows}

    return [
        AdminUserItem(
            id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=u.role,
            provider=u.provider.value if hasattr(u.provider, "value") else str(u.provider),
            avatar_url=u.avatar_url,
            event_count=counts_by_user.get(u.id, 0),
            created_at=u.created_at,
        )
        for u in users
    ]


@router.patch(
    "/users/{target_user_id}/role",
    response_model=AdminUserItem,
    summary="Cập nhật quyền hệ thống USER/ADMIN (System Admin)",
)
async def update_user_system_role(
    target_user_id: str,
    payload: AdminUserRoleUpdate,
    admin_user: User = Depends(require_system_admin),
    db: AsyncSession = Depends(get_db),
):
    user = (await db.execute(select(User).where(User.id == target_user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng.")

    if user.id == admin_user.id and payload.role != SystemRole.ADMIN:
        admin_count = (
            await db.execute(select(func.count(User.id)).where(User.role == SystemRole.ADMIN))
        ).scalar() or 0
        if admin_count <= 1:
            raise HTTPException(
                status_code=400,
                detail="Không thể hạ quyền quản trị viên hệ thống duy nhất.",
            )

    user.role = payload.role
    await db.commit()
    await db.refresh(user)

    event_count = (
        await db.execute(select(func.count(EventMember.id)).where(EventMember.user_id == user.id))
    ).scalar() or 0

    return AdminUserItem(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        provider=user.provider.value if hasattr(user.provider, "value") else str(user.provider),
        avatar_url=user.avatar_url,
        event_count=int(event_count),
        created_at=user.created_at,
    )


@router.delete(
    "/users/{target_user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Xóa tài khoản người dùng khỏi hệ thống (System Admin)",
)
async def delete_user_as_admin(
    target_user_id: str,
    admin_user: User = Depends(require_system_admin),
    db: AsyncSession = Depends(get_db),
):
    if target_user_id == admin_user.id:
        raise HTTPException(status_code=400, detail="Không thể tự xóa tài khoản Admin đang đăng nhập.")
    user = (await db.execute(select(User).where(User.id == target_user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng.")
    await db.delete(user)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/events",
    response_model=List[AdminEventItem],
    summary="Danh sách tất cả phòng chuyến đi trên toàn web (System Admin)",
)
async def list_all_events_as_admin(
    _: User = Depends(require_system_admin),
    db: AsyncSession = Depends(get_db),
):
    events = (await db.execute(select(Event).order_by(Event.created_at.desc()))).scalars().all()
    member_counts = dict(
        (
            await db.execute(
                select(EventMember.event_id, func.count(EventMember.id)).group_by(EventMember.event_id)
            )
        ).all()
    )
    creator_ids = {e.created_by for e in events if e.created_by}
    creators: Dict[str, str] = {}
    if creator_ids:
        u_rows = (await db.execute(select(User.id, User.email).where(User.id.in_(creator_ids)))).all()
        creators = {uid: email for uid, email in u_rows}

    return [
        AdminEventItem(
            id=e.id,
            name=e.name,
            destination=e.destination or e.location,
            scope=e.scope.value if hasattr(e.scope, "value") else str(e.scope),
            member_count=int(member_counts.get(e.id, 0)),
            macro_locked=bool(e.macro_locked),
            final_locked=bool(e.final_locked),
            creator_email=creators.get(e.created_by) if e.created_by else None,
            created_at=e.created_at,
        )
        for e in events
    ]


@router.delete(
    "/events/{event_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Xóa bất kỳ phòng chuyến đi nào (System Admin)",
)
async def delete_event_as_admin(
    event_id: str,
    _: User = Depends(require_system_admin),
    db: AsyncSession = Depends(get_db),
):
    event = (await db.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Không tìm thấy phòng chuyến đi.")
    await db.delete(event)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/usage/tokens",
    response_model=AdminTokenUsageResponse,
    summary="Báo cáo sử dụng AI Token và độ trễ hệ thống (System Admin)",
)
async def get_admin_token_usage(
    _: User = Depends(require_system_admin),
    db: AsyncSession = Depends(get_db),
):
    grouped = (
        await db.execute(
            select(
                AgentLog.agent_name,
                func.count(AgentLog.id),
                func.coalesce(func.sum(AgentLog.input_tokens), 0),
                func.coalesce(func.sum(AgentLog.output_tokens), 0),
                func.coalesce(func.avg(AgentLog.total_duration_ms), 0.0),
            ).group_by(AgentLog.agent_name)
        )
    ).all()

    by_agent = [
        AgentUsageSummary(
            agent_name=row[0],
            call_count=int(row[1]),
            input_tokens=int(row[2]),
            output_tokens=int(row[3]),
            avg_duration_ms=round(float(row[4]), 1),
        )
        for row in grouped
    ]

    recent = (
        await db.execute(select(AgentLog).order_by(AgentLog.created_at.desc()).limit(25))
    ).scalars().all()

    return AdminTokenUsageResponse(
        total_calls=sum(a.call_count for a in by_agent),
        total_input_tokens=sum(a.input_tokens for a in by_agent),
        total_output_tokens=sum(a.output_tokens for a in by_agent),
        by_agent=by_agent,
        recent_logs=[
            RecentAgentLogItem(
                id=log.id,
                agent_name=log.agent_name,
                event_id=log.event_id,
                input_tokens=log.input_tokens,
                output_tokens=log.output_tokens,
                duration_ms=log.total_duration_ms or log.duration_ms,
                status=log.status,
                created_at=log.created_at,
            )
            for log in recent
        ],
    )
