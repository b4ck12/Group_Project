from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.enums import PlanStatus, StopStatus
from app.models.event import Event
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.models.user import User
from app.models.vote import PlanVote
from app.schemas.plan import (
    PlanResponse,
    PlanStageHistoryResponse,
    PlanStopResponse,
    PlanVersionSummary,
)

_ONGOING_STOP_STATUSES = frozenset(
    {
        StopStatus.ONGOING_ACTIVE,
        StopStatus.ADAPTED_ON_TRIP,
        StopStatus.COMPLETED,
    }
)

_REJECTED_OR_SKIPPED_STOP_STATUSES = frozenset(
    {
        StopStatus.REJECTED_IN_VOTE,
        StopStatus.SKIPPED_ON_TRIP,
    }
)

def _resolve_created_at(plan: Plan) -> datetime:
    return plan.created_at or plan.locked_at or datetime.now(timezone.utc)

def _stop_time_sort_key(stop: PlanStop) -> tuple[int, float]:
    dt = getattr(stop, "start_time", None)
    if isinstance(dt, datetime):
        aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
        return (0, aware.timestamp())
    return (1, 0.0)


def _sort_stops(stops: Sequence[PlanStop]) -> List[PlanStop]:
    return sorted(
        stops,
        key=lambda stop: (
            stop.day_number if stop.day_number is not None else 0,
            _stop_time_sort_key(stop),
            stop.order_index if stop.order_index is not None else 0,
            stop.place_name or "",
        ),
    )


async def _load_candidate_voters_map_for_stops(
    db: AsyncSession,
    stops: Sequence[PlanStop],
) -> tuple[Dict[tuple[str, str], List[str]], Dict[tuple[int, int, str], List[str]]]:
    """Best-effort load persisted PlanVote voters grouped by (stop_id, candidate_id) and (day, order, candidate_id)."""
    stops_with_candidates = [s for s in stops if getattr(s, "candidate_options", None)]
    if not stops_with_candidates:
        return {}, {}
    stop_ids = [s.id for s in stops_with_candidates]
    stop_slot_by_id: Dict[str, tuple[int, int]] = {
        s.id: (
            s.day_number if s.day_number is not None else 0,
            s.order_index if s.order_index is not None else 0,
        )
        for s in stops_with_candidates
    }
    try:
        rows = (
            await db.execute(
                select(PlanVote, User.full_name)
                .outerjoin(User, PlanVote.user_id == User.id)
                .where(PlanVote.stop_id.in_(stop_ids))
                .order_by(PlanVote.created_at.asc())
            )
        ).all()
    except Exception:
        return {}, {}
    voters_map: Dict[tuple[str, str], List[str]] = {}
    slot_voters_map: Dict[tuple[int, int, str], List[str]] = {}
    for vote_row, full_name in rows:
        label = full_name or vote_row.user_id
        bucket = voters_map.setdefault((vote_row.stop_id, vote_row.candidate_id), [])
        if label not in bucket:
            bucket.append(label)
        slot = stop_slot_by_id.get(vote_row.stop_id)
        if slot is not None:
            slot_bucket = slot_voters_map.setdefault((slot[0], slot[1], vote_row.candidate_id), [])
            if label not in slot_bucket:
                slot_bucket.append(label)
    return voters_map, slot_voters_map


async def _load_candidate_voters_map(
    db: AsyncSession,
    plans: Sequence[Plan],
) -> Dict[tuple[str, str], List[str]]:
    """Best-effort load persisted PlanVote voters grouped by (stop_id, candidate_id) (Issue 37)."""
    all_stops: List[PlanStop] = []
    for plan in plans:
        all_stops.extend(getattr(plan, "stops", None) or [])
    voters_map, _ = await _load_candidate_voters_map_for_stops(db, all_stops)
    return voters_map


