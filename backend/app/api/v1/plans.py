from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.api.v1.dependencies import require_host, require_member
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.models.enums import PlanStatus
from app.schemas.plan import (
    PlanCloneRequest,
    PlanCreate,
    PlanGenerateRequest,
    PlanResponse,
    PlanStopCreate,
    PlanStopUpdateItem,
    PlanStopResponse,
    PlanStatusTransitionRequest,
    PlanStageHistoryResponse,
    StopDishesResponse,
)
from app.schemas.consensus import (
    FetchMoreBackupsRequest,
    FetchMoreBackupsResponse,
    FinalLockRequest,
    MacroLockRequest,
    MacroLockResponse,
    RoadmapTheme,
    StopSwapRequest,
    StopSwapResponse,
    StopAdaptationRequest,
    StopAdaptationResponse,
)

router = APIRouter(tags=["plans"])


@router.get("/events/{event_id}/plans", response_model=List[PlanResponse])
async def list_plans(event_id: str):
    """List all versioned plans for an event room (501 skeleton)."""
    raise HTTPException(status_code=501, detail="Not Implemented")


@router.post("/events/{event_id}/plans", response_model=PlanResponse)
async def create_plan(event_id: str, plan: PlanCreate):
    """Create a new plan version for an event room (501 skeleton)."""
    raise HTTPException(status_code=501, detail="Not Implemented")


@router.post("/events/{event_id}/plans/generate", response_model=PlanResponse)
async def generate_plan(event_id: str, request: PlanGenerateRequest):
    """Trigger AI itinerary generation after Gateway Input Filter validation (501 skeleton)."""
    raise HTTPException(status_code=501, detail="Not Implemented")


@router.post("/events/{event_id}/plans/{plan_id}/clone-version", response_model=PlanResponse)
async def clone_plan_version(event_id: str, plan_id: str, request: PlanCloneRequest):
    """Non-destructively clone an existing plan version into a new snapshot (501 skeleton)."""
    raise HTTPException(status_code=501, detail="Not Implemented")


@router.get("/events/{event_id}/plans/{plan_id}", response_model=PlanResponse)
async def get_plan(event_id: str, plan_id: str):
    """Get plan detail with stops (501 skeleton)."""
    raise HTTPException(status_code=501, detail="Not Implemented")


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
async def update_plan_status(event_id: str, plan_id: str, transition: PlanStatusTransitionRequest):
    """Transition plan stage (INITIAL -> VOTING -> FINALIZED -> ONGOING) (501 skeleton)."""
    raise HTTPException(status_code=501, detail="Not Implemented")


@router.post("/events/{event_id}/plans/{plan_id}/macro-lock", response_model=MacroLockResponse)
async def macro_lock_plan(
    event_id: str,
    plan_id: str,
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

    # 5. Extract roadmap themes
    roadmap_themes = []
    if plan.macro_roadmap:
        for idx, item in enumerate(plan.macro_roadmap, start=1):
            day_num = item.get("day") or item.get("day_number") or idx
            theme_title = item.get("theme") or item.get("theme_title") or f"Day {day_num}"
            roadmap_themes.append(RoadmapTheme(day=int(day_num), theme=str(theme_title)))

    return MacroLockResponse(
        event_id=event.id,
        macro_locked=event.macro_locked,
        locked_at=plan.locked_at or now,
        roadmap_themes=roadmap_themes,
    )


@router.post("/events/{event_id}/plans/{plan_id}/final-lock", response_model=PlanResponse)
async def final_lock_plan(event_id: str, plan_id: str, request: FinalLockRequest):
    """Freeze voting plan and auto-clone finalized Plan v2 snapshot (Consensus Checkpoint 2) (501 skeleton)."""
    raise HTTPException(status_code=501, detail="Not Implemented")


@router.post(
    "/events/{event_id}/plans/{plan_id}/stops/{stop_id}/swap", response_model=StopSwapResponse
)
async def swap_plan_stop(event_id: str, plan_id: str, stop_id: str, request: StopSwapRequest):
    """Non-destructively swap a stop with backup POI, marking old stop REJECTED_IN_VOTE (501 skeleton)."""
    raise HTTPException(status_code=501, detail="Not Implemented")


@router.post(
    "/events/{event_id}/plans/{plan_id}/stops/{stop_id}/backup-options/fetch-more",
    response_model=FetchMoreBackupsResponse,
)
async def fetch_more_backup_options(
    event_id: str, plan_id: str, stop_id: str, request: FetchMoreBackupsRequest
):
    """Fetch additional backup POI options or request clarification in chat (501 skeleton)."""
    raise HTTPException(status_code=501, detail="Not Implemented")


@router.post(
    "/events/{event_id}/plans/{plan_id}/stops/{stop_id}/adapt",
    response_model=StopAdaptationResponse,
)
async def adapt_plan_stop(
    event_id: str, plan_id: str, stop_id: str, request: StopAdaptationRequest
):
    """Non-destructively adapt a stop on-the-go (rainy day), marking old stop SKIPPED_ON_TRIP (501 skeleton)."""
    raise HTTPException(status_code=501, detail="Not Implemented")


@router.get(
    "/events/{event_id}/plans/{plan_id}/stops/{stop_id}/dishes",
    response_model=StopDishesResponse,
)
async def get_stop_dish_recommendations(event_id: str, plan_id: str, stop_id: str):
    """Get in-venue dish recommendations tailored to group dietary preferences (501 skeleton)."""
    raise HTTPException(status_code=501, detail="Not Implemented")


@router.get("/events/{event_id}/plans/{plan_id}/history", response_model=PlanStageHistoryResponse)
async def get_plan_stage_history(event_id: str, plan_id: str):
    """Retrieve 4-stage non-destructive history: Initial vs Finalized vs Ongoing vs Rejected (501 skeleton)."""
    raise HTTPException(status_code=501, detail="Not Implemented")
