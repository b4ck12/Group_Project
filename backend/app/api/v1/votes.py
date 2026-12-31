from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_agents.persistence import (
    get_overview_role,
    is_fixed_anchor_stop,
    is_overview_logistics_stop,
)
from app.api.v1.dependencies import get_event_membership, require_host, require_member
from app.core.database import get_db
from app.core.redis_events import enqueue_ai_task
from app.models.chat_message import ChatMessage
from app.models.checkpoint import AgentCheckpoint
from app.models.enums import ChatMessageType, ChatRole, StopCategory, StopStatus, TimeSlot
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.schemas.consensus import (
    AutoLockPlanStopsResponse,
    StopLockRequest,
    StopVoteRequest,
    StopVoteResponse,
)
from app.schemas.vote import PlanVoteResponse
from app.services.notification_service import NotificationService
from app.services.room_socket_manager import room_socket_manager
from app.services.vote_service import VoteService

router = APIRouter(tags=["votes"])

_VN_TZ = timezone(timedelta(hours=7))


def _active_stop_chronological_key(stop: PlanStop) -> Tuple[int, Tuple[int, float], int]:
    start_dt = getattr(stop, "start_time", None)
    if isinstance(start_dt, datetime):
        aware = start_dt if start_dt.tzinfo is not None else start_dt.replace(tzinfo=timezone.utc)
        time_key = (0, aware.timestamp())
    else:
        time_key = (1, 0.0)
    return (
        int(getattr(stop, "day_number", 1) or 1),
        time_key,
        int(getattr(stop, "order_index", 0) or 0),
    )


def _to_vn_time_str(dt: Optional[datetime]) -> Optional[str]:
    if not isinstance(dt, datetime):
        return None
    aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    return aware.astimezone(_VN_TZ).strftime("%H:%M")


def _extract_roadmap_day_theme(
    macro_roadmap: Any, day_number: int
) -> Tuple[Optional[str], int]:
    """Return `(theme_title_for_day, total_days_in_roadmap)` from `Plan.macro_roadmap`."""
    if not isinstance(macro_roadmap, list) or not macro_roadmap:
        return None, day_number
    matched_theme: Optional[str] = None
    max_day = day_number
    for idx, item in enumerate(macro_roadmap, start=1):
        if not isinstance(item, dict):
            continue
        try:
            d_num = int(item.get("day") or item.get("day_number") or idx)
        except (TypeError, ValueError):
            d_num = idx
        if d_num > max_day:
            max_day = d_num
        if d_num == day_number:
            raw_theme = item.get("theme") or item.get("theme_title") or item.get("title")
            if isinstance(raw_theme, str) and raw_theme.strip():
                matched_theme = raw_theme.strip()
    return matched_theme, max_day


