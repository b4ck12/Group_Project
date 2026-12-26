"""
AI Agent Background Worker cho Render.com (TASK-216 & TASK-401).
Chạy tiến trình Python AsyncIO tiêu thụ tác vụ từ Redis Streams (`ai:tasks`)
qua Consumer Group, điều phối TwoPhaseStateMachine + Macro/Micro/Adaptive nodes
+ AgentCheckpointDAL và phát sóng sự kiện qua Redis Pub/Sub (RAM <= 512MB).
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime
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

from app.ai_agents.context_loader import AgentContextLoader, clean_optional_text
from app.ai_agents.dal import AgentCheckpointDAL, CheckpointNotFoundError
from app.ai_agents.grounding.geo_clustering import GeoClusteringService
from app.ai_agents.grounding.map_verifier import MapVerifierService
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmRequest,
    Message,
    ToolCall,
    ToolResult,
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
    VN_TIMEZONE,
    TwoPhaseStateMachine,
    get_vietnam_now_context,
)
from app.ai_agents.toolkits import (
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
    build_upsert_day_theme_option_tool,
    build_upsert_macro_proposal_tool,
)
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
from app.models.enums import BudgetTier, ChatMessageType, EventScope, StopStatus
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
        "search_places",
        "get_place_details",
        "get_place_reviews",
        "get_weather",
        "get_exchange_rate",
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
    "proposal, day theme, stop candidate, stop schedule, or on-trip stop adaptation unless the "
    "corresponding write tool was ACTUALLY called and returned success in this turn.\n"
    "- NO INTERNAL JARGON: NEVER leak internal developer terms ('Prep Form', 'Option A/B/C', "
    "'Option A', raw enum names like VACATION, DAY_HANGOUT, MODERATE, ECONOMY, LUXURY, FLIGHT, "
    "TRAIN, INTERCITY_BUS, NONE, VOTING_OPEN, SELECTED_AFTER_VOTE, or internal tool/schema names). "
    "ALWAYS use the exact localized Vietnamese UI labels shown on screen: "
    "'bảng Chuẩn bị chuyến đi', 'Xác nhận sẵn sàng', 'Gọi @TripMate tìm & tính ngày giờ', "
    "'Chủ đề & Hướng đi', 'Phần 1 · Hướng đi tổng thể', 'Phần 2 · Chủ đề từng ngày', "
    "'Chốt Khung Chính', 'Chốt điểm này', 'Mở lại chọn', 'Khóa lịch'.\n"
    "- Treat `event_name` as the room title, never as a conflicting destination when `destination` "
    "or `prep_state.dest` is already set.\n"
    "- Never fabricate prices, venues, or weather data; if live lookup fails or info is missing, "
    "say so honestly."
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
        if self.session_factory is None:
            return
        input_tokens = sum(int(r.get("input_tokens") or 0) for r in usage_records)
        output_tokens = sum(int(r.get("output_tokens") or 0) for r in usage_records)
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
                for item in recent_chat[-10:]:
                    if isinstance(item, dict) and item.get("content"):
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
            allowed_qa_names = READ_ONLY_QA_TOOL_NAMES | allowed_write_tools
            active_qa_tools = [t for t in self.qa_tools if t.name in allowed_qa_names]
            qa_context_json = json.dumps(
                {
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
                },
                ensure_ascii=False,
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
            for _step in range(8):
                llm_response = await self.model.generate(
                    LlmRequest(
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
                )
                last_provider = llm_response.provider
                last_model = llm_response.model
                if llm_response.usage_metadata:
                    usage.append(llm_response.usage_metadata)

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

            saved_msg = await self._persist_with_session(
                event_id,
                lambda db: self.plan_persistence.persist_agent_chat_reply(  # type: ignore[union-attr]
                    db,
                    event_id,
                    answer_text,
                    metadata={
                        "provider": last_provider,
                        "model": last_model,
                        "agentTrace": qa_trace,
                    },
                ),
            )
            await self._record_metrics(
                agent_name="tripmate_qa",
                usage_records=usage,
                tracker=tracker,
                status="SUCCESS",
                event_id=event_id,
                user_id=user_id,
            )
            qa_result: Dict[str, Any] = {
                "event_type": "chat:message",
                "status": "completed",
                "answer": answer_text,
                "provider": last_provider,
                "model": last_model,
                "agentTrace": qa_trace,
            }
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

        curate_context = {
            "destination": state.destination,
            "start_date": state.start_date.isoformat() if state.start_date else None,
            "end_date": state.end_date.isoformat() if state.end_date else None,
            "group_size": state.group_size,
            "total_budget_vnd": str(budget_limit) if budget_limit is not None else None,
            "already_spent_vnd": str(spent_vnd),
            "remaining_budget_vnd": str(remaining_vnd) if remaining_vnd is not None else None,
            "dietary_preferences": state.dietary_preferences,
            "daily_themes": [t.model_dump(mode="json") for t in state.daily_themes],
            "day_category_counts": day_category_counts,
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
        target_day_hint = payload.get("target_day")
        user_note_hint = raw_content.strip()
        short_prompt_parts = [
            "Hãy tuyển chọn & kiểm chứng đúng 1 điểm dừng tiếp theo theo thứ tự thời gian và gọi `commit_next_stop`."
        ]
        if target_day_hint is not None:
            short_prompt_parts.append(f"Ưu tiên Ngày {target_day_hint}.")
        if user_note_hint:
            short_prompt_parts.append(f"Ghi chú: {user_note_hint[:240]}")
        curate_prompt = " ".join(short_prompt_parts)[:480]
        progressive_instructions = (
            DEFAULT_NEXT_STOP_INSTRUCTIONS
            + "\n\nCURRENT PROGRESSIVE CURATION STATE (authoritative DB truth):\n"
            + json.dumps(curate_context, ensure_ascii=False)
        )

        if self._custom_state_machine:
            exec_result = await self.state_machine.run(state, user_input=curate_prompt)
        else:
            next_stop_sm = TwoPhaseStateMachine(
                model=self.model,
                tools=build_next_stop_toolkit(session_factory=self.session_factory),
                micro_instructions=progressive_instructions,
                max_steps=self.state_machine.max_steps,
            )
            exec_result = await next_stop_sm.run(state, user_input=curate_prompt)

        trace_list = list(exec_result.agent_trace)
        usage_records = list(exec_result.usage_records)
        raw_new_stop = (exec_result.state.user_desires or {}).get("last_curated_stop")

        if isinstance(raw_new_stop, dict):
            new_stop_dto = PlaceStopDTO.model_validate(raw_new_stop)
            persisted_pair = await self._persist_with_session(
                event_id,
                lambda db: self.plan_persistence.append_curated_stop_to_plan(  # type: ignore[union-attr]
                    db,
                    event_id,
                    exec_result.state,
                    new_stop_dto,
                    plan_id=plan_id,
                ),
            )
            persisted_plan_id = plan_id
            persisted_stop_id: Optional[str] = None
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
            or (exec_result.output.strip() if isinstance(exec_result.output, str) and exec_result.output.strip() else None)
            or exec_result.error_message
            or (
                "Không thể hoàn tất tìm kiếm điểm dừng tiếp theo trong lượt này. "
                "Bạn có thể nhấn 'Thử tìm lại điểm này' hoặc nhắn `@TripMate thử lại` nhé!"
            )
        )
        saved_fail_msg = await self._persist_with_session(
            event_id,
            lambda db: self.plan_persistence.persist_agent_chat_reply(  # type: ignore[union-attr]
                db,
                event_id,
                failure_text,
                metadata={
                    "phase": AgentPhase.MICRO_CURATION.value,
                    "execution_status": exec_result.status,
                    "awaiting_user_input": exec_result.status == "awaiting_user_input",
                    "missing_fields": list(exec_result.missing_fields),
                    "suggested_options": list(exec_result.suggested_options),
                    "checkpoint_version": record.version,
                    "agentTrace": trace_list,
                },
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

        if event_id:
            await publish_room_event(
                room_id=event_id,
                event_type=publish_event_type,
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
