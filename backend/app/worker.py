"""
AI Agent Background Worker cho Render.com (TASK-216 & TASK-401).
Chạy tiến trình Python AsyncIO tiêu thụ tác vụ từ Redis Streams (`ai:tasks`)
qua Consumer Group, điều phối TwoPhaseStateMachine + Macro/Micro/Adaptive nodes
+ AgentCheckpointDAL và phát sóng sự kiện qua Redis Pub/Sub (RAM <= 512MB).
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import logging
import os
import signal
import socket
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
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmRequest,
    Message,
)
from app.ai_agents.qa_runner import BASE_QA_INSTRUCTIONS, run_qa_tool_loop
from app.ai_agents.shared_helpers import (
    extract_assistant_text,
    to_decimal,
    to_vn_datetime as _to_vn_dt,
)
from app.ai_agents.persistence import (
    AgentPlanPersistenceService,
    get_overview_role,
    is_fixed_anchor_stop,
    is_overview_logistics_stop,
)
from app.ai_agents.state import AgentPhase, AgentState, PlaceStopDTO
from app.ai_agents.state_machine import (
    DEFAULT_NEXT_STOP_INSTRUCTIONS,
    VN_TIMEZONE,
    AgentExecutionResult,
    TwoPhaseStateMachine,
    get_vietnam_now_context,
)
from app.ai_agents.toolkits import (
    balance_poi_pool_by_category,
    build_macro_toolkit,
    build_next_stop_toolkit,
    build_qa_toolkit,
)
from app.services.external_travel_service import ExternalTravelService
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

from app.ai_agents.prompts import (  # noqa: E402, F401
    DEFAULT_QA_INSTRUCTIONS,
    OVERVIEW_LOGISTICS_INTRO_INSTRUCTIONS,
    POST_LOCK_NUDGE_INSTRUCTIONS,
    READ_ONLY_QA_TOOL_NAMES,
    SHARED_QA_ROOM_WRITE_TOOL_NAMES,
    STAGE_1_PREP_QA_INSTRUCTIONS,
    STAGE_2_PROPOSALS_QA_INSTRUCTIONS,
    STAGE_3_DETAILED_QA_INSTRUCTIONS,
    STAGE_4_FINALIZED_QA_INSTRUCTIONS,
    STAGE_READ_ONLY_QA_TOOL_NAMES,
    resolve_qa_stage,
)
from app.ai_agents.logistics import (  # noqa: E402, F401
    _TIME_WINDOW_TOKEN_RE,
    _build_confirmed_road_departure_stop_dto,
    _build_overview_logistics_fallback_message,
    _build_schedule_context,
    _build_votable_flight_stop_dto,
    _build_votable_hotel_stop_dto,
    _flight_dep_minutes,
    _flight_price_sort_key,
    _is_intercity_trip,
    _parse_time_window_hhmm,
    _precompute_intercity_departure_route,
    _precompute_intercity_return_route,
    _precompute_intercity_route,
    _resolve_intercity_modes,
    _select_distinct_flight_candidates,
    _serialize_flight_candidate_dict,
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
    return to_decimal(raw, non_negative=True)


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
    return extract_assistant_text(content) or ""


class AgentWorkerRuntime:
    """Orchestrates TwoPhaseStateMachine, DAL checkpoints, DB persistence, and metrics."""

    def __init__(
        self,
        *,
        model: LLMModelAbstraction,
        checkpoint_dal: AgentCheckpointDAL,
        state_machine: Optional[TwoPhaseStateMachine] = None,
        plan_persistence: Optional[AgentPlanPersistenceService] = None,
        session_factory: Optional[Callable[[], Any]] = None,
    ) -> None:
        self.model = model
        self.checkpoint_dal = checkpoint_dal
        self.session_factory = session_factory
        self._custom_state_machine = state_machine is not None
        self.state_machine = state_machine or TwoPhaseStateMachine(
            model=model,
            macro_tools=build_macro_toolkit(session_factory=session_factory),
            tools=build_next_stop_toolkit(session_factory=session_factory),
        )
        self.plan_persistence = plan_persistence or (
            AgentPlanPersistenceService() if session_factory is not None else None
        )
        self.qa_tools = build_qa_toolkit(stage="all", session_factory=session_factory)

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
        step_metrics: List[Dict[str, Any]] = []
        for idx, rec in enumerate(usage_records, start=1):
            step_in = max(0, int(rec.get("input_tokens") or 0))
            step_hit = min(step_in, max(0, int(rec.get("cached_input_tokens") or 0)))
            step_miss = max(0, step_in - step_hit)
            step_out = max(0, int(rec.get("output_tokens") or 0))
            step_entry: Dict[str, Any] = {
                "step": idx,
                "in": step_in,
                "hit": step_hit,
                "miss": step_miss,
                "hit_pct": round((step_hit / step_in) * 100.0, 1) if step_in > 0 else 0.0,
                "out": step_out,
            }
            if isinstance(rec.get("tools"), list):
                step_entry["tools"] = [str(t) for t in rec["tools"]]
            if rec.get("duration_ms") is not None:
                step_entry["ms"] = max(0, int(rec.get("duration_ms") or 0))
            step_metrics.append(step_entry)

        logger.info(
            "agent_metrics event_id=%s agent=%s status=%s llm_calls=%d input_tokens=%d "
            "cached_input_tokens=%d cache_hit_ratio_pct=%.1f output_tokens=%d ttft_ms=%s "
            "total_duration_ms=%d",
            event_id,
            agent_name,
            status,
            len(usage_records),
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
                    cached_input_tokens=cached_input_tokens,
                    output_tokens=output_tokens,
                    llm_calls=len(usage_records),
                    step_metrics=step_metrics or None,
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
        queued = state.pop_turn_value("room_ui_broadcasts", None)
        if not queued or not isinstance(queued, list):
            return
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
            stage_read_tools = STAGE_READ_ONLY_QA_TOOL_NAMES.get(
                qa_stage, READ_ONLY_QA_TOOL_NAMES
            )
            allowed_qa_names = (
                stage_read_tools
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
                    raw_sched = _build_schedule_context(
                        qa_state,
                        stage3_active_stops,
                        remaining_vnd=remaining_vnd,
                    )
                    # C2: When active_plan_summary already carries localized stops (with DB UUIDs),
                    # omit duplicate per-stop lists from schedule_context to avoid sending stops twice.
                    has_summary_stops = (
                        isinstance(qa_active_summary, dict)
                        and isinstance(qa_active_summary.get("stops"), list)
                        and len(qa_active_summary["stops"]) > 0
                    )
                    if has_summary_stops:
                        raw_sched = {
                            **raw_sched,
                            "days": [
                                {k: v for k, v in d.items() if k != "stops"}
                                for d in raw_sched.get("days", [])
                            ],
                        }
                    stage3_extra["schedule_context"] = raw_sched

            raw_qa_context: Dict[str, Any] = {
                "event_id": qa_state.event_id,
                "qa_stage": qa_stage,
                "phase": qa_state.phase.value,
                "macro_locked": qa_state.macro_locked,
                "final_locked": qa_state.final_locked,
                "plan_stage": (qa_state.user_desires or {}).get("plan_stage"),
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
                "dietary_preferences": qa_state.dietary_preferences,
                "active_plan_summary": qa_active_summary,
            }
            if not qa_state.macro_locked:
                raw_qa_context["group_readiness"] = (qa_state.user_desires or {}).get("group_readiness")
                raw_qa_context["prep_state"] = (qa_state.user_desires or {}).get("prep_state")
                raw_qa_context["pending_questions"] = qa_state.pending_questions
                raw_qa_context["missing_fields"] = qa_state.missing_fields
            qa_context_payload: Dict[str, Any] = {
                k: v
                for k, v in raw_qa_context.items()
                if v is not None and v != "" and v != [] and v != {}
            }
            # Preserve explicit lock booleans and stop counts even when False / 0
            qa_context_payload["macro_locked"] = qa_state.macro_locked
            qa_context_payload["final_locked"] = qa_state.final_locked
            qa_context_payload["plan_stops_count"] = resolved_stops_count
            if stage3_extra:
                qa_context_payload.update(stage3_extra)
            qa_context_json = json.dumps(
                qa_context_payload,
                ensure_ascii=False,
                separators=(",", ":"),
            )
            qa_loop_result = await run_qa_tool_loop(
                model=self.model,
                state=qa_state,
                instructions=[
                    f"{BASE_QA_INSTRUCTIONS}\n\n{stage_instructions}",
                    f"Real Room Context:\n{qa_context_json}",
                    f"Current Local Time ({now_ctx['timezone']}, UTC{now_ctx['utc_offset']}): "
                    f"{now_ctx['human_vi']} (ISO: {now_ctx['iso_datetime']})",
                ],
                contents=qa_contents,
                tools=active_qa_tools,
                max_steps=8,
                event_id=event_id,
                agent_name="tripmate_qa",
                log_prefix="agent_qa_tool_call",
                swallow_model_errors=True,
            )
            usage = qa_loop_result.usage
            qa_trace = qa_loop_result.trace
            answer_text = qa_loop_result.answer_text or ""
            last_provider = qa_loop_result.last_provider
            last_model = qa_loop_result.last_model
            qa_had_error = qa_loop_result.had_error
            qa_error_detail = qa_loop_result.error_detail

            if not answer_text.strip():
                answer_text = (
                    "Xin lỗi, @TripMate AI tạm thời chưa tổng hợp được câu trả lời cho lượt này. "
                    "Bạn thử hỏi lại ngắn gọn hơn giúp mình nhé!"
                )

            # Issue 32 & 44: If AGENT_QA called `update_trip_facts`, persist confirmed facts to DB
            # and immediately broadcast `room:state_updated` with user_id="ai_agent" so Prep Form updates live.
            if qa_state.get_turn_value("confirmed_facts_updated"):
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
                qa_state.pop_turn_value("confirmed_facts_updated", None)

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

        if kind == "POST_LOCK_NUDGE":
            return await self._execute_post_lock_nudge(
                event_id=event_id,
                plan_id=plan_id,
                locked_stop_id=str(payload.get("locked_stop_id") or "").strip(),
                user_id=user_id,
                tracker=tracker,
                overview_logistics_completed=bool(payload.get("overview_logistics_completed", False)),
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
        if exec_result.state.get_turn_value("confirmed_facts_updated"):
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
            exec_result.state.pop_turn_value("confirmed_facts_updated", None)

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

    async def _compose_overview_logistics_chat_message(
        self,
        *,
        event_id: str,
        state: AgentState,
        overview_stops: Sequence[PlaceStopDTO],
        confirmed_road_stop: Optional[PlaceStopDTO],
        recent_chat: Sequence[str],
        user_id: Optional[str],
        missing_flights_notice: Optional[str] = None,
    ) -> str:
        """Lightweight 1-shot zero-tool LLM message composer for Stage 3 Overview logistics with 5s fail-open fallback (Issue 98)."""
        has_default_hotel_times = False
        compact_overview: List[Dict[str, Any]] = []
        for s in overview_stops:
            meta = s.metadata if isinstance(s.metadata, dict) else {}
            role = get_overview_role(meta)
            cand_meta_map = meta.get("hotel_candidates_meta") if isinstance(meta.get("hotel_candidates_meta"), dict) else {}
            cands_summary: List[Dict[str, Any]] = []
            for c in (s.candidate_options or [])[:3]:
                c_entry: Dict[str, Any] = {
                    "name": c.place_name,
                    "estimated_cost_vnd": c.estimated_cost,
                }
                if c.start_time and c.end_time:
                    c_entry["time_vn"] = f"{_to_vn_dt(c.start_time).strftime('%H:%M')}–{_to_vn_dt(c.end_time).strftime('%H:%M')}"
                if role == "hotel_booking":
                    cm = cand_meta_map.get(c.candidate_id) or cand_meta_map.get(c.place_ref_id) or {}
                    if isinstance(cm, dict):
                        c_entry["price_per_night_vnd"] = cm.get("price_per_night")
                        c_entry["total_price_vnd"] = cm.get("total_price")
                        c_entry["check_in_time"] = cm.get("check_in_time")
                        c_entry["check_out_time"] = cm.get("check_out_time")
                        is_def = bool(cm.get("check_in_out_is_default", True))
                        c_entry["check_in_out_is_default"] = is_def
                        if is_def:
                            has_default_hotel_times = True
                cands_summary.append(c_entry)
            compact_overview.append(
                {
                    "role": role,
                    "day_number": s.day_number,
                    "rooms_count": meta.get("rooms_count"),
                    "nights": meta.get("nights"),
                    "options": cands_summary,
                }
            )

        desires = state.user_desires or {}
        prep = desires.get("prep_state") if isinstance(desires.get("prep_state"), dict) else {}
        intro_ctx: Dict[str, Any] = {
            "destination": state.destination,
            "origin_city": state.origin_city,
            "group_size": state.group_size or 1,
            "preferences": {
                "outbound_time_window": desires.get("outbound_time_window") or prep.get("outboundTimeWindow"),
                "return_time_window": desires.get("return_time_window") or prep.get("returnTimeWindow"),
                "preferred_airline": desires.get("preferred_airline") or prep.get("preferredAirline"),
                "hotel_preference": desires.get("hotel_preference") or prep.get("hotelPreference"),
                "rooms_count": desires.get("rooms_count") or prep.get("roomsCount"),
            },
            "overview_cards": compact_overview,
            "has_any_default_hotel_times": has_default_hotel_times,
            "missing_flights_notice": missing_flights_notice,
            "recent_chat": list(recent_chat)[-6:],
        }
        if confirmed_road_stop is not None:
            intro_ctx["confirmed_day1_departure"] = {
                "route": confirmed_road_stop.place_name,
                "time_vn": f"{_to_vn_dt(confirmed_road_stop.start_time).strftime('%H:%M')}–{_to_vn_dt(confirmed_road_stop.end_time).strftime('%H:%M')}",
            }
        ctx_json = json.dumps(intro_ctx, ensure_ascii=False, separators=(",", ":"))
        compose_tracker = LatencyTracker()
        usage_records: List[Dict[str, Any]] = []
        try:
            llm_resp = await asyncio.wait_for(
                self.model.generate(
                    LlmRequest(
                        instructions=[
                            OVERVIEW_LOGISTICS_INTRO_INSTRUCTIONS,
                            f"Overview Logistics Context:\n{ctx_json}",
                        ],
                        contents=[
                            Message(
                                role="user",
                                content="Hãy giới thiệu tự nhiên các lựa chọn vừa chuẩn bị trên tab Tổng Quan.",
                            )
                        ],
                        tools=[],
                        max_tokens=1600,
                    )
                ),
                timeout=8.0,
            )
            if llm_resp.usage_metadata:
                usage_records.append(llm_resp.usage_metadata)
            text = _extract_assistant_text(llm_resp.content).strip()
            finish_reason = (llm_resp.finish_reason or "").strip().lower()
            if text and finish_reason != "length":
                await self._record_metrics(
                    agent_name="tripmate_overview_intro",
                    usage_records=usage_records,
                    tracker=compose_tracker,
                    status="SUCCESS",
                    event_id=event_id,
                    user_id=user_id,
                )
                return text
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.info(
                "Overview logistics 1-shot intro composer fell back to template event_id=%s: %s",
                event_id,
                exc,
            )

        return _build_overview_logistics_fallback_message(
            overview_stops=overview_stops,
            group_size=state.group_size,
            has_default_hotel_times=has_default_hotel_times,
            missing_flights_notice=missing_flights_notice,
        )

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

        state.pop_turn_value("last_curated_stop", None)
        state.pop_turn_value("last_curated_departure_stop", None)
        state.pop_turn_value("pending_intercity_departure_route", None)
        state = state.model_copy(
            update={
                "macro_locked": True,
                "final_locked": False,
                "phase": AgentPhase.MICRO_CURATION,
            }
        )

        active_stops = [
            s
            for s in state.plan_stops
            if s.stop_status not in (StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE)
        ]

        # Issue 100 Guard: Do not curate Day 1..N dining/sightseeing stops while Overview logistics
        # (`outbound_flight`, `return_flight`, `hotel_booking`) are still open for voting on tab `Tổng Quan`.
        open_overview_stops = [
            s
            for s in active_stops
            if get_overview_role(s.metadata) is not None
            and s.stop_status in (StopStatus.VOTING_OPEN, StopStatus.INITIAL_PROPOSED)
        ]
        if open_overview_stops and not self._custom_state_machine:
            role_labels_vi = {
                "outbound_flight": "Chuyến bay đi",
                "return_flight": "Chuyến bay về",
                "hotel_booking": "Chỗ lưu trú",
            }
            pending_names = [
                role_labels_vi.get(get_overview_role(s.metadata) or "", s.slot_title or s.place_name)
                for s in open_overview_stops
            ]
            is_solo_user = state.group_size == 1
            pending_msg = (
                f"Trên tab **Tổng Quan** vẫn còn {', '.join(pending_names)} chưa chốt. "
                + (
                    "Bạn chọn phương án ưng ý rồi bấm **Chốt điểm này** trước nhé — xong phần Tổng Quan mình sẽ lên lịch chi tiết **Ngày 1** sát theo giờ hạ cánh và chỗ ở!"
                    if is_solo_user
                    else "Cả nhóm chọn phương án ưng ý rồi Trưởng nhóm bấm **Chốt điểm này** trước nhé — xong phần Tổng Quan mình sẽ lên lịch chi tiết **Ngày 1** sát theo giờ hạ cánh và chỗ ở!"
                )
            )
            saved_pending_msg = await self._persist_with_session(
                event_id,
                lambda db: self.plan_persistence.persist_agent_chat_reply(  # type: ignore[union-attr]
                    db,
                    event_id,
                    pending_msg,
                    message_type=ChatMessageType.CHAT,
                    metadata={
                        "action": "overview_logistics_pending",
                        "plan_id": plan_id,
                    },
                ),
            )
            pending_res: Dict[str, Any] = {
                "event_type": "plan:updated",
                "action": "overview_logistics_pending",
                "open_overview_tab": True,
                "status": "completed",
                "execution_status": "overview_logistics_pending",
                "phase": AgentPhase.MICRO_CURATION.value,
                "plan_id": plan_id,
                "stops_count": len(active_stops),
                "summary": pending_msg,
                "agentTrace": ["overview_logistics_guard -> awaiting_overview_lock"],
            }
            if saved_pending_msg is not None and getattr(saved_pending_msg, "id", None):
                pending_res["chat_message_id"] = saved_pending_msg.id
                pending_res["message_id"] = saved_pending_msg.id
            return pending_res

        # Issue 74, 94, 98 & 100: On Stage 3 first entry (`len(active_stops) == 0`), seed trip-level
        # Overview logistics voting cards (flights + hotel) in parallel via asyncio.gather.
        intercity_departure_route: Optional[Dict[str, Any]] = None
        if len(active_stops) == 0:
            desires_init = state.user_desires or {}
            prep_init = desires_init.get("prep_state") if isinstance(desires_init.get("prep_state"), dict) else {}
            max_theme_day_init = max((t.day for t in (state.daily_themes or [])), default=1)
            span_days_init = (
                int((state.end_date - state.start_date).days) + 1
                if (state.start_date and state.end_date and state.end_date >= state.start_date)
                else 1
            )
            total_days_init = max(1, max_theme_day_init, span_days_init)
            is_multi_day_init = total_days_init >= 2
            is_intercity_init = _is_intercity_trip(state)
            _rmode_init, tmode_init = _resolve_intercity_modes(state)
            is_transit_prebooked_init = (
                (state.transit_info is not None and state.transit_info.is_prebooked)
                or bool(desires_init.get("is_transit_prebooked"))
            )
            is_hotel_prebooked_init = bool(
                desires_init.get("is_hotel_prebooked")
                if isinstance(desires_init.get("is_hotel_prebooked"), bool)
                else prep_init.get("isHotelPrebooked", False)
            )
            ftt_init = (
                clean_optional_text(desires_init.get("flight_trip_type") or prep_init.get("flightTripType"))
                or ""
            ).upper()

            need_outbound_flight = (
                is_intercity_init
                and tmode_init == TransportMode.FLIGHT
                and not is_transit_prebooked_init
            )
            need_return_flight = need_outbound_flight and ftt_init != "ONE_WAY" and total_days_init >= 1
            need_hotel_booking = is_multi_day_init and not is_hotel_prebooked_init and bool(state.destination)

            if not self._custom_state_machine and (need_outbound_flight or need_hotel_booking):
                dep_date = state.start_date or datetime.now(VN_TIMEZONE).date()
                ret_date = (
                    state.end_date
                    if (state.end_date and state.end_date >= dep_date)
                    else dep_date + timedelta(days=max(0, total_days_init - 1))
                )
                nights_init = max(1, (ret_date - dep_date).days)
                pax_init = max(1, int(state.group_size or 1))
                raw_rooms_init = (
                    desires_init.get("rooms_count")
                    if desires_init.get("rooms_count") is not None
                    else prep_init.get("roomsCount")
                )
                rooms_init = max(1, (pax_init + 1) // 2)
                if raw_rooms_init is not None:
                    try:
                        parsed_r = int(raw_rooms_init)
                        if 1 <= parsed_r <= 30:
                            rooms_init = parsed_r
                    except (TypeError, ValueError):
                        pass
                hotel_pref_init = clean_optional_text(
                    desires_init.get("hotel_preference") or prep_init.get("hotelPreference")
                )
                hotel_pref_lower = (hotel_pref_init or "").lower()
                homestay_only_init = any(
                    tok in hotel_pref_lower for tok in ("homestay", "villa", "bungalow", "airbnb")
                )

                async def _noop_none() -> Optional[Dict[str, Any]]:
                    return None

                ext_travel = ExternalTravelService()
                out_task = _precompute_intercity_departure_route(state) if is_intercity_init else _noop_none()
                ret_task = (
                    _precompute_intercity_return_route(state, return_date_iso=ret_date.isoformat())
                    if need_return_flight
                    else _noop_none()
                )
                hotel_task = (
                    ext_travel.search_hotels_live(
                        state.destination or "",
                        checkin=dep_date.isoformat(),
                        checkout=ret_date.isoformat(),
                        guests=pax_init,
                        rooms=rooms_init,
                        keyword=hotel_pref_init,
                        homestay_only=homestay_only_init,
                        limit=8,
                        timeout=6.0,
                    )
                    if need_hotel_booking
                    else _noop_none()
                )
                gather_res = await asyncio.gather(
                    out_task, ret_task, hotel_task, return_exceptions=True
                )
                out_route_res = gather_res[0] if isinstance(gather_res[0], dict) else None
                ret_route_res = gather_res[1] if isinstance(gather_res[1], dict) else None
                hotel_res = gather_res[2] if isinstance(gather_res[2], dict) else None
                intercity_departure_route = out_route_res

                created_stops: List[PlaceStopDTO] = []
                votable_overview_stops: List[PlaceStopDTO] = []
                confirmed_road_stop: Optional[PlaceStopDTO] = None
                ov_trace: List[str] = []

                out_flight_added = False
                ret_flight_added = False
                if out_route_res is not None:
                    out_cands = out_route_res.get("flight_candidates")
                    if need_outbound_flight and isinstance(out_cands, list) and len(out_cands) >= 1:
                        out_flight_dto = _build_votable_flight_stop_dto(
                            state=state,
                            route_info=out_route_res,
                            day_number=1,
                            stop_date=dep_date,
                            leg="outbound",
                        )
                        if out_flight_dto is not None:
                            created_stops.append(out_flight_dto)
                            votable_overview_stops.append(out_flight_dto)
                            out_flight_added = True
                            ov_trace.append("search_flights (outbound Tổng Quan) -> ok")
                    elif not need_outbound_flight and is_intercity_init:
                        confirmed_road_stop = _build_confirmed_road_departure_stop_dto(
                            state=state,
                            route_info=out_route_res,
                            stop_date=dep_date,
                        )
                        created_stops.append(confirmed_road_stop)
                        ov_trace.append("compute_route (Day 1 road departure) -> ok")

                if ret_route_res is not None and need_return_flight:
                    ret_cands = ret_route_res.get("flight_candidates")
                    if isinstance(ret_cands, list) and len(ret_cands) >= 1:
                        ret_flight_dto = _build_votable_flight_stop_dto(
                            state=state,
                            route_info=ret_route_res,
                            day_number=total_days_init,
                            stop_date=ret_date,
                            leg="return",
                        )
                        if ret_flight_dto is not None:
                            created_stops.append(ret_flight_dto)
                            votable_overview_stops.append(ret_flight_dto)
                            ret_flight_added = True
                            ov_trace.append("search_flights (return Tổng Quan) -> ok")

                missing_flight_legs: List[str] = []
                if need_outbound_flight and not out_flight_added:
                    missing_flight_legs.append("chuyến bay đi")
                    ov_trace.append("search_flights (outbound Tổng Quan) -> unavailable")
                if need_return_flight and not ret_flight_added:
                    missing_flight_legs.append("chuyến bay về")
                    ov_trace.append("search_flights (return Tổng Quan) -> unavailable")
                missing_flights_notice: Optional[str] = None
                if missing_flight_legs:
                    missing_flights_notice = (
                        f"Hiện hệ thống chưa lấy được giá trực tiếp cho {' và '.join(missing_flight_legs)} "
                        "(nguồn vé tạm chậm hoặc không có chuyến khớp khung giờ); bạn có thể tag **@TripMate** "
                        "để tìm lại hoặc nhập mã sân bay mong muốn để thêm vào tab **Tổng Quan**."
                    )

                cached_hotels_list: List[Dict[str, Any]] = []
                if isinstance(hotel_res, dict) and isinstance(hotel_res.get("hotels"), list) and hotel_res["hotels"]:
                    cached_hotels_list = [h for h in hotel_res["hotels"] if isinstance(h, dict)][:10]
                    hotel_dto = _build_votable_hotel_stop_dto(
                        state=state,
                        hotel_result=hotel_res,
                        stop_date=dep_date,
                        rooms_count=rooms_init,
                        nights=nights_init,
                    )
                    if hotel_dto is not None:
                        created_stops.append(hotel_dto)
                        votable_overview_stops.append(hotel_dto)
                        ov_trace.append(f"search_hotels (Tổng Quan, {len(hotel_dto.candidate_options)} options) -> ok")

                if votable_overview_stops:
                    next_desires_ov = {
                        **(state.user_desires or {}),
                        "is_day_complete": False,
                        "is_itinerary_complete": False,
                    }
                    next_state = state.model_copy(
                        update={
                            "plan_stops": [*state.plan_stops, *created_stops],
                            "user_desires": next_desires_ov,
                            **(
                                {"cached_hotel_pool": cached_hotels_list}
                                if cached_hotels_list
                                else {}
                            ),
                        }
                    )
                    persisted_plan_id = plan_id
                    first_votable_stop_id: Optional[str] = None
                    for dto_item in created_stops:
                        persisted_pair = await self._persist_with_session(
                            event_id,
                            lambda db, _dto=dto_item, _plan_id=persisted_plan_id: self.plan_persistence.append_curated_stop_to_plan(  # type: ignore[union-attr]
                                db,
                                event_id,
                                next_state,
                                _dto,
                                plan_id=_plan_id,
                            ),
                        )
                        if persisted_pair is not None:
                            saved_plan, saved_stop = persisted_pair
                            if getattr(saved_plan, "id", None):
                                persisted_plan_id = saved_plan.id
                            if (
                                first_votable_stop_id is None
                                and dto_item.stop_status == StopStatus.VOTING_OPEN
                                and getattr(saved_stop, "id", None)
                            ):
                                first_votable_stop_id = saved_stop.id

                    record = await self.checkpoint_dal.save_checkpoint(
                        next_state,
                        metadata={
                            "task_type": task_type,
                            "execution_status": "overview_logistics_curated",
                            "overview_stops_count": len(votable_overview_stops),
                        },
                    )

                    raw_rc_ov = (state.user_desires or {}).get("recent_chat")
                    rc_lines_ov: List[str] = []
                    if isinstance(raw_rc_ov, list):
                        for item in compact_chat_history_messages(raw_rc_ov[-6:]):
                            r_up = str(item.get("role") or "").upper()
                            au = str(item.get("author") or "").strip()
                            sp = "@TripMate" if r_up == "AI" else (au if au and au.upper() not in ("USER", "AI", "SYSTEM") else "Thành viên")
                            rc_lines_ov.append(f"[{sp}]: {str(item['content']).strip()}")

                    summary_msg = await self._compose_overview_logistics_chat_message(
                        event_id=event_id,
                        state=next_state,
                        overview_stops=votable_overview_stops,
                        confirmed_road_stop=confirmed_road_stop,
                        recent_chat=rc_lines_ov,
                        user_id=user_id,
                        missing_flights_notice=missing_flights_notice,
                    )
                    saved_intro_msg = await self._persist_with_session(
                        event_id,
                        lambda db: self.plan_persistence.persist_agent_chat_reply(  # type: ignore[union-attr]
                            db,
                            event_id,
                            summary_msg,
                            message_type=ChatMessageType.AGENT_TRIGGER,
                            metadata={
                                "action": "overview_logistics_curated",
                                "plan_id": persisted_plan_id,
                                "stop_id": first_votable_stop_id,
                                "overview_stops_count": len(votable_overview_stops),
                                "agentTrace": ov_trace,
                            },
                        ),
                    )
                    ov_result: Dict[str, Any] = {
                        "event_type": "plan:updated",
                        "action": "overview_logistics_curated",
                        "open_overview_tab": True,
                        "overview_stops_count": len(votable_overview_stops),
                        "status": "completed",
                        "execution_status": "overview_logistics_curated",
                        "phase": record.phase.value,
                        "checkpoint_version": record.version,
                        "plan_id": persisted_plan_id,
                        "stop_id": first_votable_stop_id,
                        "day_number": 1,
                        "stops_count": len(next_state.plan_stops),
                        "is_day_complete": False,
                        "is_itinerary_complete": False,
                        "summary": summary_msg,
                        "agentTrace": ov_trace,
                    }
                    if saved_intro_msg is not None and getattr(saved_intro_msg, "id", None):
                        ov_result["chat_message_id"] = saved_intro_msg.id
                        ov_result["message_id"] = saved_intro_msg.id
                    return ov_result
            elif is_intercity_init:
                intercity_departure_route = await _precompute_intercity_departure_route(state)

            if intercity_departure_route is not None:
                state.set_turn_value("pending_intercity_departure_route", intercity_departure_route)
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
        cached_pool = state.cached_poi_pool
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
            max_total=15,
            max_per_category=5,
        )

        target_day_hint = payload.get("target_day")
        schedule_context = _build_schedule_context(
            state,
            active_stops,
            requested_target_day=target_day_hint,
            remaining_vnd=remaining_vnd,
        )
        # Issue 114: Store per-turn requested_target_day in turn_scratchpad so commit_next_stop
        # deterministically enforces day locking without leaking into persisted checkpoints.
        state.set_turn_value("requested_target_day", schedule_context["requested_target_day"])

        # Issue 94 & 114: Pre-compute reverse return route / live return flights on Day N when needed
        intercity_return_route: Optional[Dict[str, Any]] = None
        if schedule_context["needs_return_transit"] and schedule_context[
            "requested_target_day"
        ] in (None, schedule_context["total_days"]):
            final_day_date = (
                schedule_context["days"][-1]["date"]
                if schedule_context["days"]
                else None
            )
            intercity_return_route = await _precompute_intercity_return_route(
                state,
                return_date_iso=final_day_date,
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

        desires_now = state.user_desires or {}
        prep_now = desires_now.get("prep_state") if isinstance(desires_now.get("prep_state"), dict) else {}
        resolved_trip_theme = (
            (str(desires_now.get("theme")).strip() if desires_now.get("theme") else None)
            or (str(prep_now.get("theme")).strip() if prep_now.get("theme") else None)
            or None
        )
        raw_curate_context: Dict[str, Any] = {
            "destination": state.destination,
            "origin_city": state.origin_city,
            "start_date": state.start_date.isoformat() if state.start_date else None,
            "end_date": state.end_date.isoformat() if state.end_date else None,
            "group_size": state.group_size,
            "total_budget_vnd": str(budget_limit) if budget_limit is not None else None,
            "already_spent_vnd": str(spent_vnd) if spent_vnd > Decimal("0") else None,
            "trip_theme": resolved_trip_theme,
            "outbound_time_window": desires_now.get("outbound_time_window") or prep_now.get("outboundTimeWindow"),
            "return_time_window": desires_now.get("return_time_window") or prep_now.get("returnTimeWindow"),
            "flight_trip_type": desires_now.get("flight_trip_type") or prep_now.get("flightTripType"),
            "preferred_airline": desires_now.get("preferred_airline") or prep_now.get("preferredAirline"),
            "rooms_count": desires_now.get("rooms_count") or prep_now.get("roomsCount"),
            "hotel_preference": desires_now.get("hotel_preference") or prep_now.get("hotelPreference"),
            "dietary_preferences": state.dietary_preferences,
            "schedule_context": schedule_context,
            "intercity_departure_route": intercity_departure_route,
            "intercity_return_route": intercity_return_route,
            "recent_chat": formatted_recent_chat,
            "cached_poi_pool": compact_cached_pool,
        }
        curate_context = {
            k: v
            for k, v in raw_curate_context.items()
            if v is not None and v != "" and v != [] and v != {}
        }
        curate_context["schedule_context"] = schedule_context
        curate_context["cached_poi_pool"] = compact_cached_pool
        user_note_hint = raw_content.strip()
        short_prompt_parts = [
            "Hãy tuyển chọn & kiểm chứng đúng 1 điểm dừng tiếp theo theo thứ tự thời gian và gọi `commit_next_stop`."
        ]
        if schedule_context["target_day_locked"]:
            short_prompt_parts.append(
                f"BẮT BUỘC xếp đúng vào Ngày {schedule_context['requested_target_day']}."
            )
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
                    include_prior_history=False,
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
        raw_new_stop = exec_result.state.get_turn_value("last_curated_stop")
        raw_dep_stop = exec_result.state.get_turn_value("last_curated_departure_stop")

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
            exec_result.state.pop_turn_value("last_curated_stop", None)
            exec_result.state.pop_turn_value("last_curated_departure_stop", None)
            exec_result.state.pop_turn_value("pending_intercity_departure_route", None)
            exec_result.state.pop_turn_value("requested_target_day", None)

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
                locked_row = next((s for s in active_stops if s.id == locked_stop_id), None)
                if locked_row is None:
                    return None
                non_overview_activity_stops = [
                    s
                    for s in active_stops
                    if not is_fixed_anchor_stop(getattr(s, "metadata_", None))
                    and not is_overview_logistics_stop(getattr(s, "metadata_", None))
                    and getattr(s, "category", None) != StopCategory.TRANSPORT
                ]
                overview_just_completed = bool(
                    is_overview_logistics_stop(getattr(locked_row, "metadata_", None))
                    and len(non_overview_activity_stops) == 0
                )
                if overview_just_completed:
                    latest_stop = locked_row
                else:
                    curated_active_stops = [
                        s
                        for s in active_stops
                        if not is_fixed_anchor_stop(getattr(s, "metadata_", None))
                        and get_overview_role(getattr(s, "metadata_", None)) != "return_flight"
                        and not (
                            get_overview_role(getattr(s, "metadata_", None)) == "hotel_booking"
                            and len(non_overview_activity_stops) > 0
                        )
                    ]
                    if not curated_active_stops:
                        return None
                    latest_stop = max(curated_active_stops, key=_active_stop_chronological_key)
                    if latest_stop.id != locked_stop_id:
                        return None

                if not include_context:
                    return {"fresh": True, "overview_logistics_completed": overview_just_completed}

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
                    "overview_logistics_completed": overview_just_completed,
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
        overview_logistics_completed: bool = False,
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
        eff_overview_completed = bool(
            overview_logistics_completed or snap.get("overview_logistics_completed", False)
        )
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
            "overview_logistics_completed": eff_overview_completed,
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
                    max_tokens=1024,
                )
            )
            last_provider = llm_response.provider
            last_model = llm_response.model
            if llm_response.usage_metadata:
                usage_records.append(llm_response.usage_metadata)
            raw_nudge = _extract_assistant_text(llm_response.content).strip()
            if raw_nudge and (llm_response.finish_reason or "").strip().lower() != "length":
                nudge_text = raw_nudge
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
                overview_logistics_completed=eff_overview_completed,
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
