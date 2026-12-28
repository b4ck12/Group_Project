"""Live collaborative room state (prep, proposals, per-user Ready check-in) and image upload endpoints."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
import re
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_agents.context_loader import clean_optional_text, parse_budget_text_vnd
from app.core.config import settings
from app.core.database import get_db
from app.api.v1.dependencies import get_current_user_id, get_event_membership, require_member
from app.models.enums import EventRole, InvitePolicy
from app.models.event import Event, EventMember
from app.models.room_state import RoomLiveState
from app.models.user import User
from app.services.room_socket_manager import room_socket_manager

router = APIRouter(tags=["room-state"])

UPLOADS_DIR = Path(__file__).resolve().parents[3] / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
ALLOWED_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10MB


class RoomLiveStateResponse(BaseModel):
    event_id: str
    invite_code: str
    invite_link: str
    invite_policy: str
    allow_guest_preview: bool
    ready_members: Dict[str, bool] = Field(default_factory=dict)
    prep_state: Dict[str, Any] = Field(default_factory=dict)
    proposals: List[Dict[str, Any]] = Field(default_factory=list)
    plan_stage: str = "empty"
    online_users: List[str] = Field(default_factory=list)


class RoomLiveStateUpdateRequest(BaseModel):
    invite_policy: Optional[str] = None
    allow_guest_preview: Optional[bool] = None
    prep_state: Optional[Dict[str, Any]] = None
    proposals: Optional[List[Dict[str, Any]]] = None
    plan_stage: Optional[str] = None


class ReadyToggleRequest(BaseModel):
    ready: Optional[bool] = None


def _default_invite_code(event_id: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]", "", event_id).upper()
    return f"TM-{(clean[:6] or uuid.uuid4().hex[:6].upper())}"


def _event_policy_to_ui(policy: Optional[InvitePolicy]) -> str:
    if policy == InvitePolicy.FRIENDS_AUTO:
        return "FRIENDS_AUTO"
    if policy == InvitePolicy.INSTANT:
        return "OPEN_FRIENDS"
    return "APPROVAL_REQUIRED"


def _ui_policy_to_event(policy: str) -> InvitePolicy:
    if policy == "FRIENDS_AUTO":
        return InvitePolicy.FRIENDS_AUTO
    if policy in {"OPEN_FRIENDS", "INSTANT"}:
        return InvitePolicy.INSTANT
    return InvitePolicy.APPROVAL_REQUIRED


async def _get_or_create_room_state(db: AsyncSession, event_id: str) -> RoomLiveState:
    state = (
        await db.execute(select(RoomLiveState).where(RoomLiveState.event_id == event_id))
    ).scalar_one_or_none()
    event = (await db.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()

    if state:
        # Keep invite_code & policy synced with Event (single source of truth for join-by-code)
        changed = False
        if event and event.invite_code and state.invite_code != event.invite_code:
            state.invite_code = event.invite_code
            changed = True
        elif event and not event.invite_code:
            event.invite_code = state.invite_code
            changed = True
        if changed:
            await db.commit()
            await db.refresh(state)
        return state

    code = (event.invite_code if event and event.invite_code else _default_invite_code(event_id))
    if event and not event.invite_code:
        event.invite_code = code

    ui_policy = _event_policy_to_ui(event.invite_policy if event else None)
    allow_preview = bool(event.allow_guest_preview) if event else True

    state = RoomLiveState(
        event_id=event_id,
        invite_code=code,
        invite_policy=ui_policy,
        allow_guest_preview=allow_preview,
        ready_members_json={},
        prep_state_json={},
        proposals_json=[],
        plan_stage="empty",
    )
    db.add(state)
    await db.commit()
    await db.refresh(state)
    return state


def _serialize_room_state(state: RoomLiveState) -> RoomLiveStateResponse:
    mode = "open" if state.invite_policy == "OPEN_FRIENDS" else "approval"
    frontend_origin = (settings.FRONTEND_URL or "http://localhost:5173").rstrip("/")
    return RoomLiveStateResponse(
        event_id=state.event_id,
        invite_code=state.invite_code,
        invite_link=f"{frontend_origin}/join/{state.invite_code}?mode={mode}",
        invite_policy=state.invite_policy,
        allow_guest_preview=bool(state.allow_guest_preview),
        ready_members=dict(state.ready_members_json or {}),
        prep_state=dict(state.prep_state_json or {}),
        proposals=list(state.proposals_json or []),
        plan_stage=state.plan_stage or "empty",
        online_users=room_socket_manager.get_online_users(state.event_id),
    )


@router.post("/uploads/image", summary="Tải ảnh lên máy chủ cho Blog nhật ký hoặc Ảnh đại diện")
async def upload_image(
    file: UploadFile = File(...),
    _: str = Depends(get_current_user_id),
):
    content_type = (file.content_type or "").lower()
    if content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(
            status_code=400,
            detail="Chỉ hỗ trợ định dạng ảnh JPG, PNG, WebP hoặc GIF.",
        )

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="File ảnh trống.")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Ảnh vượt quá giới hạn tối đa 10MB.")

    ext = ALLOWED_IMAGE_TYPES[content_type]
    filename = f"{uuid.uuid4().hex}{ext}"
    dest = UPLOADS_DIR / filename
    dest.write_bytes(data)

    return {
        "url": f"{settings.API_V1_STR}/uploads/{filename}",
        "filename": filename,
        "size": len(data),
        "content_type": content_type,
    }


@router.get("/uploads/{filename}", summary="Lấy ảnh đã tải lên")
async def serve_uploaded_image(filename: str):
    if "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Tên file không hợp lệ.")
    path = UPLOADS_DIR / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh.")
    return FileResponse(path, headers={"Cache-Control": "public, max-age=31536000"})


@router.get(
    "/events/{event_id}/room-state",
    response_model=RoomLiveStateResponse,
    summary="Lấy trạng thái đồng bộ trực tiếp của phòng",
)
async def get_room_state(
    event_id: str,
    _: EventMember = Depends(get_event_membership),
    db: AsyncSession = Depends(get_db),
):
    state = await _get_or_create_room_state(db, event_id)
    return _serialize_room_state(state)


@router.patch(
    "/events/{event_id}/room-state",
    response_model=RoomLiveStateResponse,
    summary="Cập nhật cài đặt phòng / chuẩn bị / phương án và đồng bộ realtime qua WebSocket",
)
async def update_room_state(
    event_id: str,
    payload: RoomLiveStateUpdateRequest,
    member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    state = await _get_or_create_room_state(db, event_id)
    event = (await db.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()

    if payload.invite_policy is not None or payload.allow_guest_preview is not None:
        if member.role != EventRole.HOST:
            raise HTTPException(status_code=403, detail="Chỉ Trưởng nhóm mới được đổi cài đặt phòng.")
        if payload.invite_policy in {"FRIENDS_AUTO", "OPEN_FRIENDS", "APPROVAL_REQUIRED", "INSTANT"}:
            state.invite_policy = payload.invite_policy
            if event:
                event.invite_policy = _ui_policy_to_event(payload.invite_policy)
        if payload.allow_guest_preview is not None:
            state.allow_guest_preview = bool(payload.allow_guest_preview)
            if event:
                event.allow_guest_preview = bool(payload.allow_guest_preview)

    if payload.prep_state is not None:
        merged_prep = dict(state.prep_state_json or {})
        merged_prep.update(payload.prep_state)
        state.prep_state_json = merged_prep

        # Sync authoritative destination and budget from Prep form to core.events (Issues 11 & 18)
        if event is not None:
            if "dest" in payload.prep_state:
                cleaned_dest = clean_optional_text(merged_prep.get("dest"))
                if cleaned_dest:
                    event.destination = cleaned_dest[:255]
                elif str(payload.prep_state.get("dest") or "").strip() == "":
                    event.destination = None

            if "budget" in payload.prep_state or "budgetMode" in payload.prep_state:
                raw_budget = merged_prep.get("budget")
                if raw_budget is None or str(raw_budget).strip() == "":
                    event.total_budget = None
                else:
                    member_count_res = await db.execute(
                        select(func.count(EventMember.id)).where(EventMember.event_id == event_id)
                    )
                    member_count = int(member_count_res.scalar_one_or_none() or 0) or None
                    parsed_budget = parse_budget_text_vnd(
                        raw_budget,
                        group_size=member_count,
                        budget_mode=clean_optional_text(merged_prep.get("budgetMode")),
                    )
                    if parsed_budget is not None:
                        event.total_budget = float(parsed_budget)

    if payload.proposals is not None:
        state.proposals_json = list(payload.proposals)

    if payload.plan_stage is not None:
        state.plan_stage = payload.plan_stage

    state.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(state)

    serialized = _serialize_room_state(state)
    await room_socket_manager.broadcast_event(
        room_id=event_id,
        event_type="room:state_updated",
        user_id=member.user_id,
        exclude_user_id=member.user_id,
        payload=serialized.model_dump(),
    )
    return serialized


@router.post(
    "/events/{event_id}/ready",
    response_model=RoomLiveStateResponse,
    summary="Xác nhận / hủy trạng thái Sẵn sàng của CHÍNH user đang đăng nhập",
)
async def toggle_my_ready_state(
    event_id: str,
    payload: ReadyToggleRequest,
    member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    state = await _get_or_create_room_state(db, event_id)
    ready_map = dict(state.ready_members_json or {})
    current_val = bool(ready_map.get(member.user_id, False))
    next_val = (not current_val) if payload.ready is None else bool(payload.ready)
    ready_map[member.user_id] = next_val
    state.ready_members_json = ready_map
    state.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(state)

    user = (await db.execute(select(User).where(User.id == member.user_id))).scalar_one_or_none()
    serialized = _serialize_room_state(state)
    await room_socket_manager.broadcast_event(
        room_id=event_id,
        event_type="room:ready_updated",
        user_id=member.user_id,
        payload={
            "user_id": member.user_id,
            "user_name": user.full_name if user else "Thành viên",
            "ready": next_val,
            "ready_members": serialized.ready_members,
        },
    )
    return serialized