def _enrich_stop_dto_with_votes(
    stop: PlanStop,
    voters_map: Optional[Dict[tuple[str, str], List[str]]] = None,
    slot_voters_map: Optional[Dict[tuple[int, int, str], List[str]]] = None,
) -> PlanStopResponse:
    stop_dto = PlanStopResponse.model_validate(stop)
    if (voters_map or slot_voters_map) and stop_dto.candidate_options:
        day_num = stop.day_number if stop.day_number is not None else 0
        order_idx = stop.order_index if stop.order_index is not None else 0
        enriched_opts = []
        for opt in stop_dto.candidate_options:
            persisted_voters = (
                voters_map.get((stop.id, opt.candidate_id)) if voters_map else None
            )
            if persisted_voters is None and not opt.votes and slot_voters_map:
                persisted_voters = slot_voters_map.get((day_num, order_idx, opt.candidate_id))
            if persisted_voters is not None:
                enriched_opts.append(opt.model_copy(update={"votes": persisted_voters}))
            else:
                enriched_opts.append(opt)
        stop_dto = stop_dto.model_copy(update={"candidate_options": enriched_opts})
    return stop_dto


def _build_plan_response(
    plan: Plan,
    voters_map: Optional[Dict[tuple[str, str], List[str]]] = None,
) -> PlanResponse:
    raw_stops = getattr(plan, "stops", None) or []
    sorted_stops: List[PlanStopResponse] = [
        _enrich_stop_dto_with_votes(stop, voters_map=voters_map)
        for stop in _sort_stops(raw_stops)
    ]
    return PlanResponse(
        id=plan.id,
        event_id=plan.event_id,
        title=plan.title,
        version_number=plan.version_number if plan.version_number is not None else 1,
        parent_plan_id=plan.parent_plan_id,
        status=plan.status or PlanStatus.INITIAL,
        is_ai_generated=bool(plan.is_ai_generated),
        is_active=True if plan.is_active is None else bool(plan.is_active),
        total_budget=plan.total_budget,
        created_by_id=plan.created_by_id,
        created_at=_resolve_created_at(plan),
        locked_at=plan.locked_at,
        macro_roadmap=plan.macro_roadmap,
        change_summary=plan.change_summary,
        stops=sorted_stops,
    )

def _to_version_summary(plan: Plan) -> PlanVersionSummary:
    return PlanVersionSummary(
        id=plan.id,
        version_number=plan.version_number if plan.version_number is not None else 1,
        parent_plan_id=plan.parent_plan_id,
        status=plan.status or PlanStatus.INITIAL,
        is_active=True if plan.is_active is None else bool(plan.is_active),
        total_budget=plan.total_budget,
        change_summary=plan.change_summary,
        locked_at=plan.locked_at,
        created_at=_resolve_created_at(plan),
    )

def _resolve_lineage_plans(
    event_plans: Sequence[Plan], target_plan: Plan
) -> List[Plan]:
    plan_by_id: Dict[str, Plan] = {plan.id: plan for plan in event_plans}
    lineage: List[Plan] = []
    visited: set[str] = set()
    cursor: Optional[Plan] = target_plan

    while cursor is not None and cursor.id not in visited:
        visited.add(cursor.id)
        lineage.append(cursor)
        cursor = (
            plan_by_id.get(cursor.parent_plan_id)
            if cursor.parent_plan_id
            else None
        )

    lineage.reverse()
    return lineage

async def _ensure_event_exists(db: AsyncSession, event_id: str) -> None:
    event_res = await db.execute(select(Event.id).where(Event.id == event_id))
    if event_res.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event room not found",
        )

