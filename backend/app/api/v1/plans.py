import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_agents.grounding.geo_clustering import DEFAULT_MAX_RADIUS_KM
from app.ai_agents.grounding.map_verifier import haversine_km, is_valid_place_id
from app.ai_agents.persistence import _to_vn_aware
from app.core.database import get_db
from app.core.sanitization import sanitize_ai_prompt
from app.core.redis_events import (
    acquire_curate_next_stop_lock,
    enqueue_ai_task,
    release_curate_next_stop_lock,
)
from app.api.v1.dependencies import require_host, require_member, get_event_membership
from app.models.chat_message import ChatMessage
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.room_state import RoomLiveState
from app.models.stop import PlanStop
from app.models.enums import (
    ChatMessageType,
    ChatRole,
    PlanStatus,
    StopCategory,
    StopStatus,
)
from app.schemas.plan import (
    PlanCloneRequest,
    PlanCreate,
    PlanGenerateRequest,
    PlanResponse,
    PlanStopUpdateItem,
    PlanStopResponse,
    PlanStatusTransitionRequest,
    PlanStageHistoryResponse,
    StopDishesResponse,
)
from app.schemas.consensus import (
    BackupOption,
    CurateNextStopRequest,
    CurateNextStopResponse,
    DayThemeSuggestRequest,
    FeedbackSuggestResponse,
    FetchMoreBackupsRequest,
    FetchMoreBackupsResponse,
    FinalLockRequest,
    MacroLockRequest,
    MacroLockResponse,
    MacroOptionSuggestRequest,
    RoadmapTheme,
    StopCandidateSuggestRequest,
    StopSwapRequest,
    StopSwapResponse,
    StopAdaptationRequest,
    StopAdaptationResponse,
    StopVoteResponse,
)
from app.services.external_travel_service import estimate_lodging_nightly_vnd, estimate_tour_ticket_vnd
from app.services.places_service import GooglePlacesService
from app.services.plan_history_service import PlanHistoryService
from app.services.plan_service import PlanService
from app.services.vote_service import VoteService
from app.services.notification_service import NotificationService
from app.services.room_socket_manager import room_socket_manager

router = APIRouter(tags=["plans"])


def _infer_flight_transit_from_proposal(proposal: Dict[str, Any]) -> bool:
    """Detect if a winning Stage 2 proposal explicitly prescribes flying (Issue 106)."""
    explicit_mode = str(
        proposal.get("transitMode") or proposal.get("transit_mode") or ""
    ).strip().upper()
    if explicit_mode == "FLIGHT":
        return True
    chunks: List[str] = [
        str(proposal.get("title") or ""),
        str(proposal.get("vibe") or ""),
        str(proposal.get("tag") or ""),
    ]
    for h in proposal.get("highlights") or []:
        chunks.append(str(h))
    for d in proposal.get("daysOverview") or []:
        if isinstance(d, dict):
            chunks.append(str(d.get("title") or ""))
            chunks.append(str(d.get("desc") or ""))
    haystack = " ".join(chunks).lower()
    return any(
        kw in haystack
        for kw in (
            "máy bay",
            "chuyến bay",
            "bay thẳng",
            "bay sớm",
            "bay về",
            "bay đi",
            "sân bay",
            "tân sơn nhất",
            "nội bài",
            "flight",
        )
    )


async def _sync_room_plan_stage_best_effort(
    db: AsyncSession,
    event_id: str,
    plan_stage: str,
    *,
    event: Optional[Event] = None,
    plan: Optional[Plan] = None,
) -> Optional[RoomLiveState]:
    """Update RoomLiveState.plan_stage (and sync winning Stage 2 proposal on macro-lock) safely."""
    try:
        rls_res = await db.execute(
            select(RoomLiveState).where(RoomLiveState.event_id == event_id)
        )
        rls = rls_res.scalar_one_or_none()
        if isinstance(rls, RoomLiveState):
            rls.plan_stage = plan_stage
            # Issue 106: When locking Stage 2 -> Stage 3, sync the winning proposal's destination
            # and transit mode (when set or explicitly prescribed in the proposal) onto Event/prep_state
            # before CURATE_NEXT_STOP seeds Overview flights & hotels.
            if plan_stage == "detailed" and isinstance(rls.proposals_json, list) and rls.proposals_json:
                valid_props = [p for p in rls.proposals_json if isinstance(p, dict)]
                if valid_props:
                    winning_prop = max(
                        valid_props,
                        key=lambda p: len(p.get("votes") or [])
                        if isinstance(p.get("votes"), list)
                        else 0,
                    )
                    prep = dict(rls.prep_state_json or {}) if isinstance(rls.prep_state_json, dict) else {}
                    prep_mutated = False
                    prop_dest = str(winning_prop.get("destination") or "").strip()
                    if prop_dest:
                        if event is not None and (event.destination or "").strip() != prop_dest:
                            event.destination = prop_dest[:255]
                        if str(prep.get("dest") or "").strip() != prop_dest:
                            prep["dest"] = prop_dest[:255]
                            prep_mutated = True

                    explicit_tmode = str(
                        winning_prop.get("transitMode") or winning_prop.get("transit_mode") or ""
                    ).strip().upper()
                    if explicit_tmode in {"FLIGHT", "TRAIN", "INTERCITY_BUS", "NONE"}:
                        if str(prep.get("transitMode") or "").strip().upper() != explicit_tmode:
                            prep["transitMode"] = explicit_tmode
                            prep_mutated = True
                    elif (
                        str(prep.get("transitMode") or "").strip().upper() != "FLIGHT"
                        and _infer_flight_transit_from_proposal(winning_prop)
                    ):
                        prep["transitMode"] = "FLIGHT"
                        prep_mutated = True

                    if prep_mutated:
                        rls.prep_state_json = prep

            rls.updated_at = datetime.now(timezone.utc)
            await db.commit()
            return rls
    except Exception:
        pass
    return None


def get_places_service() -> GooglePlacesService:
    """Injectable GooglePlacesService dependency for backup POI fetching."""
    return GooglePlacesService()


@router.get("/events/{event_id}/plans", response_model=List[PlanResponse])
async def list_plans(
    event_id: str,
    _member: EventMember = Depends(get_event_membership),
    db: AsyncSession = Depends(get_db),
):
    """List all versioned plans for an event room (TASK-415)."""
    return await PlanHistoryService.list_event_plans(db=db, event_id=event_id)

