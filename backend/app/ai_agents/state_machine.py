"""Pure Python AsyncIO Two-Phase State Machine for TripMate AI (TASK-109, ADR-001)."""

from __future__ import annotations

import json
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional, Type, Union
import uuid

from pydantic import BaseModel, Field

from app.ai_agents.model_abstraction import (
    AgentEvent,
    ContentItem,
    LLMModelAbstraction,
    LlmRequest,
    LlmResponse,
    Message,
    ToolCall,
    ToolResult,
)
from app.ai_agents.state import AgentMessageDTO, AgentPhase, AgentState
from app.ai_agents.tools import BaseTool, FunctionTool, format_tool_definition
from app.core.config import settings
from app.core.sanitization import MAX_CHAT_MESSAGE_LENGTH, sanitize_ai_prompt

PhaseHandler = Callable[[AgentState, str, List[BaseTool]], Awaitable[AgentState]]

ASK_USER_TOOL_NAME = "ask_user"

DEFAULT_MACRO_INSTRUCTIONS = (
    "You are TripMate AI in Phase 1 (Macro Planning). "
    "Use real room/user data only — NEVER fabricate a destination, dates, budget, group size, "
    "or intercity transit mode. If required facts are missing, call the `ask_user` tool with a "
    "clear, concise question listing `missing_fields`. Once all required facts are known, call "
    "`calculate_budget_matrix` and `commit_macro_plan` without calling external travel APIs. "
    "Wait for Host macro consensus before venue grounding."
)

DEFAULT_MICRO_INSTRUCTIONS = (
    "You are TripMate AI in Phase 2 (Micro Curation). "
    "Use grounded travel and weather tools to verify real places, enforce <=2.5km clustering, "
    "respect budget and dietary preferences, and prepare backup options. "
    "If live search returns no matching venues or a hard budget/dietary conflict occurs, "
    "call `ask_user` instead of fabricating prices or ignoring constraints."
)