class PlanHistoryService:

    @classmethod
    async def list_event_plans(
        cls,
        db: AsyncSession,
        event_id: str,
    ) -> List[PlanResponse]:
        await _ensure_event_exists(db, event_id)

        plans_res = await db.execute(
            select(Plan)
            .options(selectinload(Plan.stops))
            .where(Plan.event_id == event_id)
            .order_by(Plan.version_number.asc(), Plan.created_at.asc())
        )
        plans = list(plans_res.scalars().all())
        voters_map = await _load_candidate_voters_map(db, plans)
        return [_build_plan_response(plan, voters_map=voters_map) for plan in plans]

    @classmethod
    async def get_plan_detail(
        cls,
        db: AsyncSession,
        event_id: str,
        plan_id: str,
    ) -> PlanResponse:
        await _ensure_event_exists(db, event_id)

        plan_res = await db.execute(
            select(Plan)
            .options(selectinload(Plan.stops))
            .where(Plan.id == plan_id, Plan.event_id == event_id)
        )
        plan = plan_res.scalar_one_or_none()
        if plan is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Plan not found for this event",
            )
        voters_map = await _load_candidate_voters_map(db, [plan])
        return _build_plan_response(plan, voters_map=voters_map)

    @classmethod
    async def get_plan_stage_history(
        cls,
        db: AsyncSession,
        event_id: str,
        plan_id: str,
    ) -> PlanStageHistoryResponse:

        await _ensure_event_exists(db, event_id)

        plans_res = await db.execute(
            select(Plan)
            .where(Plan.event_id == event_id)
            .order_by(Plan.version_number.asc(), Plan.created_at.asc())
        )
        event_plans = list(plans_res.scalars().all())

        target_plan = next((p for p in event_plans if p.id == plan_id), None)
        if target_plan is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Plan not found for this event",
            )

        version_chain = [_to_version_summary(plan) for plan in event_plans]
        lineage_plans = _resolve_lineage_plans(event_plans, target_plan)
        lineage_plan_ids = [plan.id for plan in lineage_plans]

        stops_res = await db.execute(
            select(PlanStop)
            .where(PlanStop.plan_id.in_(lineage_plan_ids))
            .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
        )
        lineage_stops = list(stops_res.scalars().all())

        version_by_plan_id: Dict[str, int] = {
            plan.id: (plan.version_number if plan.version_number is not None else 1)
            for plan in lineage_plans
        }
        ordered_stops = sorted(
            lineage_stops,
            key=lambda stop: (
                version_by_plan_id.get(stop.plan_id, 0),
                stop.day_number if stop.day_number is not None else 0,
                stop.order_index if stop.order_index is not None else 0,
                stop.place_name or "",
            ),
        )

        voters_map, slot_voters_map = await _load_candidate_voters_map_for_stops(
            db, ordered_stops
        )

        initial_stops: List[PlanStopResponse] = []
        finalized_stops: List[PlanStopResponse] = []
        ongoing_stops: List[PlanStopResponse] = []
        rejected_or_skipped_stops: List[PlanStopResponse] = []

        for stop in ordered_stops:
            stop_dto = _enrich_stop_dto_with_votes(
                stop,
                voters_map=voters_map,
                slot_voters_map=slot_voters_map,
            )
            if stop.is_initial_stop:
                initial_stops.append(stop_dto)
            if stop.is_finalized_stop or stop.stop_status == StopStatus.FINALIZED_LOCKED:
                finalized_stops.append(stop_dto)
            if stop.stop_status in _ONGOING_STOP_STATUSES:
                ongoing_stops.append(stop_dto)
            if stop.stop_status in _REJECTED_OR_SKIPPED_STOP_STATUSES:
                rejected_or_skipped_stops.append(stop_dto)

        return PlanStageHistoryResponse(
            plan_id=target_plan.id,
            event_id=target_plan.event_id,
            version_number=(
                target_plan.version_number
                if target_plan.version_number is not None
                else 1
            ),
            current_status=target_plan.status or PlanStatus.INITIAL,
            version_chain=version_chain,
            initial_stops=initial_stops,
            finalized_stops=finalized_stops,
            ongoing_stops=ongoing_stops,
            rejected_or_skipped_stops=rejected_or_skipped_stops,
        )
