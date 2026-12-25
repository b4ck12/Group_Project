from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_event_membership, require_member
from app.core.database import get_db
from app.core.redis_events import publish_room_event
from app.middleware.input_filter import GatewayInputFilter, filter_chat_input
from app.models.chat_message import ChatMessage
from app.models.enums import ChatMessageType, ChatRole
from app.models.event import Event, EventMember
from app.models.user import User
from app.schemas.chat import (
    ChatMessageCreate,
    ChatMessageListResponse,
    ChatMessageResponse,
)
from app.services.filter_service import FilterDecision, InputFilterResult
from app.services.room_socket_manager import room_socket_manager

router = APIRouter(tags=["chat"])

def _to_chat_response(msg: ChatMessage) -> ChatMessageResponse:
    return ChatMessageResponse(
        id=msg.id,
        event_id=msg.event_id,
        user_id=msg.user_id,
        role=msg.role,
        message_type=msg.message_type or ChatMessageType.CHAT,
        content=msg.content,
        metadata=msg.metadata_,
        created_at=msg.created_at or datetime.now(timezone.utc),
    )



@router.get("/events/{event_id}/chat", response_model=ChatMessageListResponse)
async def list_event_chat_messages(
    event_id: str,
    limit: int = Query(50, ge=1, le=200),
    before: Optional[datetime] = None,
    _member: EventMember = Depends(get_event_membership),
    db: AsyncSession = Depends(get_db),
):
    event_res = await db.execute(select(Event.id).where(Event.id == event_id))
    if event_res.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event room not found",
        )

    total_res = await db.execute(
        select(func.count(ChatMessage.id)).where(ChatMessage.event_id == event_id)
    )
    total = int(total_res.scalar_one() or 0)

    stmt = select(ChatMessage).where(ChatMessage.event_id == event_id)
    if before is not None:
        stmt = stmt.where(ChatMessage.created_at < before)
    stmt = stmt.order_by(ChatMessage.created_at.desc()).limit(limit + 1)

    rows_res = await db.execute(stmt)
    rows = list(rows_res.scalars().all())

    has_more = len(rows) > limit
    page_rows = rows[:limit]
    page_rows.reverse()

    return ChatMessageListResponse(
        messages=[_to_chat_response(msg) for msg in page_rows],
        total=total,
        has_more=has_more,
    )

