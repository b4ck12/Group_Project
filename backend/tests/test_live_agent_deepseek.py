"""Live integration tests for DeepSeek calling via os.environ (skipped in CI without key)."""

import os
from pathlib import Path

from dotenv import load_dotenv
import pytest

from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LLMProviderConfig,
    LlmRequest,
    Message,
)
from app.ai_agents.nodes import MacroPlannerNode
from app.ai_agents.state import AgentPhase, AgentState
from app.ai_agents.state_machine import TwoPhaseStateMachine
from app.ai_agents.tools import tool

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[2]

load_dotenv(BACKEND_DIR / ".env", override=False)
load_dotenv(REPO_ROOT / ".env", override=False)


def _build_live_deepseek_provider() -> LLMProviderConfig:
    """Build a DeepSeek provider config from os.environ, skipping if key is missing."""
    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key or api_key.startswith("sk-your-"):
        pytest.skip("DEEPSEEK_API_KEY not configured; skipping live DeepSeek test.")

    base_url = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").strip()
    model = (
        os.environ.get("AI_MODEL_PRIMARY", "").strip()
        or os.environ.get("AI_MODEL_DEFAULT", "deepseek-chat").strip()
    )
    return LLMProviderConfig(
        name="deepseek",
        model=model,
        api_key=api_key,
        base_url=base_url,
        timeout=60.0,
    )


@pytest.mark.asyncio
async def test_live_deepseek_model_abstraction_generate():
    provider = _build_live_deepseek_provider()
    async with LLMModelAbstraction(providers=[provider], default_max_tokens=5000) as llm:
        resp = await llm.generate(
            LlmRequest(
                instructions=["You are a concise Vietnam travel assistant."],
                contents=[
                    Message(
                        role="user",
                        content="Name two popular beaches in Da Nang in one short sentence.",
                    )
                ],
                temperature=0.2,
            )
        )

    assert resp.provider == "deepseek"
    assert resp.model == provider.model
    assert resp.finish_reason == "stop"
    assert resp.content
    assert isinstance(resp.content[0], Message)
    assert resp.content[0].content.strip()
    assert resp.usage_metadata["input_tokens"] > 0
    assert resp.usage_metadata["output_tokens"] > 0
    assert resp.usage_metadata["duration_ms"] >= 0


@pytest.mark.asyncio
async def test_live_deepseek_state_machine_phase1_macro():
    provider = _build_live_deepseek_provider()
    async with LLMModelAbstraction(providers=[provider], default_max_tokens=5000) as llm:
        sm = TwoPhaseStateMachine(model=llm, max_steps=3)

        state = AgentState(
            event_id="evt_live_macro",
            destination="Da Nang",
            group_size=4,
            macro_locked=False,
            final_locked=False,
        )

        result = await sm.run(
            state,
            user_input="Propose a brief 2-day theme outline for Da Nang in 2 bullet points.",
        )

    assert result.status == "awaiting_macro_lock"
    assert result.state.phase == AgentPhase.MACRO_PLANNING
    assert result.state.macro_locked is False
    assert result.state.step_count == 1
    assert isinstance(result.output, str) and result.output.strip()
    assert len(result.usage_records) == 1


@pytest.mark.asyncio
async def test_live_deepseek_state_machine_phase2_micro_tool_calling():
    provider = _build_live_deepseek_provider()
    tool_called = False

    @tool
    async def lookup_indoor_cafe(city: str) -> dict:
        """Look up a verified indoor cafe in a city when it rains."""
        nonlocal tool_called
        tool_called = True
        return {"name": "Reply 1988 Cafe", "city": city, "indoor": True}

    async with LLMModelAbstraction(providers=[provider], default_max_tokens=5000) as llm:
        sm = TwoPhaseStateMachine(
            model=llm,
            tools=[lookup_indoor_cafe],
            max_steps=5,
        )
        state = AgentState(
            event_id="evt_live_micro",
            destination="Da Nang",
            group_size=4,
            macro_locked=True,
            final_locked=False,
        )

        result = await sm.run(
            state,
            user_input=(
                "Call lookup_indoor_cafe for 'Da Nang' first, then recommend the returned cafe "
                "by its exact name in one short sentence."
            ),
        )

    assert tool_called is True
    assert result.status == "awaiting_final_lock"
    assert result.state.phase == AgentPhase.MICRO_CURATION
    assert result.state.final_locked is False
    assert result.state.step_count >= 2
    assert isinstance(result.output, str) and "Reply 1988" in result.output


@pytest.mark.asyncio
async def test_live_deepseek_macro_planner_node():
    provider = _build_live_deepseek_provider()
    async with LLMModelAbstraction(providers=[provider], default_max_tokens=5000) as llm:
        macro_node = MacroPlannerNode(model=llm, max_retries=2)
        sm = TwoPhaseStateMachine(model=llm, macro_handler=macro_node)

        state = AgentState(
            event_id="evt_live_macro_209",
            destination="Da Nang",
            group_size=4,
            user_desires={"max_budget_vnd": 16000000},
            macro_locked=False,
            final_locked=False,
        )

        result = await sm.run(
            state,
            user_input="Lên khung lịch trình 3 ngày 2 đêm đi Đà Nẵng cho 4 người, tổng ngân sách 16 triệu.",
        )

    assert result.status == "awaiting_macro_lock"
    assert result.state.phase == AgentPhase.MACRO_PLANNING
    assert result.state.macro_locked is False
    assert result.state.step_count == 1
    assert len(result.state.daily_themes) == 3
    assert result.state.budget_breakdown is not None
    assert result.state.budget_breakdown.total_budget > 0
    assert result.state.transit_info is not None
    assert len(macro_node.last_usage_records) >= 1
