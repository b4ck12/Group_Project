"""Pure Python AsyncIO Two-Phase State Machine for TripMate AI (TASK-109, ADR-001)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
import time
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional, Type, Union
import uuid

from pydantic import BaseModel, Field

from app.ai_agents.context_loader import compact_chat_history_messages
from app.ai_agents.model_abstraction import (
    AgentEvent,
    ContentItem,
    LLMModelAbstraction,
    LlmRequest,
    LlmResponse,
    Message,
    ToolCall,
    ToolResult,
    log_step_token_attribution,
)
from app.ai_agents.state import AgentMessageDTO, AgentPhase, AgentState
from app.ai_agents.tools import (
    BaseTool,
    FunctionTool,
    build_model_schema_tool_definition,
    format_tool_definition,
)
from app.core.config import settings
from app.core.sanitization import MAX_CHAT_MESSAGE_LENGTH, sanitize_ai_prompt

logger = logging.getLogger(__name__)

PhaseHandler = Callable[[AgentState, str, List[BaseTool]], Awaitable[AgentState]]

ASK_USER_TOOL_NAME = "ask_user"

VN_TIMEZONE = timezone(timedelta(hours=7))
_WEEKDAYS_VI = (
    "Thứ Hai",
    "Thứ Ba",
    "Thứ Tư",
    "Thứ Năm",
    "Thứ Sáu",
    "Thứ Bảy",
    "Chủ Nhật",
)


def get_vietnam_now_context() -> Dict[str, Any]:
    """Return authoritative current time in Asia/Ho_Chi_Minh (UTC+7)."""
    now_vn = datetime.now(VN_TIMEZONE)
    weekday_vi = _WEEKDAYS_VI[now_vn.weekday()]
    return {
        "timezone": "Asia/Ho_Chi_Minh",
        "utc_offset": "+07:00",
        "iso_datetime": now_vn.isoformat(timespec="seconds"),
        "date": now_vn.strftime("%Y-%m-%d"),
        "time_24h": now_vn.strftime("%H:%M"),
        "weekday_vi": weekday_vi,
        "human_vi": f"{now_vn.strftime('%H:%M')}, {weekday_vi}, ngày {now_vn.strftime('%d/%m/%Y')} (giờ Việt Nam, UTC+7)",
    }


REALTIME_CAPABILITY_BOUNDARIES = (
    "REALTIME DATA HONESTY BOUNDARIES:\n"
    "- CAN verify live: Vietnam time, venue ratings/reviews/listed hours, weather, FX, road routes, "
    "live OTA hotel/homestay price & availability snapshots (plus rooms, contact, amenities, and "
    "verified check-in/out when `check_in_out_is_default=False`), and live flight schedules/fare snapshots.\n"
    "- CANNOT verify live: property check-in/check-out clock policies when `check_in_out_is_default=True` "
    "(label 14:00/12:00 as standard reference), unlisted amenities, restaurant tables, sudden closures, "
    "Grab/taxi surge, or live road incidents.\n"
    "- OTA hotel/flight rates fluctuate until booked; remind the group in Vietnamese to confirm live "
    "prices, policies, and open status before paying/going, and never mention internal tool/code names."
)

DEFAULT_MACRO_INSTRUCTIONS = (
    "You are TripMate AI drafting high-level directions & daily themes ('Chủ đề & Hướng đi'). "
    "Use real room/user facts only — NEVER fabricate destination, dates, budget, group size, or transit. "
    "Treat `event_name` as a room title, never a conflicting destination when `destination` or "
    "'bảng Chuẩn bị chuyến đi' already sets one.\n"
    "RULES:\n"
    "1. Call `update_trip_facts` FIRST whenever the user confirms any trip fact before calling `ask_user` "
    "for remaining missing fields. If the user asks for advice first, answer helpfully before asking.\n"
    "2. Before proposing intercity transit or committing, call `check_travel_feasibility` across "
    "`origin_city -> destination`, `duration_days`, and `total_budget`. Cite road km/hours ONLY from "
    "that tool (never guess). Reject modes whose round-trip eats most of the trip; warn upfront with "
    "concrete trade-offs if unbooked flights cannot fit the budget.\n"
    "3. STRICT UI LABELS — NO JARGON OR RAW ENUMS:\n"
    "   - NEVER print raw backend enums anywhere, even in parentheses (banned: VACATION, DAY_HANGOUT, "
    "MODERATE, ECONOMY, LUXURY, FLIGHT, TRAIN, INTERCITY_BUS, NONE, VOTING_OPEN, SELECTED_AFTER_VOTE).\n"
    "   - NEVER write internal terms ('Phase 1', 'Phase 2', 'Macro', 'khóa Macro', 'Prep Form', "
    "'Host (bạn)', 'Host lock', 'Khoá hướng đi', 'Option A/B/C', 'phương án A/B/C', tool/schema names).\n"
    "   - ALWAYS use exact screen labels: 'bảng Chuẩn bị chuyến đi', 'Xác nhận sẵn sàng', "
    "'Gọi @TripMate tìm & tính ngày giờ', 'Chủ đề & Hướng đi', 'Phần 1 · Hướng đi tổng thể', "
    "'Phần 2 · Chủ đề từng ngày', 'Chốt Khung Chính', 'Lịch trình chi tiết', 'Trưởng nhóm' (or 'bạn' if solo).\n"
    "   - Distinguish intercity transit from local transport inside the destination.\n"
    "4. Once facts are confirmed and feasible, call `calculate_budget_matrix` and `commit_macro_plan` "
    "(no venue APIs). Summarize in Vietnamese, invite voting on 'Phần 1 · Hướng đi tổng thể' and "
    "'Phần 2 · Chủ đề từng ngày', and ask Trưởng nhóm (or 'bạn') to click 'Chốt Khung Chính' to enter "
    "'Lịch trình chi tiết'. Add 1 short non-blocking question (if unset) for preferred departure/return "
    "hours (plus khứ hồi/một chiều & airline if flying) and room count / lodging preference (or prebooked) "
    "so 'Tổng Quan' matches their needs. To add an alternative direction or day theme for voting on an "
    "existing draft, call `upsert_macro_proposal` (omit `proposal_key`) or `upsert_day_theme_option` "
    "(omit `replace_option_id`).\n"
    + REALTIME_CAPABILITY_BOUNDARIES
)

DEFAULT_NEXT_STOP_INSTRUCTIONS = (
    "You are TripMate AI in Progressive Per-Stop Curation. Curate and commit EXACTLY ONE next "
    "chronological `PlanStop` via `commit_next_stop` (target 2-4 tool calls).\n"
    "RULES:\n"
    "1. SCHEDULE, `recent_chat`, & TARGET DAY LOCK:\n"
    "   - Inspect `schedule_context` (`requested_target_day`, `target_day_locked`, `total_days`, "
    "`remaining_budget_vnd`, `is_multi_day_trip`, `has_hotel_in_plan`, `is_hotel_prebooked`, "
    "`needs_return_transit`, `days`) and `recent_chat` (all times in Vietnam `+07:00`).\n"
    "   - If `target_day_locked == True`, you MUST schedule strictly on `Day {requested_target_day}` "
    "in a free non-overlapping window (NEVER jump days; call `ask_user` if no sensible window remains). "
    "Only advance to Day N+1 when `target_day_locked == False` and the current day is covered.\n"
    "   - Respect `fixed: true` anchors and `overview_role` stops (`hotel_booking`, `return_flight`): "
    "NEVER overlap any stop, and finish final-day activities >= 90 min before locked `return_flight`.\n"
    "   - Prioritize explicit group requests in `recent_chat` over generic templates while obeying all guards.\n"
    "   - INTERCITY MỐC #1: When `intercity_departure_route` is present (Day 1, 0 stops), backend "
    "auto-creates Mốc #1 (`Khởi hành & Di chuyển`). Set `departure_start_time` (`+07:00`, from `04:00`), "
    "optional `departure_note`, and start `stop` (Mốc #2) at or after departure + `duration_minutes`.\n"
    "   - TIME (`+07:00`): Emit `YYYY-MM-DDTHH:MM:00+07:00` (never UTC `'Z'`; local date == `stop_date`). "
    "Match `time_slot`: `MORNING` (`05:00–12:00`), `AFTERNOON` (`11:30–18:00`), `EVENING` (`17:30–23:30`). "
    "Realistic hours: breakfast `07:00–09:30`, morning `08:00–11:30` (sunrise `05:30–08:00`), lunch "
    "`11:30–13:30`, afternoon `13:30–17:30`, dinner `18:00–20:30`, evening `20:00–22:30`; no `RESTAURANT`/`CAFE` "
    "in `00:00–05:30` unless explicitly requested.\n"
    "   - Set `is_day_complete=True` when finishing a day; `is_itinerary_complete=True` ONLY when "
    "finishing the final day (after any required return transit).\n"
    "2. HOTEL-FIRST, RETURN LEG, CATEGORY BALANCE & SEARCH:\n"
    "   - Multi-day lodging (`is_multi_day_trip=True`): ALWAYS use `search_hotels` (not `search_places`) "
    "for canonical OTA `place_ref_id`s with 2-3 options in `candidate_options`. If `has_hotel_in_plan == False` "
    "and `is_hotel_prebooked == False` on Day 1: curate `Nhận phòng & nghỉ ngơi` (`HOTEL`) before afternoon "
    "sightseeing (after 1 light morning stop if arrival < 11:30). Do not add another `HOTEL` on Day 2+ "
    "in the same city unless asked.\n"
    "   - Final-day return (`needs_return_transit=True`): schedule return `TRANSPORT` (honoring "
    "`return_time_window` & `intercity_return_route`, with 2-3 timed `flight_candidates` if flying) "
    "before `is_itinerary_complete=True`.\n"
    "   - Balance sightseeing (`ATTRACTION`/`ENTERTAINMENT`) & meals (`RESTAURANT`); default AT MOST 1 `CAFE` "
    "per day (check `schedule_context.days[*].category_counts`) unless coffee-focused.\n"
    "   - Reuse fresh unused venues from `cached_poi_pool` when suitable; otherwise call `search_places` "
    "(1-2 calls) ALWAYS passing an explicit `category` plus `lat`/`lng` of the previous confirmed stop "
    "for same-half-day locality.\n"
    "3. GROUNDING, `slot_title`, UNIQUENESS & DISTANCE GUARD:\n"
    "   - Copy exact `place_id`, `name`, `address`, `lat`, `lng` from tools/cache; NEVER invent venues. "
    "NEVER repeat any `place_ref_id` already in `schedule_context.days[*].stops[*].ref` (neither primary "
    "nor `candidate_options`/`backup_options`).\n"
    "   - Set `slot_title` to a 2-6 word Vietnamese activity label (e.g. 'Ăn trưa đặc sản', 'Tham quan & chụp ảnh') "
    "— NEVER a venue name.\n"
    "   - Distance Guard (`FIRST_HALF`=`MORNING`, `SECOND_HALF`=`AFTERNOON`+`EVENING`): `RESTAURANT`/`CAFE`/`SHOPPING` "
    "and `candidate_options`/`backup_options` <= 2.5 km / <= 20 min; `ATTRACTION`/`ENTERTAINMENT` <= 30 min road "
    "(<= 12 km). Schedule far landmarks (> 30 min / > 12 km) as the SOLE `MORNING` stop. Call `get_travel_route` "
    "only when verifying motorbike/walking/mountain legs (commit enforces Tier-3 automatically).\n"
    "4. CANDIDATES, BACKUPS, NOTE HYGIENE & REPLY:\n"
    "   - Include 2-3 real nearby (`<= 2.5 km`) `candidate_options` (Candidate #1 = primary), 1-2 `backup_options`, "
    "and 2-3 `recommended_dishes` for dining/cafe matching dietary notes. Keep `stop.note` to venue/dish tips — "
    "do NOT write transit mode/km/minutes claims (UI renders live OSRM transit badges).\n"
    "   - Call `commit_next_stop` once ready, then reply concisely in Vietnamese (no raw enums). A newly "
    "curated stop is open for voting — NEVER announce it with '✅ Đã chốt' or 'Đã chốt điểm'! Phrase as "
    "'Đã đề xuất Điểm #X (Ngày Y) kèm các lựa chọn để cả nhóm bình chọn' and invite clicking 'Chốt điểm này'. "
    "If blocked or zero venues found, call `ask_user` honestly.\n"
    + REALTIME_CAPABILITY_BOUNDARIES
)


class AgentExecutionResult(BaseModel):
    """Output envelope returned by TwoPhaseStateMachine.run()."""

    state: AgentState
    output: Optional[Any] = None
    status: Literal[
        "completed",
        "awaiting_user_input",
        "awaiting_macro_lock",
        "awaiting_final_lock",
        "max_steps_reached",
        "finalized",
        "error",
    ] = "completed"
    error_message: Optional[str] = None
    pending_question: Optional[str] = None
    missing_fields: List[str] = Field(default_factory=list)
    suggested_options: List[str] = Field(default_factory=list)
    events: List[AgentEvent] = Field(default_factory=list)
    usage_records: List[Dict[str, Any]] = Field(default_factory=list)
    agent_trace: List[str] = Field(default_factory=list)


def build_ask_user_tool() -> FunctionTool:
    """First-class tool allowing the native agent to pause and ask the group for missing facts."""
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": (
                    "Clear, friendly question (matching the user's language) asking the group "
                    "for the missing or ambiguous information."
                ),
            },
            "missing_fields": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Machine-readable field keys that are missing or ambiguous, e.g. "
                    "['destination', 'dates', 'total_budget', 'transit_mode', 'target_stop']."
                ),
            },
            "suggested_options": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional quick-reply suggestions the user can pick from.",
            },
        },
        "required": ["question", "missing_fields"],
    }

    def _ask_user(
        state: AgentState,
        question: str,
        missing_fields: List[str],
        suggested_options: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        clean_q = (question or "").strip()
        if not clean_q:
            raise ValueError("question must be a non-empty string.")
        clean_fields = [str(f).strip() for f in (missing_fields or []) if str(f).strip()]
        clean_opts = [str(o).strip() for o in (suggested_options or []) if str(o).strip()]
        state.pending_questions = [clean_q]
        state.missing_fields = clean_fields
        state.suggested_options = clean_opts
        state.messages.append(AgentMessageDTO(role="assistant", content=clean_q))
        return {
            "status": "awaiting_user_input",
            "question": clean_q,
            "missing_fields": clean_fields,
            "suggested_options": clean_opts,
        }

    return FunctionTool(
        func=_ask_user,
        name=ASK_USER_TOOL_NAME,
        description=(
            "Pause execution and ask the user/group a targeted question when required trip "
            "information (destination, dates, budget, transit mode, group size, or target stop) "
            "is missing or ambiguous. Never guess or fabricate missing user inputs."
        ),
        tool_definition=format_tool_definition(
            name=ASK_USER_TOOL_NAME,
            description=(
                "Pause execution and ask the user/group for missing or ambiguous information "
                "instead of fabricating defaults."
            ),
            parameters=parameters,
        ),
    )


def build_structured_output_tool(
    output_model: Type[BaseModel],
    name: str = "final_answer",
) -> FunctionTool:
    """Create a strict validation tool preserving `$defs` for nested Pydantic schemas."""
    description = f"Return final structured output matching {output_model.__name__}."
    tool_definition = build_model_schema_tool_definition(
        name=name,
        description=description,
        model_cls=output_model,
    )

    def _validate_output(output: Dict[str, Any]) -> Dict[str, Any]:
        validated = output_model.model_validate(output)
        return validated.model_dump(mode="json")

    return FunctionTool(
        func=_validate_output,
        name=name,
        description=description,
        tool_definition=tool_definition,
    )


class TwoPhaseStateMachine:
    """Explicit AsyncIO state machine orchestrating Phase 1 Macro, Phase 2 Micro, and Phase 3 Adaptation."""

    def __init__(
        self,
        model: LLMModelAbstraction,
        tools: Optional[List[Union[BaseTool, Callable[..., Any]]]] = None,
        max_steps: Optional[int] = None,
        macro_instructions: str = DEFAULT_MACRO_INSTRUCTIONS,
        micro_instructions: str = DEFAULT_NEXT_STOP_INSTRUCTIONS,
        finalized_instructions: str = "",
        macro_tools: Optional[List[Union[BaseTool, Callable[..., Any]]]] = None,
        finalized_tools: Optional[List[Union[BaseTool, Callable[..., Any]]]] = None,
        macro_handler: Optional[PhaseHandler] = None,
        micro_handler: Optional[PhaseHandler] = None,
        finalized_handler: Optional[PhaseHandler] = None,
        extra_system_context: Optional[str] = None,
        include_default_state_context: bool = True,
        include_prior_history: bool = True,
        agent_name: Optional[str] = None,
    ):
        self.model = model
        self.tools: List[BaseTool] = [
            t if isinstance(t, BaseTool) else FunctionTool(t) for t in (tools or [])
        ]
        self.macro_tools: List[BaseTool] = [
            t if isinstance(t, BaseTool) else FunctionTool(t) for t in (macro_tools or [])
        ]
        self.finalized_tools: List[BaseTool] = [
            t if isinstance(t, BaseTool) else FunctionTool(t) for t in (finalized_tools or [])
        ]
        self.max_steps = max_steps if max_steps is not None else settings.AI_MAX_STEPS_PER_SESSION
        self.macro_instructions = macro_instructions
        self.micro_instructions = micro_instructions
        self.finalized_instructions = finalized_instructions
        self.macro_handler = macro_handler
        self.micro_handler = micro_handler
        self.finalized_handler = finalized_handler
        self.extra_system_context = extra_system_context
        self.include_default_state_context = include_default_state_context
        self.include_prior_history = include_prior_history
        self.agent_name = agent_name

    def resolve_phase(self, state: AgentState) -> AgentPhase:
        """Determine active phase strictly from Host-controlled lock flags."""
        if state.final_locked:
            return AgentPhase.FINALIZED
        if state.macro_locked:
            return AgentPhase.MICRO_CURATION
        return AgentPhase.MACRO_PLANNING

    async def run(
        self,
        state: AgentState,
        user_input: Optional[str] = None,
        *,
        max_input_length: int = MAX_CHAT_MESSAGE_LENGTH,
    ) -> AgentExecutionResult:
        """Execute the active phase on `state`, respecting step caps and lock invariants."""
        initial_macro_locked = state.macro_locked
        initial_final_locked = state.final_locked

        execution_id = f"{state.event_id}:{uuid.uuid4().hex[:8]}"
        events: List[AgentEvent] = []
        usage_records: List[Dict[str, Any]] = []
        agent_trace: List[str] = []

        state.phase = self.resolve_phase(state)
        prior_history: List[AgentMessageDTO] = (
            list(state.messages[-16:]) if self.include_prior_history else []
        )

        if user_input:
            try:
                user_input = sanitize_ai_prompt(user_input, max_length=max_input_length)
            except ValueError as exc:
                self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
                return AgentExecutionResult(
                    state=state,
                    output=None,
                    status="error",
                    error_message=str(exc),
                    events=events,
                    usage_records=usage_records,
                    agent_trace=agent_trace,
                )
            state.messages.append(AgentMessageDTO(role="user", content=user_input))
            events.append(
                AgentEvent(
                    execution_id=execution_id,
                    author="user",
                    content=[Message(role="user", content=user_input)],
                )
            )

        if state.phase == AgentPhase.FINALIZED:
            if self.finalized_handler is not None:
                state = await self.finalized_handler(state, user_input or "", self.tools)
                self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
                if state.pending_questions:
                    return AgentExecutionResult(
                        state=state,
                        output=state.pending_questions[-1],
                        status="awaiting_user_input",
                        pending_question=state.pending_questions[-1],
                        missing_fields=list(state.missing_fields),
                        suggested_options=list(state.suggested_options),
                        events=events,
                        usage_records=usage_records,
                        agent_trace=agent_trace,
                    )
                return AgentExecutionResult(
                    state=state,
                    output=state.messages[-1].content if state.messages else None,
                    status="finalized",
                    events=events,
                    usage_records=usage_records,
                    agent_trace=agent_trace,
                )

            if self.finalized_tools:
                output, loop_status, error_message = await self._run_phase_loop(
                    state=state,
                    execution_id=execution_id,
                    events=events,
                    prior_history=prior_history,
                    active_tools=self.finalized_tools,
                    instructions=self.finalized_instructions,
                    usage_records=usage_records,
                    agent_trace=agent_trace,
                )
                self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
                return self._build_loop_result(
                    state=state,
                    output=output,
                    loop_status=loop_status,
                    default_done_status="finalized",
                    error_message=error_message,
                    events=events,
                    usage_records=usage_records,
                    agent_trace=agent_trace,
                )

            self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
            return AgentExecutionResult(
                state=state,
                output=None,
                status="finalized",
                events=events,
                usage_records=usage_records,
                agent_trace=agent_trace,
            )

        if state.phase == AgentPhase.MACRO_PLANNING:
            # Phase 1 never exposes external travel APIs to save tokens before Macro Lock.
            if self.macro_handler is not None:
                state = await self.macro_handler(state, user_input or "", [])
                state.step_count += 1
                self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
                if state.pending_questions:
                    return AgentExecutionResult(
                        state=state,
                        output=state.pending_questions[-1],
                        status="awaiting_user_input",
                        pending_question=state.pending_questions[-1],
                        missing_fields=list(state.missing_fields),
                        suggested_options=list(state.suggested_options),
                        events=events,
                        usage_records=usage_records,
                        agent_trace=agent_trace,
                    )
                return AgentExecutionResult(
                    state=state,
                    output=state.messages[-1].content if state.messages else None,
                    status="awaiting_macro_lock",
                    events=events,
                    usage_records=usage_records,
                    agent_trace=agent_trace,
                )

            output, loop_status, error_message = await self._run_phase_loop(
                state=state,
                execution_id=execution_id,
                events=events,
                prior_history=prior_history,
                active_tools=self.macro_tools,
                instructions=self.macro_instructions,
                usage_records=usage_records,
                agent_trace=agent_trace,
            )
            self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
            return self._build_loop_result(
                state=state,
                output=output,
                loop_status=loop_status,
                default_done_status="awaiting_macro_lock",
                error_message=error_message,
                events=events,
                usage_records=usage_records,
                agent_trace=agent_trace,
            )

        # Phase 2: MICRO_CURATION
        if self.micro_handler is not None:
            state = await self.micro_handler(state, user_input or "", self.tools)
            state.step_count += 1
            self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
            if state.pending_questions:
                return AgentExecutionResult(
                    state=state,
                    output=state.pending_questions[-1],
                    status="awaiting_user_input",
                    pending_question=state.pending_questions[-1],
                    missing_fields=list(state.missing_fields),
                    suggested_options=list(state.suggested_options),
                    events=events,
                    usage_records=usage_records,
                    agent_trace=agent_trace,
                )
            return AgentExecutionResult(
                state=state,
                output=state.messages[-1].content if state.messages else None,
                status="awaiting_final_lock",
                events=events,
                usage_records=usage_records,
                agent_trace=agent_trace,
            )

        output, loop_status, error_message = await self._run_phase_loop(
            state=state,
            execution_id=execution_id,
            events=events,
            prior_history=prior_history,
            active_tools=self.tools,
            instructions=self.micro_instructions,
            usage_records=usage_records,
            agent_trace=agent_trace,
        )
        self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
        return self._build_loop_result(
            state=state,
            output=output,
            loop_status=loop_status,
            default_done_status="awaiting_final_lock",
            error_message=error_message,
            events=events,
            usage_records=usage_records,
            agent_trace=agent_trace,
        )

    @staticmethod
    def _build_loop_result(
        *,
        state: AgentState,
        output: Optional[str],
        loop_status: Literal["completed", "awaiting_user_input", "max_steps_reached", "error"],
        default_done_status: Literal["awaiting_macro_lock", "awaiting_final_lock", "finalized"],
        error_message: Optional[str],
        events: List[AgentEvent],
        usage_records: List[Dict[str, Any]],
        agent_trace: Optional[List[str]] = None,
    ) -> AgentExecutionResult:
        trace_list = list(agent_trace or [])
        if loop_status == "awaiting_user_input":
            question = output or (state.pending_questions[-1] if state.pending_questions else None)
            return AgentExecutionResult(
                state=state,
                output=question,
                status="awaiting_user_input",
                pending_question=question,
                missing_fields=list(state.missing_fields),
                suggested_options=list(state.suggested_options),
                events=events,
                usage_records=usage_records,
                agent_trace=trace_list,
            )
        if loop_status == "error":
            return AgentExecutionResult(
                state=state,
                output=output,
                status="error",
                error_message=error_message,
                events=events,
                usage_records=usage_records,
                agent_trace=trace_list,
            )
        if loop_status == "max_steps_reached":
            return AgentExecutionResult(
                state=state,
                output=output,
                status="max_steps_reached",
                events=events,
                usage_records=usage_records,
                agent_trace=trace_list,
            )
        return AgentExecutionResult(
            state=state,
            output=output,
            status=default_done_status,
            events=events,
            usage_records=usage_records,
            agent_trace=trace_list,
        )

    async def _run_phase_loop(
        self,
        state: AgentState,
        execution_id: str,
        events: List[AgentEvent],
        prior_history: List[AgentMessageDTO],
        active_tools: List[BaseTool],
        instructions: str,
        usage_records: List[Dict[str, Any]],
        agent_trace: Optional[List[str]] = None,
    ) -> tuple[
        Optional[str],
        Literal["completed", "awaiting_user_input", "max_steps_reached", "error"],
        Optional[str],
    ]:
        """Run per-turn bounded think-act steps until completion, ask_user pause, error, or max_steps."""
        # Issue 27: enforce max_steps strictly PER TURN (run invocation) using local turn_steps,
        # keeping state.step_count purely as a lifetime telemetry counter so a room never deadlocks.
        # Issue 46: track consecutive identical tool errors to break infinite retry storms cleanly.
        # Round 11 (Rec #1) & Round 21 (Issue 112): Freeze BOTH `turn_now_ctx` and the default
        # `Current TripMate AgentState Context` once per turn so mid-turn state mutations
        # (`update_trip_facts`, `commit_macro_plan`) never invalidate the KV-cache prefix.
        # The LLM already observes every mid-turn state change inside the appended ToolResult messages.
        turn_now_ctx = get_vietnam_now_context()
        turn_state_context = (
            self._serialize_state_context_block(state, prior_history=prior_history)
            if (not self.extra_system_context and self.include_default_state_context)
            else None
        )
        turn_steps = 0
        consecutive_error_sig: Optional[tuple[str, str]] = None
        consecutive_error_count = 0
        while turn_steps < self.max_steps:
            prev_event_count = len(events)
            try:
                output, should_continue, paused_for_user = await self.step(
                    state=state,
                    execution_id=execution_id,
                    events=events,
                    prior_history=prior_history,
                    active_tools=active_tools,
                    instructions=instructions,
                    usage_records=usage_records,
                    agent_trace=agent_trace,
                    turn_now_ctx=turn_now_ctx,
                    frozen_state_context=turn_state_context,
                    step_index=turn_steps + 1,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "agent_phase_loop_error event_id=%s phase=%s step=%d error=%s",
                    state.event_id,
                    state.phase.value,
                    turn_steps,
                    exc,
                )
                return None, "error", f"{type(exc).__name__}: {exc}"
            turn_steps += 1
            if paused_for_user:
                return output, "awaiting_user_input", None
            if not should_continue:
                if output is not None:
                    return output, "completed", None
                finish_reason = usage_records[-1].get("finish_reason") if usage_records else None
                if finish_reason == "length":
                    return (
                        None,
                        "error",
                        "LLM response was truncated (finish_reason='length') "
                        "with no output or tool calls.",
                    )
                return (
                    None,
                    "error",
                    f"LLM returned empty output with no tool calls (finish_reason={finish_reason!r}).",
                )

            # Inspect tool results from this step for identical consecutive failure loop (Issue 46)
            step_tool_results: List[ToolResult] = []
            for ev in events[prev_event_count:]:
                if ev.author == "tool_runner":
                    step_tool_results.extend(
                        item for item in ev.content if isinstance(item, ToolResult)
                    )
            if step_tool_results:
                failed = [tr for tr in step_tool_results if tr.status == "error"]
                if failed and len(failed) == len(step_tool_results):
                    first_err = failed[0]
                    err_text = str(first_err.content[0] if first_err.content else "").strip()
                    first_line = err_text.splitlines()[0][:160] if err_text else "unknown_error"
                    sig = (first_err.name, first_line)
                    if sig == consecutive_error_sig:
                        consecutive_error_count += 1
                    else:
                        consecutive_error_sig = sig
                        consecutive_error_count = 1

                    if consecutive_error_count == 3:
                        logger.warning(
                            "agent_circuit_breaker_warn event_id=%s tool=%s count=%d err=%s",
                            state.event_id,
                            first_err.name,
                            consecutive_error_count,
                            first_line,
                        )
                        events.append(
                            AgentEvent(
                                execution_id=execution_id,
                                author="system_guard",
                                content=[
                                    Message(
                                        role="user",
                                        content=(
                                            f"[SYSTEM GUARD]: Tool `{first_err.name}` has failed 3 times "
                                            f"consecutively with the same error ({first_line}). "
                                            "STOP repeating the same arguments. Either fix the exact failing "
                                            "fields/venues immediately or call `ask_user` to explain the issue clearly."
                                        ),
                                    )
                                ],
                            )
                        )
                    elif consecutive_error_count >= 4:
                        logger.warning(
                            "agent_circuit_breaker_trip event_id=%s tool=%s count=%d err=%s",
                            state.event_id,
                            first_err.name,
                            consecutive_error_count,
                            first_line,
                        )
                        return (
                            None,
                            "error",
                            f"Circuit breaker tripped: tool '{first_err.name}' failed "
                            f"{consecutive_error_count} times consecutively ({first_line}).",
                        )
                else:
                    consecutive_error_sig = None
                    consecutive_error_count = 0
        return None, "max_steps_reached", None

    async def step(
        self,
        state: AgentState,
        execution_id: str,
        events: List[AgentEvent],
        prior_history: List[AgentMessageDTO],
        active_tools: List[BaseTool],
        instructions: str,
        usage_records: List[Dict[str, Any]],
        agent_trace: Optional[List[str]] = None,
        *,
        turn_now_ctx: Optional[Dict[str, Any]] = None,
        extra_system_context: Optional[str] = None,
        include_default_state_context: Optional[bool] = None,
        frozen_state_context: Optional[str] = None,
        step_index: Optional[int] = None,
    ) -> tuple[Optional[str], bool, bool]:
        """Execute one think-act cycle and return `(output, should_continue, paused_for_user)`."""
        llm_request = self._build_llm_request(
            state,
            events,
            prior_history,
            active_tools,
            instructions,
            extra_system_context=extra_system_context,
            include_default_state_context=include_default_state_context,
            turn_now_ctx=turn_now_ctx,
            frozen_state_context=frozen_state_context,
        )
        llm_response = await self.think(llm_request)
        if llm_response.usage_metadata:
            usage_records.append(llm_response.usage_metadata)
        log_step_token_attribution(
            event_id=state.event_id,
            agent_name=self.agent_name or f"tripmate_{state.phase.value.lower()}",
            step=step_index if step_index is not None else (state.step_count + 1),
            request=llm_request,
            usage_metadata=llm_response.usage_metadata,
        )

        events.append(
            AgentEvent(
                execution_id=execution_id,
                author=f"tripmate_{state.phase.value.lower()}",
                content=llm_response.content,
            )
        )

        tool_calls = [c for c in llm_response.content if isinstance(c, ToolCall)]
        if tool_calls:
            tool_results = await self.act(
                state, tool_calls, active_tools, agent_trace=agent_trace
            )
            events.append(
                AgentEvent(
                    execution_id=execution_id,
                    author="tool_runner",
                    content=list(tool_results),
                )
            )
            state.step_count += 1
            for tr in tool_results:
                if tr.name == ASK_USER_TOOL_NAME and tr.status == "success":
                    payload = tr.content[0] if tr.content else {}
                    question = (
                        payload.get("question")
                        if isinstance(payload, dict)
                        else (state.pending_questions[-1] if state.pending_questions else None)
                    )
                    return question, False, True
            return None, True, False

        state.step_count += 1
        final_text = self._extract_assistant_text(llm_response.content)
        if final_text is not None:
            state.messages.append(AgentMessageDTO(role="assistant", content=final_text))
        return final_text, False, False

    async def think(self, llm_request: LlmRequest) -> LlmResponse:
        """Delegate reasoning step to the configured LLMModelAbstraction."""
        return await self.model.generate(llm_request)

    async def act(
        self,
        state: AgentState,
        tool_calls: List[ToolCall],
        active_tools: List[BaseTool],
        agent_trace: Optional[List[str]] = None,
    ) -> List[ToolResult]:
        """Execute requested tools, emitting observability logs & trace entries (Issue 28)."""
        tools_by_name = {t.name: t for t in active_tools}
        results: List[ToolResult] = []

        for tc in tool_calls:
            started = time.perf_counter()
            tool_obj = tools_by_name.get(tc.name)
            if tool_obj is None:
                duration_ms = int((time.perf_counter() - started) * 1000)
                logger.info(
                    "agent_tool_call event_id=%s phase=%s tool=%s status=not_found duration_ms=%d",
                    state.event_id,
                    state.phase.value,
                    tc.name,
                    duration_ms,
                )
                if agent_trace is not None:
                    agent_trace.append(f"{tc.name} -> not_found ({duration_ms}ms)")
                results.append(
                    ToolResult(
                        tool_call_id=tc.tool_call_id,
                        name=tc.name,
                        status="error",
                        content=[f"Tool '{tc.name}' not found or disabled in current phase."],
                    )
                )
                continue

            try:
                output = await tool_obj(state, **tc.arguments)
                duration_ms = int((time.perf_counter() - started) * 1000)
                logger.info(
                    "agent_tool_call event_id=%s phase=%s tool=%s status=success duration_ms=%d",
                    state.event_id,
                    state.phase.value,
                    tc.name,
                    duration_ms,
                )
                if agent_trace is not None:
                    agent_trace.append(f"{tc.name} -> ok ({duration_ms}ms)")
                results.append(
                    ToolResult(
                        tool_call_id=tc.tool_call_id,
                        name=tc.name,
                        status="success",
                        content=[output],
                    )
                )
            except Exception as exc:
                duration_ms = int((time.perf_counter() - started) * 1000)
                logger.info(
                    "agent_tool_call event_id=%s phase=%s tool=%s status=error duration_ms=%d error=%s",
                    state.event_id,
                    state.phase.value,
                    tc.name,
                    duration_ms,
                    str(exc)[:450],
                )
                if agent_trace is not None:
                    agent_trace.append(f"{tc.name} -> error ({duration_ms}ms)")
                results.append(
                    ToolResult(
                        tool_call_id=tc.tool_call_id,
                        name=tc.name,
                        status="error",
                        content=[f"Error executing '{tc.name}': {exc}"],
                    )
                )

        return results

    @staticmethod
    def _serialize_state_context_block(
        state: AgentState,
        *,
        prior_history: Optional[List[AgentMessageDTO]] = None,
    ) -> str:
        """Serialize compact non-empty AgentState snapshot for system context (frozen per turn for KV-cache)."""
        desires_map = state.user_desires or {}
        prep_map = desires_map.get("prep_state") if isinstance(desires_map.get("prep_state"), dict) else {}
        trip_theme_val = (
            (str(desires_map.get("theme")).strip() if desires_map.get("theme") else None)
            or (str(prep_map.get("theme")).strip() if prep_map.get("theme") else None)
            or None
        )
        prior_texts = {
            (m.content or "").strip()
            for m in (prior_history or [])
            if isinstance(m.content, str) and m.content.strip()
        }
        deduped_recent_chat: List[str] = []
        for item in compact_chat_history_messages((desires_map.get("recent_chat") or [])[-8:]):
            raw_txt = str(item.get("content") or "").strip()
            if not raw_txt or raw_txt in prior_texts:
                continue
            deduped_recent_chat.append(
                f"[{item.get('author') or item.get('role')}]: {raw_txt}"
            )
        raw_state_context: Dict[str, Any] = {
            "event_id": state.event_id,
            "phase": state.phase.value,
            "destination": state.destination,
            "scope": state.scope.value if state.scope else None,
            "start_date": state.start_date.isoformat() if state.start_date else None,
            "end_date": state.end_date.isoformat() if state.end_date else None,
            "group_size": state.group_size,
            "members": desires_map.get("members"),
            "budget_tier": state.budget_tier.value if state.budget_tier else None,
            "total_budget": str(state.effective_total_budget())
            if state.effective_total_budget() is not None
            else None,
            "origin_city": state.origin_city,
            "transit_info": state.transit_info.model_dump(mode="json")
            if state.transit_info
            else None,
            "trip_theme": trip_theme_val,
            "outbound_time_window": desires_map.get("outbound_time_window"),
            "return_time_window": desires_map.get("return_time_window"),
            "flight_trip_type": desires_map.get("flight_trip_type"),
            "preferred_airline": desires_map.get("preferred_airline"),
            "rooms_count": desires_map.get("rooms_count"),
            "hotel_preference": desires_map.get("hotel_preference"),
            "is_hotel_prebooked": desires_map.get("is_hotel_prebooked"),
            "macro_locked": state.macro_locked,
            "final_locked": state.final_locked,
            "dietary_preferences": state.dietary_preferences,
            "recent_chat": deduped_recent_chat,
            "pending_questions": state.pending_questions,
            "missing_fields": state.missing_fields,
            "daily_themes_count": len(state.daily_themes),
            "plan_stops_count": len(state.plan_stops),
        }
        compact_state = {
            k: v
            for k, v in raw_state_context.items()
            if v is not None and v != [] and v != {}
        }
        state_context = json.dumps(
            compact_state,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return f"Current TripMate AgentState Context:\n{state_context}"

    def _build_llm_request(
        self,
        state: AgentState,
        events: List[AgentEvent],
        prior_history: List[AgentMessageDTO],
        active_tools: List[BaseTool],
        instructions: str,
        *,
        extra_system_context: Optional[str] = None,
        include_default_state_context: Optional[bool] = None,
        turn_now_ctx: Optional[Dict[str, Any]] = None,
        frozen_state_context: Optional[str] = None,
    ) -> LlmRequest:
        """Assemble static-first system instructions, state summary, history, and tool schemas."""
        eff_extra = (
            extra_system_context
            if extra_system_context is not None
            else self.extra_system_context
        )
        eff_include_default = (
            include_default_state_context
            if include_default_state_context is not None
            else self.include_default_state_context
        )

        sys_instructions: List[str] = [instructions]
        if eff_extra:
            sys_instructions.append(eff_extra)
        elif eff_include_default:
            sys_instructions.append(
                frozen_state_context
                if frozen_state_context is not None
                else self._serialize_state_context_block(state, prior_history=prior_history)
            )

        now_ctx = turn_now_ctx if turn_now_ctx is not None else get_vietnam_now_context()
        sys_instructions.append(
            f"Current Local Time ({now_ctx['timezone']}, UTC{now_ctx['utc_offset']}): "
            f"{now_ctx['human_vi']} (ISO: {now_ctx['iso_datetime']})"
        )

        contents: List[ContentItem] = []
        if prior_history:
            compacted_prior = compact_chat_history_messages(
                [
                    {"role": msg.role, "content": msg.content}
                    for msg in prior_history
                    if msg.role in ("system", "user", "assistant")
                ]
            )
            for item in compacted_prior:
                contents.append(Message(role=item["role"], content=item["content"]))
        if events:
            for ev in events:
                contents.extend(ev.content)
        elif not prior_history and self.include_prior_history:
            compacted_state_msgs = compact_chat_history_messages(
                [
                    {"role": msg.role, "content": msg.content}
                    for msg in state.messages
                    if msg.role in ("system", "user", "assistant")
                ]
            )
            for item in compacted_state_msgs:
                contents.append(Message(role=item["role"], content=item["content"]))

        tool_defs = [t.tool_definition for t in active_tools if t.tool_definition is not None]

        return LlmRequest(
            instructions=sys_instructions,
            contents=contents,
            tools=tool_defs,
            tool_choice="auto" if tool_defs else None,
        )

    @staticmethod
    def _extract_assistant_text(content: List[ContentItem]) -> Optional[str]:
        for item in content:
            if isinstance(item, Message) and item.role == "assistant":
                return item.content
        return None

    @staticmethod
    def _enforce_lock_invariants(
        state: AgentState,
        macro_locked: bool,
        final_locked: bool,
    ) -> None:
        """Human-in-the-loop guarantee: agent execution never auto-locks Host consensus."""
        state.macro_locked = macro_locked
        state.final_locked = final_locked
        if state.final_locked:
            state.phase = AgentPhase.FINALIZED
        elif state.macro_locked:
            state.phase = AgentPhase.MICRO_CURATION
        else:
            state.phase = AgentPhase.MACRO_PLANNING
