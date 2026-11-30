"""Phase 1 Macro Planning handler enforcing Tier-1 Pydantic schemas (TASK-209)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import json
from typing import Any, Dict, List, Literal, Optional

from pydantic import ValidationError

from app.ai_agents.model_abstraction import LLMModelAbstraction
from app.ai_agents.schemas import (
    MacroDraftOutput,
    build_budget_breakdown,
    classify_budget_tier,
)
from app.ai_agents.state import AgentMessageDTO, AgentState
from app.ai_agents.tools import BaseTool
from app.models.enums import EventScope

DEFAULT_MACRO_PLANNER_PROMPT = (
    "You are TripMate AI's Phase 1 Macro Planner. "
    "Generate a structured multi-day itinerary outline and two-tier budget breakdown "
    "WITHOUT calling external travel APIs.\n"
    "Rules:\n"
    "1. For VACATION: split intercity transit (25-35% for unbooked FLIGHT, 10-18% for "
    "TRAIN/INTERCITY_BUS, or 0 if prebooked) and allocate remaining land_budget across "
    "accommodation (30-35%), dining (30-35%), attraction (15-20%), local_transport (8-12%), "
    "and contingency_buffer (5-10%).\n"
    "2. For DAY_HANGOUT: duration_days=1, intercity_transit_budget=0, accommodation_budget=0, "
    "dining ~50-55%, attraction ~30-35%, local_transport ~10%, contingency_buffer ~5%.\n"
    "3. daily_themes must have exact length duration_days numbered 1..duration_days.\n"
    "4. Return ONLY valid JSON matching the requested schema."
)


class MacroDraftValidationError(RuntimeError):
    """Raised when LLM output fails Tier-1 MacroDraftOutput validation after retries."""

    def __init__(self, message: str, errors: Optional[List[str]] = None):
        super().__init__(message)
        self.errors = errors or []


def _to_decimal(raw_value: Any) -> Optional[Decimal]:
    if raw_value is None:
        return None
    try:
        return Decimal(str(raw_value))
    except (InvalidOperation, ValueError):
        return None


def _infer_duration_days(state: AgentState) -> int:
    if state.start_date and state.end_date and state.end_date >= state.start_date:
        return max(1, (state.end_date - state.start_date).days + 1)
    if state.scope == EventScope.DAY_HANGOUT:
        return 1
    return max(1, len(state.daily_themes)) if state.daily_themes else 3


def _infer_total_budget(state: AgentState) -> Decimal:
    if state.budget_breakdown is not None:
        return state.budget_breakdown.total_budget
    desires = state.user_desires or {}
    for key in ("total_budget", "max_budget_vnd", "budget"):
        parsed = _to_decimal(desires.get(key))
        if parsed is not None and parsed > Decimal("0"):
            return parsed
    # Sensible default fallback based on tier, group size, and duration
    days = _infer_duration_days(state)
    per_person_day = Decimal("1000000")
    return per_person_day * Decimal(state.group_size) * Decimal(days)


class MacroPlannerNode:
    """Phase 1 Macro Drafting node compatible with TwoPhaseStateMachine `macro_handler`."""

    def __init__(
        self,
        model: LLMModelAbstraction,
        max_retries: int = 2,
        system_prompt: str = DEFAULT_MACRO_PLANNER_PROMPT,
    ):
        self.model = model
        self.max_retries = max(0, max_retries)
        self.system_prompt = system_prompt
        self.last_usage_records: List[Dict[str, Any]] = []

    def _build_baseline_guidance(self, state: AgentState) -> Dict[str, Any]:
        """Compute deterministic budget baseline so LLM numbers align with matrix rules."""
        duration_days = _infer_duration_days(state)
        total_budget = _infer_total_budget(state)

        transit_mode: Literal["FLIGHT", "TRAIN", "INTERCITY_BUS", "NONE"]
        if state.transit_info is not None:
            transit_mode = state.transit_info.transit_mode
            is_prebooked = state.transit_info.is_prebooked
        elif state.scope == EventScope.DAY_HANGOUT:
            transit_mode = "NONE"
            is_prebooked = True
        else:
            transit_mode = "FLIGHT"
            is_prebooked = bool(state.user_desires.get("is_transit_prebooked", False))

        baseline_breakdown = build_budget_breakdown(
            total_budget=total_budget,
            scope=state.scope,
            transit_mode=transit_mode,
            is_transit_prebooked=is_prebooked,
        )
        daily_per_person = (
            baseline_breakdown.land_budget
            / Decimal(max(1, state.group_size))
            / Decimal(max(1, duration_days))
        )
        suggested_tier = classify_budget_tier(daily_per_person)

        return {
            "destination": state.destination,
            "scope": state.scope.value,
            "duration_days": duration_days,
            "start_date": state.start_date.isoformat() if state.start_date else None,
            "end_date": state.end_date.isoformat() if state.end_date else None,
            "group_size": state.group_size,
            "suggested_budget_tier": suggested_tier.value,
            "suggested_transit_mode": transit_mode,
            "is_transit_prebooked": baseline_breakdown.is_transit_prebooked,
            "baseline_budget_breakdown": baseline_breakdown.model_dump(mode="json"),
            "user_desires": state.user_desires,
            "dietary_preferences": state.dietary_preferences,
        }

    async def __call__(
        self,
        state: AgentState,
        user_input: str = "",
        tools: Optional[List[BaseTool]] = None,
    ) -> AgentState:
        """Draft macro itinerary and budget allocation using strict Tier-1 schema."""
        if tools:
            raise ValueError("Phase 1 MacroPlannerNode forbids external tools.")

        self.last_usage_records = []
        guidance = self._build_baseline_guidance(state)
        base_prompt = (
            f"User request: {user_input or 'Draft macro itinerary for this group.'}\n\n"
            f"Planning context and baseline budget targets:\n"
            f"{json.dumps(guidance, ensure_ascii=False)}"
        )

        prompt = base_prompt
        validation_errors: List[str] = []

        for attempt in range(self.max_retries + 1):
            try:
                draft, llm_response = await self.model.generate_structured(
                    prompt=prompt,
                    response_model=MacroDraftOutput,
                    system_instruction=self.system_prompt,
                )
                if llm_response.usage_metadata:
                    self.last_usage_records.append(llm_response.usage_metadata)
                return self._apply_draft_to_state(state, draft)
            except (ValidationError, json.JSONDecodeError, ValueError) as exc:
                err_text = f"Attempt {attempt + 1}: {exc}"
                validation_errors.append(err_text)
                prompt = (
                    f"{base_prompt}\n\n"
                    "Your previous JSON output failed strict schema validation:\n"
                    f"{exc}\n\n"
                    "Fix every validation error and return ONLY valid JSON."
                )

        raise MacroDraftValidationError(
            f"MacroDraftOutput validation failed after {self.max_retries + 1} attempts: "
            f"{'; '.join(validation_errors)}",
            errors=validation_errors,
        )

    @staticmethod
    def _apply_draft_to_state(state: AgentState, draft: MacroDraftOutput) -> AgentState:
        """Persist validated Phase 1 output onto AgentState without mutating consensus locks."""
        state.scope = draft.scope
        state.budget_tier = draft.budget_tier
        state.transit_info = draft.transit_info
        state.budget_breakdown = draft.budget_breakdown
        state.daily_themes = draft.daily_themes
        state.running_cost = state.recalculate_running_cost()
        state.messages.append(AgentMessageDTO(role="assistant", content=draft.summary))
        return state
