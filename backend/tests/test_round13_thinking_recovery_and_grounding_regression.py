"""Regression tests for Round 13 issues (Issues 76, 77, 78, 79)."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from openai import APIStatusError
import pytest

from app.ai_agents.model_abstraction import (
    AllProvidersFailedError,
    LLMModelAbstraction,
    LLMProviderConfig,
    LlmRequest,
    Message,
    ToolCall,
    ToolResult,
    _parse_completion,
    build_messages,
)
from app.ai_agents.state import AgentPhase, AgentState, DailyThemeDTO, TransitInfoDTO
from app.ai_agents.state_machine import DEFAULT_MACRO_INSTRUCTIONS, TwoPhaseStateMachine
from app.ai_agents.toolkits import build_check_travel_feasibility_tool
from app.api.v1.ai import DEFAULT_STREAM_INSTRUCTIONS
from app.models.enums import EventScope, TransportMode
from app.schemas.place import RouteComputeResponse, TransitEstimate
from app.worker import BASE_QA_INSTRUCTIONS, AgentWorkerRuntime, process_stream_entry


def _fake_tool_call(tc_id: str, name: str, arguments: str):
    return SimpleNamespace(
        id=tc_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def _fake_thinking_completion(
    *,
    content: str | None = None,
    reasoning_content: str | None = None,
    use_model_extra: bool = False,
    tool_calls: list | None = None,
):
    if use_model_extra:
        msg = SimpleNamespace(
            content=content,
            tool_calls=tool_calls,
            model_extra={"reasoning_content": reasoning_content} if reasoning_content is not None else {},
        )
    else:
        msg = SimpleNamespace(
            content=content,
            tool_calls=tool_calls,
            reasoning_content=reasoning_content,
        )
    choice = SimpleNamespace(message=msg, finish_reason="tool_calls" if tool_calls else "stop")
    usage = SimpleNamespace(prompt_tokens=150, completion_tokens=40, total_tokens=190)
    return SimpleNamespace(choices=[choice], usage=usage)


# ---------------------------------------------------------------------------
# Issue 76 — DeepSeek Thinking-Mode `reasoning_content` Preservation
# ---------------------------------------------------------------------------


def test_issue_76_parse_completion_extracts_reasoning_content_from_attr_and_model_extra():
    resp_attr = _parse_completion(
        _fake_thinking_completion(
            content=None,
            reasoning_content="Step 1: search Tam Dao homestays.",
            tool_calls=[
                _fake_tool_call("tc_1", "search_places", '{"query":"homestay"}'),
                _fake_tool_call("tc_2", "search_places", '{"query":"restaurant"}'),
            ],
        ),
        provider_name="deepseek",
        model_name="deepseek-flash",
        duration_ms=250,
    )
    assert len(resp_attr.content) == 2
    assert all(isinstance(c, ToolCall) for c in resp_attr.content)
    assert resp_attr.content[0].reasoning_content == "Step 1: search Tam Dao homestays."
    assert resp_attr.content[1].reasoning_content == "Step 1: search Tam Dao homestays."

    resp_extra = _parse_completion(
        _fake_thinking_completion(
            content="Để mình kiểm tra giúp bạn.",
            reasoning_content="Checking via model_extra.",
            use_model_extra=True,
            tool_calls=[_fake_tool_call("tc_3", "get_weather", '{"city":"Tam Dao"}')],
        ),
        provider_name="deepseek",
        model_name="deepseek-reasoner",
        duration_ms=300,
    )
    assert isinstance(resp_extra.content[0], Message)
    assert resp_extra.content[0].reasoning_content == "Checking via model_extra."
    assert isinstance(resp_extra.content[1], ToolCall)
    assert resp_extra.content[1].reasoning_content == "Checking via model_extra."


def test_issue_76_build_messages_preserves_and_strips_reasoning_content_cleanly():
    req = LlmRequest(
        instructions=["System"],
        contents=[
            Message(role="user", content="Tìm homestay Tam Đảo"),
            Message(
                role="assistant",
                content="Đang tìm kiếm...",
                reasoning_content="Need to search places first.",
            ),
            ToolCall(
                tool_call_id="tc_1",
                name="search_places",
                arguments={"query": "homestay"},
                reasoning_content="Need to search places first.",
            ),
            ToolCall(
                tool_call_id="tc_2",
                name="get_weather",
                arguments={"city": "Tam Dao"},
                reasoning_content="Need to search places first.",
            ),
            ToolResult(tool_call_id="tc_1", name="search_places", status="success", content=[{"ok": True}]),
            ToolResult(tool_call_id="tc_2", name="get_weather", status="success", content=[{"temp": 18}]),
        ],
    )

    ds_msgs = build_messages(req, include_reasoning_content=True)
    assert len(ds_msgs) == 5
    assistant_msg = ds_msgs[2]
    assert assistant_msg["role"] == "assistant"
    assert assistant_msg["content"] == "Đang tìm kiếm..."
    assert assistant_msg["reasoning_content"] == "Need to search places first."
    assert len(assistant_msg["tool_calls"]) == 2

    # Fallback provider (OpenAI / Gemini) must NOT receive unknown `reasoning_content` key
    oa_msgs = build_messages(req, include_reasoning_content=False)
    assert "reasoning_content" not in oa_msgs[2]
    assert len(oa_msgs[2]["tool_calls"]) == 2


@pytest.mark.asyncio
async def test_issue_76_multistep_deepseek_passes_reasoning_content_and_fallback_strips_it():
    captured_deepseek_calls: list[dict] = []
    captured_openai_calls: list[dict] = []

    async def _ds_create(**kwargs):
        captured_deepseek_calls.append(kwargs)
        if len(captured_deepseek_calls) == 1:
            return _fake_thinking_completion(
                content=None,
                reasoning_content="Thinking before search_places.",
                use_model_extra=True,
                tool_calls=[_fake_tool_call("call_1", "search_places", '{"query":"Tam Dao"}')],
            )
        if len(captured_deepseek_calls) == 2:
            # Verify DeepSeek received `reasoning_content` back on assistant tool_calls turn
            sent_assistant = [m for m in kwargs["messages"] if m["role"] == "assistant"][-1]
            assert sent_assistant.get("reasoning_content") == "Thinking before search_places."
            return _fake_thinking_completion(content="Đã tìm thấy 3 điểm thật ở Tam Đảo.")
        # 3rd call simulates DeepSeek failure to verify OpenAI fallback strips reasoning_content
        req_obj = httpx.Request("POST", "https://api.deepseek.com/v1/chat/completions")
        raise APIStatusError(
            "503",
            response=httpx.Response(503, request=req_obj),
            body=None,
        )

    async def _oa_create(**kwargs):
        captured_openai_calls.append(kwargs)
        return _fake_thinking_completion(content="OpenAI fallback ok")

    ds_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=_ds_create)))
    oa_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=_oa_create)))

    providers = [
        LLMProviderConfig(
            name="deepseek",
            model="deepseek-flash",
            api_key="sk-ds",
            base_url="https://api.deepseek.com/v1",
        ),
        LLMProviderConfig(
            name="openai",
            model="gpt-4o",
            api_key="sk-oa",
            base_url=None,
        ),
    ]
    clients = {"deepseek": ds_client, "openai": oa_client}
    model = LLMModelAbstraction(providers=providers, client_factory=lambda cfg: clients[cfg.name])

    contents = [Message(role="user", content="Tìm homestay Tam Đảo")]
    step1 = await model.generate(LlmRequest(instructions=["Sys"], contents=contents))
    contents.extend(step1.content)
    contents.append(
        ToolResult(tool_call_id="call_1", name="search_places", status="success", content=[{"places": []}])
    )
    step2 = await model.generate(LlmRequest(instructions=["Sys"], contents=contents))
    assert isinstance(step2.content[0], Message)
    assert "Tam Đảo" in step2.content[0].content

    # Trigger fallback to OpenAI with the same thinking contents
    step3 = await model.generate(LlmRequest(instructions=["Sys"], contents=contents))
    assert step3.provider == "openai"
    oa_assistant = [m for m in captured_openai_calls[0]["messages"] if m["role"] == "assistant"][-1]
    assert "reasoning_content" not in oa_assistant


# ---------------------------------------------------------------------------
# Issue 77 — Bulletproof Worker & State-Machine Failure Recovery + Guaranteed XACK
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_77_state_machine_catches_all_providers_failed_error():
    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(
        side_effect=AllProvidersFailedError(
            "All configured LLM providers failed: deepseek (deepseek-flash): Error code: 400"
        )
    )
    sm = TwoPhaseStateMachine(model=mock_model, tools=[], max_steps=5)
    state = AgentState(
        event_id="evt-r13-sm",
        destination="Tam Đảo",
        macro_locked=True,
        phase=AgentPhase.MICRO_CURATION,
    )

    result = await sm.run(state, user_input="Tìm điểm dừng #1")
    assert result.status == "error"
    assert result.error_message is not None
    assert "AllProvidersFailedError" in result.error_message


@pytest.mark.asyncio
async def test_issue_77_curate_next_stop_provider_failure_broadcasts_failed_and_persists_reply():
    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(
        side_effect=AllProvidersFailedError("deepseek 400 error")
    )
    mock_dal = MagicMock()
    base_state = AgentState(
        event_id="evt-r13-curate",
        destination="Tam Đảo",
        macro_locked=True,
        phase=AgentPhase.MICRO_CURATION,
        daily_themes=[
            DailyThemeDTO(
                day=1,
                theme="Lên núi chill",
                main_mission="Nhận phòng & cafe",
            )
        ],
    )
    mock_dal.recover_or_initialize_state = AsyncMock(return_value=(base_state, True))
    mock_dal.save_checkpoint = AsyncMock(return_value=SimpleNamespace(version=2))

    mock_persistence = MagicMock()
    mock_persistence.persist_agent_chat_reply = AsyncMock(
        return_value=SimpleNamespace(id="msg-fail-r13")
    )

    class _DummySessionCtx:
        async def __aenter__(self):
            return MagicMock()

        async def __aexit__(self, *args):
            return False

    runtime = AgentWorkerRuntime(
        model=mock_model,
        checkpoint_dal=mock_dal,
        session_factory=lambda: _DummySessionCtx(),
        plan_persistence=mock_persistence,
    )
    runtime._hydrate_state_from_db = AsyncMock(return_value=base_state)  # type: ignore[method-assign]
    runtime._record_metrics = AsyncMock()  # type: ignore[method-assign]

    with (
        patch("app.worker.publish_room_event", new_callable=AsyncMock) as mock_pub,
        patch("app.worker.release_curate_next_stop_lock", new_callable=AsyncMock),
    ):
        res = await runtime.execute_task(
            event_id="evt-r13-curate",
            task_type="CURATE_NEXT_STOP",
            payload={"plan_id": "plan-1", "content": ""},
        )

    assert res["event_type"] == "chat:message"
    assert res["status"] == "error"
    assert res["chat_message_id"] == "msg-fail-r13"
    assert "Thử tìm lại điểm này" in res["answer"]
    assert "AllProvidersFailedError" not in res["answer"]

    mock_persistence.persist_agent_chat_reply.assert_awaited_once()
    runtime._record_metrics.assert_awaited_once()
    assert runtime._record_metrics.await_args.kwargs["status"] == "ERROR"

    failed_events = [
        c
        for c in mock_pub.await_args_list
        if c.kwargs.get("event_type") == "plan:updated"
        and c.kwargs.get("payload", {}).get("action") == "curate_stop_failed"
    ]
    assert len(failed_events) == 1
    assert failed_events[0].kwargs.get("user_id") == "ai_agent"


@pytest.mark.asyncio
async def test_issue_77_agent_qa_provider_failure_returns_clean_vietnamese_fallback():
    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(
        side_effect=AllProvidersFailedError("deepseek timeout")
    )
    mock_dal = MagicMock()
    base_state = AgentState(event_id="evt-r13-qa", destination="Tam Đảo")
    mock_dal.load_latest_checkpoint = AsyncMock(return_value=None)
    mock_dal.load_latest_state = AsyncMock(return_value=None)

    mock_persistence = MagicMock()
    mock_persistence.persist_agent_chat_reply = AsyncMock(
        return_value=SimpleNamespace(id="msg-qa-err")
    )

    class _DummySessionCtx:
        async def __aenter__(self):
            return MagicMock()

        async def __aexit__(self, *args):
            return False

    runtime = AgentWorkerRuntime(
        model=mock_model,
        checkpoint_dal=mock_dal,
        session_factory=lambda: _DummySessionCtx(),
        plan_persistence=mock_persistence,
    )
    runtime._hydrate_state_from_db = AsyncMock(return_value=base_state)  # type: ignore[method-assign]
    runtime._record_metrics = AsyncMock()  # type: ignore[method-assign]

    res = await runtime.execute_task(
        event_id="evt-r13-qa",
        task_type="AGENT_QA",
        payload={"content": "@TripMate thời tiết Tam Đảo sao?"},
    )

    assert res["event_type"] == "chat:message"
    assert res["status"] == "error"
    assert res["execution_status"] == "error"
    assert res["chat_message_id"] == "msg-qa-err"
    assert "sự cố kết nối tạm thời" in res["answer"]
    runtime._record_metrics.assert_awaited_once()
    assert runtime._record_metrics.await_args.kwargs["status"] == "ERROR"


@pytest.mark.asyncio
async def test_issue_77_process_stream_entry_handles_unhandled_exception_and_always_xacks():
    redis_client = AsyncMock()
    redis_client.xack = AsyncMock(return_value=1)

    mock_runtime = MagicMock()
    mock_runtime.execute_task = AsyncMock(side_effect=RuntimeError("unexpected db crash"))
    mock_runtime.plan_persistence = MagicMock()
    mock_runtime.plan_persistence.persist_agent_chat_reply = AsyncMock(
        return_value=SimpleNamespace(id="msg-unhandled-err")
    )

    async def _persist_stub(_event_id, fn):
        return await fn(MagicMock())

    mock_runtime._persist_with_session = AsyncMock(side_effect=_persist_stub)

    with patch("app.worker.publish_room_event", new_callable=AsyncMock) as mock_pub:
        envelope = await process_stream_entry(
            redis_client,
            "1798368114027-0",
            {
                "event_id": "evt-r13-stream",
                "task_type": "CURATE_NEXT_STOP",
                "payload": '{"plan_id": "plan-99"}',
            },
            runtime=mock_runtime,
        )

    # Always XACK so PEL never leaks
    redis_client.xack.assert_awaited_once()
    assert envelope["agent_result"]["status"] == "error"
    assert envelope["agent_result"]["chat_message_id"] == "msg-unhandled-err"

    # Must broadcast curate_stop_failed AND typing=False AND chat:message
    pub_calls = mock_pub.await_args_list
    assert any(
        c.kwargs.get("event_type") == "plan:updated"
        and c.kwargs.get("payload", {}).get("action") == "curate_stop_failed"
        and c.kwargs.get("user_id") == "ai_agent"
        for c in pub_calls
    )
    assert any(
        c.kwargs.get("event_type") == "chat:typing"
        and c.kwargs.get("payload", {}).get("is_typing") is False
        for c in pub_calls
    )
    assert any(c.kwargs.get("event_type") == "chat:message" for c in pub_calls)


# ---------------------------------------------------------------------------
# Issue 78 — Macro Prompt UI Labels & Jargon Alignment
# ---------------------------------------------------------------------------


def test_issue_78_macro_instructions_align_ui_labels_and_ban_jargon_and_raw_enums():
    for required_label in (
        "Chủ đề & Hướng đi",
        "Phần 1 · Hướng đi tổng thể",
        "Phần 2 · Chủ đề từng ngày",
        "Chốt Khung Chính",
        "Lịch trình chi tiết",
        "Trưởng nhóm",
    ):
        assert required_label in DEFAULT_MACRO_INSTRUCTIONS

    # Explicitly bans raw enum leakage and wrong button/jargon terms
    assert "MODERATE" in DEFAULT_MACRO_INSTRUCTIONS
    assert "Khoá hướng đi" in DEFAULT_MACRO_INSTRUCTIONS
    assert "Host (bạn)" in DEFAULT_MACRO_INSTRUCTIONS
    assert "Phase 2" in DEFAULT_MACRO_INSTRUCTIONS
    # Must NOT tell the model to "wait for Host macro lock" or "append Option B/C"
    assert "wait for Host macro lock" not in DEFAULT_MACRO_INSTRUCTIONS
    assert "append Option B/C" not in DEFAULT_MACRO_INSTRUCTIONS


# ---------------------------------------------------------------------------
# Issue 79 — Consistent Grounded Intercity Distances (QA & check_travel_feasibility)
# ---------------------------------------------------------------------------


def test_issue_79_qa_and_stream_instructions_forbid_guessed_km_or_hours():
    assert "NEVER guess or cite specific road distances" in BASE_QA_INSTRUCTIONS
    assert "get_travel_route" in BASE_QA_INSTRUCTIONS
    assert "NEVER guess or cite specific road distances" in DEFAULT_STREAM_INSTRUCTIONS
    assert "get_travel_route" in DEFAULT_STREAM_INSTRUCTIONS


@pytest.mark.asyncio
async def test_issue_79_check_travel_feasibility_uses_live_route_consistent_with_stage3():
    fake_geo = MagicMock()
    fake_geo.compute_route = AsyncMock(
        return_value=RouteComputeResponse(
            origin="21.0285,105.8542",
            destination="21.4567,105.6458",
            mode="two_wheeler",
            distance_km=73.04,
            duration_minutes=104.0,
            duration_text="1 giờ 44 phút",
            origin_coords=(21.0285, 105.8542),
            destination_coords=(21.4567, 105.6458),
            transit_estimate=TransitEstimate(
                transport_mode=TransportMode.MOTORBIKE,
                transit_duration_minutes=104,
                transit_distance_km=73.04,
                transit_cost=Decimal("0"),
            ),
            steps=[],
        )
    )
    tool = build_check_travel_feasibility_tool(geo_service=fake_geo)
    state = AgentState(
        event_id="evt-r13-feas",
        origin_city="Hà Nội",
        destination="Tam Đảo",
        scope=EventScope.VACATION,
        start_date=date(2027, 1, 2),
        end_date=date(2027, 1, 3),
        total_budget=Decimal("4000000"),
        transit_info=TransitInfoDTO(transit_mode="NONE", carrier_hint="xe máy tự có"),
    )

    res = await tool(
        state,
        origin_city="Hà Nội",
        destination="Tam Đảo",
        duration_days=2,
        total_budget_vnd=4000000,
        group_size=1,
        is_transit_prebooked=False,
    )

    assert res["known_route"] is True
    assert res["route_source"] == "live_route"
    assert res["estimated_road_distance_km"] == 73.0
    assert res["estimated_one_way_minutes"] == 104
    assert res["mode_analysis"]["local"]["estimated_one_way_hours"] == 1.7
    fake_geo.compute_route.assert_awaited_once()
    assert fake_geo.compute_route.await_args.kwargs["mode"] == "two_wheeler"


@pytest.mark.asyncio
async def test_issue_79_check_travel_feasibility_resolves_unmapped_city_via_live_route_and_fails_open():
    # 1. City pair absent from _CITY_COORDS still resolves via live route
    fake_geo_live = MagicMock()
    fake_geo_live.compute_route = AsyncMock(
        return_value=RouteComputeResponse(
            origin="Hà Nội",
            destination="Mộc Châu",
            mode="two_wheeler",
            distance_km=188.5,
            duration_minutes=270.0,
            duration_text="4 giờ 30 phút",
            origin_coords=(21.0285, 105.8542),
            destination_coords=(20.8295, 104.6401),
            transit_estimate=TransitEstimate(
                transport_mode=TransportMode.MOTORBIKE,
                transit_duration_minutes=270,
                transit_distance_km=188.5,
                transit_cost=Decimal("0"),
            ),
            steps=[],
        )
    )
    tool_live = build_check_travel_feasibility_tool(geo_service=fake_geo_live)
    state = AgentState(event_id="evt-r13-mc")
    res_mc = await tool_live(
        state,
        origin_city="Hà Nội",
        destination="Mộc Châu",
        duration_days=2,
        total_budget_vnd=5000000,
        group_size=2,
    )
    assert res_mc["known_route"] is True
    assert res_mc["route_source"] == "live_route"
    assert res_mc["estimated_road_distance_km"] == 188.5
    assert res_mc["estimated_one_way_minutes"] == 270
    assert res_mc["mode_analysis"]["MOTORBIKE_INTERCITY"]["one_way_hours"] == 4.5

    # 2. Timeout / upstream error fails open cleanly to _CITY_COORDS Haversine fallback
    async def _slow_route(*args, **kwargs):
        await asyncio.sleep(0)
        raise RuntimeError("upstream unavailable")

    fake_geo_fail = MagicMock()
    fake_geo_fail.compute_route = AsyncMock(side_effect=_slow_route)
    tool_fallback = build_check_travel_feasibility_tool(geo_service=fake_geo_fail)
    res_fb = await tool_fallback(
        state,
        origin_city="Hà Nội",
        destination="Hội An",
        duration_days=2,
        total_budget_vnd=6000000,
        group_size=2,
        is_transit_prebooked=False,
    )
    assert res_fb["known_route"] is True
    assert res_fb["route_source"] == "haversine_fallback"
    assert res_fb["feasible_intercity_modes"] == ["FLIGHT"]
