"""
AI Agent Background Worker cho Render.com (TASK-216 & TASK-401).
Chạy tiến trình Python AsyncIO tiêu thụ tác vụ từ Redis Streams (`ai:tasks`)
qua Consumer Group, điều phối TwoPhaseStateMachine + Macro/Micro/Adaptive nodes
+ AgentCheckpointDAL và phát sóng sự kiện qua Redis Pub/Sub (RAM <= 512MB).
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
import logging
import os
import signal
import socket
import time
from typing import Any, Callable, Dict, List, Optional, Sequence

from opentelemetry.trace import SpanKind
from redis.asyncio import Redis
from redis.exceptions import ResponseError
from sqlalchemy import func, select

from app.ai_agents.context_loader import (
    AgentContextLoader,
    clean_optional_text,
    compact_chat_history_messages,
)
from app.ai_agents.dal import AgentCheckpointDAL, CheckpointNotFoundError
from app.ai_agents.grounding.geo_clustering import (
    GeoClusteringService,
    get_half_day_bucket,
)
from app.ai_agents.grounding.map_verifier import MapVerifierService, haversine_km
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmRequest,
    Message,
    ToolCall,
    ToolResult,
    log_step_token_attribution,
)
from app.ai_agents.nodes.adaptive_replanner import (
    AdaptationTrigger,
    AdaptiveReplannerNode,
)
from app.ai_agents.nodes.macro_planner import MacroPlannerNode
from app.ai_agents.nodes.micro_curator import MicroCuratorNode
from app.ai_agents.persistence import AgentPlanPersistenceService
from app.ai_agents.schemas import SingleStopAdaptationOutput
from app.ai_agents.state import AgentPhase, AgentState, PlaceStopDTO
from app.ai_agents.state_machine import (
    DEFAULT_NEXT_STOP_INSTRUCTIONS,
    REALTIME_CAPABILITY_BOUNDARIES,
    VN_TIMEZONE,
    AgentExecutionResult,
    TwoPhaseStateMachine,
    get_vietnam_now_context,
)
from app.ai_agents.toolkits import (
    _estimate_mode_aware_haversine_route,
    _lookup_city_coords,
    _normalize_city_key,
    balance_poi_pool_by_category,
    build_adapt_finalized_stop_tool,
    build_add_stop_candidate_option_tool,
    build_chat_qa_toolkit,
    build_finalized_toolkit,
    build_insert_plan_stop_tool,
    build_macro_toolkit,
    build_micro_toolkit,
    build_next_stop_toolkit,
    build_update_open_stop_tool,
    build_update_trip_facts_tool,
    build_upsert_checklist_items_tool,
    build_upsert_day_theme_option_tool,
    build_upsert_macro_proposal_tool,
)
from app.services.flight_service import FlightService, resolve_airport_iata
from app.services.routing_and_reviews_service import GeoMasterService
from app.core.database import AsyncSessionLocal
from app.core.http_client import close_http_client, init_http_client
from app.core.redis import close_redis_pool, get_redis_client, init_redis_pool
from app.core.redis_events import (
    AI_TASKS_STREAM,
    publish_room_event,
    release_curate_next_stop_lock,
)
from app.core.sanitization import MAX_CHAT_MESSAGE_LENGTH, sanitize_ai_prompt
from app.core.telemetry import (
    extract_trace_context,
    get_tracer,
    setup_telemetry,
    shutdown_telemetry,
)
from app.api.v1.votes import (
    _active_stop_chronological_key,
    build_post_lock_discussion_nudge,
)
from app.models.checkpoint import AgentCheckpoint
from app.models.enums import (
    BudgetTier,
    ChatMessageType,
    EventScope,
    StopCategory,
    StopStatus,
    TimeSlot,
    TransportMode,
)
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.services.metrics_logger import LatencyTracker, MetricsLogger

logger = logging.getLogger(__name__)

WORKER_GROUP_NAME = os.getenv("AI_WORKER_GROUP", "tripmate-ai-workers")
WORKER_CONSUMER_NAME = os.getenv(
    "AI_WORKER_CONSUMER",
    f"worker-{socket.gethostname()}-{os.getpid()}",
)
READ_BLOCK_MS = 5000
READ_BATCH_COUNT = 5
# Must exceed READ_BLOCK_MS so idle XREADGROUP BLOCK calls return [] cleanly instead of timing out.
WORKER_REDIS_SOCKET_TIMEOUT = (READ_BLOCK_MS / 1000.0) + 5.0

READ_ONLY_QA_TOOL_NAMES = frozenset(
    {
        "get_current_time",
        "get_room_context",
        "list_checklist_items",
        "search_places",
        "get_place_details",
        "get_place_reviews",
        "search_hotels",
        "inspect_hotel",
        "search_flights",
        "get_weather",
        "get_exchange_rate",
        "get_travel_route",
    }
)

SHARED_QA_ROOM_WRITE_TOOL_NAMES = frozenset(
    {
        "upsert_checklist_items",
    }
)

BASE_QA_INSTRUCTIONS = (
    "You are TripMate AI, a concise, friendly Vietnam & ASEAN group travel assistant. "
    "Use the real room context (including `qa_stage`, `phase`, `macro_locked`, `final_locked`, "
    "`plan_stage`, `plan_stops_count`, `group_readiness`, `last_execution_status`, `members`, "
    "and speaker-attributed group chat history `[SpeakerName]: ...`), latest agent checkpoint "
    "state, and your currently available tools to help the group.\n"
    "SHARED RULES:\n"
    "- Answer general or simple questions directly and concisely; do NOT append an unsolicited "
    "room-planning checklist or pitch when the user did not ask to plan.\n"
    "- Pay close attention to `[SpeakerName]:` prefixes in recent group chat so you NEVER confuse "
    "which member said what, and use `members` in the room context when asked about room members.\n"
    "- Report lock, readiness, & phase status strictly from `qa_stage`, `phase`, `macro_locked`, "
    "`final_locked`, `plan_stage`, `group_readiness`, `plan_stops_count`, and "
    "`last_execution_status`. NEVER say a macro plan is 'waiting to be locked' when `macro_locked` "
    "is already True!\n"
    "- STRICT HONESTY: NEVER claim that you updated, saved, or persisted any trip fact, macro "
    "proposal, day theme, stop candidate, stop schedule, checklist item, or on-trip stop adaptation "
    "unless the corresponding write tool was ACTUALLY called and returned success in this turn.\n"
    "- CHECKLIST & LIVE LOOKUPS: You can read (`list_checklist_items`) and add/check packing & prep "
    "items in the room's 'Checklist' tab (`upsert_checklist_items`) whenever the group asks, search "
    "live hotel/homestay rates & room availability (`search_hotels` / `inspect_hotel`), and check "
    "live flight fares & schedules (`search_flights`).\n"
    "- NO INTERNAL JARGON: NEVER leak internal developer terms ('Prep Form', 'Option A/B/C', "
    "'Option A', raw enum names like VACATION, DAY_HANGOUT, MODERATE, ECONOMY, LUXURY, FLIGHT, "
    "TRAIN, INTERCITY_BUS, NONE, VOTING_OPEN, SELECTED_AFTER_VOTE, or internal tool/schema names). "
    "ALWAYS use the exact localized Vietnamese UI labels shown on screen: "
    "'bảng Chuẩn bị chuyến đi', 'Xác nhận sẵn sàng', 'Gọi @TripMate tìm & tính ngày giờ', "
    "'Chủ đề & Hướng đi', 'Phần 1 · Hướng đi tổng thể', 'Phần 2 · Chủ đề từng ngày', "
    "'Chốt Khung Chính', 'Chốt điểm này', 'Mở lại chọn', 'Khóa lịch'.\n"
    "- Treat `event_name` as the room title, never as a conflicting destination when `destination` "
    "or `prep_state.dest` is already set.\n"
    "- NEVER guess or cite specific road distances (km) or travel hours between cities or places "
    "from memory — not even in casual tips, packing advice, or destination summaries! Either call "
    "`get_travel_route` first (with `mode='two_wheeler'` for motorbike, `mode='walking'` for walking, "
    "or `mode='driving'` for car/bus, passing `origin_lat`/`origin_lng` and `dest_lat`/`dest_lng` "
    "whenever coordinates are already available in `active_plan_summary.stops` or `search_places`) "
    "or omit specific km/hour numbers altogether.\n"
    "- Never fabricate prices, venues, or weather data; if live lookup fails or info is missing, "
    "say so honestly.\n"
    + REALTIME_CAPABILITY_BOUNDARIES
)

POST_LOCK_NUDGE_INSTRUCTIONS = (
    "You are TripMate AI, a warm, concise Vietnamese travel planning companion. "
    "The traveler/group just confirmed ('Chốt điểm này') the latest stop on their itinerary. "
    "Write EXACTLY 2-3 natural, friendly Vietnamese sentences that:\n"
    "1. Acknowledge the confirmed winning venue by name and its local HH:MM–HH:MM time cleanly "
    "(NEVER produce nested double parentheses like '((...))').\n"
    "2. Suggest the most context-appropriate next step using `same_day_stops`, "
    "`has_hotel_stop_in_plan`, `daily_themes`, `is_itinerary_complete`, and `recent_chat` "
    "(for example: homestay/hotel check-in if morning arrived without a lodging stop yet, "
    "lunch/afternoon sightseeing/cafe, moving to the next day once evening is done, or clicking "
    "'Khóa lịch' if the itinerary is already complete).\n"
    "3. Remind naturally that normal chat messages will not interrupt them, they can tag `@TripMate` "
    "anytime to ask questions or request adding the next stop, or click 'Tìm điểm tiếp theo' "
    "(or 'Khóa lịch' when complete).\n"
    "STRICT RULES:\n"
    "- Addressing: inspect `group_size` in context. When `group_size == 1`, ALWAYS address the user "
    "as 'bạn' (NEVER say 'cả nhóm' or 'Trưởng nhóm'). When `group_size >= 2`, address as 'cả nhóm' "
    "(and 'Trưởng nhóm' when mentioning 'Khóa lịch').\n"
    "- NEVER guess or invent road km, travel durations, venue names, or prices not present in context.\n"
    "- NEVER leak raw backend enums (VACATION, MODERATE, HOTEL, RESTAURANT, VOTING_OPEN, "
    "SELECTED_AFTER_VOTE, etc.) or internal jargon ('Phase 2', 'Macro', 'Prep Form', 'Option A/B').\n"
    "- Keep it concise: 2-3 plain Vietnamese sentences, no bullet lists or essays."
)

STAGE_1_PREP_QA_INSTRUCTIONS = (
    "CURRENT STAGE: Giai đoạn 1 — Chuẩn bị chuyến đi (`bảng Chuẩn bị chuyến đi`).\n"
    "- Focus SOLELY on helping the group discuss and fill in 'bảng Chuẩn bị chuyến đi' "
    "(điểm đến, thời lượng / ngày đi, lịch rảnh, ngân sách, điểm xuất phát, di chuyển liên tỉnh, "
    "phong cách chuyến đi).\n"
    "- MULTI-MESSAGE EXTRACTION (Issue 66): Whenever summoned with a bare `@TripMate` mention or "
    "a summary/update request (e.g., 'tổng hợp giúp mình', 'cập nhật vào bảng nhé') after members "
    "shared trip details across earlier messages in `recent_chat`, IMMEDIATELY extract every "
    "explicitly stated trip fact from `recent_chat` and call `update_trip_facts` to populate empty "
    "fields on 'bảng Chuẩn bị chuyến đi' BEFORE replying (use `transit_mode='NONE'` + "
    "`transit_note` for motorbike/self-drive; NEVER fabricate unstated facts).\n"
    "- GROUP READINESS GATE (Issue 67): Check `group_readiness` (`ready_count`, `total_members`, "
    "`all_members_ready`, `unready_member_names`).\n"
    "  * While `all_members_ready == False`: NEVER pitch text-only 'Option A / B / C' directions, "
    "NEVER ask the user to 'chọn hướng để ghi vào Phần 1', and NEVER pretend 'Chủ đề & Hướng đi' "
    "already exists on screen! Once core trip facts on 'bảng Chuẩn bị chuyến đi' are filled "
    "(or if asked 'còn thiếu thông tin gì không?'), confirm what is saved on 'bảng Chuẩn bị chuyến "
    "đi' and proactively remind the unready member(s) by name (`unready_member_names`) to click "
    "'Xác nhận sẵn sàng' — and once cả nhóm sẵn sàng, click 'Gọi @TripMate tìm & tính ngày giờ' "
    "để chuyển sang bước 'Chủ đề & Hướng đi'.\n"
    "  * Only when `all_members_ready == True` and the group asks to create directions may you "
    "call `upsert_macro_proposal`."
)

STAGE_2_PROPOSALS_QA_INSTRUCTIONS = (
    "CURRENT STAGE: Giai đoạn 2 — Chủ đề & Hướng đi (`macro_locked == False`).\n"
    "- Help the group refine and vote on 'Phần 1 · Hướng đi tổng thể' and 'Phần 2 · Chủ đề từng ngày'.\n"
    "- Available write tools (never auto-lock):\n"
    "  1. `update_trip_facts`: if the group adjusts core trip facts (budget, duration, origin, transit).\n"
    "  2. `upsert_macro_proposal`: when the group asks to add a new overall direction (omit "
    "`proposal_key` to append a new direction alongside existing ones) or revise an existing direction.\n"
    "  3. `upsert_day_theme_option`: when the group asks to add or tweak a theme for a specific day "
    "or each day in 'Phần 2 · Chủ đề từng ngày' (omit `replace_option_id` so existing options stay "
    "available for voting). IMPORTANT: Option #1 on every day is ALREADY seeded, so ALWAYS propose "
    "a genuinely DISTINCT alternative theme title & angle rather than duplicating Option #1.\n"
    "- Remind the Host to click 'Chốt Khung Chính' once the group agrees on direction & day themes."
)

STAGE_3_DETAILED_QA_INSTRUCTIONS = (
    "CURRENT STAGE: Giai đoạn 3 — Lịch trình chi tiết (`macro_locked == True`, `final_locked == False`).\n"
    "- INTENT & `recent_chat` FIRST (Issue 82): ALWAYS inspect `recent_chat` first — especially on a "
    "bare `@TripMate` mention where the user may have forgotten to tag `@TripMate` in the preceding "
    "message(s) (e.g., asking about weather, places, costs, or distances right before sending "
    "`@TripMate`).\n"
    "  * If the user/group is asking a question, checking weather/costs/distances, or brainstorming "
    "ideas without asking to add a stop to the itinerary, ONLY answer using read-only tools "
    "(`get_weather`, `search_places`, `get_travel_route`, `get_exchange_rate`, etc.) — NEVER create "
    "or mutate a `PlanStop`!\n"
    "  * ONLY call `search_places` + `insert_plan_stop` to add the next `VOTING_OPEN` stop when the "
    "user/group explicitly asks to add/curate the next stop (e.g., 'tìm điểm tiếp theo', 'lên điểm "
    "ăn trưa tiếp đi', 'lên lịch chặng tiếp theo') OR clearly finished deciding the next activity in "
    "`recent_chat` and summoned `@TripMate` to put it onto the timeline. When adding the next "
    "chronological stop while `open_stops_count == 0`, anchor strictly to `next_slot_target` "
    "(`target_day`, `target_date`, `min_start_time_vn`, `anchor_stop`, `today_category_counts`, "
    "`remaining_budget_vnd`), avoid duplicating any venue already in `active_plan_summary.stops`, "
    "and include a concise 2–6 word Vietnamese activity `slot_title` plus 2–3 real nearby "
    "`candidate_options`.\n"
    "- AUTHORITATIVE DB TRUTH (Issue 70): ALWAYS take every stop's current `place_name`, `slot_title`, "
    "`start_time`, `end_time`, `stop_status`, and `order_index` strictly from `active_plan_summary.stops` "
    "in Real Room Context — NEVER quote an outdated candidate #1 name or old time from earlier chat turns!\n"
    "- VIETNAMESE CLOCK TIME VS DURATION: Carefully distinguish clock times ('đổi mốc thời gian "
    "lúc 1h thành 2h', 'dời từ 1h sang 2h chiều' = shift `start_time` from `13:00` to `14:00`, "
    "shifting `end_time` accordingly to preserve duration unless a new end time is stated) from "
    "durations ('tăng lên 2 tiếng', 'chơi thêm 1 tiếng' = adjust `end_time` / duration).\n"
    "- PRE-FINAL-LOCK SCHEDULE TOOLS (you CAN edit directly — NEVER give a contradictory read-only "
    "disclaimer — while the Host remains the sole decision-maker who clicks 'Chốt điểm này', "
    "'Mở lại chọn', or 'Khóa lịch'):\n"
    "  1. `add_stop_candidate_option`: use ONLY when the user wants an alternative venue for the "
    "SAME activity and SAME time slot (always call `search_places` first for a real verified "
    "`place_id` + coordinates). If the target stop was already confirmed (`SELECTED_AFTER_VOTE`), "
    "this tool AUTOMATICALLY reopens it to `VOTING_OPEN` so all candidates & 'Chốt điểm này' appear.\n"
    "  2. `insert_plan_stop`: use when the user wants to ADD A BRAND-NEW activity/stop into a free "
    "non-overlapping time gap on a day (`search_places` first, explicit `+07:00` local timestamps, "
    "concise 2–6 word Vietnamese activity `slot_title` like 'Tham quan & chụp ảnh', and 2–3 real "
    "nearby `candidate_options`).\n"
    "  3. `update_open_stop`: use to MOVE THE TIME (`start_time`/`end_time`/`time_slot`/`slot_title`) "
    "or CHANGE THE VENUE/ACTIVITY of an unconfirmed `VOTING_OPEN` stop. On an already-confirmed "
    "`SELECTED_AFTER_VOTE` stop prior to final lock, `update_open_stop` ALSO allows schedule-time-"
    "only adjustments (`start_time`/`end_time`/`time_slot`/`stop_date`/`slot_title`) while keeping "
    "the stop confirmed (`SELECTED_AFTER_VOTE`) and preserving its confirmed venue! (Changing the "
    "venue of a confirmed stop still requires `add_stop_candidate_option` or the Host clicking "
    "'Mở lại chọn'.) NEVER stuff an afternoon sightseeing venue into a dinner stop's candidates — "
    "use `insert_plan_stop` (and `update_open_stop` to shift dinner if needed)."
)

STAGE_4_FINALIZED_QA_INSTRUCTIONS = (
    "CURRENT STAGE: Giai đoạn 4 — Đã khóa lịch (`final_locked == True`, Living Itinerary).\n"
    "- Finalized plans (`Bản 2`) are IMMUTABLE — there is NO 'unlock' / 'mở khóa lịch trình cuối' "
    "button anywhere in TripMate AI. NEVER invent or tell the user to click an unlock button!\n"
    "- Explain accurately that on-trip single-stop replacements non-destructively clone "
    "`Bản 2 -> Bản 3 (Đang thích ứng)` via EITHER (a) opening **Rổ dự phòng -> Chọn đổi ngay** on "
    "the stop card OR (b) asking `@TripMate` in chat to swap a specific stop.\n"
    "- When the user asks to replace a stop during a finalized trip (rain, closed venue, craving "
    "a cafe), call `search_places` near the target stop's `(lat, lng)` from "
    "`active_plan_summary.stops`, then call `adapt_finalized_stop` to replace that stop live!"
)

# Combined instructions exported for reference and backward compatibility with existing tests.
DEFAULT_QA_INSTRUCTIONS = "\n\n".join(
    [
        BASE_QA_INSTRUCTIONS,
        STAGE_1_PREP_QA_INSTRUCTIONS,
        STAGE_2_PROPOSALS_QA_INSTRUCTIONS,
        STAGE_3_DETAILED_QA_INSTRUCTIONS,
        STAGE_4_FINALIZED_QA_INSTRUCTIONS,
    ]
)


def resolve_qa_stage(state: AgentState) -> tuple[str, str, frozenset[str]]:
    """Deterministically resolve `(stage_id, stage_instructions, allowed_write_tools)` from room state (Issue 67)."""
    if state.final_locked:
        return (
            "stage4_finalized",
            STAGE_4_FINALIZED_QA_INSTRUCTIONS,
            frozenset({"adapt_finalized_stop"}),
        )
    if state.macro_locked:
        return (
            "stage3_detailed",
            STAGE_3_DETAILED_QA_INSTRUCTIONS,
            frozenset({"add_stop_candidate_option", "insert_plan_stop", "update_open_stop"}),
        )
    desires = state.user_desires or {}
    plan_stage = str(desires.get("plan_stage") or "").strip().lower()
    if plan_stage == "proposals":
        return (
            "stage2_proposals",
            STAGE_2_PROPOSALS_QA_INSTRUCTIONS,
            frozenset(
                {"update_trip_facts", "upsert_macro_proposal", "upsert_day_theme_option"}
            ),
        )
    gr = desires.get("group_readiness")
    is_unready = (
        isinstance(gr, dict)
        and int(gr.get("total_members") or 0) > 0
        and not bool(gr.get("all_members_ready", True))
    )
    if is_unready:
        return (
            "stage1_prep",
            STAGE_1_PREP_QA_INSTRUCTIONS,
            frozenset({"update_trip_facts"}),
        )
    return (
        "stage1_prep",
        STAGE_1_PREP_QA_INSTRUCTIONS,
        frozenset({"update_trip_facts", "upsert_macro_proposal", "upsert_day_theme_option"}),
    )


def _parse_iso_date(raw: Any) -> Optional[date]:
    if raw is None or raw == "":
        return None
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError:
        return None


def _parse_budget_tier(raw: Any) -> Optional[BudgetTier]:
    if isinstance(raw, BudgetTier):
        return raw
    if isinstance(raw, str):
        upper = raw.strip().upper()
        if upper in BudgetTier._value2member_map_:
            return BudgetTier(upper)
    return None


def _parse_event_scope(
    raw: Any,
    start_date: Optional[date],
    end_date: Optional[date],
) -> Optional[EventScope]:
    if isinstance(raw, EventScope):
        return raw
    if isinstance(raw, str):
        upper = raw.strip().upper()
        if upper in EventScope._value2member_map_:
            return EventScope(upper)
    if start_date and end_date and start_date == end_date:
        return EventScope.DAY_HANGOUT
    return None


def _parse_optional_decimal(raw: Any) -> Optional[Decimal]:
    if raw is None or raw == "":
        return None
    try:
        dec = Decimal(str(raw))
        return dec if dec >= Decimal("0") else None
    except (InvalidOperation, ValueError):
        return None


def build_initial_agent_state(event_id: str, payload: Dict[str, Any]) -> AgentState:
    """Construct a validated initial `AgentState` strictly from real payload fields (zero fake defaults)."""
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    destination = clean_optional_text(payload.get("destination") or metadata.get("destination"))
    origin_city = clean_optional_text(payload.get("origin_city") or metadata.get("origin_city"))
    start_date = _parse_iso_date(payload.get("start_date") or metadata.get("start_date"))
    end_date = _parse_iso_date(payload.get("end_date") or metadata.get("end_date"))
    if start_date and end_date and end_date < start_date:
        end_date = start_date

    group_size: Optional[int] = None
    raw_group_size = payload.get("group_size")
    if raw_group_size is None:
        raw_group_size = metadata.get("group_size")
    if raw_group_size is not None and raw_group_size != "":
        try:
            group_size = max(1, min(50, int(raw_group_size)))
        except (TypeError, ValueError):
            group_size = None

    total_budget = _parse_optional_decimal(
        payload.get("total_budget")
        or payload.get("max_budget_vnd")
        or metadata.get("total_budget")
        or metadata.get("max_budget_vnd")
    )

    user_desires: Dict[str, Any] = dict(metadata)
    for key in (
        "max_budget_vnd",
        "total_budget",
        "budget",
        "duration_days",
        "date_expression",
        "transit_mode",
        "is_transit_prebooked",
    ):
        if payload.get(key) is not None and key not in user_desires:
            user_desires[key] = payload[key]

    dietary = payload.get("dietary_preferences")
    dietary_preferences = dict(dietary) if isinstance(dietary, dict) else {}

    return AgentState(
        event_id=event_id,
        destination=destination[:255] if destination else None,
        origin_city=origin_city[:255] if origin_city else None,
        scope=_parse_event_scope(
            payload.get("scope") or metadata.get("scope"), start_date, end_date
        ),
        start_date=start_date,
        end_date=end_date,
        group_size=group_size,
        budget_tier=_parse_budget_tier(payload.get("budget_tier") or metadata.get("budget_tier")),
        total_budget=total_budget,
        user_desires=user_desires,
        dietary_preferences=dietary_preferences,
    )


def _to_vn_dt(dt: datetime) -> datetime:
    """Normalize an aware or naive datetime to Asia/Ho_Chi_Minh (+07:00)."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=VN_TIMEZONE)
    return dt.astimezone(VN_TIMEZONE)


