"""Real-database context loader hydrating AgentState from PostgreSQL room truth.

Loads `core.events`, `core.event_members` + `core.users`, `core.room_live_states`,
active `core.plans` / `core.plan_stops` / `core.plan_votes`, and recent
`core.chat_messages` without fabricating defaults for fields the group never set.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import logging
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_agents.state import AgentPhase, AgentState, DailyThemeDTO
from app.models.chat_message import ChatMessage
from app.models.enums import BudgetTier, EventScope
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.room_state import RoomLiveState
from app.models.stop import PlanStop
from app.models.user import User
from app.models.vote import PlanVote

logger = logging.getLogger(__name__)

# Frontend/legacy placeholder labels that must NEVER be treated as real user input.
_PLACEHOLDER_STRINGS = frozenset(
    {
        "điểm đến mới",
        "diem den moi",
        "linh hoạt",
        "linh hoat",
        "tbd",
        "unknown",
        "chưa xác định",
        "chua xac dinh",
        "chưa chọn",
        "chua chon",
        "n/a",
        "none",
    }
)


def clean_optional_text(value: Any) -> Optional[str]:
    """Return stripped text or None when blank or a known UI placeholder."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in _PLACEHOLDER_STRINGS:
        return None
    return text


def _to_date(value: Any) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None


def _to_decimal(value: Any) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    try:
        dec = Decimal(str(value))
        return dec if dec > Decimal("0") else None
    except (InvalidOperation, ValueError):
        return None


