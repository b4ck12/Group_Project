from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from fastapi import Depends, HTTPException, status
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.redis_events import enqueue_ai_task
from app.models.chat_message import ChatMessage
from app.models.enums import ChatMessageType, ChatRole, StopStatus
from app.models.event import Event
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.schemas.chat import ChatMessageCreate
from app.schemas.plan import PlanGenerateRequest
from app.services.filter_service import (
    EventFilterContext,
    FilterDecision,
    InputFilterResult,
    InputFilterService,
)

def build_event_filter_context(
    event: Optional[Event],
    *,
    open_stops_count: Optional[int] = None,
) -> Optional[EventFilterContext]:
    if event is None:
        return None
    start_dt = (
        event.start_date.date()
        if isinstance(event.start_date, datetime)
        else event.start_date
    )
    end_dt = (
        event.end_date.date()
        if isinstance(event.end_date, datetime)
        else event.end_date
    )
    return EventFilterContext(
        destination=event.destination,
        location=event.location,
        start_date=start_dt,
        end_date=end_dt,
        budget_tier=event.budget_tier,
        macro_locked=bool(getattr(event, "macro_locked", False)),
        final_locked=bool(getattr(event, "final_locked", False)),
        open_stops_count=open_stops_count,
    )

def build_ai_task_payload(
    *,
    event_id: str,
    message_id: str,
    user_id: Optional[str],
    content: str,
    filter_result: InputFilterResult,
    raw_metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:

    ctx = filter_result.extracted_context
    meta = dict(raw_metadata or {})
    reply_to = meta.get("reply_to") if isinstance(meta.get("reply_to"), dict) else None
    payload: Dict[str, Any] = {
        "event_id": event_id,
        "message_id": message_id,
        "user_id": user_id,
        "content": content,
        "message_type": filter_result.effective_message_type.value,
        "destination": ctx.destination,
        "start_date": ctx.start_date.isoformat() if ctx.start_date else None,
        "end_date": ctx.end_date.isoformat() if ctx.end_date else None,
        "duration_days": ctx.duration_days,
        "date_expression": ctx.date_expression,
        "budget_tier": ctx.budget_tier.value if ctx.budget_tier else None,
        "dietary_preferences": ctx.dietary_preferences,
        "metadata": meta,
    }
    if reply_to:
        payload["reply_to"] = reply_to
    return payload

class GatewayInputFilter:

    @classmethod
    def evaluate_chat_message(
        cls,
        message: ChatMessageCreate,
        *,
        event: Optional[Event] = None,
        use_event_fallback: bool = True,
        awaiting_user_input: bool = False,
        native_clarification: bool = False,
        replied_to_ai: bool = False,
        open_stops_count: Optional[int] = None,
    ) -> InputFilterResult:
        return InputFilterService.evaluate(
            content=message.content,
            message_type=message.message_type,
            metadata=message.metadata_,
            event_context=build_event_filter_context(
                event, open_stops_count=open_stops_count
            ),
            use_event_fallback=use_event_fallback,
            awaiting_user_input=awaiting_user_input,
            native_clarification=native_clarification,
            replied_to_ai=replied_to_ai,
        )

    @classmethod
    def validate_plan_generate_request(
        cls,
        request: PlanGenerateRequest,
    ) -> InputFilterResult:
        result = InputFilterService.evaluate(
            content=request.prompt or f"Lên lịch trình {request.destination}",
            message_type=ChatMessageType.AGENT_TRIGGER,
            metadata={
                "destination": request.destination,
                "start_date": request.start_date,
                "end_date": request.end_date,
                "budget_tier": request.budget_tier,
                "dietary_preferences": request.dietary_preferences,
            },
            use_event_fallback=False,
        )
        if result.decision != FilterDecision.ALLOW_PLAN_TRIGGER:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "MISSING_CORE_PARAMETERS",
                    "missing_fields": result.missing_fields,
                    "message": result.guidance_message
                    or "Thiếu tham số cốt lõi (Location hoặc Date).",
                },
            )
        return result

    @classmethod
    async def dispatch_if_allowed(
        cls,
        *,
        event_id: str,
        message_id: str,
        user_id: Optional[str],
        content: str,
        filter_result: InputFilterResult,
        raw_metadata: Optional[Dict[str, Any]] = None,
        redis_client: Optional[Redis] = None,
    ) -> Optional[str]:
        """Chỉ gọi `enqueue_ai_task` vào Redis Streams `ai:tasks` khi vượt qua bộ lọc."""
        if not filter_result.should_enqueue_ai or not filter_result.task_type:
            return None

        payload = build_ai_task_payload(
            event_id=event_id,
            message_id=message_id,
            user_id=user_id,
            content=content,
            filter_result=filter_result,
            raw_metadata=raw_metadata,
        )
        return await enqueue_ai_task(
            event_id=event_id,
            task_type=filter_result.task_type,
            payload=payload,
            redis_client=redis_client,
        )