def _compute_next_slot_target(
    state: AgentState,
    active_stops: Sequence[PlaceStopDTO],
    *,
    target_day_hint: Optional[int] = None,
    remaining_vnd: Optional[Decimal] = None,
) -> Dict[str, Any]:
    """Deterministically pre-compute authoritative starting anchors for CURATE_NEXT_STOP (Rec #4)."""
    max_theme_day = max((t.day for t in (state.daily_themes or [])), default=1)
    span_days = (
        int((state.end_date - state.start_date).days) + 1
        if (state.start_date and state.end_date and state.end_date >= state.start_date)
        else 1
    )
    total_days = max(1, max_theme_day, span_days)

    parsed_hint: Optional[int] = None
    if target_day_hint is not None:
        try:
            hint_val = int(target_day_hint)
            if hint_val >= 1:
                parsed_hint = hint_val
        except (TypeError, ValueError):
            parsed_hint = None

    if parsed_hint is not None:
        target_day = parsed_hint
    elif not active_stops:
        target_day = 1
    else:
        latest_day = max(s.day_number for s in active_stops)
        latest_day_stops = sorted(
            (s for s in active_stops if s.day_number == latest_day),
            key=lambda s: (_to_vn_dt(s.start_time), s.order_index),
        )
        last_on_latest = latest_day_stops[-1]
        last_end_vn = _to_vn_dt(last_on_latest.end_time)
        prev_day_complete = bool((state.user_desires or {}).get("is_day_complete", False))
        evening_finished = last_on_latest.time_slot == TimeSlot.EVENING and (
            last_end_vn.hour >= 20 or len(latest_day_stops) >= 3
        )
        if latest_day < total_days and (prev_day_complete or evening_finished):
            target_day = latest_day + 1
        else:
            target_day = latest_day

    same_day_stops = sorted(
        (s for s in active_stops if s.day_number == target_day),
        key=lambda s: (_to_vn_dt(s.start_time), s.order_index),
    )

    target_date: Optional[str] = None
    if state.start_date is not None:
        target_date = (state.start_date + timedelta(days=target_day - 1)).isoformat()
    elif same_day_stops and same_day_stops[-1].stop_date is not None:
        target_date = same_day_stops[-1].stop_date.isoformat()
    elif active_stops:
        ref = next((s for s in active_stops if s.stop_date is not None), None)
        if ref is not None and ref.stop_date is not None:
            target_date = (ref.stop_date + timedelta(days=target_day - ref.day_number)).isoformat()

    next_order_index = max((s.order_index for s in same_day_stops), default=0) + 1
    min_start_time_vn: Optional[str] = None
    anchor_stop: Optional[Dict[str, Any]] = None
    if same_day_stops:
        last_stop = same_day_stops[-1]
        min_start_time_vn = _to_vn_dt(last_stop.end_time).isoformat(timespec="seconds")
        dest_same_day = [s for s in same_day_stops if s.category != StopCategory.TRANSPORT]
        if dest_same_day:
            anchor = dest_same_day[-1]
            anchor_stop = {
                "place_name": anchor.place_name,
                "lat": anchor.lat,
                "lng": anchor.lng,
                "time_slot": anchor.time_slot.value,
                "half_day": get_half_day_bucket(anchor.time_slot),
            }

    today_category_counts: Dict[str, int] = {}
    for stop in same_day_stops:
        cat_key = stop.category.value
        today_category_counts[cat_key] = today_category_counts.get(cat_key, 0) + 1

    return {
        "target_day": target_day,
        "target_date": target_date,
        "next_order_index": next_order_index,
        "min_start_time_vn": min_start_time_vn,
        "anchor_stop": anchor_stop,
        "today_category_counts": today_category_counts,
        "remaining_budget_vnd": str(remaining_vnd) if remaining_vnd is not None else None,
    }


def _is_intercity_trip(state: AgentState) -> bool:
    """Return True when the trip travels from a distinct `origin_city` to `destination` (Issue 74)."""
    if state.scope == EventScope.DAY_HANGOUT:
        return False
    origin = (state.origin_city or "").strip()
    dest = (state.destination or "").strip()
    if not origin or not dest:
        return False
    norm_origin = _normalize_city_key(origin)
    norm_dest = _normalize_city_key(dest)
    if not norm_origin or not norm_dest:
        return False
    if norm_origin == norm_dest:
        return False
    # Treat "Hà Nội" vs "TP Hà Nội" as same city, but NOT "Hà Nội" vs "Đường Lâm, Sơn Tây, Hà Nội" if distinct?
    # Guard against exact city aliases ("ha noi" / "hanoi" / "ho chi minh" / "sai gon").
    o_coords = _lookup_city_coords(origin)
    d_coords = _lookup_city_coords(dest)
    if o_coords is not None and d_coords is not None and o_coords == d_coords:
        return False
    return True


