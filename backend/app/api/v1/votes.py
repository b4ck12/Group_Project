from datetime import datetime, timezone
from typing import List, Optional, Tuple
from fastapi import APIRouter, Depends, BackgroundTasks
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_event_membership, require_host, require_member
from app.core.database import get_db
from app.core.redis_events import (
    acquire_curate_next_stop_lock,
    enqueue_ai_task,
    release_curate_next_stop_lock,
)
from app.models.checkpoint import AgentCheckpoint
from app.models.enums import StopStatus
from app.models.event import Event, EventMember
from app.models.stop import PlanStop
from app.schemas.consensus import (
    AutoLockPlanStopsResponse,
    StopLockRequest,
    StopVoteRequest,
    StopVoteResponse,
)
from app.schemas.vote import PlanVoteResponse
from app.services.vote_service import VoteService
from app.services.notification_service import NotificationService
from app.services.room_socket_manager import room_socket_manager

router = APIRouter(tags=["votes"])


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


async def _maybe_enqueue_next_stop_curation(
    db: AsyncSession,
    *,
    event_id: str,
    plan_id: str,
    actor_user_id: str,
    previous_stop_id: str,
) -> bool:
    """Enqueue progressive `CURATE_NEXT_STOP` after confirming the tail stop when no pending stops remain (Issues 55, 65)."""
    try:
        ev_res = await db.execute(select(Event).where(Event.id == event_id))
        event = ev_res.scalar_one_or_none()
        if not isinstance(event, Event) or not event.macro_locked or event.final_locked:
            return False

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
            return False

        # Issue 65: Tail-only auto-curation guard — do NOT auto-enqueue CURATE_NEXT_STOP when
        # re-confirming an earlier reopened stop that already has subsequent active stops after it.
        active_stops_res = await db.execute(
            select(PlanStop).where(
                PlanStop.plan_id == plan_id,
                PlanStop.stop_status.not_in(
                    [StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE]
                ),
            )
        )
        active_stops = list(active_stops_res.scalars().all())
        if active_stops:
            latest_stop = max(active_stops, key=_active_stop_chronological_key)
            if latest_stop.id != previous_stop_id:
                return False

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
                return False

        # Issue 60: Prevent duplicate concurrent CURATE_NEXT_STOP tasks for the same plan
        acquired = await acquire_curate_next_stop_lock(event_id, plan_id)
        if not acquired:
            return False

        try:
            await enqueue_ai_task(
                event_id=event_id,
                task_type="CURATE_NEXT_STOP",
                payload={
                    "event_id": event_id,
                    "plan_id": plan_id,
                    "user_id": actor_user_id,
                    "destination": event.destination or event.name,
                    "macro_locked": True,
                    "final_locked": False,
                    "previous_locked_stop_id": previous_stop_id,
                },
            )
        except Exception:
            await release_curate_next_stop_lock(event_id, plan_id)
            raise
        await room_socket_manager.broadcast_event(
            room_id=event_id,
            event_type="plan:updated",
            user_id="ai_agent",
            payload={
                "action": "curating_next_stop",
                "plan_id": plan_id,
                "previous_stop_id": previous_stop_id,
            },
        )
        return True
    except Exception:
        return False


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
        await _maybe_enqueue_next_stop_curation(
            db,
            event_id=event_id,
            plan_id=plan_id,
            actor_user_id=member.user_id,
            previous_stop_id=stop_id,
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
    """Host locks the winning candidate for a stop and unlocks the next stop (TASK-305)."""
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
        await _maybe_enqueue_next_stop_curation(
            db,
            event_id=event_id,
            plan_id=plan_id,
            actor_user_id=_host.user_id,
            previous_stop_id=stop_id,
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
