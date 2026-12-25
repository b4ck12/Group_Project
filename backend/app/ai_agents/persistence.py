"""Persistence bridge mapping validated AI agent outputs into core SQLAlchemy tables."""

from __future__ import annotations

from datetime import datetime, time, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_agents.schemas import SingleStopAdaptationOutput
from app.ai_agents.state import AgentState
from app.models.chat_message import ChatMessage
from app.models.enums import ChatMessageType, ChatRole, PlanStatus, StopStatus, TimeSlot
from app.models.event import Event
from app.models.plan import Plan
from app.models.room_state import RoomLiveState
from app.models.stop import PlanStop
from app.schemas.consensus import StopAdaptationResponse
from app.services.plan_service import PlanService

_INACTIVE_STOP_STATUSES = (StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE)
_TIME_SLOT_RANK = {
    TimeSlot.MORNING: 0,
    TimeSlot.AFTERNOON: 1,
    TimeSlot.EVENING: 2,
}


def _chronological_stop_key(stop: Any) -> Tuple[int, Tuple[int, float], int, int]:
    start_dt = getattr(stop, "start_time", None)
    if isinstance(start_dt, datetime):
        aware = start_dt if start_dt.tzinfo is not None else start_dt.replace(tzinfo=timezone.utc)
        time_key = (0, aware.timestamp())
    else:
        time_key = (1, 0.0)
    slot = getattr(stop, "time_slot", None)
    return (
        int(getattr(stop, "day_number", 1) or 1),
        time_key,
        _TIME_SLOT_RANK.get(slot, 9),
        int(getattr(stop, "order_index", 0) or 0),
    )


