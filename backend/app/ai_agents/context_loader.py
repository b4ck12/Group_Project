"""Real-database context loader hydrating AgentState from PostgreSQL room truth.

Loads `core.events`, `core.event_members` + `core.users`, `core.room_live_states`,
active `core.plans` / `core.plan_stops` / `core.plan_votes`, and recent
`core.chat_messages` without fabricating defaults for fields the group never set.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
import logging
import re
from typing import Any, Dict, List, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_agents.state import (
    AgentPhase,
    AgentState,
    DailyThemeDTO,
    PlaceStopDTO,
    TransitInfoDTO,
)
from app.core.sanitization import clean_optional_text
from app.models.chat_message import ChatMessage
from app.models.enums import (
    BudgetTier,
    EventScope,
    StopCategory,
    StopStatus,
    TimeSlot,
    TransportMode,
)
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.room_state import RoomLiveState
from app.models.stop import PlanStop
from app.models.user import User
from app.models.vote import PlanVote

logger = logging.getLogger(__name__)

_PER_PERSON_RE = re.compile(
    r"(/\s*người|/\s*nguoi|mỗi\s+người|moi\s+nguoi|/\s*person|per\s+person|/\s*pax|mỗi\s+bạn|moi\s+ban)",
    re.IGNORECASE,
)
_GROUP_TOTAL_RE = re.compile(
    r"(cả\s+nhóm|ca\s+nhom|tổng|tong|total|all|nhóm|nhom)",
    re.IGNORECASE,
)
_BUDGET_NUM_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(tỷ|ty|triệu|trieu|tr|m|nghìn|nghin|ngàn|ngan|k|vnđ|vnd|đ|d)?",
    re.IGNORECASE,
)
_DURATION_DAYS_RE = re.compile(
    r"(\d{1,2})\s*(?:ngày|ngay|n(?=\s*\d*\s*[đd])|days?|d\b)",
    re.IGNORECASE,
)


def parse_budget_text_vnd(
    raw_value: Any,
    *,
    group_size: Optional[int] = None,
    budget_mode: Optional[str] = None,
) -> Optional[Decimal]:
    """Parse user-entered Vietnamese/English budget text into total group VND.

    Returns None for blank strings or ambiguous bare small digits (e.g. mid-typing '2').
    When `budget_mode == 'per_person'` or the string explicitly says '/ người',
    multiplies by `group_size` (only when `group_size >= 1` is known).
    """
    if raw_value is None:
        return None
    if isinstance(raw_value, (int, float, Decimal)):
        dec = _to_decimal(raw_value)
        if dec is None or dec < Decimal("1000"):
            return None
        if budget_mode == "per_person":
            if group_size and group_size >= 1:
                return (dec * Decimal(group_size)).quantize(Decimal("1"))
            return None
        return dec.quantize(Decimal("1"))

    text = clean_optional_text(raw_value)
    if not text:
        return None

    lower = text.lower()
    # Handle grouped thousand separators like "14.000.000đ", "6.000.000" or "6,000,000"
    # Use digit lookarounds rather than \b because Unicode 'đ' is a word character (\w).
    grouped_match = re.search(r"(?<!\d)\d{1,3}(?:[.,]\d{3})+(?!\d)", lower)
    base_vnd: Optional[Decimal] = None
    if grouped_match:
        digits = re.sub(r"[.,]", "", grouped_match.group(0))
        base_vnd = _to_decimal(digits)
    else:
        match = _BUDGET_NUM_RE.search(lower)
        if not match:
            return None
        num_str = match.group(1).replace(",", ".")
        unit = (match.group(2) or "").lower()
        try:
            num = Decimal(num_str)
        except InvalidOperation:
            return None
        if num <= Decimal("0"):
            return None

        if unit in {"tỷ", "ty"}:
            base_vnd = num * Decimal("1000000000")
        elif unit in {"triệu", "trieu", "tr", "m"}:
            base_vnd = num * Decimal("1000000")
        elif unit in {"nghìn", "nghin", "ngàn", "ngan", "k"}:
            base_vnd = num * Decimal("1000")
        elif unit in {"vnđ", "vnd", "đ", "d"}:
            base_vnd = num if num >= Decimal("1000") else None
        else:
            # Bare number with no unit: reject tiny mid-typing fragments like "2" or "30"
            base_vnd = num if num >= Decimal("10000") else None

    if base_vnd is None or base_vnd < Decimal("1000"):
        return None

    is_per_person = False
    if budget_mode == "per_person":
        is_per_person = True
    elif budget_mode == "total":
        is_per_person = False
    elif _PER_PERSON_RE.search(lower):
        is_per_person = True
    elif _GROUP_TOTAL_RE.search(lower):
        is_per_person = False

    if is_per_person:
        if group_size and group_size >= 1:
            return (base_vnd * Decimal(group_size)).quantize(Decimal("1"))
        return None

    return base_vnd.quantize(Decimal("1"))


def parse_duration_days_text(raw_value: Any) -> Optional[int]:
    """Parse duration strings like '2 ngày 1 đêm', '3N2Đ', '4 days' -> int days."""
    if raw_value is None:
        return None
    if isinstance(raw_value, int) and 1 <= raw_value <= 30:
        return raw_value
    text = clean_optional_text(raw_value)
    if not text:
        return None
    match = _DURATION_DAYS_RE.search(text)
    if not match:
        return None
    days = int(match.group(1))
    return days if 1 <= days <= 30 else None


def normalize_transit_mode(raw_value: Any) -> Optional[str]:
    """Normalize canonical enum values or exact UI dropdown labels to TransitInfoDTO transit_mode."""
    text = clean_optional_text(raw_value)
    if not text:
        return None
    upper = text.upper()
    if upper in {"FLIGHT", "TRAIN", "INTERCITY_BUS", "NONE"}:
        return upper
    low = text.lower()
    if low == "máy bay":
        return "FLIGHT"
    if low == "tàu hỏa":
        return "TRAIN"
    if low == "xe khách":
        return "INTERCITY_BUS"
    if low == "tự túc":
        return "NONE"
    return None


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


class GroupReadinessContext(BaseModel):
    """Authoritative Stage 1 member readiness state from RoomLiveState.ready_members_json (Issue 67)."""

    model_config = ConfigDict(from_attributes=True)

    ready_count: int = 0
    total_members: int = 0
    all_members_ready: bool = True
    unready_member_names: List[str] = Field(default_factory=list)
    ready_members: Dict[str, bool] = Field(default_factory=dict)


_PRIOR_ASSISTANT_KEEP_RECENT = 2
_PRIOR_ASSISTANT_MAX_CHARS = 350

_COMPACT_STOP_FIELDS = (
    "id",
    "day_number",
    "order_index",
    "time_slot",
    "start_time",
    "end_time",
    "slot_title",
    "place_name",
    "place_ref_id",
    "category",
    "lat",
    "lng",
    "estimated_cost",
    "stop_status",
    "selected_candidate_id",
)


def compact_active_stop_dict(stop: Dict[str, Any]) -> Dict[str, Any]:
    """Keep essential non-null stop fields for LLM context (Issues 87, 100)."""
    out: Dict[str, Any] = {}
    for key in _COMPACT_STOP_FIELDS:
        val = stop.get(key)
        if val is not None and val != "":
            out[key] = val
    if "start_time" not in out and stop.get("stop_date"):
        out["stop_date"] = stop["stop_date"]
    raw_meta = stop.get("metadata")
    if isinstance(raw_meta, dict):
        ov_role = raw_meta.get("overview_role")
        if isinstance(ov_role, str) and ov_role.strip():
            out["overview_role"] = ov_role.strip()
        if raw_meta.get("fixed_anchor"):
            out["fixed_anchor"] = True
        if raw_meta.get("is_hotel_checkout"):
            out["is_hotel_checkout"] = True
        if raw_meta.get("is_luggage_drop"):
            out["is_luggage_drop"] = True
    return out


def compact_chat_history_messages(
    messages: Sequence[Dict[str, Any]],
    *,
    keep_recent_assistant: int = _PRIOR_ASSISTANT_KEEP_RECENT,
    max_old_assistant_chars: int = _PRIOR_ASSISTANT_MAX_CHARS,
) -> List[Dict[str, Any]]:
    """Keep ALL user messages verbatim; truncate assistant replies older than the last 2 (Issue 89)."""
    items = [dict(m) for m in messages if isinstance(m, dict) and m.get("content")]
    assistant_indices = [
        idx
        for idx, item in enumerate(items)
        if str(item.get("role") or "").strip().upper() in ("AI", "ASSISTANT")
    ]
    verbatim_assistant_indices = (
        set(assistant_indices[-keep_recent_assistant:])
        if keep_recent_assistant > 0
        else set()
    )
    compacted: List[Dict[str, Any]] = []
    for idx, item in enumerate(items):
        if idx in assistant_indices and idx not in verbatim_assistant_indices:
            text = str(item["content"]).strip()
            if len(text) > max_old_assistant_chars:
                item["content"] = text[:max_old_assistant_chars].rstrip() + "… [rút gọn]"
        compacted.append(item)
    return compacted


def _compact_macro_roadmap(
    roadmap: List[Dict[str, Any]],
    *,
    macro_locked: bool,
) -> List[Dict[str, Any]]:
    """Drop unselected themeOptions/votes once macro_locked=True (Issue 87)."""
    if not macro_locked:
        return roadmap
    compacted: List[Dict[str, Any]] = []
    for item in roadmap:
        if not isinstance(item, dict):
            continue
        slim: Dict[str, Any] = {}
        for k in ("day", "theme", "summary"):
            if item.get(k) is not None and item.get(k) != "":
                slim[k] = item[k]
        if slim:
            compacted.append(slim)
    return compacted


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
    budget_mode: Optional[str] = None
    origin_city: Optional[str] = None
    transit_mode: Optional[str] = None
    is_transit_prebooked: Optional[bool] = None
    duration_days: Optional[int] = None
    macro_locked: bool = False
    final_locked: bool = False
    group_size: Optional[int] = None
    room_member_count: Optional[int] = None
    members: List[RoomMemberContext] = Field(default_factory=list)
    group_readiness: Optional[GroupReadinessContext] = None
    dietary_preferences: Dict[str, Any] = Field(default_factory=dict)
    prep_state: Dict[str, Any] = Field(default_factory=dict)
    plan_stage: Optional[str] = None
    active_plan: Optional[ActivePlanSnapshot] = None
    recent_messages: List[RoomChatHistoryItem] = Field(default_factory=list)

    def to_compact_dict(
        self,
        *,
        include_recent_messages: bool = True,
        compact_active_plan: bool = True,
    ) -> Dict[str, Any]:
        """Compact JSON-safe view suitable for LLM tool results and prompt context (Issues 87, 89)."""
        data = self.model_dump(mode="json", exclude_none=True)
        if not include_recent_messages:
            data.pop("recent_messages", None)
        elif isinstance(data.get("recent_messages"), list):
            data["recent_messages"] = compact_chat_history_messages(data["recent_messages"])

        for empty_key in ("dietary_preferences", "prep_state"):
            if data.get(empty_key) == {}:
                data.pop(empty_key, None)

        if isinstance(data.get("group_readiness"), dict):
            gr = dict(data["group_readiness"])
            if gr.get("all_members_ready"):
                gr.pop("ready_members", None)
            data["group_readiness"] = gr

        if compact_active_plan and isinstance(data.get("active_plan"), dict):
            ap = dict(data["active_plan"])
            raw_stops = ap.get("stops")
            open_stop_ids: set[str] = set()
            if isinstance(raw_stops, list):
                active_stops: List[Dict[str, Any]] = []
                for s in raw_stops:
                    if not isinstance(s, dict):
                        continue
                    st_val = str(s.get("stop_status") or "").upper()
                    if st_val in ("REJECTED_IN_VOTE", "SKIPPED_ON_TRIP"):
                        continue
                    if st_val in ("VOTING_OPEN", "INITIAL_PROPOSED") and s.get("id"):
                        open_stop_ids.add(str(s["id"]))
                    active_stops.append(compact_active_stop_dict(s))
                ap["stops"] = active_stops

            if isinstance(ap.get("macro_roadmap"), list):
                ap["macro_roadmap"] = _compact_macro_roadmap(
                    ap["macro_roadmap"],
                    macro_locked=bool(self.macro_locked),
                )

            raw_votes = ap.get("votes_summary")
            if isinstance(raw_votes, dict):
                open_votes = {k: v for k, v in raw_votes.items() if str(k) in open_stop_ids}
                if open_votes:
                    ap["votes_summary"] = open_votes
                else:
                    ap.pop("votes_summary", None)
            data["active_plan"] = ap

        return data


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

        # 2. RoomLiveState (prep form + stage + member readiness)
        prep_state: Dict[str, Any] = {}
        plan_stage: Optional[str] = None
        group_readiness: Optional[GroupReadinessContext] = None
        try:
            rls_res = await db.execute(
                select(RoomLiveState).where(RoomLiveState.event_id == event_id)
            )
            rls = rls_res.scalar_one_or_none()
            if rls is not None:
                if isinstance(rls.prep_state_json, dict):
                    cleaned_prep: Dict[str, Any] = {}
                    for k, v in rls.prep_state_json.items():
                        if isinstance(v, bool):
                            cleaned_prep[k] = v
                        elif v is not None and clean_optional_text(v) is not None:
                            cleaned_prep[k] = clean_optional_text(v) if isinstance(v, str) else v
                    prep_state = cleaned_prep
                plan_stage = rls.plan_stage
                ready_map_raw = (
                    dict(rls.ready_members_json)
                    if isinstance(rls.ready_members_json, dict)
                    else {}
                )
                if members:
                    ready_count = 0
                    unready_names: List[str] = []
                    normalized_ready: Dict[str, bool] = {}
                    for m in members:
                        is_ready = bool(ready_map_raw.get(m.user_id, False))
                        normalized_ready[m.user_id] = is_ready
                        if is_ready:
                            ready_count += 1
                        else:
                            unready_names.append(m.full_name or "Thành viên")
                    group_readiness = GroupReadinessContext(
                        ready_count=ready_count,
                        total_members=len(members),
                        all_members_ready=(len(unready_names) == 0),
                        unready_member_names=unready_names,
                        ready_members=normalized_ready,
                    )
                else:
                    group_readiness = GroupReadinessContext(
                        ready_count=0,
                        total_members=0,
                        all_members_ready=True,
                        unready_member_names=[],
                        ready_members={str(k): bool(v) for k, v in ready_map_raw.items()},
                    )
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
                    raw_meta = s.metadata_ if isinstance(s.metadata_, dict) else {}
                    slot_title_val = clean_optional_text(raw_meta.get("slot_title"))
                    stops_compact.append(
                        {
                            "id": s.id,
                            "day_number": s.day_number,
                            "stop_date": s.stop_date.isoformat() if s.stop_date else None,
                            "order_index": s.order_index,
                            "time_slot": s.time_slot.value if s.time_slot else None,
                            "start_time": s.start_time.isoformat() if s.start_time else None,
                            "end_time": s.end_time.isoformat() if s.end_time else None,
                            "duration_minutes": s.duration_minutes,
                            "slot_title": slot_title_val,
                            "place_name": s.place_name,
                            "place_ref_id": s.place_ref_id,
                            "category": s.category.value if s.category else None,
                            "address": s.address,
                            "lat": float(s.lat) if s.lat is not None else None,
                            "lng": float(s.lng) if s.lng is not None else None,
                            "estimated_cost": str(s.estimated_cost)
                            if s.estimated_cost is not None
                            else None,
                            "transport_mode": s.transport_mode.value
                            if hasattr(s.transport_mode, "value")
                            else s.transport_mode,
                            "transit_cost": str(s.transit_cost)
                            if s.transit_cost is not None
                            else None,
                            "stop_status": s.stop_status.value if s.stop_status else None,
                            "selected_candidate_id": s.selected_candidate_id,
                            "note": s.note,
                            "metadata": raw_meta,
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
                member_name_by_id = {
                    m.user_id: m.full_name for m in members if m.user_id and m.full_name
                }
                for msg in chat_rows:
                    meta = msg.metadata_ if isinstance(msg.metadata_, dict) else {}
                    resolved_author = meta.get("author_name") or (
                        member_name_by_id.get(msg.user_id) if msg.user_id else None
                    )
                    recent_messages.append(
                        RoomChatHistoryItem(
                            id=msg.id,
                            role=msg.role.value if hasattr(msg.role, "value") else str(msg.role),
                            author_name=resolved_author,
                            message_type=msg.message_type.value
                            if hasattr(msg.message_type, "value")
                            else str(msg.message_type),
                            content=msg.content,
                            created_at=msg.created_at.isoformat() if msg.created_at else None,
                        )
                    )
            except Exception as exc:
                logger.debug("Skipping ChatMessage load for %s: %s", event_id, exc)

        destination = (
            clean_optional_text(event.destination)
            or clean_optional_text(prep_state.get("dest"))
            or clean_optional_text(event.location)
        )

        start_d = _to_date(event.start_date)
        end_d = _to_date(event.end_date)
        if start_d and end_d and end_d < start_d:
            end_d = start_d

        room_member_count = len(members) if members else None
        explicit_group_size: Optional[int] = None
        raw_prep_pax = prep_state.get("groupSize")
        if raw_prep_pax is None:
            raw_prep_pax = prep_state.get("group_size")
        if raw_prep_pax is not None and raw_prep_pax != "":
            try:
                parsed_pax = int(raw_prep_pax)
                if 1 <= parsed_pax <= 100:
                    explicit_group_size = parsed_pax
            except (TypeError, ValueError):
                pass
        group_size = explicit_group_size if explicit_group_size is not None else room_member_count
        budget_mode = clean_optional_text(prep_state.get("budgetMode"))
        total_budget = _to_decimal(event.total_budget)
        if total_budget is None and active_plan_snapshot is not None:
            total_budget = active_plan_snapshot.total_budget
        if total_budget is None and prep_state.get("budget"):
            total_budget = parse_budget_text_vnd(
                prep_state.get("budget"),
                group_size=group_size,
                budget_mode=budget_mode,
            )

        origin_city = clean_optional_text(prep_state.get("originCity") or prep_state.get("origin_city"))
        transit_mode = normalize_transit_mode(
            prep_state.get("transitMode") or prep_state.get("transit_mode")
        )
        raw_prebooked = prep_state.get("isTransitPrebooked")
        if raw_prebooked is None:
            raw_prebooked = prep_state.get("is_transit_prebooked")
        is_transit_prebooked = bool(raw_prebooked) if isinstance(raw_prebooked, bool) else None
        duration_days = parse_duration_days_text(prep_state.get("days"))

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
            budget_mode=budget_mode,
            origin_city=origin_city,
            transit_mode=transit_mode,
            is_transit_prebooked=is_transit_prebooked,
            duration_days=duration_days,
            macro_locked=bool(event.macro_locked),
            final_locked=bool(event.final_locked),
            group_size=group_size,
            room_member_count=room_member_count,
            members=members,
            group_readiness=group_readiness,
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

        if snapshot.destination is not None:
            updates["destination"] = snapshot.destination[:255]
        if state.scope is None and snapshot.scope is not None:
            updates["scope"] = snapshot.scope
        if snapshot.start_date is not None:
            updates["start_date"] = snapshot.start_date
        if snapshot.end_date is not None:
            updates["end_date"] = snapshot.end_date
        # Issue 107: Separate room voter count (`room_member_count`) from trip traveler count (`group_size`).
        # An explicit user/agent-stated `groupSize` in `prep_state` is authoritative; otherwise preserve
        # any explicit `state.group_size` from checkpoint instead of blindly overwriting with `len(members)`.
        explicit_prep_pax: Optional[int] = None
        if isinstance(snapshot.prep_state, dict):
            raw_gp = snapshot.prep_state.get("groupSize")
            if raw_gp is None:
                raw_gp = snapshot.prep_state.get("group_size")
            if raw_gp is not None and raw_gp != "":
                try:
                    gp_int = int(raw_gp)
                    if 1 <= gp_int <= 100:
                        explicit_prep_pax = gp_int
                except (TypeError, ValueError):
                    pass
        if explicit_prep_pax is not None:
            updates["group_size"] = explicit_prep_pax
        elif state.group_size is None and snapshot.group_size is not None and snapshot.group_size > 0:
            updates["group_size"] = min(100, max(1, snapshot.group_size))
        if snapshot.total_budget is not None:
            updates["total_budget"] = snapshot.total_budget
        if state.budget_tier is None and snapshot.budget_tier is not None:
            updates["budget_tier"] = snapshot.budget_tier
        if snapshot.origin_city is not None:
            updates["origin_city"] = snapshot.origin_city[:255]
        if snapshot.transit_mode is not None:
            existing_transit = state.transit_info
            if snapshot.transit_mode in {"FLIGHT", "TRAIN", "INTERCITY_BUS", "NONE"}:
                prebooked = (
                    snapshot.is_transit_prebooked
                    if snapshot.is_transit_prebooked is not None
                    else (existing_transit.is_prebooked if existing_transit else False)
                )
                updates["transit_info"] = TransitInfoDTO(
                    transit_mode=snapshot.transit_mode,  # type: ignore[arg-type]
                    carrier_hint=(
                        clean_optional_text(snapshot.prep_state.get("transitNote"))
                        or (existing_transit.carrier_hint if existing_transit else None)
                    ),
                    origin_city=snapshot.origin_city
                    or (existing_transit.origin_city if existing_transit else state.origin_city),
                    destination_city=snapshot.destination
                    or (existing_transit.destination_city if existing_transit else state.destination),
                    is_prebooked=prebooked,
                    roundtrip_cost_per_person=(
                        existing_transit.roundtrip_cost_per_person
                        if existing_transit
                        else Decimal("0")
                    ),
                    total_transit_cost=(
                        existing_transit.total_transit_cost
                        if existing_transit
                        else Decimal("0")
                    ),
                )

        if snapshot.dietary_preferences:
            merged_diet = dict(snapshot.dietary_preferences)
            merged_diet.update(state.dietary_preferences)
            updates["dietary_preferences"] = merged_diet

        merged_desires = dict(state.user_desires)
        if snapshot.prep_state:
            merged_desires["prep_state"] = snapshot.prep_state
            # Issue 18.5, 93 & 99: Sync prep_state theme, time windows, airline, rooms, & hotel prefs into user_desires
            for p_key, d_key in (
                ("theme", "theme"),
                ("outboundTimeWindow", "outbound_time_window"),
                ("returnTimeWindow", "return_time_window"),
                ("flightTripType", "flight_trip_type"),
                ("hotelPreference", "hotel_preference"),
                ("preferredAirline", "preferred_airline"),
            ):
                p_val = clean_optional_text(snapshot.prep_state.get(p_key))
                if p_val:
                    merged_desires[d_key] = p_val
            raw_rooms = snapshot.prep_state.get("roomsCount")
            if raw_rooms is not None:
                try:
                    rooms_int = int(raw_rooms)
                    if 1 <= rooms_int <= 30:
                        merged_desires["rooms_count"] = rooms_int
                except (TypeError, ValueError):
                    pass
            if isinstance(snapshot.prep_state.get("isHotelPrebooked"), bool):
                merged_desires["is_hotel_prebooked"] = snapshot.prep_state["isHotelPrebooked"]
        if snapshot.plan_stage:
            merged_desires["plan_stage"] = snapshot.plan_stage
        if snapshot.duration_days is not None:
            merged_desires["duration_days"] = snapshot.duration_days
        if snapshot.members:
            merged_desires["members"] = [m.model_dump(mode="json", exclude_none=True) for m in snapshot.members]
        if snapshot.room_member_count is not None:
            merged_desires["room_member_count"] = snapshot.room_member_count
        if snapshot.group_readiness is not None:
            merged_desires["group_readiness"] = snapshot.group_readiness.model_dump(mode="json")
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
            active_stop_rows = [
                s
                for s in snapshot.active_plan.stops
                if s.get("stop_status") not in ("REJECTED_IN_VOTE", "SKIPPED_ON_TRIP")
            ]
            active_stops_compact = [compact_active_stop_dict(s) for s in active_stop_rows]
            open_stop_ids = {
                str(s.get("id"))
                for s in active_stop_rows
                if str(s.get("stop_status") or "").upper() in ("VOTING_OPEN", "INITIAL_PROPOSED")
                and s.get("id")
            }
            active_summary_dict: Dict[str, Any] = {
                "plan_id": snapshot.active_plan.plan_id,
                "version_number": snapshot.active_plan.version_number,
                "status": snapshot.active_plan.status,
                "stops_count": len(active_stops_compact),
                "stops": active_stops_compact,
            }
            open_votes = {
                k: v
                for k, v in (snapshot.active_plan.votes_summary or {}).items()
                if str(k) in open_stop_ids
            }
            if open_votes:
                active_summary_dict["votes_summary"] = open_votes
            merged_desires["active_plan_summary"] = active_summary_dict
            # Issue 55: Keep AgentState.plan_stops synchronized with authoritative DB PlanStops
            # (especially winning candidate GPS/cost/status after Host locks a stop!)
            if active_stop_rows:
                synced_dtos: List[PlaceStopDTO] = []
                base_date = snapshot.start_date or state.start_date or date.today()
                for row in active_stop_rows:
                    try:
                        day_n = max(1, int(row.get("day_number") or 1))
                        order_i = max(1, int(row.get("order_index") or 1))
                        stop_d = _to_date(row.get("stop_date")) or (base_date + timedelta(days=day_n - 1))
                        raw_start = row.get("start_time")
                        raw_end = row.get("end_time")
                        start_dt = (
                            datetime.fromisoformat(str(raw_start).replace("Z", "+00:00"))
                            if raw_start
                            else datetime.combine(stop_d, time(9, 0), tzinfo=timezone.utc)
                        )
                        dur_min = int(row.get("duration_minutes") or 60)
                        if dur_min <= 0:
                            dur_min = 60
                        end_dt = (
                            datetime.fromisoformat(str(raw_end).replace("Z", "+00:00"))
                            if raw_end
                            else start_dt + timedelta(minutes=dur_min)
                        )
                        if end_dt <= start_dt:
                            end_dt = start_dt + timedelta(minutes=dur_min)
                        slot_val = str(row.get("time_slot") or "MORNING").upper()
                        slot_enum = (
                            TimeSlot(slot_val)
                            if slot_val in TimeSlot._value2member_map_
                            else TimeSlot.MORNING
                        )
                        cat_val = str(row.get("category") or "OTHER").upper()
                        cat_enum = (
                            StopCategory(cat_val)
                            if cat_val in StopCategory._value2member_map_
                            else StopCategory.OTHER
                        )
                        status_val = str(row.get("stop_status") or "VOTING_OPEN").upper()
                        status_enum = (
                            StopStatus(status_val)
                            if status_val in StopStatus._value2member_map_
                            else StopStatus.VOTING_OPEN
                        )
                        tmode_val = str(row.get("transport_mode") or "TAXI_GRAB").upper()
                        tmode_enum = (
                            TransportMode(tmode_val)
                            if tmode_val in TransportMode._value2member_map_
                            else TransportMode.TAXI_GRAB
                        )
                        lat_v = float(row["lat"]) if row.get("lat") is not None else 0.0
                        lng_v = float(row["lng"]) if row.get("lng") is not None else 0.0
                        est_cost = _to_decimal(row.get("estimated_cost")) or Decimal("0")
                        t_cost = _to_decimal(row.get("transit_cost")) or Decimal("0")
                        synced_dtos.append(
                            PlaceStopDTO(
                                day_number=day_n,
                                stop_date=stop_d,
                                time_slot=slot_enum,
                                order_index=order_i,
                                start_time=start_dt,
                                end_time=end_dt,
                                duration_minutes=dur_min,
                                slot_title=(
                                    str(row["slot_title"])[:120]
                                    if isinstance(row.get("slot_title"), str) and row["slot_title"].strip()
                                    else None
                                ),
                                place_name=str(row.get("place_name") or "Điểm dừng")[:255],
                                place_ref_id=str(row.get("place_ref_id") or row.get("id") or f"stop-{day_n}-{order_i}")[:255],
                                address=str(row.get("address") or snapshot.destination or "Việt Nam")[:500],
                                category=cat_enum,
                                lat=lat_v,
                                lng=lng_v,
                                estimated_cost=est_cost,
                                transport_mode=tmode_enum,
                                transit_cost=t_cost,
                                stop_status=status_enum,
                                selected_candidate_id=row.get("selected_candidate_id"),
                                note=row.get("note"),
                                metadata=dict(row.get("metadata") or {})
                                if isinstance(row.get("metadata"), dict)
                                else {},
                            )
                        )
                    except Exception as exc:
                        logger.debug("Skipping DB PlanStop DTO hydration for row %s: %s", row.get("id"), exc)
                if synced_dtos:
                    updates["plan_stops"] = synced_dtos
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