@router.post("/events/{event_id}/plans", response_model=PlanResponse)
async def create_plan(
    event_id: str,
    plan: PlanCreate,
    member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    """Create a new plan version for an event room."""
    return await PlanService.create_plan_version(
        db=db,
        event_id=event_id,
        plan_in=plan,
        created_by_id=member.user_id,
    )


@router.post("/events/{event_id}/plans/generate", response_model=PlanResponse)
async def generate_plan(
    event_id: str,
    request: PlanGenerateRequest,
    member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    """Create AI plan version and enqueue worker with real room/member DB truth (zero fake defaults).

    If destination, dates, budget, or transit preferences are omitted, the native AI agent
    will inspect the hydrated room state and inject targeted clarifying questions in chat.
    """
    from app.ai_agents.context_loader import AgentContextLoader

    if request.destination and request.start_date and request.end_date:
        plan_title = f"{request.destination} ({request.start_date.isoformat()} - {request.end_date.isoformat()})"
    elif request.destination:
        plan_title = f"{request.destination} · Khung lịch trình"
    else:
        plan_title = "Khung lịch trình chuyến đi"

    created_plan = await PlanService.create_plan_version(
        db=db,
        event_id=event_id,
        plan_in=PlanCreate(
            title=plan_title,
            total_budget=request.total_budget,
            is_ai_generated=True,
            is_active=True,
            change_summary=request.prompt[:500] if request.prompt else None,
        ),
        created_by_id=member.user_id,
    )

    room_snapshot = None
    try:
        room_snapshot = await AgentContextLoader.load_room_context(db, event_id, recent_chat_limit=0)
    except Exception:
        room_snapshot = None

    # Issue 67: Block Stage 1 -> Stage 2 transition via /plans/generate until N/N members are ready.
    if (
        room_snapshot is not None
        and not room_snapshot.macro_locked
        and (room_snapshot.plan_stage or "empty") in ("", "empty")
        and room_snapshot.group_readiness is not None
        and room_snapshot.group_readiness.total_members > 0
        and not room_snapshot.group_readiness.all_members_ready
    ):
        unready_names = room_snapshot.group_readiness.unready_member_names
        try:
            await db.execute(delete(Plan).where(Plan.id == created_plan.id))
            await db.commit()
        except Exception:
            pass
        raise HTTPException(
            status_code=400,
            detail=(
                f"Chưa thể tạo hướng đi vì còn {len(unready_names)}/"
                f"{room_snapshot.group_readiness.total_members} thành viên chưa bấm "
                f"'Xác nhận sẵn sàng': {', '.join(unready_names)}."
            ),
        )

    eff_destination = request.destination or (
        room_snapshot.destination if room_snapshot is not None else None
    )
    eff_start = request.start_date or (
        room_snapshot.start_date if room_snapshot is not None else None
    )
    eff_end = request.end_date or (
        room_snapshot.end_date if room_snapshot is not None else None
    )
    eff_scope = request.scope or (
        room_snapshot.scope if room_snapshot is not None else None
    )
    eff_budget_tier = request.budget_tier or (
        room_snapshot.budget_tier if room_snapshot is not None else None
    )
    eff_total_budget = request.total_budget or (
        room_snapshot.total_budget if room_snapshot is not None else None
    )
    eff_group_size = room_snapshot.group_size if room_snapshot is not None else None
    merged_dietary: Dict[str, Any] = dict(
        room_snapshot.dietary_preferences if room_snapshot is not None else {}
    )
    if request.dietary_preferences:
        merged_dietary.update(request.dietary_preferences)

    task_payload: Dict[str, Any] = {
        "event_id": event_id,
        "plan_id": created_plan.id,
        "user_id": member.user_id,
        "destination": eff_destination,
        "start_date": eff_start.isoformat() if eff_start else None,
        "end_date": eff_end.isoformat() if eff_end else None,
        "scope": eff_scope.value if eff_scope else None,
        "group_size": eff_group_size,
        "total_budget": str(eff_total_budget) if eff_total_budget is not None else None,
        "budget_tier": eff_budget_tier.value if eff_budget_tier else None,
        "origin_city": request.origin_city,
        "transit_mode": request.transit_mode,
        "is_transit_prebooked": request.is_transit_prebooked,
        "content": request.prompt
        or (f"Lên lịch trình {eff_destination}" if eff_destination else "Lên lịch trình cho nhóm"),
        "dietary_preferences": merged_dietary,
    }
    await enqueue_ai_task(
        event_id=event_id,
        task_type="GENERATE_PLAN",
        payload=task_payload,
    )
    return created_plan


@router.post("/events/{event_id}/plans/{plan_id}/clone-version", response_model=PlanResponse)
async def clone_plan_version(
    event_id: str,
    plan_id: str,
    request: PlanCloneRequest,
    member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    """Non-destructively clone an existing plan version into a new snapshot."""
    return await PlanService.clone_plan_version(
        db=db,
        event_id=event_id,
        plan_id=plan_id,
        request=request,
        actor_user_id=member.user_id,
    )


@router.get("/events/{event_id}/plans/{plan_id}", response_model=PlanResponse)
async def get_plan(
    event_id: str,
    plan_id: str,
    _member: EventMember = Depends(get_event_membership),
    db: AsyncSession = Depends(get_db),
):
    """Get plan detail with stops (TASK-415)."""
    return await PlanHistoryService.get_plan_detail(
        db=db, event_id=event_id, plan_id=plan_id
    )

@router.patch("/events/{event_id}/plans/{plan_id}/stops", response_model=List[PlanStopResponse])
async def update_plan_stops(
    event_id: str,
    plan_id: str,
    stops: List[PlanStopUpdateItem],
    _member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    """Update stop ordering, duration, and notes for a plan (TASK-303)."""
    # 1. Verify Event exists
    event_res = await db.execute(select(Event).where(Event.id == event_id))
    event = event_res.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Event room not found")

    # 2. Verify Plan exists and belongs to this Event (IDOR protection)
    plan_res = await db.execute(
        select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
    )
    plan = plan_res.scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found for this event")

    # 3. State guard: prevent direct edits on finalized/ongoing plans or final-locked events
    if event.final_locked or plan.status in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
        raise HTTPException(
            status_code=400,
            detail="Cannot update stops directly: plan is finalized or event is final-locked",
        )

    # 4. Load existing stops for this plan and apply partial updates
    existing_res = await db.execute(
        select(PlanStop).where(PlanStop.plan_id == plan_id)
    )
    existing_stops = existing_res.scalars().all()
    stop_map = {s.id: s for s in existing_stops}

    for item in stops:
        db_stop = stop_map.get(item.id)
        if not db_stop:
            raise HTTPException(
                status_code=404,
                detail=f"PlanStop '{item.id}' not found in this plan",
            )
        update_data = item.model_dump(exclude_unset=True, exclude={"id"})
        #Lệnh này biến item thành một dict chỉ chứa các trường được gửi lên (trừ id
        for field, value in update_data.items():
            setattr(db_stop, field, value)
             #Thay vì viết 7 đoạn if ... is not None: thủ công cho từng cột (order_index, day_number, duration_minutes, start_time, end_time, time_slot, note), setattr tự động cập nhật đúng các trường có trong update_data lên đối tượng

    if stops:
        await db.commit()

    # 5. Return updated stops ordered by day_number, order_index
    ordered_res = await db.execute(
        select(PlanStop)
        .where(PlanStop.plan_id == plan_id)
        .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
    )
    return ordered_res.scalars().all()


@router.patch("/events/{event_id}/plans/{plan_id}/status", response_model=PlanResponse)
async def update_plan_status(
    event_id: str,
    plan_id: str,
    transition: PlanStatusTransitionRequest,
    _host: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    """Transition plan stage (INITIAL -> VOTING -> FINALIZED -> ONGOING -> COMPLETED) (Host only)."""
    return await PlanService.transition_plan_status(
        db=db,
        event_id=event_id,
        plan_id=plan_id,
        transition=transition,
    )


@router.post("/events/{event_id}/plans/{plan_id}/macro-lock", response_model=MacroLockResponse)
async def macro_lock_plan(
    event_id: str,
    plan_id: str,
    background_tasks: BackgroundTasks,
    request: Optional[MacroLockRequest] = None,
    _host: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    """Lock macro roadmap (Consensus Checkpoint 1 — Host only)."""
    # 1. Verify Event exists
    event_stmt = select(Event).where(Event.id == event_id)
    event_res = await db.execute(event_stmt)
    event = event_res.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Event room not found")

    # 2. Verify Plan exists and belongs to this Event
    plan_stmt = select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
    plan_res = await db.execute(plan_stmt)
    plan = plan_res.scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found for this event")

    # 3. State machine validation: cannot lock macro if event is already finalized
    if event.final_locked:
        raise HTTPException(
            status_code=400,
            detail="Cannot lock macro roadmap because the event is already final-locked",
        )

    # 4. State mutation
    now = datetime.now(timezone.utc)
    event.macro_locked = True
    plan.status = PlanStatus.VOTING
    plan.locked_at = now

    await db.commit()
    await db.refresh(event)
    await db.refresh(plan)

    await _sync_room_plan_stage_best_effort(db, event.id, "detailed", event=event, plan=plan)

    acquired = await acquire_curate_next_stop_lock(event.id, plan.id)
    if acquired:
        try:
            await enqueue_ai_task(
                event_id=event.id,
                task_type="CURATE_NEXT_STOP",
                payload={
                    "event_id": event.id,
                    "plan_id": plan.id,
                    "user_id": _host.user_id,
                    "destination": event.destination or event.name,
                    "macro_locked": True,
                    "final_locked": False,
                },
            )
        except Exception:
            await release_curate_next_stop_lock(event.id, plan.id)
            raise

    try:
        await room_socket_manager.broadcast_event(
            room_id=event.id,
            event_type="plan:updated",
            user_id=_host.user_id,
            payload={
                "action": "macro_locked",
                "plan_id": plan.id,
                "macro_locked": True,
                "plan_stage": "detailed",
            },
        )
    except Exception:
        pass

    # 5. Extract roadmap themes
    roadmap_themes = []
    if plan.macro_roadmap:
        for idx, item in enumerate(plan.macro_roadmap, start=1):
            day_num = item.get("day") or item.get("day_number") or idx
            theme_title = item.get("theme") or item.get("theme_title") or f"Day {day_num}"
            roadmap_themes.append(RoadmapTheme(day=int(day_num), theme=str(theme_title)))

    background_tasks.add_task(
        NotificationService.dispatch_voting_opened_in_background,
        event_id=event.id,
        plan_id=plan.id,
        exclude_user_id=_host.user_id,
    )

    return MacroLockResponse(
        event_id=event.id,
        macro_locked=event.macro_locked,
        locked_at=plan.locked_at or now,
        roadmap_themes=roadmap_themes,
    )


@router.post(
    "/events/{event_id}/plans/{plan_id}/curate-next-stop",
    response_model=CurateNextStopResponse,
)
async def curate_next_stop(
    event_id: str,
    plan_id: str,
    request: Optional[CurateNextStopRequest] = None,
    member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    """Manually advance or retry single-stop Phase 2 curation without wiping confirmed stops (Issues 55, 56)."""
    event_res = await db.execute(select(Event).where(Event.id == event_id))
    event = event_res.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Event room not found")

    plan_res = await db.execute(
        select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
    )
    plan = plan_res.scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found for this event")

    if not event.macro_locked:
        raise HTTPException(
            status_code=400,
            detail="Cannot curate next stop before the macro roadmap is locked by the Host",
        )
    if event.final_locked or plan.status in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
        raise HTTPException(
            status_code=400,
            detail="Cannot curate next stop because the itinerary is already final-locked",
        )

    task_payload: Dict[str, Any] = {
        "event_id": event.id,
        "plan_id": plan.id,
        "user_id": member.user_id,
        "destination": event.destination or event.name,
        "macro_locked": True,
        "final_locked": False,
    }
    if request is not None:
        if request.target_day is not None:
            task_payload["target_day"] = request.target_day
        if request.note and request.note.strip():
            task_payload["content"] = request.note.strip()

    # Issue 60: Deduplicate concurrent CURATE_NEXT_STOP requests via short-TTL Redis lock
    acquired = await acquire_curate_next_stop_lock(event.id, plan.id)
    if not acquired:
        return CurateNextStopResponse(
            event_id=event.id,
            plan_id=plan.id,
            status="ALREADY_IN_PROGRESS",
            message="@TripMate AI is already curating the next stop for this plan.",
            created_at=datetime.now(timezone.utc),
        )

    try:
        await enqueue_ai_task(
            event_id=event.id,
            task_type="CURATE_NEXT_STOP",
            payload=task_payload,
        )
    except Exception:
        await release_curate_next_stop_lock(event.id, plan.id)
        raise
    try:
        await room_socket_manager.broadcast_event(
            room_id=event.id,
            event_type="plan:updated",
            user_id="ai_agent",
            payload={
                "action": "curating_next_stop",
                "plan_id": plan.id,
                "target_day": request.target_day if request else None,
            },
        )
    except Exception:
        pass

    return CurateNextStopResponse(
        event_id=event.id,
        plan_id=plan.id,
        status="QUEUED",
        message="Queued progressive next-stop curation for @TripMate.",
        created_at=datetime.now(timezone.utc),
    )


def _build_final_lock_announcement(
    *,
    plan_title: Optional[str],
    version_number: int,
    group_size: Optional[int],
) -> str:
    """Build a concise solo/group-aware Vietnamese `@TripMate` confirmation upon Final Lock (Issue 96)."""
    clean_title = (plan_title or "").strip()
    title_label = f" **{clean_title}**" if clean_title else ""
    is_solo = group_size == 1
    subject = "Bạn" if is_solo else "Cả nhóm"
    return (
        f"Đã khóa lịch trình chính thức (Bản {version_number}){title_label}! "
        f"{subject} đã có thể bấm **Xuất PDF** hoặc **Lưu lịch (.ics)** ngay trên bảng lịch trình để mang theo khi đi. "
        "Nếu trong chuyến đi có phát sinh thay đổi (trời mưa, quán đóng cửa hoặc muốn đổi chỗ), "
        "chỉ cần mở **Rổ dự phòng** trên điểm dừng hoặc nhắn **@TripMate** trong chat — "
        "hệ thống sẽ giữ nguyên bản đã chốt và tự động tạo **Bản 3** để cập nhật linh hoạt nhé!"
    )


@router.post("/events/{event_id}/plans/{plan_id}/final-lock", response_model=PlanResponse)
async def final_lock_plan(
    event_id: str,
    plan_id: str,
    background_tasks: BackgroundTasks,
    request: Optional[FinalLockRequest] = None,
    host: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    """Freeze voting plan and auto-clone finalized Plan v2 snapshot (Consensus Checkpoint 2) (TASK-306)."""
    finalized_plan = await PlanService.final_lock_and_clone_snapshot(
        db=db,
        event_id=event_id,
        plan_id=plan_id,
        host_user_id=host.user_id,
    )
    await _sync_room_plan_stage_best_effort(db, event_id, "finalized")

    # Issue 96: Persist & broadcast a solo/group-aware @TripMate Final Lock announcement
    announcement_msg_id: Optional[str] = None
    announcement_text: Optional[str] = None
    announcement_created_at: Optional[datetime] = None
    try:
        ev_res = await db.execute(select(Event).where(Event.id == event_id))
        ev_row = ev_res.scalar_one_or_none()
        mem_count_res = await db.execute(
            select(func.count(EventMember.id)).where(EventMember.event_id == event_id)
        )
        raw_mem_count = mem_count_res.scalar_one_or_none()
        member_count = int(raw_mem_count) if isinstance(raw_mem_count, int) and raw_mem_count > 0 else None
        ev_group_size = (
            int(ev_row.group_size)
            if isinstance(ev_row, Event) and isinstance(ev_row.group_size, int) and ev_row.group_size > 0
            else None
        )
        effective_group_size = member_count or ev_group_size
        announcement_text = _build_final_lock_announcement(
            plan_title=getattr(finalized_plan, "title", None),
            version_number=int(getattr(finalized_plan, "version_number", 2) or 2),
            group_size=effective_group_size,
        )
        announcement_created_at = datetime.now(timezone.utc)
        ai_msg = ChatMessage(
            id=str(uuid.uuid4()),
            event_id=event_id,
            user_id=None,
            role=ChatRole.AI,
            message_type=ChatMessageType.TEXT,
            content=announcement_text,
            metadata_={
                "action": "final_locked",
                "plan_id": finalized_plan.id,
                "version_number": int(getattr(finalized_plan, "version_number", 2) or 2),
            },
            created_at=announcement_created_at,
        )
        db.add(ai_msg)
        await db.commit()
        announcement_msg_id = ai_msg.id
    except Exception:
        try:
            await db.rollback()
        except Exception:
            pass
        if announcement_text is None:
            announcement_text = _build_final_lock_announcement(
                plan_title=getattr(finalized_plan, "title", None),
                version_number=int(getattr(finalized_plan, "version_number", 2) or 2),
                group_size=None,
            )
            announcement_created_at = datetime.now(timezone.utc)

    await enqueue_ai_task(
        event_id=event_id,
        task_type="SYNC_LOCKS",
        payload={
            "event_id": event_id,
            "plan_id": finalized_plan.id,
            "user_id": host.user_id,
            "macro_locked": True,
            "final_locked": True,
        },
    )
    try:
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="plan:updated",
            user_id=host.user_id,
            payload={
                "action": "final_locked",
                "plan_id": finalized_plan.id,
                "final_locked": True,
                "plan_stage": "finalized",
            },
        )
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="room:state_updated",
            user_id=host.user_id,
            payload={
                "event_id": event_id,
                "plan_stage": "finalized",
            },
        )
        if announcement_text:
            await room_socket_manager.broadcast_event(
                room_id=event_id,
                event_type="chat:message",
                user_id="ai_agent",
                payload={
                    "id": announcement_msg_id or str(uuid.uuid4()),
                    "role": ChatRole.AI.value,
                    "content": announcement_text,
                    "created_at": (announcement_created_at or datetime.now(timezone.utc)).isoformat(),
                    "metadata": {
                        "action": "final_locked",
                        "plan_id": finalized_plan.id,
                        "version_number": int(getattr(finalized_plan, "version_number", 2) or 2),
                    },
                },
            )
    except Exception:
        pass
    background_tasks.add_task(
        NotificationService.dispatch_plan_finalized_in_background,
        event_id=event_id,
        plan_id=finalized_plan.id,
    )
    return finalized_plan


@router.post(
    "/events/{event_id}/plans/{plan_id}/stops/{stop_id}/swap", response_model=StopSwapResponse
)
async def swap_plan_stop(
    event_id: str,
    plan_id: str,
    stop_id: str,
    request: StopSwapRequest,
    _member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    """Non-destructively swap a stop with backup POI, marking old stop REJECTED_IN_VOTE (TASK-305)."""
    # 1. Verify Event & Plan exist (IDOR protection)
    event_res = await db.execute(select(Event).where(Event.id == event_id))
    event = event_res.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Event room not found")

    plan_res = await db.execute(
        select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
    )
    plan = plan_res.scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found for this event")

    if event.final_locked or plan.status in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
        raise HTTPException(
            status_code=400,
            detail="Cannot swap stop: plan is already finalized or event is final-locked",
        )

    # 2. Verify PlanStop exists in this plan
    stop_res = await db.execute(
        select(PlanStop).where(PlanStop.id == stop_id, PlanStop.plan_id == plan_id)
    )
    old_stop = stop_res.scalar_one_or_none()
    if not old_stop:
        raise HTTPException(status_code=404, detail="PlanStop not found in this plan")

    # 3. Pick backup option (by target_backup_place_ref_id or cycle_next)
    backups = old_stop.backup_options or []
    if not backups:
        raise HTTPException(
            status_code=400, detail="No backup options available for this stop"
        )

    if request.target_backup_place_ref_id:
        chosen_backup = next(
            (b for b in backups if b.get("place_ref_id") == request.target_backup_place_ref_id),
            None,
        )
        if not chosen_backup:
            raise HTTPException(
                status_code=404, detail="Target backup option not found for this stop"
            )
    else:
        chosen_backup = backups[0]

    remaining_backups = [b for b in backups if b is not chosen_backup]

    # 4. Non-destructive clone: create new stop and mark old stop REJECTED_IN_VOTE
    now = datetime.now(timezone.utc)
    new_stop_id = str(uuid.uuid4())
    new_category = chosen_backup.get("category") or old_stop.category or StopCategory.OTHER

    # Resolve real coordinates/address from backup option or matching candidate_options
    resolved_address = chosen_backup.get("address")
    resolved_lat = chosen_backup.get("lat")
    resolved_lng = chosen_backup.get("lng")
    chosen_ref = chosen_backup.get("place_ref_id")
    chosen_name = str(chosen_backup.get("place_name") or "").strip().lower()
    if resolved_lat is None or resolved_lng is None or not resolved_address:
        for cand in (old_stop.candidate_options or []):
            if not isinstance(cand, dict):
                continue
            cand_ref = cand.get("place_ref_id")
            cand_name = str(cand.get("place_name") or "").strip().lower()
            if (chosen_ref and cand_ref == chosen_ref) or (chosen_name and cand_name == chosen_name):
                if resolved_address is None and cand.get("address"):
                    resolved_address = cand.get("address")
                if resolved_lat is None and cand.get("lat") is not None:
                    resolved_lat = cand.get("lat")
                if resolved_lng is None and cand.get("lng") is not None:
                    resolved_lng = cand.get("lng")
                break
    same_venue = chosen_name == str(old_stop.place_name or "").strip().lower()
    if not resolved_address and same_venue:
        resolved_address = old_stop.address
    if resolved_lat is None:
        resolved_lat = old_stop.lat
    if resolved_lng is None:
        resolved_lng = old_stop.lng

    new_stop = PlanStop(
        id=new_stop_id,
        plan_id=plan_id,
        day_number=old_stop.day_number,
        stop_date=old_stop.stop_date,
        time_slot=old_stop.time_slot,
        order_index=old_stop.order_index,
        place_name=chosen_backup.get("place_name", old_stop.place_name),
        place_ref_id=chosen_backup.get("place_ref_id"),
        address=resolved_address,
        category=new_category,
        start_time=old_stop.start_time,
        end_time=old_stop.end_time,
        duration_minutes=old_stop.duration_minutes,
        estimated_cost=chosen_backup.get("estimated_cost", old_stop.estimated_cost),
        lat=resolved_lat,
        lng=resolved_lng,
        transport_mode=old_stop.transport_mode,
        transit_duration_minutes=old_stop.transit_duration_minutes,
        transit_distance_km=old_stop.transit_distance_km,
        transit_cost=old_stop.transit_cost,
        note=chosen_backup.get("note") or old_stop.note,
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        is_initial_stop=False,
        is_finalized_stop=False,
        backup_options=remaining_backups,
        change_reason=request.change_reason,
    )
    # Issue 52: INSERT new_stop and flush FIRST before updating self-referential FK replaced_by_stop_id
    db.add(new_stop)
    await db.flush()

    old_stop.stop_status = StopStatus.REJECTED_IN_VOTE
    old_stop.replaced_by_stop_id = new_stop_id
    old_stop.change_reason = request.change_reason
    await db.commit()

    try:
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="plan:updated",
            user_id=_member.user_id,
            payload={
                "action": "stop_swapped",
                "plan_id": plan_id,
                "previous_stop_id": old_stop.id,
                "new_stop_id": new_stop_id,
            },
        )
    except Exception:
        pass

    return StopSwapResponse(
        previous_stop_id=old_stop.id,
        new_stop_id=new_stop_id,
        new_place_name=new_stop.place_name,
        selected_option_index=chosen_backup.get("option_index", 2),
        category=new_category,
        lat=float(new_stop.lat or 0.0),
        lng=float(new_stop.lng or 0.0),
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        replaced_by_stop_id=new_stop_id,
        updated_at=now,
    )


@router.post(
    "/events/{event_id}/plans/{plan_id}/stops/{stop_id}/backup-options/fetch-more",
    response_model=FetchMoreBackupsResponse,
)
async def fetch_more_backup_options(
    event_id: str,
    plan_id: str,
    stop_id: str,
    request: FetchMoreBackupsRequest,
    _member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
    places_svc: GooglePlacesService = Depends(get_places_service),
):
    """Fetch additional backup POI options within <=2.5 km or ask for clarification."""
    event_res = await db.execute(select(Event).where(Event.id == event_id))
    event = event_res.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Event room not found")

    plan_res = await db.execute(
        select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
    )
    plan = plan_res.scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found for this event")

    stop_res = await db.execute(
        select(PlanStop).where(PlanStop.id == stop_id, PlanStop.plan_id == plan_id)
    )
    stop = stop_res.scalar_one_or_none()
    if not stop:
        raise HTTPException(status_code=404, detail="PlanStop not found in this plan")

    if (
        not (request.clarification_notes and request.clarification_notes.strip())
        and not (request.dietary_filter and request.dietary_filter.strip())
        and len(request.exclude_place_ref_ids) >= 3
    ):
        return FetchMoreBackupsResponse(
            stop_id=stop_id,
            backup_options=[],
            needs_clarification=True,
            clarification_question=(
                "Mình thấy nhóm chưa ưng ý các phương án trước đó. "
                "Các bạn muốn ưu tiên phong cách, khẩu vị hay tầm giá nào hơn "
                "để @TripMate tìm chính xác nhất nhé?"
            ),
        )

    existing_backups = list(stop.backup_options or [])
    excluded_ids = set(request.exclude_place_ref_ids)
    if stop.place_ref_id:
        excluded_ids.add(stop.place_ref_id)
    max_existing_index = 1
    for item in existing_backups:
        if isinstance(item, dict):
            if item.get("place_ref_id"):
                excluded_ids.add(str(item["place_ref_id"]))
            idx_val = item.get("option_index")
            if isinstance(idx_val, int):
                max_existing_index = max(max_existing_index, idx_val)

    keyword_parts = [event.destination or stop.address or stop.place_name]
    if request.clarification_notes:
        keyword_parts.append(request.clarification_notes.strip())
    if request.dietary_filter:
        keyword_parts.append(request.dietary_filter.strip())
    keyword = " ".join(p for p in keyword_parts if p).strip()
    category_str = (
        stop.category.value.lower()
        if isinstance(stop.category, StopCategory)
        else None
    )

    try:
        search_res = await places_svc.search_places(
            keyword=keyword,
            category=category_str,
            lat=float(stop.lat) if stop.lat is not None else None,
            lng=float(stop.lng) if stop.lng is not None else None,
            radius=int(DEFAULT_MAX_RADIUS_KM * 1000),
            open_now=(getattr(plan, "status", None) == PlanStatus.ONGOING),
        )
        raw_pois = list(search_res.results)
    except Exception:
        raw_pois = []

    ranked: list[tuple[float, BackupOption]] = []
    next_index = max_existing_index + 1
    base_lat = float(stop.lat) if stop.lat is not None else None
    base_lng = float(stop.lng) if stop.lng is not None else None
    fallback_cost = float(stop.estimated_cost or 0)

    for poi in raw_pois:
        if poi.place_id in excluded_ids:
            continue
        if base_lat is not None and base_lng is not None:
            if poi.lat is None or poi.lng is None:
                continue
            dist_km = haversine_km(base_lat, base_lng, poi.lat, poi.lng)
            if dist_km > DEFAULT_MAX_RADIUS_KM:
                continue
        else:
            dist_km = 0.0

        est_cost = fallback_cost
        if stop.category == StopCategory.HOTEL:
            est_cost = float(estimate_lodging_nightly_vnd(poi.price_level))
        elif stop.category == StopCategory.ATTRACTION:
            est_cost = float(estimate_tour_ticket_vnd(poi.price_level))
        elif poi.price_level is not None and est_cost == 0.0:
            est_cost = float({0: 0, 1: 55000, 2: 170000, 3: 430000, 4: 800000}.get(poi.price_level, 170000))

        ranked.append(
            (
                round(dist_km, 2),
                BackupOption(
                    option_index=next_index,
                    place_name=poi.name,
                    place_ref_id=poi.place_id,
                    category=stop.category or StopCategory.OTHER,
                    estimated_cost=est_cost,
                    distance_km=round(dist_km, 2),
                    address=poi.address,
                    lat=poi.lat,
                    lng=poi.lng,
                ),
            )
        )
        excluded_ids.add(poi.place_id)

    ranked.sort(key=lambda item: item[0])
    new_backups: List[BackupOption] = []
    for idx, (_dist, opt) in enumerate(ranked[:3], start=next_index):
        new_backups.append(opt.model_copy(update={"option_index": idx}))

    if new_backups:
        stop.backup_options = existing_backups + [b.model_dump(mode="json") for b in new_backups]
        await db.commit()

    return FetchMoreBackupsResponse(
        stop_id=stop_id,
        backup_options=new_backups,
        needs_clarification=False,
    )


@router.post(
    "/events/{event_id}/plans/{plan_id}/stops/{stop_id}/adapt",
    response_model=StopAdaptationResponse,
)
async def adapt_plan_stop(
    event_id: str,
    plan_id: str,
    stop_id: str,
    request: StopAdaptationRequest,
    member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
    places_svc: GooglePlacesService = Depends(get_places_service),
):
    """Non-destructively adapt a stop on-the-go (rainy day), auto-cloning v2 -> v3 ONGOING (TASK-307)."""
    result = await PlanService.adapt_stop_on_trip(
        db=db,
        event_id=event_id,
        plan_id=plan_id,
        stop_id=stop_id,
        request=request,
        actor_user_id=member.user_id,
        places_svc=places_svc,
    )
    try:
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="plan:updated",
            user_id=member.user_id,
            payload={
                "action": "stop_adapted",
                "plan_id": result.cloned_plan_id or plan_id,
                "previous_stop_id": result.previous_stop_id,
                "new_stop_id": result.new_stop_id,
            },
        )
    except Exception:
        pass
    return result


@router.get(
    "/events/{event_id}/plans/{plan_id}/stops/{stop_id}/dishes",
    response_model=StopDishesResponse,
)
async def get_stop_dish_recommendations(
    event_id: str,
    plan_id: str,
    stop_id: str,
    _member: EventMember = Depends(get_event_membership),
    db: AsyncSession = Depends(get_db),
):
    """Get in-venue dish recommendations tailored to room member dietary_notes."""
    await _get_plan_in_event(db, event_id, plan_id)
    stop_res = await db.execute(
        select(PlanStop).where(PlanStop.id == stop_id, PlanStop.plan_id == plan_id)
    )
    stop = stop_res.scalar_one_or_none()
    if not stop:
        raise HTTPException(status_code=404, detail="PlanStop not found in this plan")

    notes_res = await db.execute(
        select(EventMember.dietary_notes).where(
            EventMember.event_id == event_id,
            EventMember.dietary_notes.is_not(None),
        )
    )
    dietary_notes: List[str] = []
    seen_notes: set[str] = set()
    for raw_note in notes_res.scalars().all():
        if not raw_note:
            continue
        for part in re.split(r"[,;]+", str(raw_note)):
            cleaned = part.strip()
            if cleaned and cleaned.lower() not in seen_notes:
                seen_notes.add(cleaned.lower())
                dietary_notes.append(cleaned)

    return PlanService.evaluate_stop_dishes(stop=stop, dietary_notes=dietary_notes)


@router.get("/events/{event_id}/plans/{plan_id}/history", response_model=PlanStageHistoryResponse)
async def get_plan_stage_history(
    event_id: str,
    plan_id: str,
    _member: EventMember = Depends(get_event_membership),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve 4-stage non-destructive history: Initial vs Finalized vs Ongoing vs Rejected (TASK-415)."""
    return await PlanHistoryService.get_plan_stage_history(
        db=db, event_id=event_id, plan_id=plan_id
    )

async def _get_plan_in_event(db: AsyncSession, event_id: str, plan_id: str) -> Plan:
    """Kiểm tra Event và Plan thuộc Event tồn tại (chống IDOR)."""
    ev_res = await db.execute(select(Event.id).where(Event.id == event_id))
    if not ev_res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Event room not found")
    plan_res = await db.execute(
        select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
    )
    plan = plan_res.scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found for this event")
    return plan


@router.post(
    "/events/{event_id}/plans/{plan_id}/macro-options/suggest",
    response_model=FeedbackSuggestResponse,
)
async def suggest_macro_option(
    event_id: str,
    plan_id: str,
    payload: MacroOptionSuggestRequest,
    _member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    """Góp ý hướng đi vĩ mô khác để @TripMate bổ sung phương án mới (TASK-319, Issue 45)."""
    plan = await _get_plan_in_event(db, event_id, plan_id)
    try:
        clean_feedback = sanitize_ai_prompt(payload.feedback)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    plan.change_summary = clean_feedback[:500]
    await db.commit()
    await enqueue_ai_task(
        event_id=event_id,
        task_type="MACRO_PLAN",
        payload={
            "event_id": event_id,
            "plan_id": plan.id,
            "user_id": _member.user_id,
            "content": (
                f"Người dùng góp ý thêm một hướng đi tổng thể mới (KHÔNG ghi đè hướng A hiện có, "
                f"hãy dùng công cụ `upsert_macro_proposal` để thêm phương án B/C mới cho nhóm bình chọn): "
                f"{clean_feedback}"
            ),
            "preferred_theme": payload.preferred_theme,
            "feedback_type": "MACRO_OPTION",
        },
    )
    try:
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="plan:updated",
            user_id=_member.user_id,
            payload={
                "action": "macro_option_suggested",
                "plan_id": plan.id,
            },
        )
    except Exception:
        pass
    return FeedbackSuggestResponse(
        event_id=event_id,
        plan_id=plan.id,
        target_type="MACRO_OPTION",
        message="Macro option feedback recorded for @TripMate.",
        created_at=datetime.now(timezone.utc),
    )


@router.post(
    "/events/{event_id}/plans/{plan_id}/day-themes/suggest",
    response_model=FeedbackSuggestResponse,
)
async def suggest_day_theme(
    event_id: str,
    plan_id: str,
    payload: DayThemeSuggestRequest,
    _member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    """Gửi góp ý chủ đề Ngày X cho @TripMate AI tạo phương án bình chọn sạch qua `upsert_day_theme_option` (Issue 68)."""
    plan = await _get_plan_in_event(db, event_id, plan_id)
    day_num = int(payload.day_number)
    feedback_raw = (
        payload.note.strip()
        if payload.note and payload.note.strip()
        else payload.suggested_theme.strip()
    )
    try:
        feedback_text = sanitize_ai_prompt(feedback_raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    clean_theme = payload.suggested_theme.strip()[:255]

    plan.change_summary = feedback_text
    await db.commit()

    await enqueue_ai_task(
        event_id=event_id,
        task_type="AGENT_QA",
        payload={
            "event_id": event_id,
            "plan_id": plan.id,
            "user_id": _member.user_id,
            "content": (
                f"Thành viên vừa gửi góp ý cho 'Phần 2 · Chủ đề từng ngày' — Ngày {day_num}: "
                f"\"{feedback_text}\". "
                f"Hãy dùng công cụ `upsert_day_theme_option` (KHÔNG truyền `replace_option_id`, "
                f"đặt tiêu đề ngắn gọn, khác biệt với các phương án đã có của Ngày {day_num} và mô tả "
                f"trọng tâm rõ ràng bằng tiếng Việt) để thêm một lựa chọn chủ đề mới cho Ngày {day_num}, "
                f"rồi xác nhận ngắn gọn trong chat."
            ),
            "day_number": day_num,
            "suggested_theme": clean_theme,
            "feedback_type": "DAY_THEME",
        },
    )
    try:
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="plan:updated",
            user_id=_member.user_id,
            payload={
                "action": "day_theme_suggested",
                "plan_id": plan.id,
                "day_number": day_num,
            },
        )
    except Exception:
        pass
    return FeedbackSuggestResponse(
        event_id=event_id,
        plan_id=plan.id,
        target_type="DAY_THEME",
        status="QUEUED_FOR_TRIPMATE",
        message=f"Đã gửi góp ý chủ đề Ngày {day_num} tới @TripMate AI.",
        created_at=datetime.now(timezone.utc),
    )


@router.post(
    "/events/{event_id}/plans/{plan_id}/stops/{stop_id}/reopen",
    response_model=StopVoteResponse,
)
async def reopen_plan_stop(
    event_id: str,
    plan_id: str,
    stop_id: str,
    host: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    """Host reopens a confirmed stop (`SELECTED_AFTER_VOTE -> VOTING_OPEN`) prior to final lock (Issue 65)."""
    ev_res = await db.execute(select(Event).where(Event.id == event_id))
    event = ev_res.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Event room not found")
    if not event.macro_locked:
        raise HTTPException(
            status_code=400,
            detail="Cannot reopen stop before the macro plan is locked.",
        )
    if event.final_locked:
        raise HTTPException(
            status_code=400,
            detail="Cannot reopen stop because the itinerary is already final-locked.",
        )

    plan_res = await db.execute(
        select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
    )
    plan = plan_res.scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found for this event")
    if plan.status in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
        raise HTTPException(
            status_code=400,
            detail="Cannot reopen stop on a finalized or ongoing plan.",
        )

    stop_res = await db.execute(
        select(PlanStop).where(PlanStop.id == stop_id, PlanStop.plan_id == plan_id)
    )
    stop = stop_res.scalar_one_or_none()
    if not stop:
        raise HTTPException(status_code=404, detail="PlanStop not found in this plan")
    if stop.stop_status in (StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE):
        raise HTTPException(
            status_code=400,
            detail="Cannot reopen a skipped or rejected stop.",
        )

    # Ensure at least Candidate #1 exists so the reopened voting card renders cleanly
    options = list(stop.candidate_options or [])
    if not options and stop.place_name:
        orig_cand_id = f"orig_{str(stop.id)[:8]}"
        orig_cat = (
            stop.category.value
            if hasattr(stop.category, "value")
            else str(stop.category or StopCategory.OTHER.value)
        )
        options.append(
            {
                "candidate_id": orig_cand_id,
                "place_name": stop.place_name,
                "place_ref_id": stop.place_ref_id or orig_cand_id,
                "category": orig_cat,
                "address": stop.address,
                "lat": float(stop.lat) if stop.lat is not None else None,
                "lng": float(stop.lng) if stop.lng is not None else None,
                "estimated_cost": float(stop.estimated_cost) if stop.estimated_cost is not None else 0.0,
                "description": stop.note,
            }
        )
        stop.candidate_options = options

    if stop.stop_status == StopStatus.SELECTED_AFTER_VOTE:
        stop.stop_status = StopStatus.VOTING_OPEN
        stop.locked_at = None
        await db.commit()

    candidates_summary = await VoteService._tally_stop_votes(db, stop)
    ov_role = (
        stop.metadata_.get("overview_role")
        if isinstance(stop.metadata_, dict)
        else None
    )
    try:
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="plan:updated",
            user_id=host.user_id,
            payload={
                "action": "stop_reopened",
                "plan_id": plan_id,
                "stop_id": stop_id,
                "day_number": stop.day_number,
                "stop_status": stop.stop_status.value,
                "overview_role": ov_role,
            },
        )
    except Exception:
        pass

    return StopVoteResponse(
        stop_id=stop.id,
        selected_candidate_id=stop.selected_candidate_id,
        quorum_reached=False,
        stop_status=stop.stop_status,
        next_unlocked_stop_id=None,
        candidates=candidates_summary,
    )


@router.delete(
    "/events/{event_id}/plans/{plan_id}/stops/{stop_id}",
)
async def delete_plan_stop(
    event_id: str,
    plan_id: str,
    stop_id: str,
    host: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    """Host deletes a single eligible Stage 3 stop and re-indexes that day 1..N (Issue 101)."""
    from app.ai_agents.persistence import AgentPlanPersistenceService

    try:
        res = await AgentPlanPersistenceService.remove_plan_stop_in_room(
            db,
            event_id,
            stop_id=stop_id,
            allow_confirmed=True,
            plan_id=plan_id,
        )
    except ValueError as exc:
        msg = str(exc)
        status_code = 404 if "not found" in msg.lower() or "could not identify" in msg.lower() else 400
        raise HTTPException(status_code=status_code, detail=msg) from exc

    try:
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="plan:updated",
            user_id=host.user_id,
            payload={
                "action": "stop_removed",
                "plan_id": res["plan_id"],
                "stop_id": res["removed_stop_id"],
                "day_number": res["day_number"],
            },
        )
    except Exception:
        pass

    return {
        "status": "deleted",
        **res,
    }


@router.post(
    "/events/{event_id}/plans/{plan_id}/stops/{stop_id}/candidates/suggest",
    response_model=FeedbackSuggestResponse,
)
async def suggest_stop_candidate(
    event_id: str,
    plan_id: str,
    stop_id: str,
    payload: StopCandidateSuggestRequest,
    _member: EventMember = Depends(require_member),
    db: AsyncSession = Depends(get_db),
):
    """Đề xuất thêm địa điểm ứng viên mới vào stop.candidate_options để nhóm vote UP (TASK-319, Issue 65)."""
    ev_res = await db.execute(select(Event).where(Event.id == event_id))
    event = ev_res.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Event room not found")
    plan_res = await db.execute(
        select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
    )
    plan = plan_res.scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found for this event")
    is_final_locked = bool(getattr(event, "final_locked", False))
    if is_final_locked or plan.status in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
        raise HTTPException(
            status_code=400,
            detail="Cannot suggest stop candidates on a finalized or ongoing plan.",
        )

    stop_res = await db.execute(
        select(PlanStop).where(PlanStop.id == stop_id, PlanStop.plan_id == plan_id)
    )
    stop = stop_res.scalar_one_or_none()
    if not stop:
        raise HTTPException(status_code=404, detail="PlanStop not found in this plan")

    # Issue 68: Direct persistence ONLY when an already-verified external place_ref_id is supplied.
    # For normal inline user text/feedback (no verified place_ref_id), NEVER persist raw text as a
    # synthetic `user_cand_*` candidate — route to Worker `AGENT_QA` so @TripMate runs live
    # `search_places` and adds real grounded options via `add_stop_candidate_option` / `update_open_stop`.
    raw_place_ref = (payload.place_ref_id or "").strip()
    has_verified_place_ref = bool(
        raw_place_ref
        and is_valid_place_id(raw_place_ref)
        and not raw_place_ref.lower().startswith("user_")
    )
    if not has_verified_place_ref:
        existing_cand_names = [
            str(c.get("place_name"))
            for c in (stop.candidate_options or [])
            if isinstance(c, dict) and c.get("place_name")
        ]
        start_label = (
            _to_vn_aware(stop.start_time).strftime("%H:%M")
            if isinstance(stop.start_time, datetime)
            else ""
        )
        end_label = (
            _to_vn_aware(stop.end_time).strftime("%H:%M")
            if isinstance(stop.end_time, datetime)
            else ""
        )
        time_window = (
            f"{start_label}–{end_label}"
            if start_label and end_label
            else (start_label or "chưa ấn định")
        )
        user_feedback_raw = payload.place_name.strip()
        if payload.reason and payload.reason.strip():
            user_feedback_raw = f"{user_feedback_raw} ({payload.reason.strip()})"
        try:
            user_feedback = sanitize_ai_prompt(user_feedback_raw)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if stop.category == StopCategory.TRANSPORT:
            queued_instruction = (
                f"Thành viên vừa bấm '+ Đề xuất khác' trên thẻ chuyến bay (stop_id='{stop.id}', "
                f"Ngày {stop.day_number}, khung giờ hiện tại {time_window}, lựa chọn hiện có: "
                f"{existing_cand_names or [stop.place_name]}) với yêu cầu: \"{user_feedback}\". "
                "Hãy gọi `search_flights` đúng chặng và khung giờ/hãng người dùng muốn (KHÔNG tự bịa mã chuyến bay hay giá), "
                f"sau đó gọi `update_open_stop` (truyền `stop_id='{stop.id}'`, danh sách `candidate_options` kèm đầy đủ "
                "`start_time`, `end_time`, `duration_minutes`, `estimated_cost`) hoặc `add_stop_candidate_option` để cập nhật danh sách chuyến bay thật."
            )
        elif stop.category == StopCategory.HOTEL:
            queued_instruction = (
                f"Thành viên vừa bấm '+ Đề xuất khác' trên thẻ chỗ lưu trú (stop_id='{stop.id}', "
                f"Ngày {stop.day_number}, lựa chọn hiện có: {existing_cand_names or [stop.place_name]}) "
                f"với yêu cầu: \"{user_feedback}\". "
                "Hãy gọi `search_hotels` (và `inspect_hotel` nếu cần kiểm tra phòng/giờ nhận trả phòng) để tìm 1–3 khách sạn/homestay thật phù hợp "
                f"(KHÔNG trùng phương án cũ), sau đó gọi `add_stop_candidate_option` hoặc `update_open_stop` (truyền đúng `stop_id='{stop.id}'`)."
            )
        else:
            queued_instruction = (
                f"Thành viên vừa bấm '+ Đề xuất khác' tại Điểm #{stop.order_index} Ngày {stop.day_number} "
                f"(stop_id='{stop.id}', khung giờ {time_window}, địa điểm hiện tại: '{stop.place_name}', "
                f"các phương án hiện có: {existing_cand_names or [stop.place_name]}) "
                f"với yêu cầu: \"{user_feedback}\". "
                f"Hãy gọi `search_places` để tìm 1–2 địa điểm thật phù hợp gần khu vực này "
                f"(KHÔNG trùng các phương án hiện có và KHÔNG tự bịa place_id), sau đó gọi "
                f"`add_stop_candidate_option` (truyền đúng `stop_id='{stop.id}'`) để thêm phương án "
                f"mới vào danh sách bình chọn — hoặc gọi `update_open_stop` nếu người dùng yêu cầu đổi giờ/hoạt động."
            )

        await enqueue_ai_task(
            event_id=event_id,
            task_type="AGENT_QA",
            payload={
                "event_id": event_id,
                "plan_id": plan_id,
                "stop_id": stop.id,
                "day_number": stop.day_number,
                "order_index": stop.order_index,
                "user_id": _member.user_id,
                "feedback_type": "STOP_CANDIDATE",
                "content": queued_instruction,
            },
        )
        try:
            await room_socket_manager.broadcast_event(
                room_id=event_id,
                event_type="plan:updated",
                user_id=_member.user_id,
                payload={
                    "action": "stop_candidate_feedback_queued",
                    "plan_id": plan_id,
                    "stop_id": stop_id,
                    "day_number": stop.day_number,
                },
            )
        except Exception:
            pass
        return FeedbackSuggestResponse(
            event_id=event_id,
            plan_id=plan_id,
            target_type="STOP_CANDIDATE",
            status="QUEUED_FOR_TRIPMATE",
            message="Đã gửi yêu cầu tìm địa điểm thay thế cho @TripMate AI.",
            added_candidate_id=None,
            created_at=datetime.now(timezone.utc),
        )

    cand_id = f"cand_{uuid.uuid4().hex[:8]}"
    options = list(stop.candidate_options or [])
    # Issue 36: Seed the original AI stop as Candidate #1 before adding the first user suggestion
    if not options and stop.place_name:
        orig_cand_id = f"orig_{str(stop.id)[:8]}"
        orig_cat = (
            stop.category.value
            if hasattr(stop.category, "value")
            else str(stop.category or StopCategory.OTHER.value)
        )
        options.append(
            {
                "candidate_id": orig_cand_id,
                "place_name": stop.place_name,
                "place_ref_id": stop.place_ref_id or orig_cand_id,
                "category": orig_cat,
                "address": stop.address,
                "lat": float(stop.lat) if stop.lat is not None else None,
                "lng": float(stop.lng) if stop.lng is not None else None,
                "estimated_cost": float(stop.estimated_cost) if stop.estimated_cost is not None else 0.0,
                "description": stop.note,
            }
        )
    options.append(
        {
            "candidate_id": cand_id,
            "place_name": payload.place_name,
            "place_ref_id": raw_place_ref,
            "category": payload.category.value,
            "address": payload.address,
            "description": payload.reason,
        }
    )
    stop.candidate_options = options
    # Issue 65: Auto-reopen confirmed stops prior to final_locked so group can vote & re-confirm
    reopened = False
    if not is_final_locked and stop.stop_status == StopStatus.SELECTED_AFTER_VOTE:
        stop.stop_status = StopStatus.VOTING_OPEN
        stop.locked_at = None
        reopened = True
    await db.commit()

    try:
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="plan:updated",
            user_id=_member.user_id,
            payload={
                "action": (
                    "stop_reopened_with_candidate"
                    if reopened
                    else "stop_candidate_suggested"
                ),
                "plan_id": plan_id,
                "stop_id": stop_id,
                "day_number": stop.day_number,
                "added_candidate_id": cand_id,
                "reopened": reopened,
            },
        )
    except Exception:
        pass

    return FeedbackSuggestResponse(
        event_id=event_id,
        plan_id=plan_id,
        target_type="STOP_CANDIDATE",
        status="REOPENED_AND_ADDED" if reopened else "ADDED",
        message=(
            f"Reopened stop for voting and added '{payload.place_name}' to candidate options."
            if reopened
            else f"Added '{payload.place_name}' to stop candidate options."
        ),
        added_candidate_id=cand_id,
        created_at=datetime.now(timezone.utc),
    )