def _resolve_intercity_modes(state: AgentState) -> tuple[str, TransportMode]:
    """Map room `transit_info` / `transit_note` into `(compute_route_mode, TransportMode)`."""
    desires = state.user_desires or {}
    prep = desires.get("prep_state") if isinstance(desires.get("prep_state"), dict) else {}
    t_mode = (
        state.transit_info.transit_mode
        if state.transit_info is not None
        else str(desires.get("transit_mode") or prep.get("transitMode") or "").strip().upper()
    )
    note_text = " ".join(
        str(x)
        for x in (
            state.transit_info.carrier_hint if state.transit_info is not None else "",
            desires.get("transit_note") or "",
            prep.get("transitNote") or "",
        )
        if x
    ).lower()

    if t_mode == "FLIGHT":
        return "driving", TransportMode.FLIGHT
    if t_mode == "TRAIN":
        return "transit", TransportMode.TRAIN
    if t_mode == "INTERCITY_BUS":
        return "driving", TransportMode.BUS
    if any(k in note_text for k in ("xe máy", "xe may", "motorbike", "phượt", "phuot", "motor")):
        return "two_wheeler", TransportMode.MOTORBIKE
    if any(k in note_text for k in ("limousine", "xe khách", "xe khach", "bus")):
        return "driving", TransportMode.BUS
    return "driving", TransportMode.CAR


async def _precompute_intercity_departure_route(
    state: AgentState,
    *,
    geo_service: Optional[GeoMasterService] = None,
    flight_service: Optional[FlightService] = None,
) -> Optional[Dict[str, Any]]:
    """Pre-compute real intercity departure route for Day 1 Mốc #1 with 4.0s fail-open fallback (Issues 74, 84)."""
    if not _is_intercity_trip(state):
        return None
    origin = (state.origin_city or "").strip()
    dest = (state.destination or "").strip()
    route_mode, transport_enum = _resolve_intercity_modes(state)

    orig_coords = _lookup_city_coords(origin)
    dest_coords = _lookup_city_coords(dest)

    # Flights use live flight schedule duration/fare snapshot (fail-open) or air distance + check-in buffer
    if transport_enum == TransportMode.FLIGHT and orig_coords is not None and dest_coords is not None:
        air_km = round(haversine_km(orig_coords[0], orig_coords[1], dest_coords[0], dest_coords[1]), 1)
        flight_min = max(60, round((air_km / 700.0) * 60)) + 90
        source = "flight_estimate"
        sample_flight: Optional[Dict[str, Any]] = None

        if state.start_date is not None:
            orig_iata = resolve_airport_iata(origin)
            dest_iata = resolve_airport_iata(dest)
            if orig_iata and dest_iata and orig_iata != dest_iata:
                f_svc = flight_service or FlightService()
                try:
                    flight_snap = await asyncio.wait_for(
                        f_svc.search_flights(
                            orig_iata,
                            dest_iata,
                            state.start_date.isoformat(),
                            currency="VND",
                            adults=1,
                            limit=3,
                            timeout=3.5,
                        ),
                        timeout=4.0,
                    )
                    flights_list = flight_snap.get("flights") if isinstance(flight_snap, dict) else None
                    if flight_snap.get("available") and flights_list:
                        top = flights_list[0]
                        live_dur = top.get("duration_minutes")
                        if isinstance(live_dur, (int, float)) and live_dur > 0:
                            flight_min = max(60, int(round(live_dur))) + 90
                            source = "live_flight_schedule"
                        sample_flight = {
                            "airlines": top.get("airlines"),
                            "flight_numbers": top.get("flight_numbers"),
                            "departure_time": top.get("departure_time"),
                            "arrival_time": top.get("arrival_time"),
                            "duration_minutes": live_dur,
                            "price": top.get("price"),
                            "currency": top.get("currency", "VND"),
                        }
                except Exception as exc:
                    logger.info(
                        "Intercity live flight lookup skipped for %s -> %s: %s",
                        orig_iata,
                        dest_iata,
                        exc,
                    )

        hours, mins = divmod(flight_min, 60)
        dur_text = f"{hours} giờ {mins} phút" if hours else f"{mins} phút"
        out: Dict[str, Any] = {
            "origin_city": origin,
            "destination": dest,
            "route_mode": "flight",
            "transport_mode": TransportMode.FLIGHT.value,
            "distance_km": air_km,
            "duration_minutes": flight_min,
            "duration_text": dur_text,
            "origin_lat": orig_coords[0],
            "origin_lng": orig_coords[1],
            "dest_lat": dest_coords[0],
            "dest_lng": dest_coords[1],
            "source": source,
        }
        if sample_flight is not None:
            out["sample_flight"] = sample_flight
        return out

    geo = geo_service or GeoMasterService()
    origin_arg = f"{orig_coords[0]},{orig_coords[1]}" if orig_coords is not None else origin
    dest_arg = f"{dest_coords[0]},{dest_coords[1]}" if dest_coords is not None else dest
    near_lat = orig_coords[0] if orig_coords is not None else 21.0285
    near_lng = orig_coords[1] if orig_coords is not None else 105.8542

    try:
        resp = await asyncio.wait_for(
            geo.compute_route(
                origin_arg,
                dest_arg,
                mode=route_mode,
                near_lat=float(near_lat),
                near_lng=float(near_lng),
            ),
            timeout=4.0,
        )
        if resp.distance_km is not None and resp.duration_minutes is not None:
            dur_min = max(15, round(float(resp.duration_minutes)))
            dist_km = round(float(resp.distance_km), 2)
            hours, mins = divmod(dur_min, 60)
            dur_text = resp.duration_text or (f"{hours} giờ {mins} phút" if hours else f"{mins} phút")
            return {
                "origin_city": origin,
                "destination": dest,
                "route_mode": route_mode,
                "transport_mode": transport_enum.value,
                "distance_km": dist_km,
                "duration_minutes": dur_min,
                "duration_text": dur_text,
                "origin_lat": orig_coords[0] if orig_coords else None,
                "origin_lng": orig_coords[1] if orig_coords else None,
                "dest_lat": dest_coords[0] if dest_coords else None,
                "dest_lng": dest_coords[1] if dest_coords else None,
                "source": "gmaps_directions",
            }
    except Exception as exc:
        logger.warning(
            "Intercity compute_route failed for %s -> %s (mode=%s): %s; falling back to Haversine.",
            origin,
            dest,
            route_mode,
            exc,
        )

    if orig_coords is not None and dest_coords is not None:
        fallback = _estimate_mode_aware_haversine_route(
            orig_coords[0],
            orig_coords[1],
            dest_coords[0],
            dest_coords[1],
            route_mode,
        )
        return {
            "origin_city": origin,
            "destination": dest,
            "route_mode": route_mode,
            "transport_mode": transport_enum.value,
            "distance_km": fallback["distance_km"],
            "duration_minutes": max(15, int(fallback["duration_minutes"])),
            "duration_text": fallback["duration_text"],
            "origin_lat": orig_coords[0],
            "origin_lng": orig_coords[1],
            "dest_lat": dest_coords[0],
            "dest_lng": dest_coords[1],
            "source": "haversine_fallback",
        }
    return None


def _extract_assistant_text(content: Sequence[Any]) -> str:
    for item in content:
        if isinstance(item, Message) and item.role == "assistant":
            return item.content
    return ""


