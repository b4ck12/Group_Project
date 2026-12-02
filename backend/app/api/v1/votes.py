from typing import List
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_event_membership, require_member
from app.core.database import get_db
from app.models.event import EventMember
from app.schemas.consensus import StopVoteRequest, StopVoteResponse
from app.schemas.vote import PlanVoteResponse
from app.services.vote_service import VoteService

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
    """Vote for a candidate option on a stop (TASK-304)."""
    return await VoteService.cast_candidate_vote(
        db=db,
        event_id=event_id,
        plan_id=plan_id,
        stop_id=stop_id,
        user_id=member.user_id,
        vote_in=vote,
    )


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