def build_post_lock_discussion_nudge(
    locked_stop: PlanStop,
    *,
    macro_roadmap: Any = None,
    is_itinerary_complete: bool = False,
    group_size: Optional[int] = None,
    overview_logistics_completed: bool = False,
) -> str:
    """Build a deterministic fail-open Vietnamese post-lock reminder respecting solo vs group size (Issues 73, 80, 100)."""
    is_solo = group_size == 1
    if overview_logistics_completed:
        if is_solo:
            return (
                "Tuyệt vời! Bạn đã chốt xong phần **Tổng Quan** (chuyến bay / chỗ lưu trú cùng mốc nhận–trả phòng) rồi. "
                "Bạn chuyển sang tab **Ngày 1** rồi bấm **Tìm điểm tiếp theo**, hoặc nhắn **@TripMate** món ăn sáng / hoạt động đầu ngày bạn muốn nhé!"
            )
        return (
            "Tuyệt vời! Cả nhóm đã chốt xong phần **Tổng Quan** (chuyến bay / chỗ lưu trú cùng mốc nhận–trả phòng) rồi. "
            "Cả nhóm cứ bàn thoải mái xem sáng Ngày 1 muốn ăn gì, đi đâu (nhắn bình thường mình sẽ không chen ngang), "
            "rồi chuyển sang tab **Ngày 1** bấm **Tìm điểm tiếp theo** hoặc tag **@TripMate** nhé!"
        )

    day_num = int(getattr(locked_stop, "day_number", 1) or 1)
    place_name = str(getattr(locked_stop, "place_name", "") or "điểm dừng vừa chọn").strip()
    start_str = _to_vn_time_str(getattr(locked_stop, "start_time", None))
    end_str = _to_vn_time_str(getattr(locked_stop, "end_time", None))
    if start_str and end_str:
        time_label = f"{start_str}–{end_str}, Ngày {day_num}"
    elif start_str:
        time_label = f"lúc {start_str}, Ngày {day_num}"
    else:
        time_label = f"Ngày {day_num}"

    cur_theme, total_days = _extract_roadmap_day_theme(macro_roadmap, day_num)
    next_theme, _ = _extract_roadmap_day_theme(macro_roadmap, day_num + 1)
    has_next_day = day_num < total_days

    end_dt = getattr(locked_stop, "end_time", None)
    end_minutes: Optional[int] = None
    if isinstance(end_dt, datetime):
        end_vn = (
            end_dt if end_dt.tzinfo is not None else end_dt.replace(tzinfo=timezone.utc)
        ).astimezone(_VN_TZ)
        end_minutes = end_vn.hour * 60 + end_vn.minute

    slot = getattr(locked_stop, "time_slot", None)
    is_evening = slot == TimeSlot.EVENING or (end_minutes is not None and end_minutes >= 18 * 60)
    is_late_afternoon = (
        not is_evening
        and (
            (end_minutes is not None and 14 * 60 + 30 <= end_minutes < 18 * 60)
            or slot == TimeSlot.AFTERNOON
            and end_minutes is None
        )
    )
    is_midday = (
        not is_evening
        and not is_late_afternoon
        and (
            (end_minutes is not None and 11 * 60 + 30 <= end_minutes < 14 * 60 + 30)
            or slot == TimeSlot.AFTERNOON
        )
    )

    if is_itinerary_complete or (is_evening and not has_next_day):
        if is_solo:
            return (
                f"Đã chốt **{place_name}** ({time_label})! "
                "Các chặng chính của chuyến đi đã tương đối đầy đủ rồi. "
                "Bạn cứ ghi chú thêm trong chat nếu muốn ghé thêm chỗ nào "
                "(nhắn bình thường mình sẽ không chen ngang) rồi tag **@TripMate** hoặc bấm **Tìm điểm tiếp theo**, "
                "còn nếu đã ưng ý thì bạn có thể bấm **Khóa lịch** nhé!"
            )
        return (
            f"Đã chốt **{place_name}** ({time_label})! "
            "Các chặng chính của chuyến đi đã tương đối đầy đủ rồi. "
            "Cả nhóm cứ bàn thêm trong chat nếu muốn ghé thêm chỗ nào "
            "(nhắn bình thường mình sẽ không chen ngang) rồi tag **@TripMate** hoặc bấm **Tìm điểm tiếp theo**, "
            "còn nếu đã ưng ý thì Trưởng nhóm có thể bấm **Khóa lịch** nhé!"
        )

    if is_evening and has_next_day:
        next_day_hint = (
            f"Ngày {day_num + 1} · {next_theme}"
            if next_theme
            else f"Ngày {day_num + 1}"
        )
        if is_solo:
            return (
                f"Đã chốt **{place_name}** ({time_label})! "
                f"Bạn cứ cân nhắc xem tối nay muốn dạo chơi/cafe thêm hay chuyển sang lên lịch **{next_day_hint}** luôn "
                "(nhắn bình thường mình sẽ không chen ngang). Khi sẵn sàng nhớ tag **@TripMate** hoặc bấm **Tìm điểm tiếp theo** nhé!"
            )
        return (
            f"Đã chốt **{place_name}** ({time_label})! "
            f"Cả nhóm cứ bàn thoải mái trong chat xem tối nay muốn dạo chơi/cafe thêm hay chuyển sang lên lịch **{next_day_hint}** luôn "
            "(nhắn bình thường mình sẽ không chen ngang). Bàn xong nhớ tag **@TripMate** hoặc bấm **Tìm điểm tiếp theo** nhé!"
        )

    if is_late_afternoon:
        theme_hint = f" theo chủ đề *{cur_theme}*" if cur_theme else ""
        if is_solo:
            return (
                f"Đã chốt **{place_name}** ({time_label})! "
                f"Bạn cứ nghĩ thêm xem chiều muộn muốn ghé đâu hay ăn tối món gì{theme_hint} "
                "(nhắn bình thường mình sẽ không chen ngang). Khi sẵn sàng nhớ tag **@TripMate** hoặc bấm **Tìm điểm tiếp theo** nhé!"
            )
        return (
            f"Đã chốt **{place_name}** ({time_label})! "
            f"Cả nhóm cứ bàn thoải mái trong chat xem chiều muộn muốn ghé thêm đâu hay đi ăn tối món gì{theme_hint} "
            "(nhắn bình thường mình sẽ không chen ngang). Thống nhất xong nhớ tag **@TripMate** hoặc bấm **Tìm điểm tiếp theo** nhé!"
        )

    if is_midday:
        theme_hint = f" theo chủ đề *{cur_theme}*" if cur_theme else ""
        if is_solo:
            return (
                f"Đã chốt **{place_name}** ({time_label})! "
                f"Bạn cứ cân nhắc xem buổi chiều muốn tham quan, check-in hay tìm quán cafe chill{theme_hint} "
                "(nhắn bình thường mình sẽ không chen ngang). Khi sẵn sàng nhớ tag **@TripMate** hoặc bấm **Tìm điểm tiếp theo** nhé!"
            )
        return (
            f"Đã chốt **{place_name}** ({time_label})! "
            f"Cả nhóm cứ bàn thoải mái trong chat xem buổi chiều muốn đi tham quan, check-in hay tìm quán cafe chill{theme_hint} "
            "(nhắn bình thường mình sẽ không chen ngang). Bàn xong nhớ tag **@TripMate** hoặc bấm **Tìm điểm tiếp theo** nhé!"
        )

    theme_hint = f" · {cur_theme}" if cur_theme else ""
    if is_solo:
        return (
            f"Đã chốt **{place_name}** ({time_label}{theme_hint})! "
            "Bạn cứ ghi chú trong chat nếu muốn ưu tiên chặng tiếp theo như nhận phòng, tham quan hay ăn trưa "
            "(nhắn bình thường mình sẽ không chen ngang). Khi sẵn sàng nhớ tag **@TripMate** hoặc bấm **Tìm điểm tiếp theo** nhé!"
        )
    return (
        f"Đã chốt **{place_name}** ({time_label}{theme_hint})! "
        "Cả nhóm cứ bàn thoải mái trong chat xem tiếp theo muốn nhận phòng, ghé điểm buổi sáng hay ăn trưa món gì "
        "(nhắn bình thường mình sẽ không chen ngang). Bàn xong nhớ tag **@TripMate** hoặc bấm **Tìm điểm tiếp theo** nhé!"
    )


