"""Regression tests for Round 11: Issue 72 (Mode-Specific Live Routing & Walking Fix)
and Context Engineering P0 optimizations (Recs #1, #3, #4, #10).
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
from decimal import Decimal
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

import pytest

from app.ai_agents.dal import AgentCheckpointDAL
from app.ai_agents.grounding.geo_clustering import (
    GeoClusteringService,
    _derive_osrm_transit_fields,
    build_geo_cluster_tool,
)
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmRequest,
    LlmResponse,
    Message,
    ToolCall,
    _parse_completion,
)
from app.ai_agents.state import AgentPhase, AgentState, DailyThemeDTO, PlaceStopDTO
from app.ai_agents.state_machine import (
    DEFAULT_NEXT_STOP_INSTRUCTIONS,
    TwoPhaseStateMachine,
    VN_TIMEZONE,
)
from app.ai_agents.toolkits import (
    build_finalized_toolkit,
    build_get_travel_route_tool,
    build_micro_toolkit,
    build_next_stop_toolkit,
)
from app.ai_agents.tools import tool
from app.models.enums import StopCategory, StopStatus, TimeSlot, TransportMode
from app.schemas.place import (
    RouteComputeResponse,
    RouteMatrixCell,
    RouteMatrixResponse,
    TransitEstimate,
)
from app.worker import (
    READ_ONLY_QA_TOOL_NAMES,
    AgentWorkerRuntime,
    _compute_next_slot_target,
    resolve_qa_stage,
)


# ---------------------------------------------------------------------------
# Rec #10: KV Prompt Cache Telemetry in _parse_completion()
# ---------------------------------------------------------------------------


def _make_fake_completion(usage: object) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason="stop",
                message=SimpleNamespace(content="Xin chào!", tool_calls=None),
            )
        ],
        usage=usage,
    )


def test_rec10_parse_completion_extracts_deepseek_openai_and_legacy_cache_metrics():
    """Verify cached_input_tokens extraction for DeepSeek, OpenAI/Gemini, and legacy mocked usage."""
    # 1. DeepSeek top-level attributes
    ds_usage = SimpleNamespace(
        prompt_tokens=1500,
        completion_tokens=120,
        total_tokens=1620,
        prompt_cache_hit_tokens=1100,
        prompt_cache_miss_tokens=400,
    )
    ds_res = _parse_completion(_make_fake_completion(ds_usage), "deepseek", "deepseek-chat", 250)
    assert ds_res.usage_metadata["cached_input_tokens"] == 1100
    assert ds_res.usage_metadata["prompt_cache_miss_tokens"] == 400

    # 2. DeepSeek via Pydantic v2 model_extra dict
    ds_extra_usage = SimpleNamespace(
        prompt_tokens=1000,
        completion_tokens=50,
        total_tokens=1050,
        model_extra={"prompt_cache_hit_tokens": 800, "prompt_cache_miss_tokens": 200},
    )
    ds_extra_res = _parse_completion(
        _make_fake_completion(ds_extra_usage), "deepseek", "deepseek-chat", 180
    )
    assert ds_extra_res.usage_metadata["cached_input_tokens"] == 800
    assert ds_extra_res.usage_metadata["prompt_cache_miss_tokens"] == 200

    # 3. OpenAI / Gemini compat prompt_tokens_details.cached_tokens (object)
    oai_usage = SimpleNamespace(
        prompt_tokens=2000,
        completion_tokens=200,
        total_tokens=2200,
        prompt_tokens_details=SimpleNamespace(cached_tokens=1536),
    )
    oai_res = _parse_completion(_make_fake_completion(oai_usage), "openai", "gpt-4o", 310)
    assert oai_res.usage_metadata["cached_input_tokens"] == 1536
    assert "prompt_cache_miss_tokens" not in oai_res.usage_metadata

    # 4. OpenAI / Gemini compat prompt_tokens_details as dict
    oai_dict_usage = SimpleNamespace(
        prompt_tokens=1200,
        completion_tokens=90,
        total_tokens=1290,
        prompt_tokens_details={"cached_tokens": 640},
    )
    oai_dict_res = _parse_completion(
        _make_fake_completion(oai_dict_usage), "gemini", "gemini-2.5-flash", 220
    )
    assert oai_dict_res.usage_metadata["cached_input_tokens"] == 640

    # 5. Legacy SimpleNamespace without cache attributes defaults cleanly to 0
    legacy_usage = SimpleNamespace(prompt_tokens=300, completion_tokens=40, total_tokens=340)
    legacy_res = _parse_completion(
        _make_fake_completion(legacy_usage), "deepseek", "deepseek-chat", 100
    )
    assert legacy_res.usage_metadata["cached_input_tokens"] == 0
    assert "prompt_cache_miss_tokens" not in legacy_res.usage_metadata


# ---------------------------------------------------------------------------
# Rec #1 & Rec #3: Byte-Identical Per-Turn Prefix & Deduplicated CURATE_NEXT_STOP Context
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rec1_rec3_multi_step_turn_preserves_byte_identical_system_prefix():
    """Multi-step ReAct turns freeze clock once per turn and order system blocks static -> dynamic -> clock."""
    captured_requests: list[LlmRequest] = []

    @tool(name="noop_lookup", description="Simple read-only lookup.")
    async def noop_lookup(query: str) -> dict:
        return {"query": query, "ok": True}

    async def fake_generate(req: LlmRequest) -> LlmResponse:
        captured_requests.append(req)
        if len(captured_requests) == 1:
            return LlmResponse(
                provider="deepseek",
                model="deepseek-chat",
                content=[
                    ToolCall(
                        tool_call_id="tc_1",
                        name="noop_lookup",
                        arguments={"query": "Tam Đảo"},
                    )
                ],
                usage_metadata={"input_tokens": 100, "output_tokens": 20, "cached_input_tokens": 0},
            )
        return LlmResponse(
            provider="deepseek",
            model="deepseek-chat",
            content=[Message(role="assistant", content="Đã kiểm tra xong.")],
            usage_metadata={"input_tokens": 120, "output_tokens": 15, "cached_input_tokens": 90},
        )

    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(side_effect=fake_generate)

    sm = TwoPhaseStateMachine(
        model=mock_model,
        macro_tools=[noop_lookup],
        macro_instructions="STATIC_MACRO_POLICY",
    )
    state = AgentState(event_id="evt_prefix_test", destination="Tam Đảo")

    # Simulate wall clock advancing between calls to get_vietnam_now_context()
    clock_ticks = iter(
        [
            {
                "timezone": "Asia/Ho_Chi_Minh",
                "utc_offset": "+07:00",
                "iso_datetime": "2026-12-27T15:30:01+07:00",
                "date": "2026-12-27",
                "time_24h": "15:30",
                "weekday_vi": "Chủ Nhật",
                "human_vi": "15:30, Chủ Nhật, ngày 27/12/2026 (giờ Việt Nam, UTC+7)",
            },
            {
                "timezone": "Asia/Ho_Chi_Minh",
                "utc_offset": "+07:00",
                "iso_datetime": "2026-12-27T15:30:09+07:00",
                "date": "2026-12-27",
                "time_24h": "15:30",
                "weekday_vi": "Chủ Nhật",
                "human_vi": "15:30, Chủ Nhật, ngày 27/12/2026 (giờ Việt Nam, UTC+7)",
            },
        ]
    )

    with patch("app.ai_agents.state_machine.get_vietnam_now_context", side_effect=lambda: next(clock_ticks)):
        res = await sm.run(state, user_input="Kiểm tra giúp mình")

    assert res.status == "awaiting_macro_lock"
    assert len(captured_requests) == 2
    # Byte-identical system prefix across step 1 and step 2
    assert captured_requests[0].instructions == captured_requests[1].instructions
    # Static-first ordering: [0] static policy, [1] compact state context, [2] frozen local time
    assert captured_requests[0].instructions[0] == "STATIC_MACRO_POLICY"
    assert captured_requests[0].instructions[1].startswith("Current TripMate AgentState Context:\n")
    assert captured_requests[0].instructions[2].startswith("Current Local Time (Asia/Ho_Chi_Minh")
    # Compact JSON strips null / empty fields while retaining explicit false booleans
    ctx_payload = json.loads(
        captured_requests[0].instructions[1].split("Current TripMate AgentState Context:\n", 1)[1]
    )
    assert ctx_payload["destination"] == "Tam Đảo"
    assert ctx_payload["macro_locked"] is False
    assert "origin_city" not in ctx_payload
    assert "pending_questions" not in ctx_payload


@pytest.mark.asyncio
async def test_rec1_rec3_rec4_curate_next_stop_static_prefix_no_duplicate_state_and_next_slot_target():
    """CURATE_NEXT_STOP keeps instructions[0] purely static, drops duplicate AgentState block, and injects next_slot_target."""
    event_id = str(uuid.uuid4())
    plan_id = str(uuid.uuid4())
    captured_requests: list[LlmRequest] = []

    class _CapturingModel(LLMModelAbstraction):
        def __init__(self) -> None:
            pass

        async def generate(self, request: LlmRequest) -> LlmResponse:
            captured_requests.append(request)
            return LlmResponse(
                content=[Message(role="assistant", content="Không cần thêm điểm.")],
                provider="deepseek",
                model="deepseek-chat",
                usage_metadata={"input_tokens": 20, "output_tokens": 5, "cached_input_tokens": 0},
            )

    day1_stop = PlaceStopDTO(
        day_number=1,
        stop_date=date(2027, 1, 10),
        time_slot=TimeSlot.MORNING,
        order_index=1,
        start_time=datetime(2027, 1, 10, 8, 30, tzinfo=VN_TIMEZONE),
        end_time=datetime(2027, 1, 10, 10, 0, tzinfo=VN_TIMEZONE),
        duration_minutes=90,
        place_name="Quảng trường Tam Đảo",
        place_ref_id="ChIJQuangTruong01",
        address="Tam Đảo",
        category=StopCategory.ATTRACTION,
        lat=21.4561,
        lng=105.6432,
        estimated_cost=Decimal("50000"),
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
    )
    initial_state = AgentState(
        event_id=event_id,
        destination="Tam Đảo",
        start_date=date(2027, 1, 10),
        end_date=date(2027, 1, 11),
        total_budget=Decimal("3000000"),
        macro_locked=True,
        final_locked=False,
        phase=AgentPhase.MICRO_CURATION,
        daily_themes=[
            DailyThemeDTO(day=1, theme="Khám phá thị trấn"),
            DailyThemeDTO(day=2, theme="Săn mây & ẩm thực"),
        ],
        plan_stops=[day1_stop],
    )

    mock_dal = MagicMock(spec=AgentCheckpointDAL)
    mock_dal.recover_or_initialize_state = AsyncMock(return_value=(initial_state, True))
    mock_dal.save_checkpoint = AsyncMock(return_value=MagicMock(version=2))

    runtime = AgentWorkerRuntime(
        model=_CapturingModel(),
        checkpoint_dal=mock_dal,
        session_factory=None,
    )
    runtime._hydrate_state_from_db = AsyncMock(side_effect=lambda _eid, st: st)  # type: ignore[method-assign]
    runtime._persist_with_session = AsyncMock(return_value=None)  # type: ignore[method-assign]
    runtime._record_metrics = AsyncMock(return_value=None)  # type: ignore[method-assign]

    with (
        patch("app.worker.publish_room_event", new_callable=AsyncMock),
        patch("app.worker.release_curate_next_stop_lock", new_callable=AsyncMock),
    ):
        await runtime.execute_task(
            event_id=event_id,
            task_type="CURATE_NEXT_STOP",
            payload={"plan_id": plan_id},
        )

    assert len(captured_requests) == 1
    req = captured_requests[0]
    # Pure static instruction block at index 0
    assert req.instructions[0] == DEFAULT_NEXT_STOP_INSTRUCTIONS
    # Dedicated curate_context block at index 1 (no duplicate AgentState Context)
    marker = "CURRENT PROGRESSIVE CURATION STATE (authoritative DB truth):\n"
    assert req.instructions[1].startswith(marker)
    assert not any(i.startswith("Current TripMate AgentState Context:") for i in req.instructions)
    assert req.instructions[2].startswith("Current Local Time (Asia/Ho_Chi_Minh")

    # Round 7/8 marker parsing compatibility check
    joined = "\n".join(req.instructions)
    ctx = json.loads(joined.split(marker, 1)[1].splitlines()[0])
    target = ctx["next_slot_target"]
    assert target["target_day"] == 1
    assert target["target_date"] == "2027-01-10"
    assert target["next_order_index"] == 2
    assert target["min_start_time_vn"] == "2027-01-10T10:00:00+07:00"
    assert target["anchor_stop"]["place_name"] == "Quảng trường Tam Đảo"
    assert target["anchor_stop"]["half_day"] == "FIRST_HALF"
    assert target["today_category_counts"] == {"ATTRACTION": 1}
    assert target["remaining_budget_vnd"] == "2950000"


# ---------------------------------------------------------------------------
# Rec #4: _compute_next_slot_target() unit tests
# ---------------------------------------------------------------------------


def test_rec4_compute_next_slot_target_empty_midday_complete_and_hint():
    """Verify deterministic anchor calculation across empty Day 1, mid-Day 1, day rollover, and day hint."""
    base_state = AgentState(
        event_id="evt_anchor",
        destination="Đà Lạt",
        start_date=date(2027, 2, 14),
        end_date=date(2027, 2, 15),
        total_budget=Decimal("5000000"),
        daily_themes=[
            DailyThemeDTO(day=1, theme="Trung tâm Đà Lạt"),
            DailyThemeDTO(day=2, theme="Đồi chè & săn mây"),
        ],
    )

    # 1. Empty Day 1
    t_empty = _compute_next_slot_target(base_state, [], remaining_vnd=Decimal("5000000"))
    expected_empty = {
        "target_day": 1,
        "target_date": "2027-02-14",
        "next_order_index": 1,
        "min_start_time_vn": None,
        "anchor_stop": None,
        "today_category_counts": {},
        "remaining_budget_vnd": "5000000",
    }
    assert {k: t_empty[k] for k in expected_empty} == expected_empty

    # 2. Mid-Day 1 (1 UTC-stored stop ending 03:30Z == 10:30+07:00)
    stop1 = PlaceStopDTO(
        day_number=1,
        stop_date=date(2027, 2, 14),
        time_slot=TimeSlot.MORNING,
        order_index=1,
        start_time=datetime(2027, 2, 14, 2, 0, tzinfo=timezone.utc),
        end_time=datetime(2027, 2, 14, 3, 30, tzinfo=timezone.utc),
        duration_minutes=90,
        place_name="Hồ Xuân Hương",
        place_ref_id="ChIJHoXuanHuong01",
        address="Đà Lạt",
        category=StopCategory.ATTRACTION,
        lat=11.9404,
        lng=108.4583,
        estimated_cost=Decimal("0"),
    )
    t_mid = _compute_next_slot_target(base_state, [stop1], remaining_vnd=Decimal("4900000"))
    assert t_mid["target_day"] == 1
    assert t_mid["target_date"] == "2027-02-14"
    assert t_mid["next_order_index"] == 2
    assert t_mid["min_start_time_vn"] == "2027-02-14T10:30:00+07:00"
    assert t_mid["anchor_stop"] == {
        "place_name": "Hồ Xuân Hương",
        "lat": 11.9404,
        "lng": 108.4583,
        "time_slot": "MORNING",
        "half_day": "FIRST_HALF",
    }
    assert t_mid["today_category_counts"] == {"ATTRACTION": 1}

    # 3. Explicit target_day_hint=2 overrides Day 1
    t_hint = _compute_next_slot_target(
        base_state, [stop1], target_day_hint=2, remaining_vnd=Decimal("4900000")
    )
    assert t_hint["target_day"] == 2
    assert t_hint["target_date"] == "2027-02-15"
    assert t_hint["next_order_index"] == 1
    assert t_hint["min_start_time_vn"] is None
    assert t_hint["anchor_stop"] is None
    assert t_hint["today_category_counts"] == {}

    # 4. Day 1 marked complete advances automatically to Day 2
    done_day1_state = base_state.model_copy(update={"user_desires": {"is_day_complete": True}})
    t_next_day = _compute_next_slot_target(done_day1_state, [stop1], remaining_vnd=Decimal("4500000"))
    assert t_next_day["target_day"] == 2
    assert t_next_day["target_date"] == "2027-02-15"
    assert t_next_day["next_order_index"] == 1


# ---------------------------------------------------------------------------
# Issue 72: Mode-Specific get_travel_route Tool & Tier-3 Walking Duration Fix
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_72_get_travel_route_live_coord_first_and_fallbacks():
    """get_travel_route supports two_wheeler/walking, passes coords first, and fails open cleanly."""
    mock_geo = MagicMock()
    mock_geo.compute_route = AsyncMock(
        return_value=RouteComputeResponse(
            origin_coords=(21.0285, 105.8542),
            destination_coords=(21.4567, 105.6458),
            summary="QL2B qua Vĩnh Yên",
            distance_km=72.4,
            distance_text="72,4 km",
            duration_minutes=118.0,
            duration_text="1 giờ 58 phút",
            static_duration_text="1 giờ 50 phút",
            transit_estimate=TransitEstimate(
                transport_mode=TransportMode.MOTORBIKE,
                transit_distance_km=72.4,
                transit_duration_minutes=118,
                transit_cost=Decimal("869000"),
            ),
            provider="gmaps_web",
        )
    )
    route_tool = build_get_travel_route_tool(geo_service=mock_geo)
    state = AgentState(event_id="evt_route_72", destination="Tam Đảo")

    # 1. Live two_wheeler with explicit lat/lng skips geocoding by passing "lat,lng" strings
    res_moto = await route_tool.execute(
        state=state,
        origin="Hồ Hoàn Kiếm, Hà Nội",
        destination="Quảng trường Tam Đảo",
        mode="two_wheeler",
        origin_lat=21.0285,
        origin_lng=105.8542,
        dest_lat=21.4567,
        dest_lng=105.6458,
    )
    assert res_moto["source"] == "gmaps_directions"
    assert res_moto["mode"] == "two_wheeler"
    assert res_moto["distance_km"] == 72.4
    assert res_moto["duration_minutes"] == 118
    assert res_moto["transport_mode"] == "MOTORBIKE"
    called_args = mock_geo.compute_route.await_args
    assert called_args.args[0] == "21.0285,105.8542"
    assert called_args.args[1] == "21.4567,105.6458"
    assert called_args.kwargs["mode"] == "two_wheeler"

    # 2. Timeout with coordinates fails open to mode-aware Haversine walking estimate
    mock_geo.compute_route = AsyncMock(side_effect=asyncio.TimeoutError("upstream timeout"))
    res_walk_fb = await route_tool.execute(
        state=state,
        origin="Điểm A",
        destination="Điểm B",
        mode="walking",
        origin_lat=21.4560,
        origin_lng=105.6430,
        dest_lat=21.4605,
        dest_lng=105.6430,  # ~0.5 km straight -> ~0.62 km road -> ~7 min walking
    )
    assert res_walk_fb["source"] == "haversine_fallback"
    assert res_walk_fb["mode"] == "walking"
    assert res_walk_fb["transport_mode"] == "WALKING"
    assert res_walk_fb["estimated_transit_cost_vnd"] == "0"
    assert res_walk_fb["duration_minutes"] >= 5

    # 3. Empty upstream response without coordinates returns honest structured unavailable notice
    mock_geo.compute_route = AsyncMock(
        return_value=RouteComputeResponse(
            origin_coords=(0.0, 0.0),
            destination_coords=(0.0, 0.0),
            distance_km=None,
            duration_minutes=None,
            transit_estimate=TransitEstimate(
                transport_mode=TransportMode.WALKING,
                transit_distance_km=0.0,
                transit_duration_minutes=2,
                transit_cost=Decimal("0"),
            ),
            provider="gmaps_web",
        )
    )
    res_unavail = await route_tool.execute(
        state=state,
        origin="Chỗ bí ẩn A",
        destination="Chỗ bí ẩn B",
        mode="walking",
    )
    assert res_unavail["source"] == "unavailable"
    assert res_unavail["distance_km"] is None
    assert "search_places" in res_unavail["note"]


def test_issue_72_get_travel_route_registered_in_qa_and_phase_toolkits():
    """get_travel_route is registered across all 4 AGENT_QA stages and Phase 2/3 toolkits."""
    assert "get_travel_route" in READ_ONLY_QA_TOOL_NAMES

    mock_model = MagicMock(spec=LLMModelAbstraction)
    mock_dal = MagicMock(spec=AgentCheckpointDAL)
    runtime = AgentWorkerRuntime(model=mock_model, checkpoint_dal=mock_dal)
    qa_names = {t.name for t in runtime.qa_tools}
    assert "get_travel_route" in qa_names

    # Verify availability in all 4 QA stages
    for st in (
        AgentState(event_id="s1", macro_locked=False, final_locked=False, user_desires={"plan_stage": "empty"}),
        AgentState(event_id="s2", macro_locked=False, final_locked=False, user_desires={"plan_stage": "proposals"}),
        AgentState(event_id="s3", macro_locked=True, final_locked=False),
        AgentState(event_id="s4", macro_locked=True, final_locked=True),
    ):
        _stage_id, _instr, allowed_writes = resolve_qa_stage(st)
        effective_names = READ_ONLY_QA_TOOL_NAMES | allowed_writes
        assert "get_travel_route" in effective_names

    assert "get_travel_route" in {t.name for t in build_next_stop_toolkit()}
    assert "get_travel_route" in {t.name for t in build_micro_toolkit()}
    assert "get_travel_route" in {t.name for t in build_finalized_toolkit()}


@pytest.mark.asyncio
async def test_issue_72_osrm_walking_duration_fix_and_mode_aware_distance_guard():
    """_derive_osrm_transit_fields derives realistic walking time (<=0.8km) and evaluate_distance_guard honors travel_mode."""
    # 1. 0.6 km OSRM driving cell (1 min by car) -> WALKING at ~5 km/h (~7 min, never 1 min)
    mode_w, dur_w, cost_w = _derive_osrm_transit_fields(0.6, 1.0)
    assert mode_w == TransportMode.WALKING
    assert dur_w == 7
    assert cost_w == Decimal("0")

    # Very short 0.1 km hop floors at 2 min
    mode_short, dur_short, _ = _derive_osrm_transit_fields(0.1, 0.4)
    assert mode_short == TransportMode.WALKING
    assert dur_short == 2

    # 2. evaluate_distance_guard with explicit travel_mode='walking' invokes compute_route
    mock_geo = MagicMock()
    mock_geo.compute_route = AsyncMock(
        return_value=RouteComputeResponse(
            origin_coords=(21.4560, 105.6430),
            destination_coords=(21.4610, 105.6430),
            distance_km=0.75,
            duration_minutes=11.0,
            transit_estimate=TransitEstimate(
                transport_mode=TransportMode.WALKING,
                transit_distance_km=0.75,
                transit_duration_minutes=11,
                transit_cost=Decimal("0"),
            ),
            provider="gmaps_web",
        )
    )
    mock_geo.compute_route_matrix = AsyncMock(
        return_value=RouteMatrixResponse(
            cells=[RouteMatrixCell(origin_index=0, destination_index=0, distance_km=0.75, duration_minutes=2.0)],
            total=1,
            mode="driving",
            provider="osrm",
        )
    )
    service = GeoClusteringService(geo_service=mock_geo, category_aware=True)
    guard_tool = build_geo_cluster_tool(service)
    state = AgentState(event_id="evt_guard_72", destination="Tam Đảo")

    walk_res = await guard_tool.execute(
        state=state,
        anchor_lat=21.4560,
        anchor_lng=105.6430,
        target_lat=21.4610,
        target_lng=105.6430,
        travel_mode="walking",
    )
    assert walk_res["source"] == "gmaps_directions"
    assert walk_res["transport_mode"] == "WALKING"
    assert walk_res["duration_minutes"] == 11
    assert walk_res["within_guard"] is True
    mock_geo.compute_route.assert_awaited_once()

    # 3. If compute_route fails for travel_mode='two_wheeler', fails open cleanly to OSRM matrix
    mock_geo.compute_route = AsyncMock(side_effect=RuntimeError("directions blocked"))
    fallback_res = await guard_tool.execute(
        state=state,
        anchor_lat=21.4560,
        anchor_lng=105.6430,
        target_lat=21.4610,
        target_lng=105.6430,
        travel_mode="two_wheeler",
    )
    assert fallback_res["source"] == "osrm"
    # 0.75 km falls in <= 0.8 km walking fix -> max(2, round(0.75 * 12)) == 9 min
    assert fallback_res["duration_minutes"] == 9
    assert fallback_res["within_guard"] is True
