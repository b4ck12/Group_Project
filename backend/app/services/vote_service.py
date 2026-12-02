"""
Vote Service for TASK-304: Candidate Stop Voting (Multi-Choice Poll).
Owner: Ta Quang Huy (Backend Core Dev & Two-Stage Consensus Architect).
"""

import uuid
from datetime import datetime, timezone
from typing import Dict, List

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import PlanStatus
from app.models.event import Event
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.models.user import User
from app.models.vote import PlanVote
from app.schemas.consensus import (
    CandidateVoteSummary,
    StopVoteRequest,
    StopVoteResponse,
)


class VoteService:
    """Service layer for candidate stop voting and vote aggregation."""

    @staticmethod
    async def cast_candidate_vote(
        db: AsyncSession,
        event_id: str,
        plan_id: str,
        stop_id: str,
        user_id: str,
        vote_in: StopVoteRequest,
    ) -> StopVoteResponse:
        # 1. Verify Event exists
        event_res = await db.execute(select(Event).where(Event.id == event_id))
        event = event_res.scalar_one_or_none()
        if not event:
            raise HTTPException(status_code=404, detail="Event room not found")

        # 2. Verify Plan exists and belongs to Event (IDOR protection)
        plan_res = await db.execute(
            select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
        )
        plan = plan_res.scalar_one_or_none()
        if not plan:
            raise HTTPException(status_code=404, detail="Plan not found for this event")

        # 3. State guard: voting is only allowed while plan is in VOTING and not final-locked
        if event.final_locked or plan.status in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
            raise HTTPException(
                status_code=400,
                detail="Cannot vote: plan is already finalized or event is final-locked",
            )
        if plan.status != PlanStatus.VOTING:
            raise HTTPException(
                status_code=400,
                detail="Voting is only allowed when the plan is in VOTING status",
            )

        # 4. Verify PlanStop exists and belongs to Plan
        stop_res = await db.execute(
            select(PlanStop).where(PlanStop.id == stop_id, PlanStop.plan_id == plan_id)
        )
        stop = stop_res.scalar_one_or_none()
        if not stop:
            raise HTTPException(status_code=404, detail="PlanStop not found in this plan")

        # 5. Validate candidate_id exists in stop.candidate_options
        options = stop.candidate_options or []
        matched_candidate = next(
            (opt for opt in options if opt.get("candidate_id") == vote_in.candidate_id),
            None,
        )
        if not matched_candidate:
            raise HTTPException(
                status_code=400,
                detail=f"Candidate '{vote_in.candidate_id}' is not a valid option for this stop",
            )

        candidate_name = matched_candidate.get("place_name", "")

        # 6. Atomic UPSERT on unique (stop_id, user_id) to prevent race conditions
        upsert_stmt = (
            pg_insert(PlanVote)
            .values(
                id=str(uuid.uuid4()),
                stop_id=stop_id,
                user_id=user_id,
                candidate_id=vote_in.candidate_id,
                candidate_name=candidate_name,
                comment=vote_in.comment,
                created_at=datetime.now(timezone.utc),
            )
            .on_conflict_do_update(
                constraint="uq_stop_user_vote", #Nghĩa là: "Nếu PostgreSQL phát hiện cặp (stop_id, user_id) đã tồn tại trong bảng (đụng độ constraint này) thì ĐỪNG báo lỗi, hãy chuyển sang UPDATE!"
                set_={
                    "candidate_id": vote_in.candidate_id,
                    "candidate_name": candidate_name,
                    "comment": vote_in.comment,
                },
            )
        )
        await db.execute(upsert_stmt)
        await db.commit()

        # 7. Tally votes across all candidates for this stop
        votes_res = await db.execute(
            select(PlanVote, User.full_name)
            .outerjoin(User, PlanVote.user_id == User.id)
            .where(PlanVote.stop_id == stop_id)
        )
        rows = votes_res.all()

        counts_by_cand: Dict[str, List[str]] = {}
        for vote_row, full_name in rows:
            voter_label = full_name or vote_row.user_id
            counts_by_cand.setdefault(vote_row.candidate_id, []).append(voter_label)

        candidates_summary = [
            CandidateVoteSummary(
                candidate_id=opt["candidate_id"],
                place_name=opt.get("place_name", ""),
                votes_count=len(counts_by_cand.get(opt["candidate_id"], [])),
                voters=counts_by_cand.get(opt["candidate_id"], []),
            )
            for opt in options
        ]

        return StopVoteResponse(
            stop_id=stop.id,
            selected_candidate_id=stop.selected_candidate_id,
            quorum_reached=False,
            stop_status=stop.stop_status,
            next_unlocked_stop_id=None,
            candidates=candidates_summary,
        )

    @staticmethod
    async def list_plan_votes(
        db: AsyncSession,
        event_id: str,
        plan_id: str,
    ) -> List[PlanVote]:
        # Verify Event & Plan exist (IDOR protection)
        plan_res = await db.execute(
            select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
        )
        plan = plan_res.scalar_one_or_none()
        if not plan:
            raise HTTPException(status_code=404, detail="Plan not found for this event")

        votes_res = await db.execute(
            select(PlanVote)
            .join(PlanStop, PlanVote.stop_id == PlanStop.id)
            .where(PlanStop.plan_id == plan_id)
            .order_by(PlanVote.created_at.asc())
        )
        return list(votes_res.scalars().all())