async def _has_pending_agent_question(db: AsyncSession, event_id: str) -> bool:
    """Check whether the room's latest agent checkpoint paused on `ask_user`."""
    try:
        from app.models.checkpoint import AgentCheckpoint

        res = await db.execute(
            select(AgentCheckpoint.state_payload)
            .where(
                AgentCheckpoint.event_id == event_id,
                AgentCheckpoint.is_latest.is_(True),
            )
            .limit(1)
        )
        payload = res.scalar_one_or_none()
        if isinstance(payload, dict) and payload.get("pending_questions"):
            return True
    except Exception:
        return False
    return False


async def resolve_reply_to_metadata(
    db: AsyncSession,
    event_id: str,
    raw_metadata: Optional[Dict[str, Any]],
) -> Tuple[Optional[Dict[str, Any]], bool]:
    """Validate `metadata.reply_to.id` in `event_id` and return `(normalized_reply_to, replied_to_ai)`."""
    if not isinstance(raw_metadata, dict):
        return None, False
    raw_reply = raw_metadata.get("reply_to")
    if not isinstance(raw_reply, dict):
        return None, False
    parent_id = str(raw_reply.get("id") or "").strip()
    if not parent_id:
        return None, False

    try:
        parent_res = await db.execute(
            select(ChatMessage).where(
                ChatMessage.id == parent_id,
                ChatMessage.event_id == event_id,
            )
        )
        parent = parent_res.scalar_one_or_none()
    except Exception:
        return None, False

    if parent is None:
        return None, False

    parent_meta = parent.metadata_ if isinstance(parent.metadata_, dict) else {}
    is_ai = parent.role == ChatRole.AI
    author_name = (
        "@TripMate"
        if is_ai
        else str(parent_meta.get("author_name") or raw_reply.get("author_name") or "Thành viên")
    )
    preview = (parent.content or "").strip().replace("\n", " ")[:140]
    normalized = {
        "id": parent.id,
        "role": parent.role.value if hasattr(parent.role, "value") else str(parent.role),
        "author_name": author_name,
        "preview": preview,
    }
    return normalized, is_ai


async def _count_open_voting_stops(db: AsyncSession, event_id: str) -> Optional[int]:
    """Count open voting stops on the latest active plan so Stage 3 routing knows when open_stops == 0 (Issue 73)."""
    try:
        plan_res = await db.execute(
            select(Plan.id)
            .where(Plan.event_id == event_id)
            .order_by(Plan.is_active.desc(), Plan.version_number.desc())
            .limit(1)
        )
        plan_id = plan_res.scalar_one_or_none()
        if not plan_id:
            return None
        cnt_res = await db.execute(
            select(func.count(PlanStop.id)).where(
                PlanStop.plan_id == plan_id,
                PlanStop.stop_status.in_(
                    [StopStatus.VOTING_OPEN, StopStatus.INITIAL_PROPOSED]
                ),
            )
        )
        return int(cnt_res.scalar_one() or 0)
    except Exception:
        return None


async def filter_chat_input(
    event_id: str,
    message: ChatMessageCreate,
    db: AsyncSession = Depends(get_db),
) -> Tuple[Event, InputFilterResult]:
    event_res = await db.execute(select(Event).where(Event.id == event_id))
    event = event_res.scalar_one_or_none()
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event room not found",
        )

    normalized_reply, replied_to_ai = await resolve_reply_to_metadata(
        db, event_id, message.metadata_
    )
    if normalized_reply is not None:
        if message.metadata_ is None:
            message.metadata_ = {}
        message.metadata_["reply_to"] = normalized_reply
    elif isinstance(message.metadata_, dict) and "reply_to" in message.metadata_:
        # Strip unverified / cross-room reply_to payloads cleanly
        message.metadata_.pop("reply_to", None)

    awaiting = await _has_pending_agent_question(db, event_id)
    open_stops_count: Optional[int] = None
    if bool(getattr(event, "macro_locked", False)) and not bool(
        getattr(event, "final_locked", False)
    ):
        open_stops_count = await _count_open_voting_stops(db, event_id)
    filter_result = GatewayInputFilter.evaluate_chat_message(
        message,
        event=event,
        awaiting_user_input=awaiting,
        replied_to_ai=replied_to_ai,
        open_stops_count=open_stops_count,
    )
    return event, filter_result