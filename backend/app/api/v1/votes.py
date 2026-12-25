from typing import List, Optional
from fastapi import APIRouter, Depends, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_event_membership, require_host, require_member
from app.core.database import get_db
from app.models.event import EventMember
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