@router.post("/events/{event_id}/chat", response_model=ChatMessageResponse)
async def create_event_chat_message(
    event_id: str,
    message: ChatMessageCreate,
    member: EventMember = Depends(require_member),
    filtered: Tuple[Event, InputFilterResult] = Depends(filter_chat_input),
    db: AsyncSession = Depends(get_db),
):
    """Send a group chat message (USER or persisted AI concierge reply) and broadcast realtime."""
    msg_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    merged_metadata = dict(message.metadata_ or {})
    is_ai_reply = message.role == ChatRole.AI

    if is_ai_reply:
        author_name = str(merged_metadata.get("author_name") or "@TripMate")
        merged_metadata["author_name"] = author_name
        ai_msg = ChatMessage(
            id=msg_id,
            event_id=event_id,
            user_id=None,
            role=ChatRole.AI,
            message_type=message.message_type or ChatMessageType.CHAT,
            content=message.content,
            metadata_=merged_metadata,
            created_at=now,
        )
        db.add(ai_msg)
        await db.commit()

        client_msg_id = merged_metadata.get("client_msg_id") or ai_msg.id
        ai_ws_payload: Dict[str, Any] = {
            "id": ai_msg.id,
            "client_msg_id": client_msg_id,
            "sender": "concierge",
            "name": "@TripMate",
            "text": ai_msg.content,
            "time": now.strftime("%H:%M"),
            "created_at": now.isoformat(),
            "isSystemEvent": bool(merged_metadata.get("isSystemEvent")),
            "message_type": ai_msg.message_type.value,
        }
        for rich_key in ("agentTrace", "flightOptions", "hotelOptions", "actionType"):
            if merged_metadata.get(rich_key) is not None:
                ai_ws_payload[rich_key] = merged_metadata[rich_key]

        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="chat:message",
            user_id=member.user_id,
            exclude_user_id=member.user_id,
            payload=ai_ws_payload,
        )
        try:
            other_member_ids = [
                uid
                for uid in (
                    await db.execute(
                        select(EventMember.user_id).where(
                            EventMember.event_id == event_id,
                            EventMember.user_id != member.user_id,
                        )
                    )
                ).scalars().all()
                if uid
            ]
            if other_member_ids:
                await room_socket_manager.push_to_users(
                    other_member_ids,
                    "user:unread_updated",
                    {
                        "event_id": event_id,
                        "message_id": ai_msg.id,
                        "sender_name": "@TripMate",
                        "preview": ai_msg.content[:90],
                    },
                )
        except Exception:
            pass
        return _to_chat_response(ai_msg)

    _event, filter_result = filtered
    msg_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)

    stream_entry_id = await GatewayInputFilter.dispatch_if_allowed(
        event_id=event_id,
        message_id=msg_id,
        user_id=member.user_id,
        content=message.content,
        filter_result=filter_result,
        raw_metadata=message.metadata_,
    )

    guidance_msg: Optional[ChatMessage] = None
    if (
        filter_result.decision == FilterDecision.NEEDS_CLARIFICATION
        and filter_result.guidance_message
    ):
        guidance_msg = ChatMessage(
            id=str(uuid.uuid4()),
            event_id=event_id,
            user_id=None,
            role=ChatRole.AI,
            message_type=ChatMessageType.SYSTEM,
            content=filter_result.guidance_message,
            metadata_={
                "input_filter": {
                    "decision": filter_result.decision.value,
                    "missing_fields": list(filter_result.missing_fields),
                    "in_reply_to": msg_id,
                }
            },
            created_at=now,
        )

    author_name = (message.metadata_ or {}).get("author_name")
    if not author_name:
        try:
            author_row = (
                await db.execute(select(User).where(User.id == member.user_id))
            ).scalar_one_or_none()
            author_name = author_row.full_name if author_row else None
        except Exception:
            author_name = None
    author_name = author_name or "Thành viên"

    merged_metadata = dict(message.metadata_ or {})
    merged_metadata["author_name"] = author_name
    merged_metadata["input_filter"] = filter_result.to_metadata_dict(
        stream_entry_id=stream_entry_id,
        guidance_message_id=guidance_msg.id if guidance_msg else None,
    )

    user_msg = ChatMessage(
        id=msg_id,
        event_id=event_id,
        user_id=member.user_id,
        role=ChatRole.USER,
        message_type=filter_result.effective_message_type,
        content=message.content,
        metadata_=merged_metadata,
        created_at=now,
    )

    db.add(user_msg)
    if guidance_msg is not None:
        db.add(guidance_msg)
    await db.commit()

    user_ws_payload: Dict[str, Any] = {
        "id": user_msg.id,
        "client_msg_id": merged_metadata.get("client_msg_id") or user_msg.id,
        "sender": "user",
        "user_id": member.user_id,
        "name": author_name,
        "text": user_msg.content,
        "time": now.strftime("%H:%M"),
        "created_at": now.isoformat(),
        "message_type": user_msg.message_type.value,
    }
    if isinstance(merged_metadata.get("reply_to"), dict):
        user_ws_payload["reply_to"] = merged_metadata["reply_to"]

    await room_socket_manager.broadcast_event(
        room_id=event_id,
        event_type="chat:message",
        user_id=member.user_id,
        exclude_user_id=member.user_id,
        payload=user_ws_payload,
    )

    try:
        other_member_ids = [
            uid
            for uid in (
                await db.execute(
                    select(EventMember.user_id).where(
                        EventMember.event_id == event_id,
                        EventMember.user_id != member.user_id,
                    )
                )
            ).scalars().all()
            if uid
        ]
        if other_member_ids:
            await room_socket_manager.push_to_users(
                other_member_ids,
                "user:unread_updated",
                {
                    "event_id": event_id,
                    "message_id": user_msg.id,
                    "sender_name": author_name,
                    "preview": user_msg.content[:90],
                },
            )
    except Exception:
        pass

    if guidance_msg is not None:
        guidance_payload = {
            "id": guidance_msg.id,
            "sender": "concierge",
            "name": "@TripMate",
            "text": guidance_msg.content,
            "time": now.strftime("%H:%M"),
            "created_at": now.isoformat(),
            "message_type": guidance_msg.message_type.value,
            "missing_fields": list(filter_result.missing_fields),
        }
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="chat:message",
            payload=guidance_payload,
        )
        await publish_room_event(
            room_id=event_id,
            event_type="chat:message",
            payload=guidance_payload,
        )

    return _to_chat_response(user_msg)