class AgentPlanPersistenceService:
    """Writes validated AI Agent drafts, curated stops, adaptations, and replies to `core.*`."""

    @staticmethod
    async def _resolve_or_create_plan(
        db: AsyncSession,
        event_id: str,
        state: AgentState,
        *,
        plan_id: Optional[str] = None,
    ) -> Plan:
        """Load `plan_id` or the latest active plan for `event_id`, creating v1 if missing."""
        if plan_id:
            res = await db.execute(
                select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
            )
            plan = res.scalar_one_or_none()
            if plan is not None:
                return plan

        active_res = await db.execute(
            select(Plan)
            .where(Plan.event_id == event_id, Plan.is_active.is_(True))
            .order_by(Plan.version_number.desc())
            .limit(1)
        )
        plan = active_res.scalar_one_or_none()
        if plan is not None:
            return plan

        max_res = await db.execute(
            select(func.max(Plan.version_number)).where(Plan.event_id == event_id)
        )
        next_version = int(max_res.scalar_one_or_none() or 0) + 1
        now = datetime.now(timezone.utc)
        new_plan = Plan(
            id=str(uuid.uuid4()),
            event_id=event_id,
            version_number=next_version,
            title=f"{state.destination} Itinerary" if state.destination else "AI Itinerary Draft",
            status=PlanStatus.INITIAL,
            is_ai_generated=True,
            is_active=True,
            total_budget=(
                float(state.budget_breakdown.total_budget)
                if state.budget_breakdown is not None
                else float(state.running_cost) if state.running_cost > Decimal("0") else None
            ),
            created_at=now,
        )
        db.add(new_plan)
        await db.flush()
        return new_plan

    @staticmethod
    async def sync_macro_draft_to_plan(
        db: AsyncSession,
        event_id: str,
        state: AgentState,
        *,
        plan_id: Optional[str] = None,
    ) -> Plan:
        """Persist Phase 1 `daily_themes` and budget ceiling onto `core.plans.macro_roadmap`."""
        plan = await AgentPlanPersistenceService._resolve_or_create_plan(
            db, event_id, state, plan_id=plan_id
        )
        plan.macro_roadmap = [t.model_dump(mode="json") for t in state.daily_themes]
        plan.is_ai_generated = True
        if state.budget_breakdown is not None:
            plan.total_budget = float(state.budget_breakdown.total_budget)
        elif state.running_cost > Decimal("0"):
            plan.total_budget = float(state.running_cost)
        try:
            rls_res = await db.execute(
                select(RoomLiveState).where(RoomLiveState.event_id == event_id)
            )
            rls = rls_res.scalar_one_or_none()
            if rls is not None and (not rls.plan_stage or rls.plan_stage == "empty"):
                rls.plan_stage = "proposals"
                rls.updated_at = datetime.now(timezone.utc)
        except Exception:
            pass
        await db.commit()
        return plan

    @staticmethod
    async def sync_micro_stops_to_plan(
        db: AsyncSession,
        event_id: str,
        state: AgentState,
        *,
        plan_id: Optional[str] = None,
    ) -> Tuple[Plan, int]:
        """Persist Phase 2 curated `PlaceStopDTO` entries onto `core.plan_stops` for a draft plan."""
        plan = await AgentPlanPersistenceService._resolve_or_create_plan(
            db, event_id, state, plan_id=plan_id
        )
        if plan.status in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
            raise ValueError("Cannot overwrite stops on a finalized or ongoing plan.")

        # Clear unfinalized AI draft stops before inserting the freshly curated batch.
        await db.execute(
            delete(PlanStop).where(
                PlanStop.plan_id == plan.id,
                PlanStop.stop_status == StopStatus.INITIAL_PROPOSED,
            )
        )

        target_status = (
            StopStatus.VOTING_OPEN if state.macro_locked else StopStatus.INITIAL_PROPOSED
        )
        sorted_plan_stops = sorted(state.plan_stops, key=_chronological_stop_key)
        per_day_order: Dict[int, int] = {}
        inserted_stops: List[PlanStop] = []
        for stop_dto in sorted_plan_stops:
            create_dto = stop_dto.to_plan_stop_create()
            day_num = int(create_dto.day_number or 1)
            monotonic_idx = per_day_order.get(day_num, 1)
            per_day_order[day_num] = monotonic_idx + 1
            db_stop = PlanStop(
                id=str(uuid.uuid4()),
                plan_id=plan.id,
                day_number=day_num,
                stop_date=create_dto.stop_date,
                time_slot=create_dto.time_slot,
                order_index=monotonic_idx,
                place_name=create_dto.place_name,
                place_ref_id=create_dto.place_ref_id,
                address=create_dto.address,
                lat=create_dto.lat,
                lng=create_dto.lng,
                category=create_dto.category,
                start_time=create_dto.start_time,
                end_time=create_dto.end_time,
                duration_minutes=create_dto.duration_minutes,
                estimated_cost=create_dto.estimated_cost,
                transport_mode=create_dto.transport_mode,
                transit_duration_minutes=create_dto.transit_duration_minutes,
                transit_distance_km=create_dto.transit_distance_km,
                transit_cost=create_dto.transit_cost,
                stop_status=target_status,
                is_initial_stop=True,
                is_finalized_stop=False,
                recommended_dishes=[
                    d.model_dump(mode="json") for d in stop_dto.recommended_dishes
                ],
                candidate_options=[
                    c.model_dump(mode="json") for c in stop_dto.candidate_options
                ],
                selected_candidate_id=stop_dto.selected_candidate_id,
                backup_options=[b.model_dump(mode="json") for b in stop_dto.backup_options],
                note=create_dto.note,
                metadata_=create_dto.metadata_,
            )
            db.add(db_stop)
            inserted_stops.append(db_stop)

        if state.daily_themes:
            plan.macro_roadmap = [t.model_dump(mode="json") for t in state.daily_themes]
        if state.running_cost > Decimal("0"):
            plan.total_budget = float(state.running_cost)
        plan.is_ai_generated = True
        try:
            rls_res = await db.execute(
                select(RoomLiveState).where(RoomLiveState.event_id == event_id)
            )
            rls = rls_res.scalar_one_or_none()
            if rls is not None and rls.plan_stage in (None, "", "empty", "proposals"):
                rls.plan_stage = "detailed"
                rls.updated_at = datetime.now(timezone.utc)
        except Exception:
            pass
        await db.commit()
        return plan, len(inserted_stops)

    @staticmethod
    async def sync_single_stop_adaptation_to_plan(
        db: AsyncSession,
        event_id: str,
        adaptation: SingleStopAdaptationOutput,
        *,
        plan_id: Optional[str] = None,
        actor_user_id: Optional[str] = None,
    ) -> Optional[StopAdaptationResponse]:
        """Apply an AI single-stop adaptation via `PlanService.adapt_stop_on_trip` (v2 -> v3)."""
        if plan_id:
            plan_res = await db.execute(
                select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
            )
        else:
            plan_res = await db.execute(
                select(Plan)
                .where(
                    Plan.event_id == event_id,
                    Plan.is_active.is_(True),
                    Plan.status.in_((PlanStatus.FINALIZED, PlanStatus.ONGOING)),
                )
                .order_by(Plan.version_number.desc())
                .limit(1)
            )
        plan = plan_res.scalar_one_or_none()
        if plan is None or plan.status not in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
            return None

        stop_res = await db.execute(
            select(PlanStop)
            .where(
                PlanStop.plan_id == plan.id,
                PlanStop.place_ref_id == adaptation.target_place_ref_id,
                PlanStop.stop_status.not_in(_INACTIVE_STOP_STATUSES),
            )
            .limit(1)
        )
        target_stop = stop_res.scalar_one_or_none()
        if target_stop is None:
            return None

        return await PlanService.adapt_stop_on_trip(
            db=db,
            event_id=event_id,
            plan_id=plan.id,
            stop_id=target_stop.id,
            request=adaptation.to_stop_adaptation_request(),
            actor_user_id=actor_user_id,
        )

    @staticmethod
    async def sync_confirmed_facts_to_room(
        db: AsyncSession,
        event_id: str,
        state: AgentState,
    ) -> bool:
        """Persist confirmed partial trip facts from `update_trip_facts` back to core.events & prep_state (Issue 16)."""
        event_res = await db.execute(select(Event).where(Event.id == event_id))
        event = event_res.scalar_one_or_none()
        if event is None:
            return False

        changed = False
        if state.destination and event.destination != state.destination:
            event.destination = state.destination[:255]
            changed = True
        if state.scope is not None and event.scope != state.scope:
            event.scope = state.scope
            changed = True
        if state.total_budget is not None and state.total_budget > Decimal("0"):
            if event.total_budget is None or Decimal(str(event.total_budget)) != state.total_budget:
                event.total_budget = float(state.total_budget)
                changed = True
        if state.start_date is not None:
            start_dt = datetime.combine(state.start_date, time(0, 0), tzinfo=timezone.utc)
            if event.start_date is None or event.start_date.date() != state.start_date:
                event.start_date = start_dt
                changed = True
        if state.end_date is not None:
            end_dt = datetime.combine(state.end_date, time(23, 59), tzinfo=timezone.utc)
            if event.end_date is None or event.end_date.date() != state.end_date:
                event.end_date = end_dt
                changed = True

        rls_res = await db.execute(
            select(RoomLiveState).where(RoomLiveState.event_id == event_id)
        )
        rls = rls_res.scalar_one_or_none()
        if rls is not None:
            prep = dict(rls.prep_state_json or {})
            prep_changed = False
            if state.destination and prep.get("dest") != state.destination:
                prep["dest"] = state.destination
                prep_changed = True
            if state.origin_city and prep.get("originCity") != state.origin_city:
                prep["originCity"] = state.origin_city
                prep_changed = True
            if state.transit_info is not None:
                if prep.get("transitMode") != state.transit_info.transit_mode:
                    prep["transitMode"] = state.transit_info.transit_mode
                    prep_changed = True
                if prep.get("isTransitPrebooked") != bool(state.transit_info.is_prebooked):
                    prep["isTransitPrebooked"] = bool(state.transit_info.is_prebooked)
                    prep_changed = True
            dur = (state.user_desires or {}).get("duration_days")
            if isinstance(dur, int) and dur >= 1 and not prep.get("days"):
                prep["days"] = f"{dur} ngày {max(0, dur - 1)} đêm" if dur > 1 else "1 ngày"
                prep_changed = True
            if prep_changed:
                rls.prep_state_json = prep
                rls.updated_at = datetime.now(timezone.utc)
                changed = True

        if changed:
            event.updated_at = datetime.now(timezone.utc)
            await db.commit()
        return changed

    @staticmethod
    async def persist_agent_chat_reply(
        db: AsyncSession,
        event_id: str,
        content: str,
        *,
        message_type: ChatMessageType = ChatMessageType.AGENT_QA,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ChatMessage:
        """Persist an AI assistant reply into `core.chat_messages`."""
        msg = ChatMessage(
            id=str(uuid.uuid4()),
            event_id=event_id,
            user_id=None,
            role=ChatRole.AI,
            message_type=message_type,
            content=content,
            metadata_=metadata,
            created_at=datetime.now(timezone.utc),
        )
        db.add(msg)
        await db.commit()
        return msg