DEFAULT_FINALIZED_INSTRUCTIONS = (
    "You are TripMate AI in Phase 3 (On-Trip Single-Stop Adaptation). "
    "Use weather and nearby place tools to replace strictly ONE stop non-destructively while "
    "keeping all other stops untouched. If it is unclear which stop to replace or where the "
    "group currently is, call `ask_user` instead of guessing."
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
    output_schema = output_model.model_json_schema()
    output_schema.pop("title", None)
    defs = output_schema.pop("$defs", None)

    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {"output": output_schema},
        "required": ["output"],
    }
    if defs is not None:
        parameters["$defs"] = defs

    tool_definition = format_tool_definition(
        name=name,
        description=f"Return final structured output matching {output_model.__name__}.",
        parameters=parameters,
    )

    def _validate_output(output: Dict[str, Any]) -> Dict[str, Any]:
        validated = output_model.model_validate(output)
        return validated.model_dump(mode="json")

    return FunctionTool(
        func=_validate_output,
        name=name,
        description=f"Return final structured output matching {output_model.__name__}.",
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
        micro_instructions: str = DEFAULT_MICRO_INSTRUCTIONS,
        finalized_instructions: str = DEFAULT_FINALIZED_INSTRUCTIONS,
        macro_tools: Optional[List[Union[BaseTool, Callable[..., Any]]]] = None,
        finalized_tools: Optional[List[Union[BaseTool, Callable[..., Any]]]] = None,
        macro_handler: Optional[PhaseHandler] = None,
        micro_handler: Optional[PhaseHandler] = None,
        finalized_handler: Optional[PhaseHandler] = None,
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
    ) -> AgentExecutionResult:
        """Execute the active phase on `state`, respecting step caps and lock invariants."""
        initial_macro_locked = state.macro_locked
        initial_final_locked = state.final_locked

        execution_id = f"{state.event_id}:{uuid.uuid4().hex[:8]}"
        events: List[AgentEvent] = []
        usage_records: List[Dict[str, Any]] = []

        state.phase = self.resolve_phase(state)
        prior_history: List[AgentMessageDTO] = list(state.messages[-16:])

        if user_input:
            try:
                user_input = sanitize_ai_prompt(user_input, max_length=MAX_CHAT_MESSAGE_LENGTH)
            except ValueError as exc:
                self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
                return AgentExecutionResult(
                    state=state,
                    output=None,
                    status="error",
                    error_message=str(exc),
                    events=events,
                    usage_records=usage_records,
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
                    )
                return AgentExecutionResult(
                    state=state,
                    output=state.messages[-1].content if state.messages else None,
                    status="finalized",
                    events=events,
                    usage_records=usage_records,
                )

            if self.finalized_tools:
                if state.step_count >= self.max_steps:
                    self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
                    return AgentExecutionResult(
                        state=state,
                        output=None,
                        status="max_steps_reached",
                        events=events,
                        usage_records=usage_records,
                    )
                output, loop_status, error_message = await self._run_phase_loop(
                    state=state,
                    execution_id=execution_id,
                    events=events,
                    prior_history=prior_history,
                    active_tools=self.finalized_tools,
                    instructions=self.finalized_instructions,
                    usage_records=usage_records,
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
                )

            self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
            return AgentExecutionResult(
                state=state,
                output=None,
                status="finalized",
                events=events,
                usage_records=usage_records,
            )

        if state.step_count >= self.max_steps:
            self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
            return AgentExecutionResult(
                state=state,
                output=None,
                status="max_steps_reached",
                events=events,
                usage_records=usage_records,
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
                    )
                return AgentExecutionResult(
                    state=state,
                    output=state.messages[-1].content if state.messages else None,
                    status="awaiting_macro_lock",
                    events=events,
                    usage_records=usage_records,
                )

            output, loop_status, error_message = await self._run_phase_loop(
                state=state,
                execution_id=execution_id,
                events=events,
                prior_history=prior_history,
                active_tools=self.macro_tools,
                instructions=self.macro_instructions,
                usage_records=usage_records,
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
                )
            return AgentExecutionResult(
                state=state,
                output=state.messages[-1].content if state.messages else None,
                status="awaiting_final_lock",
                events=events,
                usage_records=usage_records,
            )

        output, loop_status, error_message = await self._run_phase_loop(
            state=state,
            execution_id=execution_id,
            events=events,
            prior_history=prior_history,
            active_tools=self.tools,
            instructions=self.micro_instructions,
            usage_records=usage_records,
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
    ) -> AgentExecutionResult:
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
            )
        if loop_status == "error":
            return AgentExecutionResult(
                state=state,
                output=output,
                status="error",
                error_message=error_message,
                events=events,
                usage_records=usage_records,
            )
        if loop_status == "max_steps_reached":
            return AgentExecutionResult(
                state=state,
                output=output,
                status="max_steps_reached",
                events=events,
                usage_records=usage_records,
            )
        return AgentExecutionResult(
            state=state,
            output=output,
            status=default_done_status,
            events=events,
            usage_records=usage_records,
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
    ) -> tuple[
        Optional[str],
        Literal["completed", "awaiting_user_input", "max_steps_reached", "error"],
        Optional[str],
    ]:
        """Run bounded think-act steps until completion, ask_user pause, error, or max_steps."""
        while state.step_count < self.max_steps:
            output, should_continue, paused_for_user = await self.step(
                state=state,
                execution_id=execution_id,
                events=events,
                prior_history=prior_history,
                active_tools=active_tools,
                instructions=instructions,
                usage_records=usage_records,
            )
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
    ) -> tuple[Optional[str], bool, bool]:
        """Execute one think-act cycle and return `(output, should_continue, paused_for_user)`."""
        llm_request = self._build_llm_request(
            state, events, prior_history, active_tools, instructions
        )
        llm_response = await self.think(llm_request)
        if llm_response.usage_metadata:
            usage_records.append(llm_response.usage_metadata)

        events.append(
            AgentEvent(
                execution_id=execution_id,
                author=f"tripmate_{state.phase.value.lower()}",
                content=llm_response.content,
            )
        )

        tool_calls = [c for c in llm_response.content if isinstance(c, ToolCall)]
        if tool_calls:
            tool_results = await self.act(state, tool_calls, active_tools)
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
    ) -> List[ToolResult]:
        """Execute requested tools, capturing unknown/failed calls cleanly as ToolResult."""
        tools_by_name = {t.name: t for t in active_tools}
        results: List[ToolResult] = []

        for tc in tool_calls:
            tool_obj = tools_by_name.get(tc.name)
            if tool_obj is None:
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
                results.append(
                    ToolResult(
                        tool_call_id=tc.tool_call_id,
                        name=tc.name,
                        status="success",
                        content=[output],
                    )
                )
            except Exception as exc:
                results.append(
                    ToolResult(
                        tool_call_id=tc.tool_call_id,
                        name=tc.name,
                        status="error",
                        content=[f"Error executing '{tc.name}': {exc}"],
                    )
                )

        return results

    def _build_llm_request(
        self,
        state: AgentState,
        events: List[AgentEvent],
        prior_history: List[AgentMessageDTO],
        active_tools: List[BaseTool],
        instructions: str,
    ) -> LlmRequest:
        """Assemble system instructions, state summary, history, and tool schemas."""
        state_context = json.dumps(
            {
                "event_id": state.event_id,
                "phase": state.phase.value,
                "destination": state.destination,
                "scope": state.scope.value if state.scope else None,
                "start_date": state.start_date.isoformat() if state.start_date else None,
                "end_date": state.end_date.isoformat() if state.end_date else None,
                "group_size": state.group_size,
                "budget_tier": state.budget_tier.value if state.budget_tier else None,
                "total_budget": str(state.effective_total_budget())
                if state.effective_total_budget() is not None
                else None,
                "origin_city": state.origin_city,
                "transit_info": state.transit_info.model_dump(mode="json")
                if state.transit_info
                else None,
                "macro_locked": state.macro_locked,
                "final_locked": state.final_locked,
                "dietary_preferences": state.dietary_preferences,
                "pending_questions": state.pending_questions,
                "missing_fields": state.missing_fields,
                "daily_themes_count": len(state.daily_themes),
                "plan_stops_count": len(state.plan_stops),
            },
            ensure_ascii=False,
        )

        contents: List[ContentItem] = []
        for msg in prior_history:
            if msg.role in ("system", "user", "assistant"):
                contents.append(Message(role=msg.role, content=msg.content))
        if events:
            for ev in events:
                contents.extend(ev.content)
        elif not prior_history:
            for msg in state.messages:
                if msg.role in ("system", "user", "assistant"):
                    contents.append(Message(role=msg.role, content=msg.content))

        tool_defs = [t.tool_definition for t in active_tools if t.tool_definition is not None]

        return LlmRequest(
            instructions=[
                instructions,
                f"Current TripMate AgentState Context:\n{state_context}",
            ],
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