class AgentWorkerRuntime:
    """Orchestrates TwoPhaseStateMachine, Phase 1/2/Adapt nodes, DAL checkpoints, and metrics."""

    def __init__(
        self,
        *,
        model: LLMModelAbstraction,
        checkpoint_dal: AgentCheckpointDAL,
        macro_node: Optional[MacroPlannerNode] = None,
        micro_node: Optional[MicroCuratorNode] = None,
        adaptive_node: Optional[AdaptiveReplannerNode] = None,
        state_machine: Optional[TwoPhaseStateMachine] = None,
        plan_persistence: Optional[AgentPlanPersistenceService] = None,
        session_factory: Optional[Callable[[], Any]] = None,
    ) -> None:
        self.model = model
        self.checkpoint_dal = checkpoint_dal
        self.session_factory = session_factory
        self._explicit_macro_node = macro_node
        self._explicit_micro_node = micro_node
        self._explicit_adaptive_node = adaptive_node
        self._custom_state_machine = state_machine is not None
        self.macro_node = macro_node or MacroPlannerNode(model=model)
        self.micro_node = micro_node or MicroCuratorNode(model=model)
        self.adaptive_node = adaptive_node or AdaptiveReplannerNode(model=model)
        self.state_machine = state_machine or TwoPhaseStateMachine(
            model=model,
            macro_tools=build_macro_toolkit(session_factory=session_factory),
            tools=build_micro_toolkit(session_factory=session_factory),
            finalized_tools=build_finalized_toolkit(session_factory=session_factory),
            macro_handler=macro_node,
            micro_handler=micro_node,
            finalized_handler=adaptive_node,
        )
        self.plan_persistence = plan_persistence or (
            AgentPlanPersistenceService() if session_factory is not None else None
        )
        qa_map_verifier = MapVerifierService(require_verified_hours=False)
        qa_geo_clustering = GeoClusteringService(
            geo_service=GeoMasterService(),
            category_aware=True,
        )
        self.qa_tools = [
            *build_chat_qa_toolkit(session_factory=session_factory),
            build_upsert_checklist_items_tool(session_factory),
            build_update_trip_facts_tool(),
            build_upsert_macro_proposal_tool(session_factory),
            build_upsert_day_theme_option_tool(session_factory),
            build_add_stop_candidate_option_tool(session_factory),
            build_insert_plan_stop_tool(
                session_factory,
                map_verifier=qa_map_verifier,
                geo_clustering=qa_geo_clustering,
            ),
            build_update_open_stop_tool(
                session_factory,
                map_verifier=qa_map_verifier,
                geo_clustering=qa_geo_clustering,
            ),
            build_adapt_finalized_stop_tool(
                session_factory,
                map_verifier=qa_map_verifier,
            ),
        ]

    @classmethod
    def from_default_settings(cls) -> AgentWorkerRuntime:
        """Build runtime wired to configured OpenAI-compatible providers and Supabase DAL."""
        model = LLMModelAbstraction.from_settings()
        return cls(
            model=model,
            checkpoint_dal=AgentCheckpointDAL(),
            session_factory=AsyncSessionLocal,
        )

    async def _record_metrics(
        self,
        *,
        agent_name: str,
        usage_records: Sequence[Dict[str, Any]],
        tracker: LatencyTracker,
        status: str,
        event_id: str,
        user_id: Optional[str],
    ) -> None:
        total_duration_ms = tracker.finish()
        input_tokens = sum(int(r.get("input_tokens") or 0) for r in usage_records)
        cached_input_tokens = sum(int(r.get("cached_input_tokens") or 0) for r in usage_records)
        output_tokens = sum(int(r.get("output_tokens") or 0) for r in usage_records)
        cache_hit_ratio_pct = (
            round((cached_input_tokens / input_tokens) * 100.0, 1) if input_tokens > 0 else 0.0
        )
        logger.info(
            "agent_metrics event_id=%s agent=%s status=%s input_tokens=%d cached_input_tokens=%d "
            "cache_hit_ratio_pct=%.1f output_tokens=%d ttft_ms=%s total_duration_ms=%d",
            event_id,
            agent_name,
            status,
            input_tokens,
            cached_input_tokens,
            cache_hit_ratio_pct,
            output_tokens,
            tracker.ttft_ms,
            total_duration_ms,
        )
        if self.session_factory is None:
            return
        try:
            async with self.session_factory() as db_session:
                await MetricsLogger.log_agent_metrics(
                    db_session,
                    agent_name=agent_name,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    ttft_ms=tracker.ttft_ms,
                    total_duration_ms=total_duration_ms,
                    status=status,
                    user_id=user_id,
                    event_id=event_id,
                )
        except Exception as exc:
            logger.warning("Skipping worker metrics persistence for %s: %s", event_id, exc)

    @staticmethod
    async def _flush_room_ui_broadcasts(event_id: str, state: AgentState) -> None:
        """Broadcast any queued AI UI mutations (`room:state_updated` / `plan:updated`) with user_id='ai_agent'."""
        desires = dict(state.user_desires or {})
        queued = desires.pop("room_ui_broadcasts", None)
        if not queued or not isinstance(queued, list):
            return
        state.user_desires = desires
        for item in queued:
            if not isinstance(item, dict):
                continue
            evt_type = item.get("event_type")
            evt_payload = item.get("payload")
            if isinstance(evt_type, str) and isinstance(evt_payload, dict):
                await publish_room_event(
                    room_id=event_id,
                    event_type=evt_type,
                    user_id="ai_agent",
                    payload=evt_payload,
                )

    async def _persist_with_session(
        self,
        event_id: str,
        fn: Callable[[Any], Any],
    ) -> Any:
        """Run best-effort SQLAlchemy persistence without failing Redis Pub/Sub delivery."""
        if self.session_factory is None or self.plan_persistence is None:
            return None
        try:
            async with self.session_factory() as db_session:
                return await fn(db_session)
        except Exception as exc:
            logger.warning("Skipping worker DB persistence for %s: %s", event_id, exc)
            return None

    async def _hydrate_state_from_db(
        self,
        event_id: str,
        state: AgentState,
    ) -> AgentState:
        """Load authoritative room/member/plan/chat facts from PostgreSQL into AgentState."""
        if self.session_factory is None:
            return state
        try:
            async with self.session_factory() as db_session:
                snapshot = await AgentContextLoader.load_room_context(db_session, event_id)
                if snapshot is not None:
                    return AgentContextLoader.hydrate_agent_state(state, snapshot)
        except Exception as exc:
            logger.warning("Skipping DB context hydration for %s: %s", event_id, exc)
        return state

    async def execute_task(
        self,
        *,
        event_id: str,
        task_type: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Dispatch a Redis Streams task through the appropriate AI agent workflow."""
        kind = (task_type or "").strip().upper()
        user_id = str(payload["user_id"]) if payload.get("user_id") else None
        plan_id = str(payload["plan_id"]) if payload.get("plan_id") else None
        raw_content = str(payload.get("content") or payload.get("prompt") or "")
        tracker = LatencyTracker()

        if kind == "SYNC_LOCKS":
            macro_flag = (
                payload["macro_locked"]
                if isinstance(payload.get("macro_locked"), bool)
                else None
            )
            final_flag = (
                payload["final_locked"]
                if isinstance(payload.get("final_locked"), bool)
                else None
            )
            try:
                record = await self.checkpoint_dal.sync_consensus_locks(
                    event_id,
                    macro_locked=macro_flag,
                    final_locked=final_flag,
                    metadata={"task_type": task_type},
                )
            except CheckpointNotFoundError:
                init_state = build_initial_agent_state(event_id, payload)
                next_macro = bool(macro_flag) if macro_flag is not None else False
                next_final = bool(final_flag) if final_flag is not None else False
                if next_final and not next_macro:
                    next_macro = True
                next_phase = (
                    AgentPhase.FINALIZED
                    if next_final
                    else AgentPhase.MICRO_CURATION
                    if next_macro
                    else AgentPhase.MACRO_PLANNING
                )
                record = await self.checkpoint_dal.save_checkpoint(
                    init_state.model_copy(
                        update={
                            "macro_locked": next_macro,
                            "final_locked": next_final,
                            "phase": next_phase,
                        }
                    ),
                    metadata={"task_type": task_type},
                )
            return {
                "event_type": "ai:sync_locks:ack",
                "status": "completed",
                "phase": record.phase.value,
                "checkpoint_version": record.version,
                "macro_locked": record.macro_locked,
                "final_locked": record.final_locked,
            }

        if kind == "AGENT_QA":
            qa_max_length = (
                2000 if payload.get("feedback_type") else MAX_CHAT_MESSAGE_LENGTH
            )
            try:
                clean_content = sanitize_ai_prompt(raw_content, max_length=qa_max_length)
            except ValueError as exc:
                logger.warning(
                    "AGENT_QA prompt rejected for event_id=%s: %s", event_id, exc
                )
                return {
                    "event_type": "chat:message",
                    "status": "error",
                    "execution_status": "error",
                    "answer": f"Không thể xử lý yêu cầu này: {exc}",
                    "error_message": str(exc),
                }
            # Build context from DB + latest checkpoint (including execution metadata) + recent chat.
            qa_state = build_initial_agent_state(event_id, payload)
            last_execution_status: Optional[str] = None
            try:
                latest_record = await self.checkpoint_dal.load_latest_checkpoint(event_id)
                if latest_record is not None and isinstance(
                    getattr(latest_record, "state", None), AgentState
                ):
                    qa_state = latest_record.state.model_copy(deep=True)
                    if isinstance(latest_record.metadata, dict):
                        raw_exec_status = latest_record.metadata.get("execution_status")
                        if raw_exec_status is not None:
                            last_execution_status = str(raw_exec_status)
                else:
                    latest_ckpt = await self.checkpoint_dal.load_latest_state(event_id)
                    if isinstance(latest_ckpt, AgentState):
                        qa_state = latest_ckpt.model_copy(deep=True)
            except Exception as exc:
                logger.debug("Skipping checkpoint read for AGENT_QA %s: %s", event_id, exc)
            qa_state = await self._hydrate_state_from_db(event_id, qa_state)

            qa_contents: List[Any] = []
            recent_chat = (qa_state.user_desires or {}).get("recent_chat")
            if isinstance(recent_chat, list):
                for item in compact_chat_history_messages(recent_chat[-10:]):
                    role_str = "assistant" if str(item.get("role")).upper() == "AI" else "user"
                    msg_text = str(item["content"])
                    if role_str == "user":
                        author = str(item.get("author") or "").strip()
                        if author and author.upper() not in ("USER", "AI", "SYSTEM"):
                            msg_text = f"[{author}]: {msg_text}"
                    qa_contents.append(Message(role=role_str, content=msg_text))

            reply_to = payload.get("reply_to") if isinstance(payload.get("reply_to"), dict) else None
            speaker_name = str(
                payload.get("author_name")
                or (
                    payload.get("metadata").get("author_name")
                    if isinstance(payload.get("metadata"), dict)
                    else ""
                )
                or ""
            ).strip()
            effective_qa_prompt = clean_content
            if speaker_name and speaker_name.upper() not in ("USER", "AI", "SYSTEM"):
                effective_qa_prompt = f"[{speaker_name}]: {effective_qa_prompt}"
            if reply_to and reply_to.get("preview"):
                effective_qa_prompt = (
                    f"[Đang trả lời tin nhắn của {reply_to.get('author_name', '@TripMate')}: "
                    f"\"{reply_to['preview']}\"]\n{effective_qa_prompt}"
                )
            qa_contents.append(Message(role="user", content=effective_qa_prompt))

            active_summary = (qa_state.user_desires or {}).get("active_plan_summary")
            qa_active_summary = active_summary
            if isinstance(active_summary, dict) and isinstance(active_summary.get("stops"), list):
                localized_stops: List[Dict[str, Any]] = []
                for s in active_summary["stops"]:
                    if not isinstance(s, dict):
                        continue
                    s_copy = dict(s)
                    for tk in ("start_time", "end_time"):
                        raw_t = s_copy.get(tk)
                        if isinstance(raw_t, str) and raw_t.strip():
                            try:
                                dt = datetime.fromisoformat(raw_t.strip().replace("Z", "+00:00"))
                                dt_vn = (
                                    dt.replace(tzinfo=VN_TIMEZONE)
                                    if dt.tzinfo is None
                                    else dt.astimezone(VN_TIMEZONE)
                                )
                                s_copy[tk] = dt_vn.isoformat(timespec="seconds")
                            except ValueError:
                                pass
                    localized_stops.append(s_copy)
                qa_active_summary = {**active_summary, "stops": localized_stops}
            resolved_stops_count = (
                len(qa_state.plan_stops)
                if qa_state.plan_stops
                else (
                    int(active_summary.get("stops_count") or 0)
                    if isinstance(active_summary, dict)
                    else 0
                )
            )
            now_ctx = get_vietnam_now_context()
            qa_stage, stage_instructions, allowed_write_tools = resolve_qa_stage(qa_state)
            allowed_qa_names = (
                READ_ONLY_QA_TOOL_NAMES
                | SHARED_QA_ROOM_WRITE_TOOL_NAMES
                | allowed_write_tools
            )
            active_qa_tools = [t for t in self.qa_tools if t.name in allowed_qa_names]

            # Issue 82: Equip Stage 3 AGENT_QA with authoritative open_stops_count & next_slot_target
            # when open_stops_count == 0 so the LLM can answer questions OR insert the next stop cleanly.
            stage3_extra: Dict[str, Any] = {}
            if qa_stage == "stage3_detailed":
                stage3_active_stops = [
                    s
                    for s in qa_state.plan_stops
                    if s.stop_status
                    not in (StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE)
                ]
                if stage3_active_stops:
                    open_stops_count = sum(
                        1
                        for s in stage3_active_stops
                        if s.stop_status
                        in (StopStatus.VOTING_OPEN, StopStatus.INITIAL_PROPOSED)
                    )
                elif isinstance(qa_active_summary, dict) and isinstance(
                    qa_active_summary.get("stops"), list
                ):
                    open_stops_count = sum(
                        1
                        for s in qa_active_summary["stops"]
                        if isinstance(s, dict)
                        and str(s.get("stop_status") or "").upper()
                        in (StopStatus.VOTING_OPEN.value, StopStatus.INITIAL_PROPOSED.value)
                    )
                else:
                    open_stops_count = 0
                stage3_extra["open_stops_count"] = open_stops_count
                if open_stops_count == 0:
                    spent_vnd = sum(
                        (s.estimated_cost + s.transit_cost for s in stage3_active_stops),
                        Decimal("0"),
                    )
                    budget_limit = qa_state.effective_total_budget()
                    remaining_vnd = (
                        max(Decimal("0"), budget_limit - spent_vnd)
                        if budget_limit is not None
                        else None
                    )
                    stage3_extra["next_slot_target"] = _compute_next_slot_target(
                        qa_state,
                        stage3_active_stops,
                        remaining_vnd=remaining_vnd,
                    )
                    if qa_state.daily_themes:
                        stage3_extra["daily_themes"] = [
                            t.model_dump(mode="json") for t in qa_state.daily_themes
                        ]

            qa_context_payload: Dict[str, Any] = {
                "event_id": qa_state.event_id,
                "qa_stage": qa_stage,
                "phase": qa_state.phase.value,
                "macro_locked": qa_state.macro_locked,
                "final_locked": qa_state.final_locked,
                "plan_stage": (qa_state.user_desires or {}).get("plan_stage"),
                "group_readiness": (qa_state.user_desires or {}).get("group_readiness"),
                "plan_stops_count": resolved_stops_count,
                "last_execution_status": last_execution_status,
                "destination": qa_state.destination,
                "scope": qa_state.scope.value if qa_state.scope else None,
                "start_date": qa_state.start_date.isoformat() if qa_state.start_date else None,
                "end_date": qa_state.end_date.isoformat() if qa_state.end_date else None,
                "duration_days": (qa_state.user_desires or {}).get("duration_days"),
                "group_size": qa_state.group_size,
                "members": (qa_state.user_desires or {}).get("members"),
                "total_budget": str(qa_state.effective_total_budget())
                if qa_state.effective_total_budget() is not None
                else None,
                "origin_city": qa_state.origin_city,
                "transit_info": qa_state.transit_info.model_dump(mode="json")
                if qa_state.transit_info
                else None,
                "pending_questions": qa_state.pending_questions,
                "missing_fields": qa_state.missing_fields,
                "dietary_preferences": qa_state.dietary_preferences,
                "prep_state": (qa_state.user_desires or {}).get("prep_state"),
                "active_plan_summary": qa_active_summary,
            }
            if stage3_extra:
                qa_context_payload.update(stage3_extra)
            qa_context_json = json.dumps(
                qa_context_payload,
                ensure_ascii=False,
                separators=(",", ":"),
            )
            qa_tool_defs = [
                t.tool_definition for t in active_qa_tools if t.tool_definition is not None
            ]
            qa_tools_by_name = {t.name: t for t in active_qa_tools}

            usage: List[Dict[str, Any]] = []
            qa_trace: List[str] = []
            answer_text = ""
            last_provider: Optional[str] = None
            last_model: Optional[str] = None
            qa_had_error = False
            qa_error_detail: Optional[str] = None
            for _step in range(8):
                qa_request = LlmRequest(
                    instructions=[
                        f"{BASE_QA_INSTRUCTIONS}\n\n{stage_instructions}",
                        f"Real Room Context:\n{qa_context_json}",
                        f"Current Local Time ({now_ctx['timezone']}, UTC{now_ctx['utc_offset']}): "
                        f"{now_ctx['human_vi']} (ISO: {now_ctx['iso_datetime']})",
                    ],
                    contents=qa_contents,
                    tools=qa_tool_defs,
                    tool_choice="auto" if qa_tool_defs else None,
                )
                try:
                    llm_response = await self.model.generate(qa_request)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    qa_had_error = True
                    qa_error_detail = f"{type(exc).__name__}: {exc}"
                    logger.warning(
                        "AGENT_QA model error event_id=%s step=%d: %s",
                        event_id,
                        _step,
                        qa_error_detail,
                    )
                    answer_text = (
                        "Xin lỗi, @TripMate AI đang gặp sự cố kết nối tạm thời nên chưa thể trả lời "
                        "lượt này. Bạn thử gửi lại sau giây lát giúp mình nhé!"
                    )
                    break
                last_provider = llm_response.provider
                last_model = llm_response.model
                if llm_response.usage_metadata:
                    usage.append(llm_response.usage_metadata)
                log_step_token_attribution(
                    event_id=event_id,
                    agent_name="tripmate_qa",
                    step=_step + 1,
                    request=qa_request,
                    usage_metadata=llm_response.usage_metadata,
                )

                tool_calls = [c for c in llm_response.content if isinstance(c, ToolCall)]
                if not tool_calls:
                    answer_text = _extract_assistant_text(llm_response.content)
                    break

                qa_contents.extend(llm_response.content)
                for tc in tool_calls:
                    t_start = time.perf_counter()
                    tool_obj = qa_tools_by_name.get(tc.name)
                    if tool_obj is None:
                        dur_ms = int((time.perf_counter() - t_start) * 1000)
                        logger.info(
                            "agent_qa_tool_call event_id=%s tool=%s status=not_found duration_ms=%d",
                            event_id,
                            tc.name,
                            dur_ms,
                        )
                        qa_trace.append(f"{tc.name} -> not_found ({dur_ms}ms)")
                        qa_contents.append(
                            ToolResult(
                                tool_call_id=tc.tool_call_id,
                                name=tc.name,
                                status="error",
                                content=[f"Tool '{tc.name}' is not available in read-only Q&A."],
                            )
                        )
                        continue
                    try:
                        out = await tool_obj(qa_state, **tc.arguments)
                        dur_ms = int((time.perf_counter() - t_start) * 1000)
                        logger.info(
                            "agent_qa_tool_call event_id=%s tool=%s status=success duration_ms=%d",
                            event_id,
                            tc.name,
                            dur_ms,
                        )
                        qa_trace.append(f"{tc.name} -> ok ({dur_ms}ms)")
                        qa_contents.append(
                            ToolResult(
                                tool_call_id=tc.tool_call_id,
                                name=tc.name,
                                status="success",
                                content=[out],
                            )
                        )
                    except Exception as exc:
                        dur_ms = int((time.perf_counter() - t_start) * 1000)
                        logger.info(
                            "agent_qa_tool_call event_id=%s tool=%s status=error duration_ms=%d error=%s",
                            event_id,
                            tc.name,
                            dur_ms,
                            str(exc)[:180],
                        )
                        qa_trace.append(f"{tc.name} -> error ({dur_ms}ms)")
                        qa_contents.append(
                            ToolResult(
                                tool_call_id=tc.tool_call_id,
                                name=tc.name,
                                status="error",
                                content=[f"Error executing '{tc.name}': {exc}"],
                            )
                        )

            if not answer_text.strip():
                answer_text = (
                    "Xin lỗi, @TripMate AI tạm thời chưa tổng hợp được câu trả lời cho lượt này. "
                    "Bạn thử hỏi lại ngắn gọn hơn giúp mình nhé!"
                )

            # Issue 32 & 44: If AGENT_QA called `update_trip_facts`, persist confirmed facts to DB
            # and immediately broadcast `room:state_updated` with user_id="ai_agent" so Prep Form updates live.
            if (qa_state.user_desires or {}).get("confirmed_facts_updated"):
                updated_prep = await self._persist_with_session(
                    event_id,
                    lambda db: self.plan_persistence.sync_confirmed_facts_to_room(  # type: ignore[union-attr]
                        db, event_id, qa_state
                    ),
                )
                if isinstance(updated_prep, dict) and updated_prep:
                    await publish_room_event(
                        room_id=event_id,
                        event_type="room:state_updated",
                        user_id="ai_agent",
                        payload={
                            "event_id": event_id,
                            "prep_state": updated_prep,
                        },
                    )
                cleaned_qa_desires = dict(qa_state.user_desires or {})
                cleaned_qa_desires.pop("confirmed_facts_updated", None)
                qa_state.user_desires = cleaned_qa_desires

            # Issue 45: Broadcast any live proposal / day-theme / stop-candidate mutations
            await self._flush_room_ui_broadcasts(event_id, qa_state)

            qa_reply_metadata: Dict[str, Any] = {
                "provider": last_provider,
                "model": last_model,
                "agentTrace": qa_trace,
            }
            if qa_had_error:
                qa_reply_metadata["execution_status"] = "error"
                if qa_error_detail:
                    qa_reply_metadata["technical_error"] = qa_error_detail[:300]

            saved_msg = await self._persist_with_session(
                event_id,
                lambda db: self.plan_persistence.persist_agent_chat_reply(  # type: ignore[union-attr]
                    db,
                    event_id,
                    answer_text,
                    metadata=qa_reply_metadata,
                ),
            )
            await self._record_metrics(
                agent_name="tripmate_qa",
                usage_records=usage,
                tracker=tracker,
                status="ERROR" if qa_had_error else "SUCCESS",
                event_id=event_id,
                user_id=user_id,
            )
            qa_result: Dict[str, Any] = {
                "event_type": "chat:message",
                "status": "error" if qa_had_error else "completed",
                "answer": answer_text,
                "provider": last_provider,
                "model": last_model,
                "agentTrace": qa_trace,
            }
            if qa_had_error:
                qa_result["execution_status"] = "error"
                qa_result["error_message"] = qa_error_detail
            if saved_msg is not None and getattr(saved_msg, "id", None):
                qa_result["chat_message_id"] = saved_msg.id
                qa_result["message_id"] = saved_msg.id
            return qa_result

        if kind == "ADAPT_STOP":
            state, _recovered = await self.checkpoint_dal.recover_or_initialize_state(
                event_id,
                default_factory=lambda: build_initial_agent_state(event_id, payload),
            )
            state = await self._hydrate_state_from_db(event_id, state)
            trigger = AdaptationTrigger(
                target_place_ref_id=payload.get("target_place_ref_id"),
                target_day=payload.get("target_day"),
                target_order_index=payload.get("target_order_index"),
                current_lat=payload.get("current_lat"),
                current_lng=payload.get("current_lng"),
                reason=payload.get("reason"),
                require_indoor=payload.get("require_indoor"),
            )

            adapt_trace: List[str] = []
            if self._explicit_adaptive_node is not None:
                updated_state, adaptation = await self._explicit_adaptive_node.adapt_single_stop(
                    state,
                    user_input=raw_content,
                    trigger=trigger,
                )
                usage_records = list(self._explicit_adaptive_node.last_usage_records)
            else:
                # Native ReAct Phase 3 loop: let the agent inspect weather, search places,
                # ask_user if target stop or location is unclear, or commit_stop_adaptation.
                adapt_state = state.model_copy(
                    update={
                        "macro_locked": True,
                        "final_locked": True,
                        "phase": AgentPhase.FINALIZED,
                        "user_desires": {
                            **state.user_desires,
                            "adaptation_trigger": trigger.model_dump(mode="json", exclude_none=True),
                        },
                    }
                )
                adapt_prompt = raw_content or (
                    f"Adapt a single itinerary stop (reason: {trigger.reason or 'user request'})."
                )
                exec_result = await self.state_machine.run(adapt_state, user_input=adapt_prompt)
                usage_records = list(exec_result.usage_records)
                adapt_trace = list(exec_result.agent_trace)

                if exec_result.status == "awaiting_user_input":
                    record = await self.checkpoint_dal.save_checkpoint(
                        exec_result.state,
                        metadata={
                            "task_type": task_type,
                            "execution_status": "awaiting_user_input",
                            "missing_fields": exec_result.missing_fields,
                        },
                    )
                    question_text = (
                        exec_result.pending_question
                        or (exec_result.output if isinstance(exec_result.output, str) else "")
                        or "Bạn muốn thay đổi điểm dừng nào hoặc nhóm đang ở khu vực nào?"
                    )
                    saved_q = await self._persist_with_session(
                        event_id,
                        lambda db: self.plan_persistence.persist_agent_chat_reply(  # type: ignore[union-attr]
                            db,
                            event_id,
                            question_text,
                            metadata={
                                "awaiting_user_input": True,
                                "missing_fields": list(exec_result.missing_fields),
                                "suggested_options": list(exec_result.suggested_options),
                                "checkpoint_version": record.version,
                                "agentTrace": adapt_trace,
                            },
                        ),
                    )
                    await self._record_metrics(
                        agent_name="tripmate_adaptive_replanner",
                        usage_records=usage_records,
                        tracker=tracker,
                        status="SUCCESS",
                        event_id=event_id,
                        user_id=user_id,
                    )
                    ask_res: Dict[str, Any] = {
                        "event_type": "chat:message",
                        "status": "awaiting_user_input",
                        "execution_status": "awaiting_user_input",
                        "awaiting_user_input": True,
                        "phase": exec_result.state.phase.value,
                        "checkpoint_version": record.version,
                        "question": question_text,
                        "answer": question_text,
                        "missing_fields": list(exec_result.missing_fields),
                        "suggested_options": list(exec_result.suggested_options),
                        "agentTrace": adapt_trace,
                    }
                    if saved_q is not None and getattr(saved_q, "id", None):
                        ask_res["chat_message_id"] = saved_q.id
                        ask_res["message_id"] = saved_q.id
                    return ask_res

                updated_state = exec_result.state
                raw_adapt = (updated_state.user_desires or {}).get("last_adaptation")
                if not isinstance(raw_adapt, dict):
                    record = await self.checkpoint_dal.save_checkpoint(
                        updated_state,
                        metadata={"task_type": task_type, "execution_status": exec_result.status},
                    )
                    fallback_text = (
                        (exec_result.output if isinstance(exec_result.output, str) else "")
                        or exec_result.error_message
                        or (
                            "Xin lỗi, @TripMate AI chưa thể xử lý thay đổi điểm dừng trong lượt này. "
                            "Bạn thử nêu rõ tên điểm dừng muốn đổi giúp mình nhé!"
                        )
                    )
                    saved_fallback = await self._persist_with_session(
                        event_id,
                        lambda db: self.plan_persistence.persist_agent_chat_reply(  # type: ignore[union-attr]
                            db,
                            event_id,
                            fallback_text,
                            metadata={
                                "execution_status": exec_result.status,
                                "checkpoint_version": record.version,
                                "agentTrace": adapt_trace,
                            },
                        ),
                    )
                    await self._record_metrics(
                        agent_name="tripmate_adaptive_replanner",
                        usage_records=usage_records,
                        tracker=tracker,
                        status="SUCCESS" if exec_result.status != "error" else "ERROR",
                        event_id=event_id,
                        user_id=user_id,
                    )
                    fallback_res: Dict[str, Any] = {
                        "event_type": "chat:message",
                        "status": exec_result.status,
                        "phase": updated_state.phase.value,
                        "checkpoint_version": record.version,
                        "answer": fallback_text,
                        "agentTrace": adapt_trace,
                    }
                    if saved_fallback is not None and getattr(saved_fallback, "id", None):
                        fallback_res["chat_message_id"] = saved_fallback.id
                        fallback_res["message_id"] = saved_fallback.id
                    return fallback_res
                adaptation = SingleStopAdaptationOutput.model_validate(raw_adapt)

            record = await self.checkpoint_dal.save_checkpoint(
                updated_state,
                metadata={
                    "task_type": task_type,
                    "adapted_stop": adaptation.target_place_ref_id,
                },
            )
            db_adapt = await self._persist_with_session(
                event_id,
                lambda db: self.plan_persistence.sync_single_stop_adaptation_to_plan(  # type: ignore[union-attr]
                    db,
                    event_id,
                    adaptation,
                    plan_id=plan_id,
                    actor_user_id=user_id,
                ),
            )
            saved_adapt_msg = None
            if adaptation.summary and adaptation.summary.strip():
                saved_adapt_msg = await self._persist_with_session(
                    event_id,
                    lambda db: self.plan_persistence.persist_agent_chat_reply(  # type: ignore[union-attr]
                        db,
                        event_id,
                        adaptation.summary,
                        message_type=ChatMessageType.AGENT_TRIGGER,
                        metadata={
                            "adaptation": True,
                            "checkpoint_version": record.version,
                            "agentTrace": adapt_trace,
                        },
                    ),
                )
            await self._record_metrics(
                agent_name="tripmate_adaptive_replanner",
                usage_records=usage_records,
                tracker=tracker,
                status="SUCCESS",
                event_id=event_id,
                user_id=user_id,
            )
            adapt_result: Dict[str, Any] = {
                "event_type": "plan:updated",
                "status": "completed",
                "phase": updated_state.phase.value,
                "checkpoint_version": record.version,
                "summary": adaptation.summary,
                "adaptation": adaptation.to_stop_adaptation_request().model_dump(mode="json"),
                "stops_count": len(updated_state.plan_stops),
                "running_cost": str(updated_state.running_cost),
                "agentTrace": adapt_trace,
            }
            if db_adapt is not None:
                adapt_result["cloned_plan_id"] = db_adapt.cloned_plan_id
                adapt_result["new_stop_id"] = db_adapt.new_stop_id
            if saved_adapt_msg is not None and getattr(saved_adapt_msg, "id", None):
                adapt_result["chat_message_id"] = saved_adapt_msg.id
                adapt_result["message_id"] = saved_adapt_msg.id
            return adapt_result

        if kind == "POST_LOCK_NUDGE":
            return await self._execute_post_lock_nudge(
                event_id=event_id,
                plan_id=plan_id,
                locked_stop_id=str(payload.get("locked_stop_id") or "").strip(),
                user_id=user_id,
                tracker=tracker,
            )

        if kind == "CURATE_NEXT_STOP":
            try:
                return await self._execute_curate_next_stop(
                    event_id=event_id,
                    task_type=task_type,
                    payload=payload,
                    plan_id=plan_id,
                    user_id=user_id,
                    raw_content=raw_content,
                    tracker=tracker,
                )
            finally:
                await release_curate_next_stop_lock(event_id, plan_id)

        # Default: Two-Phase State Machine (GENERATE_PLAN, MACRO_PLAN, MICRO_CURATION)
        state, _recovered = await self.checkpoint_dal.recover_or_initialize_state(
            event_id,
            default_factory=lambda: build_initial_agent_state(event_id, payload),
        )
        state = await self._hydrate_state_from_db(event_id, state)

        # Issue 67: Enforce Stage 1 -> Stage 2 readiness gate on chat-triggered GENERATE_PLAN / MACRO_PLAN.
        # If the room is still in Stage 1 ("empty") with unready members, redirect cleanly to Stage 1
        # AGENT_QA (where `update_trip_facts` is allowed so shared facts are saved, while Stage 2
        # proposal creation is blocked and unready members are reminded to click 'Xác nhận sẵn sàng').
        if (
            kind in ("GENERATE_PLAN", "MACRO_PLAN")
            and not state.macro_locked
            and not bool(payload.get("macro_locked"))
        ):
            stage1_desires = state.user_desires or {}
            stage1_plan_stage = str(stage1_desires.get("plan_stage") or "empty").strip().lower()
            stage1_readiness = stage1_desires.get("group_readiness")
            if (
                stage1_plan_stage in ("", "empty")
                and isinstance(stage1_readiness, dict)
                and int(stage1_readiness.get("total_members") or 0) > 0
                and not bool(stage1_readiness.get("all_members_ready", True))
            ):
                return await self.execute_task(
                    event_id=event_id,
                    task_type="AGENT_QA",
                    payload=payload,
                )
        updates: Dict[str, Any] = {}
        clean_dest = clean_optional_text(payload.get("destination"))
        if clean_dest:
            updates["destination"] = clean_dest[:255]
        clean_origin = clean_optional_text(payload.get("origin_city"))
        if clean_origin:
            updates["origin_city"] = clean_origin[:255]
        parsed_start = _parse_iso_date(payload.get("start_date"))
        parsed_end = _parse_iso_date(payload.get("end_date"))
        if parsed_start is not None:
            updates["start_date"] = parsed_start
        if parsed_end is not None:
            updates["end_date"] = parsed_end
        parsed_scope = _parse_event_scope(payload.get("scope"), parsed_start, parsed_end)
        if parsed_scope is not None:
            updates["scope"] = parsed_scope
        parsed_tier = _parse_budget_tier(payload.get("budget_tier"))
        if parsed_tier is not None:
            updates["budget_tier"] = parsed_tier
        parsed_budget = _parse_optional_decimal(
            payload.get("total_budget") or payload.get("max_budget_vnd")
        )
        if parsed_budget is not None:
            updates["total_budget"] = parsed_budget
        if payload.get("group_size") is not None:
            try:
                updates["group_size"] = max(1, min(50, int(payload["group_size"])))
            except (TypeError, ValueError):
                pass
        if isinstance(payload.get("dietary_preferences"), dict):
            merged_dietary = dict(state.dietary_preferences)
            merged_dietary.update(payload["dietary_preferences"])
            updates["dietary_preferences"] = merged_dietary
        merged_desires = dict(state.user_desires)
        for desire_key in ("transit_mode", "is_transit_prebooked", "duration_days"):
            if payload.get(desire_key) is not None:
                merged_desires[desire_key] = payload[desire_key]
        if merged_desires != state.user_desires:
            updates["user_desires"] = merged_desires
        if isinstance(payload.get("macro_locked"), bool):
            updates["macro_locked"] = payload["macro_locked"]
        if isinstance(payload.get("final_locked"), bool):
            updates["final_locked"] = payload["final_locked"]
        if updates:
            eff_start = updates.get("start_date", state.start_date)
            eff_end = updates.get("end_date", state.end_date)
            if eff_start and eff_end and eff_end < eff_start:
                updates["end_date"] = eff_start
            state = state.model_copy(update=updates)

        prev_themes_dump = [t.model_dump(mode="json") for t in state.daily_themes]
        prev_stops_dump = [s.model_dump(mode="json") for s in state.plan_stops]

        effective_user_input = raw_content
        reply_to = payload.get("reply_to") if isinstance(payload.get("reply_to"), dict) else None
        max_turn_input_length = (
            2000 if payload.get("feedback_type") else MAX_CHAT_MESSAGE_LENGTH
        )
        if reply_to and reply_to.get("preview") and raw_content:
            effective_user_input = (
                f"[Đang trả lời tin nhắn của {reply_to.get('author_name', '@TripMate')}: "
                f"\"{reply_to['preview']}\"]\n{raw_content}"
            )
            max_turn_input_length = max(max_turn_input_length, 2000)

        exec_result = await self.state_machine.run(
            state,
            user_input=effective_user_input,
            max_input_length=max_turn_input_length,
        )

        # Issue 16 & 44: Sync confirmed partial trip facts (update_trip_facts) back to core.events & prep_state
        # and broadcast `room:state_updated` with user_id="ai_agent" so Prep Form updates live.
        if (exec_result.state.user_desires or {}).get("confirmed_facts_updated"):
            updated_prep = await self._persist_with_session(
                event_id,
                lambda db: self.plan_persistence.sync_confirmed_facts_to_room(  # type: ignore[union-attr]
                    db, event_id, exec_result.state
                ),
            )
            if isinstance(updated_prep, dict) and updated_prep:
                await publish_room_event(
                    room_id=event_id,
                    event_type="room:state_updated",
                    user_id="ai_agent",
                    payload={
                        "event_id": event_id,
                        "prep_state": updated_prep,
                    },
                )
            cleaned_desires = dict(exec_result.state.user_desires or {})
            cleaned_desires.pop("confirmed_facts_updated", None)
            exec_result.state.user_desires = cleaned_desires

        # Issue 45: Broadcast any live proposal / day-theme / stop-candidate mutations from planning turn
        await self._flush_room_ui_broadcasts(event_id, exec_result.state)

        record = await self.checkpoint_dal.save_checkpoint(
            exec_result.state,
            metadata={
                "task_type": task_type,
                "execution_status": exec_result.status,
                "missing_fields": exec_result.missing_fields,
            },
        )

        usage_records: List[Dict[str, Any]] = list(exec_result.usage_records)
        if exec_result.status == "awaiting_macro_lock":
            usage_records.extend(self.macro_node.last_usage_records)
        elif exec_result.status == "awaiting_final_lock":
            usage_records.extend(self.micro_node.last_usage_records)
        elif exec_result.status == "finalized":
            usage_records.extend(self.adaptive_node.last_usage_records)

        trace_list = list(exec_result.agent_trace)

        if exec_result.status == "awaiting_user_input":
            question_text = (
                exec_result.pending_question
                or (exec_result.output if isinstance(exec_result.output, str) else "")
                or "Mình cần thêm thông tin để lập lịch chính xác cho nhóm."
            )
            saved_q = await self._persist_with_session(
                event_id,
                lambda db: self.plan_persistence.persist_agent_chat_reply(  # type: ignore[union-attr]
                    db,
                    event_id,
                    question_text,
                    metadata={
                        "awaiting_user_input": True,
                        "missing_fields": list(exec_result.missing_fields),
                        "suggested_options": list(exec_result.suggested_options),
                        "checkpoint_version": record.version,
                        "agentTrace": trace_list,
                    },
                ),
            )
            await self._record_metrics(
                agent_name=f"tripmate_{exec_result.state.phase.value.lower()}",
                usage_records=usage_records,
                tracker=tracker,
                status="SUCCESS",
                event_id=event_id,
                user_id=user_id,
            )
            # Issue 56: If Phase 2 MICRO_CURATION paused on ask_user without committing any stops,
            # broadcast `micro_curation_failed` so the UI clears its loading spinner and offers Retry.
            if (
                exec_result.state.phase == AgentPhase.MICRO_CURATION
                and not exec_result.state.plan_stops
            ):
                await publish_room_event(
                    room_id=event_id,
                    event_type="plan:updated",
                    user_id="ai_agent",
                    payload={
                        "action": "micro_curation_failed",
                        "phase": AgentPhase.MICRO_CURATION.value,
                        "execution_status": "awaiting_user_input",
                        "stops_count": 0,
                        "plan_id": plan_id,
                        "error_message": question_text,
                    },
                )
            ask_result: Dict[str, Any] = {
                "event_type": "chat:message",
                "status": "awaiting_user_input",
                "execution_status": "awaiting_user_input",
                "awaiting_user_input": True,
                "phase": exec_result.state.phase.value,
                "checkpoint_version": record.version,
                "question": question_text,
                "answer": question_text,
                "missing_fields": list(exec_result.missing_fields),
                "suggested_options": list(exec_result.suggested_options),
                "agentTrace": trace_list,
            }
            if saved_q is not None and getattr(saved_q, "id", None):
                ask_result["chat_message_id"] = saved_q.id
                ask_result["message_id"] = saved_q.id
            return ask_result

        persisted_plan_id: Optional[str] = plan_id
        persisted_stops_count: Optional[int] = None
        new_themes_dump = [t.model_dump(mode="json") for t in exec_result.state.daily_themes]
        new_stops_dump = [s.model_dump(mode="json") for s in exec_result.state.plan_stops]
        plan_mutated = (new_themes_dump != prev_themes_dump) or (new_stops_dump != prev_stops_dump)

        if (
            exec_result.state.phase == AgentPhase.MACRO_PLANNING
            and exec_result.state.daily_themes
        ):
            saved_plan = await self._persist_with_session(
                event_id,
                lambda db: self.plan_persistence.sync_macro_draft_to_plan(  # type: ignore[union-attr]
                    db, event_id, exec_result.state, plan_id=plan_id
                ),
            )
            if saved_plan is not None and getattr(saved_plan, "id", None):
                persisted_plan_id = saved_plan.id
        elif (
            exec_result.state.phase == AgentPhase.MICRO_CURATION
            and exec_result.state.plan_stops
        ):
            saved_micro = await self._persist_with_session(
                event_id,
                lambda db: self.plan_persistence.sync_micro_stops_to_plan(  # type: ignore[union-attr]
                    db, event_id, exec_result.state, plan_id=plan_id
                ),
            )
            if saved_micro is not None:
                saved_plan, persisted_stops_count = saved_micro
                if getattr(saved_plan, "id", None):
                    persisted_plan_id = saved_plan.id

        # Issue 24 & 27: Always persist non-empty assistant replies AND clear fallback error messages
        reply_text: Optional[str] = (
            exec_result.output.strip()
            if isinstance(exec_result.output, str) and exec_result.output.strip()
            else None
        )
        if reply_text is None and exec_result.status in ("max_steps_reached", "error"):
            reply_text = (
                "Xin lỗi, @TripMate AI gặp trục trặc trong lượt xử lý này "
                "(vượt quá giới hạn bước suy luận hoặc lỗi tạm thời). "
                "Bạn thử gửi lại hoặc chia nhỏ yêu cầu giúp mình nhé!"
            )

        saved_reply_msg = None
        if reply_text:
            saved_reply_msg = await self._persist_with_session(
                event_id,
                lambda db: self.plan_persistence.persist_agent_chat_reply(  # type: ignore[union-attr]
                    db,
                    event_id,
                    reply_text,
                    message_type=(
                        ChatMessageType.AGENT_TRIGGER
                        if plan_mutated
                        else ChatMessageType.AGENT_QA
                    ),
                    metadata={
                        "phase": exec_result.state.phase.value,
                        "execution_status": exec_result.status,
                        "checkpoint_version": record.version,
                        "agentTrace": trace_list,
                    },
                ),
            )

        await self._record_metrics(
            agent_name=f"tripmate_{exec_result.state.phase.value.lower()}",
            usage_records=usage_records,
            tracker=tracker,
            status="SUCCESS" if exec_result.status != "error" else "ERROR",
            event_id=event_id,
            user_id=user_id,
        )

        # Issue 47: When Phase 2 MICRO_CURATION fails without committing stops, broadcast a structured
        # `plan:updated` failure notification so clients stop the loading spinner and show a Retry CTA.
        if (
            exec_result.state.phase == AgentPhase.MICRO_CURATION
            and exec_result.status in ("max_steps_reached", "error")
            and not exec_result.state.plan_stops
        ):
            await publish_room_event(
                room_id=event_id,
                event_type="plan:updated",
                user_id="ai_agent",
                payload={
                    "action": "micro_curation_failed",
                    "phase": AgentPhase.MICRO_CURATION.value,
                    "execution_status": exec_result.status,
                    "stops_count": 0,
                    "plan_id": persisted_plan_id,
                    "error_message": exec_result.error_message or reply_text,
                },
            )

        # Issue 24: Distinguish pure text-only / error replies as `chat:message` instead of `plan:updated`
        is_text_only_reply = (
            not plan_mutated
            and not exec_result.state.daily_themes
            and not exec_result.state.plan_stops
        ) or exec_result.status in ("max_steps_reached", "error")

        if is_text_only_reply and reply_text:
            chat_only_result: Dict[str, Any] = {
                "event_type": "chat:message",
                "status": "completed" if exec_result.status not in ("max_steps_reached", "error") else exec_result.status,
                "execution_status": exec_result.status,
                "phase": exec_result.state.phase.value,
                "checkpoint_version": record.version,
                "answer": reply_text,
                "summary": reply_text,
                "agentTrace": trace_list,
            }
            if saved_reply_msg is not None and getattr(saved_reply_msg, "id", None):
                chat_only_result["chat_message_id"] = saved_reply_msg.id
                chat_only_result["message_id"] = saved_reply_msg.id
            return chat_only_result

        phase_result: Dict[str, Any] = {
            "event_type": "plan:updated",
            "status": "completed",
            "execution_status": exec_result.status,
            "phase": exec_result.state.phase.value,
            "checkpoint_version": record.version,
            "summary": reply_text,
            "daily_themes": new_themes_dump,
            "stops_count": len(exec_result.state.plan_stops),
            "running_cost": str(exec_result.state.running_cost),
            "agentTrace": trace_list,
        }
        if persisted_plan_id is not None:
            phase_result["plan_id"] = persisted_plan_id
        if persisted_stops_count is not None:
            phase_result["persisted_stops_count"] = persisted_stops_count
        if saved_reply_msg is not None and getattr(saved_reply_msg, "id", None):
            phase_result["chat_message_id"] = saved_reply_msg.id
            phase_result["message_id"] = saved_reply_msg.id
        return phase_result

    async def _execute_curate_next_stop(
        self,
        *,
        event_id: str,
        task_type: str,
        payload: Dict[str, Any],
        plan_id: Optional[str],
        user_id: Optional[str],
        raw_content: str,
        tracker: LatencyTracker,
    ) -> Dict[str, Any]:
        """Run progressive single-stop Phase 2 curation with cross-day POI filtering (Issues 55, 56, 60)."""
        state, _recovered = await self.checkpoint_dal.recover_or_initialize_state(
            event_id,
            default_factory=lambda: build_initial_agent_state(event_id, payload),
        )
        state = await self._hydrate_state_from_db(event_id, state)

        cleaned_desires = dict(state.user_desires or {})
        cleaned_desires.pop("last_curated_stop", None)
        cleaned_desires.pop("last_curated_departure_stop", None)
        cleaned_desires.pop("pending_intercity_departure_route", None)
        state = state.model_copy(
            update={
                "macro_locked": True,
                "final_locked": False,
                "phase": AgentPhase.MICRO_CURATION,
                "user_desires": cleaned_desires,
            }
        )

        active_stops = [
            s
            for s in state.plan_stops
            if s.stop_status not in (StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE)
        ]

        # Issue 74: Pre-compute real intercity departure route on Day 1 (0 stops) for intercity trips
        intercity_departure_route: Optional[Dict[str, Any]] = None
        if len(active_stops) == 0 and _is_intercity_trip(state):
            intercity_departure_route = await _precompute_intercity_departure_route(state)
            if intercity_departure_route is not None:
                state = state.model_copy(
                    update={
                        "user_desires": {
                            **(state.user_desires or {}),
                            "pending_intercity_departure_route": intercity_departure_route,
                        }
                    }
                )
        used_place_ids = {s.place_ref_id for s in active_stops if s.place_ref_id}
        spent_vnd = sum(
            (s.estimated_cost + s.transit_cost for s in active_stops),
            Decimal("0"),
        )
        budget_limit = state.effective_total_budget()
        remaining_vnd = (
            max(Decimal("0"), budget_limit - spent_vnd)
            if budget_limit is not None
            else None
        )
        cached_pool = (state.user_desires or {}).get("cached_poi_pool")
        # Issues 60 & 62: Exclude venues already scheduled on earlier days AND balance by category
        # so cafe-heavy search results never crowd out ATTRACTION, RESTAURANT, or HOTEL entries.
        unused_cached_pool = (
            [
                poi
                for poi in cached_pool
                if isinstance(poi, dict)
                and str(poi.get("place_id") or poi.get("place_ref_id") or "") not in used_place_ids
            ]
            if isinstance(cached_pool, list)
            else []
        )
        compact_cached_pool = balance_poi_pool_by_category(
            unused_cached_pool,
            max_total=25,
            max_per_category=6,
        )
        day_category_counts: Dict[str, Dict[str, int]] = {}
        for stop in active_stops:
            day_key = str(stop.day_number)
            cat_key = stop.category.value
            day_bucket = day_category_counts.setdefault(day_key, {})
            day_bucket[cat_key] = day_bucket.get(cat_key, 0) + 1

        target_day_hint = payload.get("target_day")
        next_slot_target = _compute_next_slot_target(
            state,
            active_stops,
            target_day_hint=target_day_hint,
            remaining_vnd=remaining_vnd,
        )

        # Issue 73 & Issue 89: Inject speaker-attributed recent_chat (last 15 messages) so CURATE_NEXT_STOP
        # honors explicit group discussion while truncating verbose assistant replies older than the last 2.
        raw_recent_chat = (state.user_desires or {}).get("recent_chat")
        formatted_recent_chat: List[str] = []
        if isinstance(raw_recent_chat, list):
            for item in compact_chat_history_messages(raw_recent_chat[-15:]):
                role_upper = str(item.get("role") or "").upper()
                author = str(item.get("author") or "").strip()
                if role_upper == "AI":
                    speaker = "@TripMate"
                elif author and author.upper() not in ("USER", "AI", "SYSTEM"):
                    speaker = author
                else:
                    speaker = "Thành viên"
                formatted_recent_chat.append(f"[{speaker}]: {str(item['content']).strip()}")

        curate_context = {
            "destination": state.destination,
            "origin_city": state.origin_city,
            "start_date": state.start_date.isoformat() if state.start_date else None,
            "end_date": state.end_date.isoformat() if state.end_date else None,
            "group_size": state.group_size,
            "total_budget_vnd": str(budget_limit) if budget_limit is not None else None,
            "already_spent_vnd": str(spent_vnd),
            "remaining_budget_vnd": str(remaining_vnd) if remaining_vnd is not None else None,
            "dietary_preferences": state.dietary_preferences,
            "daily_themes": [t.model_dump(mode="json") for t in state.daily_themes],
            "day_category_counts": day_category_counts,
            "next_slot_target": next_slot_target,
            "intercity_departure_route": intercity_departure_route,
            "recent_chat": formatted_recent_chat,
            "existing_active_stops": [
                {
                    "day_number": s.day_number,
                    "order_index": s.order_index,
                    "time_slot": s.time_slot.value,
                    "start_time": (
                        s.start_time.astimezone(VN_TIMEZONE)
                        if s.start_time.tzinfo is not None
                        else s.start_time.replace(tzinfo=VN_TIMEZONE)
                    ).isoformat(timespec="seconds"),
                    "end_time": (
                        s.end_time.astimezone(VN_TIMEZONE)
                        if s.end_time.tzinfo is not None
                        else s.end_time.replace(tzinfo=VN_TIMEZONE)
                    ).isoformat(timespec="seconds"),
                    "place_name": s.place_name,
                    "place_ref_id": s.place_ref_id,
                    "category": s.category.value,
                    "lat": s.lat,
                    "lng": s.lng,
                    "estimated_cost": str(s.estimated_cost),
                    "stop_status": s.stop_status.value,
                }
                for s in active_stops
            ],
            "already_used_place_ref_ids": sorted(used_place_ids),
            "cached_poi_pool_count": len(compact_cached_pool),
            "cached_poi_pool": compact_cached_pool,
        }
        user_note_hint = raw_content.strip()
        short_prompt_parts = [
            "Hãy tuyển chọn & kiểm chứng đúng 1 điểm dừng tiếp theo theo thứ tự thời gian và gọi `commit_next_stop`."
        ]
        if target_day_hint is not None:
            short_prompt_parts.append(f"Ưu tiên Ngày {target_day_hint}.")
        if user_note_hint:
            short_prompt_parts.append(f"Ghi chú: {user_note_hint[:240]}")
        curate_prompt = " ".join(short_prompt_parts)[:480]
        curate_context_block = (
            "CURRENT PROGRESSIVE CURATION STATE (authoritative DB truth):\n"
            + json.dumps(curate_context, ensure_ascii=False, separators=(",", ":"))
        )

        try:
            if self._custom_state_machine:
                exec_result = await self.state_machine.run(state, user_input=curate_prompt)
            else:
                next_stop_sm = TwoPhaseStateMachine(
                    model=self.model,
                    tools=build_next_stop_toolkit(session_factory=self.session_factory),
                    micro_instructions=DEFAULT_NEXT_STOP_INSTRUCTIONS,
                    extra_system_context=curate_context_block,
                    include_default_state_context=False,
                    max_steps=self.state_machine.max_steps,
                    agent_name="tripmate_curate_next_stop",
                )
                exec_result = await next_stop_sm.run(state, user_input=curate_prompt)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("CURATE_NEXT_STOP execution error event_id=%s", event_id)
            exec_result = AgentExecutionResult(
                state=state,
                output=None,
                status="error",
                error_message=f"{type(exc).__name__}: {exc}",
                events=[],
                usage_records=[],
                agent_trace=[],
            )

        trace_list = list(exec_result.agent_trace)
        usage_records = list(exec_result.usage_records)
        raw_new_stop = (exec_result.state.user_desires or {}).get("last_curated_stop")
        raw_dep_stop = (exec_result.state.user_desires or {}).get("last_curated_departure_stop")

        if isinstance(raw_new_stop, dict):
            new_stop_dto = PlaceStopDTO.model_validate(raw_new_stop)
            persisted_plan_id = plan_id
            persisted_stop_id: Optional[str] = None
            persisted_departure_stop_id: Optional[str] = None

            # Issue 74: Persist Mốc #1 (intercity TRANSPORT milestone, SELECTED_AFTER_VOTE) FIRST
            if isinstance(raw_dep_stop, dict):
                dep_stop_dto = PlaceStopDTO.model_validate(raw_dep_stop)
                dep_pair = await self._persist_with_session(
                    event_id,
                    lambda db: self.plan_persistence.append_curated_stop_to_plan(  # type: ignore[union-attr]
                        db,
                        event_id,
                        exec_result.state,
                        dep_stop_dto,
                        plan_id=persisted_plan_id,
                    ),
                )
                if dep_pair is not None:
                    saved_dep_plan, saved_dep_stop = dep_pair
                    if getattr(saved_dep_plan, "id", None):
                        persisted_plan_id = saved_dep_plan.id
                    if getattr(saved_dep_stop, "id", None):
                        persisted_departure_stop_id = saved_dep_stop.id

            persisted_pair = await self._persist_with_session(
                event_id,
                lambda db: self.plan_persistence.append_curated_stop_to_plan(  # type: ignore[union-attr]
                    db,
                    event_id,
                    exec_result.state,
                    new_stop_dto,
                    plan_id=persisted_plan_id,
                ),
            )
            if persisted_pair is not None:
                saved_plan, saved_stop = persisted_pair
                if getattr(saved_plan, "id", None):
                    persisted_plan_id = saved_plan.id
                if getattr(saved_stop, "id", None):
                    persisted_stop_id = saved_stop.id

            is_day_complete = bool((exec_result.state.user_desires or {}).get("is_day_complete", False))
            is_itinerary_complete = bool(
                (exec_result.state.user_desires or {}).get("is_itinerary_complete", False)
            )
            post_desires = dict(exec_result.state.user_desires or {})
            post_desires.pop("last_curated_stop", None)
            post_desires.pop("last_curated_departure_stop", None)
            post_desires.pop("pending_intercity_departure_route", None)
            exec_result.state.user_desires = post_desires

            record = await self.checkpoint_dal.save_checkpoint(
                exec_result.state,
                metadata={
                    "task_type": task_type,
                    "execution_status": "stop_curated",
                    "is_day_complete": is_day_complete,
                    "is_itinerary_complete": is_itinerary_complete,
                    "last_stop_day": new_stop_dto.day_number,
                    "last_stop_order": new_stop_dto.order_index,
                },
            )

            cand_count = len(new_stop_dto.candidate_options or [])
            reply_text = (
                exec_result.output.strip()
                if isinstance(exec_result.output, str) and exec_result.output.strip()
                else (
                    f"Đã chuẩn bị Điểm #{new_stop_dto.order_index} (Ngày {new_stop_dto.day_number}): "
                    f"**{new_stop_dto.place_name}**"
                    + (f" kèm {cand_count} lựa chọn thật để nhóm bình chọn!" if cand_count >= 2 else " để nhóm xem xét và chốt!")
                )
            )
            saved_reply = await self._persist_with_session(
                event_id,
                lambda db: self.plan_persistence.persist_agent_chat_reply(  # type: ignore[union-attr]
                    db,
                    event_id,
                    reply_text,
                    message_type=ChatMessageType.AGENT_TRIGGER,
                    metadata={
                        "phase": AgentPhase.MICRO_CURATION.value,
                        "execution_status": "stop_curated",
                        "day_number": new_stop_dto.day_number,
                        "order_index": new_stop_dto.order_index,
                        "is_itinerary_complete": is_itinerary_complete,
                        "checkpoint_version": record.version,
                        "agentTrace": trace_list,
                    },
                ),
            )
            await self._record_metrics(
                agent_name="tripmate_curate_next_stop",
                usage_records=usage_records,
                tracker=tracker,
                status="SUCCESS",
                event_id=event_id,
                user_id=user_id,
            )
            stop_curated_result: Dict[str, Any] = {
                "event_type": "plan:updated",
                "action": "stop_curated",
                "status": "completed",
                "execution_status": "stop_curated",
                "phase": AgentPhase.MICRO_CURATION.value,
                "checkpoint_version": record.version,
                "day_number": new_stop_dto.day_number,
                "order_index": new_stop_dto.order_index,
                "stops_count": len(exec_result.state.plan_stops),
                "is_day_complete": is_day_complete,
                "is_itinerary_complete": is_itinerary_complete,
                "running_cost": str(exec_result.state.running_cost),
                "summary": reply_text,
                "agentTrace": trace_list,
            }
            if persisted_plan_id is not None:
                stop_curated_result["plan_id"] = persisted_plan_id
            if persisted_stop_id is not None:
                stop_curated_result["stop_id"] = persisted_stop_id
            if persisted_departure_stop_id is not None:
                stop_curated_result["departure_stop_id"] = persisted_departure_stop_id
            if saved_reply is not None and getattr(saved_reply, "id", None):
                stop_curated_result["chat_message_id"] = saved_reply.id
                stop_curated_result["message_id"] = saved_reply.id
            return stop_curated_result

        # Issue 56: ANY non-commit exit (awaiting_user_input, max_steps_reached, error, or text-only)
        # MUST broadcast `plan:updated(action="curate_stop_failed")` so UI clears the spinner and shows Retry!
        record = await self.checkpoint_dal.save_checkpoint(
            exec_result.state,
            metadata={
                "task_type": task_type,
                "execution_status": exec_result.status,
                "missing_fields": exec_result.missing_fields,
            },
        )
        failure_text = (
            exec_result.pending_question
            or (
                exec_result.output.strip()
                if isinstance(exec_result.output, str) and exec_result.output.strip()
                else None
            )
            or (
                "Xin lỗi, @TripMate AI gặp sự cố kết nối tạm thời khi tìm điểm dừng tiếp theo. "
                "Bạn có thể nhấn 'Thử tìm lại điểm này' hoặc nhắn `@TripMate thử lại` giúp mình nhé!"
            )
        )
        fail_metadata: Dict[str, Any] = {
            "phase": AgentPhase.MICRO_CURATION.value,
            "execution_status": exec_result.status,
            "awaiting_user_input": exec_result.status == "awaiting_user_input",
            "missing_fields": list(exec_result.missing_fields),
            "suggested_options": list(exec_result.suggested_options),
            "checkpoint_version": record.version,
            "agentTrace": trace_list,
        }
        if exec_result.error_message:
            fail_metadata["technical_error"] = str(exec_result.error_message)[:300]
        saved_fail_msg = await self._persist_with_session(
            event_id,
            lambda db: self.plan_persistence.persist_agent_chat_reply(  # type: ignore[union-attr]
                db,
                event_id,
                failure_text,
                metadata=fail_metadata,
            ),
        )
        await self._record_metrics(
            agent_name="tripmate_curate_next_stop",
            usage_records=usage_records,
            tracker=tracker,
            status="ERROR" if exec_result.status in ("error", "max_steps_reached") else "SUCCESS",
            event_id=event_id,
            user_id=user_id,
        )
        await publish_room_event(
            room_id=event_id,
            event_type="plan:updated",
            user_id="ai_agent",
            payload={
                "action": "curate_stop_failed",
                "phase": AgentPhase.MICRO_CURATION.value,
                "execution_status": exec_result.status,
                "stops_count": len(exec_result.state.plan_stops),
                "plan_id": plan_id,
                "error_message": failure_text,
            },
        )
        fail_chat_res: Dict[str, Any] = {
            "event_type": "chat:message",
            "status": exec_result.status,
            "execution_status": exec_result.status,
            "awaiting_user_input": exec_result.status == "awaiting_user_input",
            "phase": AgentPhase.MICRO_CURATION.value,
            "checkpoint_version": record.version,
            "question": exec_result.pending_question,
            "answer": failure_text,
            "missing_fields": list(exec_result.missing_fields),
            "suggested_options": list(exec_result.suggested_options),
            "agentTrace": trace_list,
        }
        if saved_fail_msg is not None and getattr(saved_fail_msg, "id", None):
            fail_chat_res["chat_message_id"] = saved_fail_msg.id
            fail_chat_res["message_id"] = saved_fail_msg.id
        return fail_chat_res

    async def _check_post_lock_nudge_freshness(
        self,
        *,
        event_id: str,
        plan_id: str,
        locked_stop_id: str,
        include_context: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Verify that `locked_stop_id` is still the unlocked tail stop with zero open voting stops (Issue 80)."""
        if self.session_factory is None or not plan_id or not locked_stop_id:
            return None
        try:
            async with self.session_factory() as db:
                ev_res = await db.execute(select(Event).where(Event.id == event_id))
                event = ev_res.scalar_one_or_none()
                if not isinstance(event, Event) or not event.macro_locked or event.final_locked:
                    return None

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
                    return None

                active_res = await db.execute(
                    select(PlanStop).where(
                        PlanStop.plan_id == plan_id,
                        PlanStop.stop_status.not_in(
                            [StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE]
                        ),
                    )
                )
                active_stops = list(active_res.scalars().all())
                if not active_stops:
                    return None
                latest_stop = max(active_stops, key=_active_stop_chronological_key)
                if latest_stop.id != locked_stop_id:
                    return None

                if not include_context:
                    return {"fresh": True}

                plan_res = await db.execute(select(Plan).where(Plan.id == plan_id))
                plan = plan_res.scalar_one_or_none()
                macro_roadmap = plan.macro_roadmap if plan is not None else None

                member_count_res = await db.execute(
                    select(func.count(EventMember.id)).where(EventMember.event_id == event_id)
                )
                member_count = int(member_count_res.scalar() or 0)
                group_size = member_count if member_count > 0 else 1

                is_itinerary_complete = False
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
                        is_itinerary_complete = True
                    if member_count == 0 and ckpt_payload.get("group_size"):
                        try:
                            group_size = max(1, int(ckpt_payload["group_size"]))
                        except (TypeError, ValueError):
                            pass

                recent_chat: List[str] = []
                try:
                    snapshot = await AgentContextLoader.load_room_context(db, event_id)
                    if snapshot is not None:
                        if member_count == 0 and snapshot.members:
                            group_size = len(snapshot.members)
                        for msg in snapshot.recent_messages[-5:]:
                            if not msg.content:
                                continue
                            if msg.role.upper() == "AI":
                                speaker = "@TripMate"
                            else:
                                author = (msg.author_name or "").strip()
                                speaker = (
                                    author
                                    if author and author.upper() not in ("USER", "AI", "SYSTEM")
                                    else "Thành viên"
                                )
                            recent_chat.append(f"[{speaker}]: {msg.content.strip()[:260]}")
                except Exception as exc:
                    logger.debug("POST_LOCK_NUDGE recent_chat load skipped for %s: %s", event_id, exc)

                return {
                    "fresh": True,
                    "event": event,
                    "locked_stop": latest_stop,
                    "active_stops": active_stops,
                    "macro_roadmap": macro_roadmap,
                    "group_size": group_size,
                    "is_itinerary_complete": is_itinerary_complete,
                    "recent_chat": recent_chat,
                }
        except Exception as exc:
            logger.warning("POST_LOCK_NUDGE freshness check failed for %s: %s", event_id, exc)
            return None

    async def _execute_post_lock_nudge(
        self,
        *,
        event_id: str,
        plan_id: Optional[str],
        locked_stop_id: str,
        user_id: Optional[str],
        tracker: LatencyTracker,
    ) -> Dict[str, Any]:
        """Generate a lightweight single-turn zero-tool Vietnamese post-lock nudge (Issue 80)."""
        if not plan_id or not locked_stop_id:
            return {
                "event_type": "ai:post_lock_nudge:skipped",
                "status": "skipped",
                "skip_publish": True,
                "reason": "missing_ids",
            }

        # Check #1 (before LLM): abort with 0 tokens if stale/finalized/new open stop exists
        snap = await self._check_post_lock_nudge_freshness(
            event_id=event_id,
            plan_id=plan_id,
            locked_stop_id=locked_stop_id,
            include_context=True,
        )
        if snap is None:
            return {
                "event_type": "ai:post_lock_nudge:skipped",
                "status": "skipped",
                "skip_publish": True,
                "reason": "stale_before_llm",
            }

        locked_stop: PlanStop = snap["locked_stop"]
        active_stops: List[PlanStop] = snap["active_stops"]
        macro_roadmap = snap["macro_roadmap"]
        group_size: int = snap["group_size"]
        is_itinerary_complete: bool = snap["is_itinerary_complete"]
        event: Event = snap["event"]

        def _fmt_hhmm(dt: Optional[datetime]) -> Optional[str]:
            if not isinstance(dt, datetime):
                return None
            aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
            return aware.astimezone(VN_TIMEZONE).strftime("%H:%M")

        locked_day = int(getattr(locked_stop, "day_number", 1) or 1)
        same_day_stops = sorted(
            [s for s in active_stops if int(getattr(s, "day_number", 1) or 1) == locked_day],
            key=_active_stop_chronological_key,
        )
        has_hotel_stop = any(
            getattr(s, "category", None) == StopCategory.HOTEL for s in active_stops
        )
        locked_meta = getattr(locked_stop, "metadata_", None) or {}
        locked_slot_title = (
            locked_meta.get("slot_title") if isinstance(locked_meta, dict) else None
        )

        compact_themes: List[Dict[str, Any]] = []
        if isinstance(macro_roadmap, list):
            for idx, item in enumerate(macro_roadmap, start=1):
                if not isinstance(item, dict):
                    continue
                compact_themes.append(
                    {
                        "day": item.get("day") or item.get("day_number") or idx,
                        "theme": item.get("theme") or item.get("theme_title") or item.get("title"),
                        "main_mission": item.get("main_mission") or item.get("desc"),
                    }
                )

        nudge_context = {
            "destination": event.destination,
            "group_size": group_size,
            "is_itinerary_complete": is_itinerary_complete,
            "has_hotel_stop_in_plan": has_hotel_stop,
            "locked_stop": {
                "day_number": locked_day,
                "order_index": locked_stop.order_index,
                "place_name": locked_stop.place_name,
                "slot_title": locked_slot_title,
                "category": locked_stop.category.value if locked_stop.category else None,
                "time_slot": locked_stop.time_slot.value if locked_stop.time_slot else None,
                "start_time_vn": _fmt_hhmm(locked_stop.start_time),
                "end_time_vn": _fmt_hhmm(locked_stop.end_time),
            },
            "same_day_stops": [
                {
                    "order_index": s.order_index,
                    "place_name": s.place_name,
                    "slot_title": (
                        (getattr(s, "metadata_", None) or {}).get("slot_title")
                        if isinstance(getattr(s, "metadata_", None), dict)
                        else None
                    ),
                    "category": s.category.value if s.category else None,
                    "start_time_vn": _fmt_hhmm(s.start_time),
                    "end_time_vn": _fmt_hhmm(s.end_time),
                }
                for s in same_day_stops
            ],
            "daily_themes": compact_themes,
            "recent_chat": snap["recent_chat"],
        }
        ctx_json = json.dumps(nudge_context, ensure_ascii=False, separators=(",", ":"))

        usage_records: List[Dict[str, Any]] = []
        last_provider: Optional[str] = None
        last_model: Optional[str] = None
        llm_failed = False
        used_fallback = False
        nudge_text = ""

        try:
            llm_response = await self.model.generate(
                LlmRequest(
                    instructions=[
                        POST_LOCK_NUDGE_INSTRUCTIONS,
                        f"Post-Lock Context:\n{ctx_json}",
                    ],
                    contents=[
                        Message(
                            role="user",
                            content="Hãy viết lời nhắc ngắn gọn sau khi chốt điểm dừng vừa rồi.",
                        )
                    ],
                    tools=[],
                    max_tokens=512,
                )
            )
            last_provider = llm_response.provider
            last_model = llm_response.model
            if llm_response.usage_metadata:
                usage_records.append(llm_response.usage_metadata)
            nudge_text = _extract_assistant_text(llm_response.content).strip()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            llm_failed = True
            logger.warning(
                "POST_LOCK_NUDGE LLM error (falling back to template) event_id=%s: %s",
                event_id,
                exc,
            )

        if not nudge_text:
            used_fallback = True
            nudge_text = build_post_lock_discussion_nudge(
                locked_stop,
                macro_roadmap=macro_roadmap,
                is_itinerary_complete=is_itinerary_complete,
                group_size=group_size,
            )

        # Check #2 (after LLM, before persisting/broadcasting): abort if user moved on while LLM ran
        still_fresh = await self._check_post_lock_nudge_freshness(
            event_id=event_id,
            plan_id=plan_id,
            locked_stop_id=locked_stop_id,
            include_context=False,
        )
        if still_fresh is None:
            await self._record_metrics(
                agent_name="tripmate_post_lock_nudge",
                usage_records=usage_records,
                tracker=tracker,
                status="SUCCESS",
                event_id=event_id,
                user_id=user_id,
            )
            return {
                "event_type": "ai:post_lock_nudge:skipped",
                "status": "skipped",
                "skip_publish": True,
                "reason": "stale_after_llm",
            }

        saved_msg = await self._persist_with_session(
            event_id,
            lambda db: self.plan_persistence.persist_agent_chat_reply(  # type: ignore[union-attr]
                db,
                event_id,
                nudge_text,
                message_type=ChatMessageType.CHAT,
                metadata={
                    "author_name": "@TripMate",
                    "post_lock_nudge": True,
                    "plan_id": plan_id,
                    "stop_id": locked_stop_id,
                    "provider": last_provider,
                    "model": last_model,
                    "used_fallback_template": used_fallback,
                },
            ),
        )
        await self._record_metrics(
            agent_name="tripmate_post_lock_nudge",
            usage_records=usage_records,
            tracker=tracker,
            status="ERROR" if llm_failed else "SUCCESS",
            event_id=event_id,
            user_id=user_id,
        )
        res: Dict[str, Any] = {
            "event_type": "chat:message",
            "status": "completed",
            "answer": nudge_text,
            "post_lock_nudge": True,
            "plan_id": plan_id,
            "stop_id": locked_stop_id,
            "provider": last_provider,
            "model": last_model,
            "used_fallback_template": used_fallback,
        }
        if saved_msg is not None and getattr(saved_msg, "id", None):
            res["chat_message_id"] = saved_msg.id
            res["message_id"] = saved_msg.id
        return res

    async def aclose(self) -> None:
        """Close underlying async LLM clients cleanly."""
        await self.model.aclose()


async def ensure_consumer_group(
    redis_client: Redis,
    stream_name: str = AI_TASKS_STREAM,
    group_name: str = WORKER_GROUP_NAME,
) -> None:
    """Đảm bảo Redis Streams Consumer Group tồn tại trước khi đọc tác vụ."""
    try:
        await redis_client.xgroup_create(
            name=stream_name,
            groupname=group_name,
            id="0",
            mkstream=True,
        )
        logger.info("Đã tạo Consumer Group '%s' trên stream '%s'.", group_name, stream_name)
    except ResponseError as exc:
        if "BUSYGROUP" in str(exc):
            logger.debug("Consumer Group '%s' đã tồn tại.", group_name)
        else:
            raise


async def process_stream_entry(
    redis_client: Redis,
    entry_id: str,
    fields: dict[str, Any],
    *,
    stream_name: str = AI_TASKS_STREAM,
    group_name: str = WORKER_GROUP_NAME,
    runtime: Optional[AgentWorkerRuntime] = None,
) -> dict[str, Any]:
    """Xử lý 1 thông điệp từ Redis Streams, phát sự kiện kết quả và XACK."""
    event_id = str(fields.get("event_id", ""))
    task_type = str(fields.get("task_type", "unknown"))
    raw_payload = fields.get("payload", "{}")
    try:
        payload = json.loads(raw_payload) if isinstance(raw_payload, str) else dict(raw_payload)
    except json.JSONDecodeError:
        payload = {"raw": str(raw_payload)}

    parent_ctx = extract_trace_context(fields)
    with get_tracer("tripmate.ai_worker").start_as_current_span(
        f"ai_worker.process {task_type}",
        context=parent_ctx,
        kind=SpanKind.CONSUMER,
        attributes={
            "tripmate.stage": "ai_worker",
            "tripmate.event_id": event_id,
            "tripmate.task_type": task_type,
            "tripmate.stream_entry_id": entry_id,
        },
    ):
        logger.info("Worker nhận task=%s event_id=%s entry_id=%s", task_type, event_id, entry_id)

        result_envelope: dict[str, Any] = {
            "entry_id": entry_id,
            "task_type": task_type,
            "status": "processed",
            "payload": payload,
        }
        publish_event_type = f"ai:{task_type}:ack"

        should_broadcast_typing = bool(
            runtime is not None and event_id and task_type.strip().upper() != "SYNC_LOCKS"
        )
        if should_broadcast_typing:
            await publish_room_event(
                room_id=event_id,
                event_type="chat:typing",
                payload={
                    "sender": "concierge",
                    "name": "@TripMate",
                    "is_typing": True,
                    "task_type": task_type,
                },
                redis_client=redis_client,
            )

        if runtime is not None and event_id:
            try:
                agent_result = await runtime.execute_task(
                    event_id=event_id,
                    task_type=task_type,
                    payload=payload,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception(
                    "Unhandled exception in worker task=%s event_id=%s entry_id=%s",
                    task_type,
                    event_id,
                    entry_id,
                )
                kind_upper = (task_type or "").strip().upper()
                fallback_msg = (
                    "Xin lỗi, @TripMate AI gặp sự cố tạm thời khi tìm điểm dừng tiếp theo. "
                    "Bạn có thể nhấn 'Thử tìm lại điểm này' hoặc nhắn `@TripMate thử lại` giúp mình nhé!"
                    if kind_upper in ("CURATE_NEXT_STOP", "MICRO_CURATION")
                    else (
                        "Xin lỗi, @TripMate AI đang gặp sự cố kết nối tạm thời nên chưa thể hoàn tất lượt này. "
                        "Bạn thử gửi lại sau giây lát giúp mình nhé!"
                    )
                )
                tech_err = f"{type(exc).__name__}: {str(exc)[:300]}"
                saved_err_msg = None
                if (
                    hasattr(runtime, "_persist_with_session")
                    and getattr(runtime, "plan_persistence", None) is not None
                ):
                    saved_err_msg = await runtime._persist_with_session(
                        event_id,
                        lambda db: runtime.plan_persistence.persist_agent_chat_reply(  # type: ignore[union-attr]
                            db,
                            event_id,
                            fallback_msg,
                            metadata={
                                "execution_status": "error",
                                "task_type": task_type,
                                "technical_error": tech_err,
                            },
                        ),
                    )
                if kind_upper in ("CURATE_NEXT_STOP", "MICRO_CURATION"):
                    fail_action = (
                        "curate_stop_failed"
                        if kind_upper == "CURATE_NEXT_STOP"
                        else "micro_curation_failed"
                    )
                    await publish_room_event(
                        room_id=event_id,
                        event_type="plan:updated",
                        user_id="ai_agent",
                        payload={
                            "action": fail_action,
                            "phase": AgentPhase.MICRO_CURATION.value,
                            "execution_status": "error",
                            "plan_id": payload.get("plan_id"),
                            "error_message": fallback_msg,
                        },
                        redis_client=redis_client,
                    )
                agent_result = {
                    "event_type": "chat:message",
                    "status": "error",
                    "execution_status": "error",
                    "answer": fallback_msg,
                    "error_message": f"{type(exc).__name__}: {exc}",
                }
                if saved_err_msg is not None and getattr(saved_err_msg, "id", None):
                    agent_result["chat_message_id"] = saved_err_msg.id
                    agent_result["message_id"] = saved_err_msg.id
            finally:
                if should_broadcast_typing:
                    await publish_room_event(
                        room_id=event_id,
                        event_type="chat:typing",
                        payload={
                            "sender": "concierge",
                            "name": "@TripMate",
                            "is_typing": False,
                            "task_type": task_type,
                        },
                        redis_client=redis_client,
                    )
            result_envelope["agent_result"] = agent_result
            publish_event_type = str(agent_result.get("event_type") or publish_event_type)

        agent_result_obj = result_envelope.get("agent_result")
        skip_publish = bool(
            isinstance(agent_result_obj, dict) and agent_result_obj.get("skip_publish")
        )
        if event_id and not skip_publish:
            pub_user_id = (
                "ai_agent"
                if isinstance(agent_result_obj, dict) and agent_result_obj.get("post_lock_nudge")
                else None
            )
            await publish_room_event(
                room_id=event_id,
                event_type=publish_event_type,
                user_id=pub_user_id,
                payload=result_envelope,
                redis_client=redis_client,
            )

        await redis_client.xack(stream_name, group_name, entry_id)
        return result_envelope


async def run_worker_loop(
    stop_event: asyncio.Event,
    *,
    runtime: Optional[AgentWorkerRuntime] = None,
) -> None:
    """Vòng lặp đọc và xử lý Redis Streams cho đến khi nhận tín hiệu dừng."""
    setup_telemetry(service_name="tripmate-ai-worker")
    await init_redis_pool(socket_timeout=WORKER_REDIS_SOCKET_TIMEOUT)
    await init_http_client()
    client = get_redis_client()
    if client is None:
        raise RuntimeError("Không thể khởi tạo Redis client cho AI Worker.")

    active_runtime = runtime or AgentWorkerRuntime.from_default_settings()
    owns_runtime = runtime is None

    try:
        await ensure_consumer_group(client)
        logger.info(
            "AI Worker '%s' sẵn sàng lắng nghe stream '%s' (group '%s').",
            WORKER_CONSUMER_NAME,
            AI_TASKS_STREAM,
            WORKER_GROUP_NAME,
        )
        while not stop_event.is_set():
            try:
                entries = await client.xreadgroup(
                    groupname=WORKER_GROUP_NAME,
                    consumername=WORKER_CONSUMER_NAME,
                    streams={AI_TASKS_STREAM: ">"},
                    count=READ_BATCH_COUNT,
                    block=READ_BLOCK_MS,
                )
                if not entries:
                    continue
                for _stream, messages in entries:
                    for entry_id, fields in messages:
                        await process_stream_entry(
                            client,
                            str(entry_id),
                            fields,
                            runtime=active_runtime,
                        )
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Lỗi trong vòng lặp AI Worker (tự thử lại sau 2s): %s", exc)
                await asyncio.sleep(2.0)
    finally:
        if owns_runtime:
            await active_runtime.aclose()
        await close_http_client()
        await close_redis_pool()
        shutdown_telemetry()
        logger.info("AI Worker đã dừng sạch sẽ.")


def main() -> None:
    """Entrypoint chạy `python -m app.worker` trong Render Background Worker."""
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    stop_event = asyncio.Event()

    async def _runner() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                pass
        await run_worker_loop(stop_event)

    asyncio.run(_runner())


if __name__ == "__main__":
    main()