async def _maybe_post_post_lock_discussion_nudge(
    db: AsyncSession,
    *,
    event_id: str,
    plan_id: str,
    locked_stop_id: str,
    user_id: Optional[str] = None,
) -> Optional[ChatMessage]:
    """Enqueue lightweight single-turn POST_LOCK_NUDGE worker task on tail stop lock, failing open to template (Issues 73, 80)."""
    try:
        ev_res = await db.execute(select(Event).where(Event.id == event_id))
        event = ev_res.scalar_one_or_none()
        if not isinstance(event, Event) or not event.macro_locked or event.final_locked:
            return None

        open_res = await db.execute(
            select(PlanStop.id)
            .where(
                PlanStop.plan_id == plan_id,
                PlanStop.stop_status.in_(
                    [StopStatus.VOTING_OPEN, StopStatus.INITIAL_PROPOSED]
                ),
            )
            .limit(1)
        )
        if open_res.scalar_one_or_none() is not None:
            return None

        # Tail-only guard (Issue 65): do NOT post a next-stop nudge when re-locking an earlier reopened stop
        active_stops_res = await db.execute(
            select(PlanStop).where(
                PlanStop.plan_id == plan_id,
                PlanStop.stop_status.not_in(
                    [StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE]
                ),
            )
        )
        active_stops = list(active_stops_res.scalars().all())
        if not active_stops:
            return None
        # Tail-only guard (Issues 65, 95 & 100):
        # Case 1: Host just locked the LAST open Overview Logistics stop (flight/hotel) and zero curated
        # Day 1..N activity stops exist yet -> fire the "Overview complete -> ready for Day 1" nudge!
        # Case 2: Normal Day 1..N activity stop locked -> ignore pre-anchored fixed anchors & Day N return_flight.
        non_overview_activity_stops = [
            s
            for s in active_stops
            if not is_fixed_anchor_stop(getattr(s, "metadata_", None))
            and not is_overview_logistics_stop(getattr(s, "metadata_", None))
            and getattr(s, "category", None) != StopCategory.TRANSPORT
        ]
        locked_row = next((s for s in active_stops if s.id == locked_stop_id), None)
        if locked_row is None:
            return None

        overview_just_completed = bool(
            is_overview_logistics_stop(getattr(locked_row, "metadata_", None))
            and len(non_overview_activity_stops) == 0
        )
        if not overview_just_completed:
            curated_active_stops = [
                s
                for s in active_stops
                if not is_fixed_anchor_stop(getattr(s, "metadata_", None))
                and get_overview_role(getattr(s, "metadata_", None)) != "return_flight"
                and not (
                    get_overview_role(getattr(s, "metadata_", None)) == "hotel_booking"
                    and len(non_overview_activity_stops) > 0
                )
            ]
            if not curated_active_stops:
                return None
            latest_stop = max(curated_active_stops, key=_active_stop_chronological_key)
            if latest_stop.id != locked_stop_id:
                return None
        else:
            latest_stop = locked_row

        # Issue 80: Prefer lightweight single-turn AI worker task for natural context-aware nudge
        entry_id = await enqueue_ai_task(
            event_id=event_id,
            task_type="POST_LOCK_NUDGE",
            payload={
                "plan_id": plan_id,
                "locked_stop_id": locked_stop_id,
                "user_id": user_id,
                "overview_logistics_completed": overview_just_completed,
            },
        )
        if entry_id is not None:
            return None

        # Fail-open fallback when Redis is unavailable (e.g., offline unit tests or transient Redis outage)
        plan_res = await db.execute(select(Plan).where(Plan.id == plan_id))
        plan = plan_res.scalar_one_or_none()
        macro_roadmap = plan.macro_roadmap if plan is not None else None

        member_count_res = await db.execute(
            select(func.count(EventMember.id)).where(EventMember.event_id == event_id)
        )
        member_count = int(member_count_res.scalar() or 0)
        resolved_group_size = member_count if member_count > 0 else None

        is_itinerary_complete = False
        ckpt_res = await db.execute(
            select(AgentCheckpoint.state_payload)
            .where(
                AgentCheckpoint.event_id == event_id,
                AgentCheckpoint.is_latest.is_(True),
            )
            .limit(1)
        )
        ckpt_payload = ckpt_res.scalar_one_or_none()
        if isinstance(ckpt_payload, dict):
            desires = ckpt_payload.get("user_desires")
            if isinstance(desires, dict) and desires.get("is_itinerary_complete") is True:
                is_itinerary_complete = True

        nudge_text = build_post_lock_discussion_nudge(
            latest_stop,
            macro_roadmap=macro_roadmap,
            is_itinerary_complete=is_itinerary_complete,
            group_size=resolved_group_size,
            overview_logistics_completed=overview_just_completed,
        )
        now = datetime.now(timezone.utc)
        ai_msg = ChatMessage(
            id=str(uuid.uuid4()),
            event_id=event_id,
            user_id=None,
            role=ChatRole.AI,
            message_type=ChatMessageType.CHAT,
            content=nudge_text,
            metadata_={
                "author_name": "@TripMate",
                "post_lock_nudge": True,
                "plan_id": plan_id,
                "stop_id": locked_stop_id,
            },
            created_at=now,
        )
        db.add(ai_msg)
        await db.commit()

        chat_payload: Dict[str, Any] = {
            "id": ai_msg.id,
            "client_msg_id": ai_msg.id,
            "sender": "concierge",
            "name": "@TripMate",
            "text": nudge_text,
            "time": now.astimezone(_VN_TZ).strftime("%H:%M"),
            "created_at": now.isoformat(),
            "message_type": ChatMessageType.CHAT.value,
        }
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="chat:message",
            user_id="ai_agent",
            payload=chat_payload,
        )
        return ai_msg
    except Exception:
        return None