class RoomMemberContext(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    full_name: Optional[str] = None
    role: str = "MEMBER"
    dietary_notes: Optional[str] = None
    dietary_preferences: Optional[Dict[str, Any]] = None


class RoomChatHistoryItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    role: str
    author_name: Optional[str] = None
    message_type: str = "CHAT"
    content: str
    created_at: Optional[str] = None


class ActivePlanSnapshot(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    plan_id: str
    version_number: int = 1
    status: str = "INITIAL"
    title: str = ""
    total_budget: Optional[Decimal] = None
    macro_roadmap: List[Dict[str, Any]] = Field(default_factory=list)
    stops: List[Dict[str, Any]] = Field(default_factory=list)
    votes_summary: Dict[str, Dict[str, int]] = Field(default_factory=dict)


class RoomContextSnapshot(BaseModel):
    """Real PostgreSQL truth for an event room (zero fabricated defaults)."""

    model_config = ConfigDict(from_attributes=True)

    event_id: str
    event_name: Optional[str] = None
    description: Optional[str] = None
    destination: Optional[str] = None
    scope: Optional[EventScope] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    total_budget: Optional[Decimal] = None
    budget_tier: Optional[BudgetTier] = None
    macro_locked: bool = False
    final_locked: bool = False
    group_size: Optional[int] = None
    members: List[RoomMemberContext] = Field(default_factory=list)
    dietary_preferences: Dict[str, Any] = Field(default_factory=dict)
    prep_state: Dict[str, Any] = Field(default_factory=dict)
    plan_stage: Optional[str] = None
    active_plan: Optional[ActivePlanSnapshot] = None
    recent_messages: List[RoomChatHistoryItem] = Field(default_factory=list)

    def to_compact_dict(self) -> Dict[str, Any]:
        """Compact JSON-safe view suitable for LLM tool results and prompt context."""
        return self.model_dump(mode="json", exclude_none=True)


class AgentContextLoader:
    """Loads real room/member/plan/chat facts from PostgreSQL and hydrates AgentState."""

    @staticmethod
    async def load_room_context(
        db: AsyncSession,
        event_id: str,
        *,
        recent_chat_limit: int = 15,
    ) -> Optional[RoomContextSnapshot]:
        """Query PostgreSQL for the authoritative state of `event_id`."""
        event_res = await db.execute(select(Event).where(Event.id == event_id))
        event = event_res.scalar_one_or_none()
        if event is None:
            return None

        # 1. Members + User dietary profiles
        members: List[RoomMemberContext] = []
        dietary_notes_list: List[str] = []
        user_dietary_merged: Dict[str, Any] = {}
        try:
            member_rows = (
                await db.execute(
                    select(EventMember, User)
                    .outerjoin(User, EventMember.user_id == User.id)
                    .where(EventMember.event_id == event_id)
                )
            ).all()
            for row in member_rows:
                em = row[0]
                user = row[1] if len(row) > 1 else None
                u_diet = (
                    dict(user.dietary_preferences)
                    if user is not None and isinstance(user.dietary_preferences, dict)
                    else None
                )
                note = clean_optional_text(em.dietary_notes)
                if note:
                    dietary_notes_list.append(note)
                if u_diet:
                    for key, val in u_diet.items():
                        if isinstance(val, list):
                            existing = list(user_dietary_merged.get(key) or [])
                            for item in val:
                                if item not in existing:
                                    existing.append(item)
                            user_dietary_merged[key] = existing
                        elif val is not None and key not in user_dietary_merged:
                            user_dietary_merged[key] = val
                members.append(
                    RoomMemberContext(
                        user_id=em.user_id,
                        full_name=getattr(user, "full_name", None) if user is not None else None,
                        role=em.role.value if hasattr(em.role, "value") else str(em.role),
                        dietary_notes=note,
                        dietary_preferences=u_diet,
                    )
                )
        except Exception as exc:
            logger.debug("Skipping EventMember/User load for %s: %s", event_id, exc)

        if dietary_notes_list:
            user_dietary_merged["member_dietary_notes"] = dietary_notes_list

        # 2. RoomLiveState (prep form + stage)
        prep_state: Dict[str, Any] = {}
        plan_stage: Optional[str] = None
        try:
            rls_res = await db.execute(
                select(RoomLiveState).where(RoomLiveState.event_id == event_id)
            )
            rls = rls_res.scalar_one_or_none()
            if rls is not None:
                if isinstance(rls.prep_state_json, dict):
                    prep_state = {
                        k: v
                        for k, v in rls.prep_state_json.items()
                        if v is not None and clean_optional_text(v) is not None
                    }
                plan_stage = rls.plan_stage
        except Exception as exc:
            logger.debug("Skipping RoomLiveState load for %s: %s", event_id, exc)

        # 3. Active Plan + Stops + Votes
        active_plan_snapshot: Optional[ActivePlanSnapshot] = None
        try:
            plan_res = await db.execute(
                select(Plan)
                .where(Plan.event_id == event_id)
                .order_by(Plan.is_active.desc(), Plan.version_number.desc())
                .limit(1)
            )
            plan = plan_res.scalar_one_or_none()
            if plan is not None:
                stops_rows = (
                    await db.execute(
                        select(PlanStop)
                        .where(PlanStop.plan_id == plan.id)
                        .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
                    )
                ).scalars().all()
                stop_ids = [s.id for s in stops_rows]
                votes_summary: Dict[str, Dict[str, int]] = {}
                if stop_ids:
                    try:
                        vote_rows = (
                            await db.execute(
                                select(PlanVote).where(PlanVote.stop_id.in_(stop_ids))
                            )
                        ).scalars().all()
                        for v in vote_rows:
                            bucket = votes_summary.setdefault(v.stop_id, {"UP": 0, "DOWN": 0})
                            v_val = v.value.value if hasattr(v.value, "value") else str(v.value)
                            if v_val in bucket:
                                bucket[v_val] += 1
                    except Exception as exc:
                        logger.debug("Skipping PlanVote load for %s: %s", event_id, exc)

                stops_compact: List[Dict[str, Any]] = []
                for s in stops_rows:
                    stops_compact.append(
                        {
                            "id": s.id,
                            "day_number": s.day_number,
                            "order_index": s.order_index,
                            "time_slot": s.time_slot.value if s.time_slot else None,
                            "place_name": s.place_name,
                            "place_ref_id": s.place_ref_id,
                            "category": s.category.value if s.category else None,
                            "address": s.address,
                            "lat": s.lat,
                            "lng": s.lng,
                            "estimated_cost": str(s.estimated_cost)
                            if s.estimated_cost is not None
                            else None,
                            "stop_status": s.stop_status.value if s.stop_status else None,
                            "up_votes": s.up_votes,
                            "down_votes": s.down_votes,
                        }
                    )

                active_plan_snapshot = ActivePlanSnapshot(
                    plan_id=plan.id,
                    version_number=plan.version_number,
                    status=plan.status.value if hasattr(plan.status, "value") else str(plan.status),
                    title=plan.title,
                    total_budget=_to_decimal(plan.total_budget),
                    macro_roadmap=list(plan.macro_roadmap)
                    if isinstance(plan.macro_roadmap, list)
                    else [],
                    stops=stops_compact,
                    votes_summary=votes_summary,
                )
        except Exception as exc:
            logger.debug("Skipping Plan/PlanStop load for %s: %s", event_id, exc)

        # 4. Recent ChatMessages
        recent_messages: List[RoomChatHistoryItem] = []
        if recent_chat_limit > 0:
            try:
                chat_rows = list(
                    (
                        await db.execute(
                            select(ChatMessage)
                            .where(ChatMessage.event_id == event_id)
                            .order_by(ChatMessage.created_at.desc())
                            .limit(recent_chat_limit)
                        )
                    )
                    .scalars()
                    .all()
                )
                chat_rows.reverse()
                for msg in chat_rows:
                    meta = msg.metadata_ if isinstance(msg.metadata_, dict) else {}
                    recent_messages.append(
                        RoomChatHistoryItem(
                            id=msg.id,
                            role=msg.role.value if hasattr(msg.role, "value") else str(msg.role),
                            author_name=meta.get("author_name"),
                            message_type=msg.message_type.value
                            if hasattr(msg.message_type, "value")
                            else str(msg.message_type),
                            content=msg.content,
                            created_at=msg.created_at.isoformat() if msg.created_at else None,
                        )
                    )
            except Exception as exc:
                logger.debug("Skipping ChatMessage load for %s: %s", event_id, exc)

        destination = clean_optional_text(event.destination) or clean_optional_text(event.location)
        if not destination and prep_state.get("dest"):
            destination = clean_optional_text(prep_state.get("dest"))

        start_d = _to_date(event.start_date)
        end_d = _to_date(event.end_date)
        if start_d and end_d and end_d < start_d:
            end_d = start_d

        total_budget = _to_decimal(event.total_budget)
        if total_budget is None and active_plan_snapshot is not None:
            total_budget = active_plan_snapshot.total_budget

        return RoomContextSnapshot(
            event_id=event.id,
            event_name=clean_optional_text(event.name),
            description=clean_optional_text(event.description),
            destination=destination,
            scope=event.scope,
            start_date=start_d,
            end_date=end_d,
            total_budget=total_budget,
            budget_tier=event.budget_tier,
            macro_locked=bool(event.macro_locked),
            final_locked=bool(event.final_locked),
            group_size=len(members) if members else None,
            members=members,
            dietary_preferences=user_dietary_merged,
            prep_state=prep_state,
            plan_stage=plan_stage,
            active_plan=active_plan_snapshot,
            recent_messages=recent_messages,
        )

    @staticmethod
    def hydrate_agent_state(
        state: AgentState,
        snapshot: RoomContextSnapshot,
    ) -> AgentState:
        """Merge real PostgreSQL facts into `AgentState` without overwriting explicit overrides."""
        updates: Dict[str, Any] = {}

        # Authoritative Host consensus locks from core.events
        macro_locked = bool(snapshot.macro_locked or state.macro_locked)
        final_locked = bool(snapshot.final_locked or state.final_locked)
        if final_locked and not macro_locked:
            macro_locked = True
        updates["macro_locked"] = macro_locked
        updates["final_locked"] = final_locked
        if final_locked:
            updates["phase"] = AgentPhase.FINALIZED
        elif macro_locked:
            updates["phase"] = AgentPhase.MICRO_CURATION
        else:
            updates["phase"] = AgentPhase.MACRO_PLANNING

        if state.destination is None and snapshot.destination is not None:
            updates["destination"] = snapshot.destination[:255]
        if state.scope is None and snapshot.scope is not None:
            updates["scope"] = snapshot.scope
        if state.start_date is None and snapshot.start_date is not None:
            updates["start_date"] = snapshot.start_date
        if state.end_date is None and snapshot.end_date is not None:
            updates["end_date"] = snapshot.end_date
        if snapshot.group_size is not None and (
            state.group_size is None or snapshot.group_size > 0
        ):
            # Real member count in core.event_members is authoritative unless explicitly overridden
            if state.group_size is None:
                updates["group_size"] = min(50, max(1, snapshot.group_size))
        if state.total_budget is None and snapshot.total_budget is not None:
            updates["total_budget"] = snapshot.total_budget
        if state.budget_tier is None and snapshot.budget_tier is not None:
            updates["budget_tier"] = snapshot.budget_tier

        if snapshot.dietary_preferences:
            merged_diet = dict(snapshot.dietary_preferences)
            merged_diet.update(state.dietary_preferences)
            updates["dietary_preferences"] = merged_diet

        merged_desires = dict(state.user_desires)
        if snapshot.prep_state:
            merged_desires.setdefault("prep_state", snapshot.prep_state)
        if snapshot.members:
            merged_desires["members"] = [m.model_dump(mode="json", exclude_none=True) for m in snapshot.members]
        if snapshot.recent_messages:
            merged_desires["recent_chat"] = [
                {
                    "role": m.role,
                    "author": m.author_name or m.role,
                    "content": m.content,
                }
                for m in snapshot.recent_messages
            ]
        if snapshot.active_plan is not None:
            merged_desires["active_plan_summary"] = {
                "plan_id": snapshot.active_plan.plan_id,
                "version_number": snapshot.active_plan.version_number,
                "status": snapshot.active_plan.status,
                "stops_count": len(snapshot.active_plan.stops),
                "votes_summary": snapshot.active_plan.votes_summary,
            }
            if not state.daily_themes and snapshot.active_plan.macro_roadmap:
                hydrated_themes: List[DailyThemeDTO] = []
                for idx, item in enumerate(snapshot.active_plan.macro_roadmap, start=1):
                    if isinstance(item, dict) and item.get("theme"):
                        hydrated_themes.append(
                            DailyThemeDTO(
                                day=int(item.get("day") or idx),
                                theme=str(item["theme"])[:255],
                                summary=item.get("summary"),
                            )
                        )
                if hydrated_themes:
                    updates["daily_themes"] = hydrated_themes
        updates["user_desires"] = merged_desires

        # Ensure end_date >= start_date invariant holds when mixing partial state + DB dates
        eff_start = updates.get("start_date", state.start_date)
        eff_end = updates.get("end_date", state.end_date)
        if eff_start and eff_end and eff_end < eff_start:
            updates["end_date"] = eff_start

        return state.model_copy(update=updates)