@router.post(
    "/events/{event_id}/plans/{plan_id}/stops/{stop_id}/vote",
    response_model=StopVoteResponse,
)
async def vote_stop_candidate(
    event_id: str,
    plan_id: str,
    stop_id: str,
    vote: StopVoteRequest,
    member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    """Vote/like a candidate option on a stop without auto-locking (TASK-304)."""
    result = await VoteService.cast_candidate_vote(
        db=db,
        event_id=event_id,
        plan_id=plan_id,
        stop_id=stop_id,
        user_id=member.user_id,
        vote_in=vote,
    )
    try:
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="plan:updated",
            user_id=member.user_id,
            payload={
                "action": "stop_voted",
                "plan_id": plan_id,
                "stop_id": stop_id,
                "candidates": [c.model_dump(mode="json") for c in result.candidates],
            },
        )
    except Exception:
        pass
    if (
        result.stop_status == StopStatus.SELECTED_AFTER_VOTE
        and result.next_unlocked_stop_id is None
    ):
        await _maybe_post_post_lock_discussion_nudge(
            db,
            event_id=event_id,
            plan_id=plan_id,
            locked_stop_id=stop_id,
            user_id=member.user_id,
        )
    return result


@router.post(
    "/events/{event_id}/plans/{plan_id}/stops/{stop_id}/lock",
    response_model=StopVoteResponse,
)
async def lock_stop_selection(
    event_id: str,
    plan_id: str,
    stop_id: str,
    background_tasks: BackgroundTasks,
    request: Optional[StopLockRequest] = None,
    _host: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    """Host locks the winning candidate for a stop and pauses for group discussion (TASK-305, Issue 73)."""
    result = await VoteService.lock_stop_selection(
        db=db,
        event_id=event_id,
        plan_id=plan_id,
        stop_id=stop_id,
        candidate_id=request.candidate_id if request else None,
    )
    try:
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="plan:updated",
            user_id=_host.user_id,
            payload={
                "action": "stop_locked",
                "plan_id": plan_id,
                "stop_id": stop_id,
                "selected_candidate_id": result.selected_candidate_id,
                "stop_status": result.stop_status.value,
            },
        )
    except Exception:
        pass
    if result.next_unlocked_stop_id:
        background_tasks.add_task(
            NotificationService.dispatch_voting_opened_in_background,
            event_id=event_id,
            plan_id=plan_id,
            stop_id=result.next_unlocked_stop_id,
            exclude_user_id=_host.user_id,
        )
    else:
        await _maybe_post_post_lock_discussion_nudge(
            db,
            event_id=event_id,
            plan_id=plan_id,
            locked_stop_id=stop_id,
            user_id=_host.user_id,
        )
    return result


@router.post(
    "/events/{event_id}/plans/{plan_id}/stops/auto-lock",
    response_model=AutoLockPlanStopsResponse,
)
async def auto_lock_all_stops(
    event_id: str,
    plan_id: str,
    _host: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    """Host quick-locks all pending stops in a plan at once (editable/swappable afterward) (TASK-305)."""
    result = await VoteService.auto_lock_all_stops(
        db=db,
        event_id=event_id,
        plan_id=plan_id,
    )
    try:
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="plan:updated",
            user_id=_host.user_id,
            payload={
                "action": "stops_auto_locked",
                "plan_id": plan_id,
                "locked_stop_ids": list(result.locked_stop_ids),
            },
        )
    except Exception:
        pass
    return result


@router.get(
    "/events/{event_id}/plans/{plan_id}/votes",
    response_model=List[PlanVoteResponse],
)
async def list_plan_votes(
    event_id: str,
    plan_id: str,
    _member: EventMember = Depends(get_event_membership),
    db: AsyncSession = Depends(get_db),
):
    """List all candidate votes and comments across stops in a plan version (TASK-304)."""
    return await VoteService.list_plan_votes(
        db=db,
        event_id=event_id,
        plan_id=plan_id,
    )
