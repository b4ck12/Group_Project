"""Regression tests for Round 23 live audit fixes (Issues 1-5 in playground/issues.md)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.ai_agents.context_loader import AgentContextLoader
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LLMProviderConfig,
    LlmRequest,
    LlmResponse,
    Message,
    ToolCall,
)
from app.ai_agents.schemas import BackupOptionInputSchema, NextStopCurationOutput
from app.ai_agents.state import AgentPhase, AgentState
from app.ai_agents.toolkits.common import _normalize_next_stop_output_payload
from app.ai_agents.toolkits.stops import build_add_stop_candidate_option_tool
from app.api.v1.ai import get_llm_model
from app.main import app
from app.models.enums import EventRole, PlanStatus, StopCategory, StopStatus, VoteValue
from app.services.metrics_logger import LatencyTracker, MetricsLogger
from app.worker import AgentWorkerRuntime


# ---------------------------------------------------------------------------
# Issue 1: Candidate vote breakdown in AgentContextLoader.load_room_context
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue1_context_loader_aggregates_candidate_votes_with_null_legacy_value():
    event = SimpleNamespace(
        id="evt-votes-1",
        name="di choui",
        description=None,
        destination="Đà Nẵng",
        location=None,
        scope=None,
        start_date=datetime(2027, 1, 9, tzinfo=timezone.utc),
        end_date=datetime(2027, 1, 10, tzinfo=timezone.utc),
        total_budget=Decimal("10000000"),
        budget_tier=None,
        macro_locked=True,
        final_locked=False,
    )
    members_rows = [
        (
            SimpleNamespace(user_id="u-duong", role=EventRole.HOST, dietary_notes=None),
            SimpleNamespace(full_name="Duong", dietary_preferences=None),
        ),
        (
            SimpleNamespace(user_id="u-minh", role=EventRole.MEMBER, dietary_notes=None),
            SimpleNamespace(full_name="Minh", dietary_preferences=None),
        ),
    ]
    plan = SimpleNamespace(
        id="plan-1",
        version_number=1,
        status=PlanStatus.VOTING,
        title="Đà Nẵng 2N1Đ",
        total_budget=Decimal("10000000"),
        macro_roadmap=[],
    )
    stop_flight = SimpleNamespace(
        id="stop-flight-out",
        day_number=1,
        stop_date=None,
        order_index=1,
        time_slot=None,
        start_time=None,
        end_time=None,
        duration_minutes=80,
        place_name="Chuyến bay đi",
        place_ref_id="flight-out-1",
        category=StopCategory.TRANSPORT,
        address=None,
        lat=None,
        lng=None,
        estimated_cost=Decimal("1558181"),
        transport_mode=None,
        transit_cost=None,
        stop_status=StopStatus.VOTING_OPEN,
        selected_candidate_id=None,
        note=None,
        metadata_={"overview_role": "outbound_flight"},
        candidate_options=[
            {"candidate_id": "cand-9g907", "place_name": "Sun PhuQuoc Airways (9G907)"},
            {"candidate_id": "cand-vu201", "place_name": "Vietravel Airlines (VU201)"},
        ],
        up_votes=0,
        down_votes=0,
    )
    stop_legacy = SimpleNamespace(
        id="stop-legacy-1",
        day_number=1,
        stop_date=None,
        order_index=2,
        time_slot=None,
        start_time=None,
        end_time=None,
        duration_minutes=60,
        place_name="Bãi biển Mỹ Khê",
        place_ref_id="gp-mykhe",
        category=StopCategory.ATTRACTION,
        address=None,
        lat=16.0592,
        lng=108.2474,
        estimated_cost=Decimal("0"),
        transport_mode=None,
        transit_cost=None,
        stop_status=StopStatus.VOTING_OPEN,
        selected_candidate_id=None,
        note=None,
        metadata_={},
        candidate_options=[],
        up_votes=0,
        down_votes=0,
    )
    vote_rows = [
        SimpleNamespace(
            stop_id="stop-flight-out",
            user_id="u-duong",
            candidate_id="cand-9g907",
            candidate_name="Sun PhuQuoc Airways (9G907)",
            value=None,
        ),
        SimpleNamespace(
            stop_id="stop-flight-out",
            user_id="u-minh",
            candidate_id="cand-9g907",
            candidate_name="",
            value=None,
        ),
        SimpleNamespace(
            stop_id="stop-legacy-1",
            user_id="u-duong",
            candidate_id="",
            candidate_name=None,
            value=VoteValue.UP,
        ),
    ]

    def _scalar_res(val):
        r = MagicMock()
        r.scalar_one_or_none.return_value = val
        return r

    def _scalars_res(vals):
        r = MagicMock()
        r.scalars.return_value.all.return_value = vals
        return r

    members_res = MagicMock()
    members_res.all.return_value = members_rows

    db = MagicMock()
    db.execute = AsyncMock(
        side_effect=[
            _scalar_res(event),
            members_res,
            _scalar_res(None),  # RoomLiveState
            _scalar_res(plan),
            _scalars_res([stop_flight, stop_legacy]),
            _scalars_res(vote_rows),
            _scalars_res([]),  # ChatMessage
        ]
    )

    snapshot = await AgentContextLoader.load_room_context(db, "evt-votes-1")
    assert snapshot is not None
    assert snapshot.active_plan is not None

    flight_votes = snapshot.active_plan.votes_summary["stop-flight-out"]
    assert flight_votes["total_votes"] == 2
    assert len(flight_votes["by_candidate"]) == 1
    assert flight_votes["by_candidate"][0] == {
        "candidate_id": "cand-9g907",
        "candidate_name": "Sun PhuQuoc Airways (9G907)",
        "votes": 2,
        "voters": ["Duong", "Minh"],
    }
    assert snapshot.active_plan.votes_summary["stop-legacy-1"] == {"UP": 1, "DOWN": 0}


# ---------------------------------------------------------------------------
# Issue 2: Batch insertion in add_stop_candidate_option
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue2_add_stop_candidate_option_batch_single_commit_and_broadcast():
    event = SimpleNamespace(id="evt-batch-1", macro_locked=True, final_locked=False)
    plan = SimpleNamespace(id="plan-b1", status=PlanStatus.VOTING)
    stop = SimpleNamespace(
        id="stop-hotel-1",
        plan_id="plan-b1",
        day_number=1,
        order_index=1,
        place_name="Meliá Vinpearl Danang Riverfront",
        place_ref_id="ota_melia_1",
        category=StopCategory.HOTEL,
        address="341 Trần Hưng Đạo, Đà Nẵng",
        lat=16.071,
        lng=108.23,
        estimated_cost=Decimal("1647616"),
        note=None,
        metadata_={"overview_role": "hotel_booking"},
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        locked_at=datetime.now(timezone.utc),
        candidate_options=[
            {
                "candidate_id": "cand-orig",
                "place_name": "Meliá Vinpearl Danang Riverfront",
                "place_ref_id": "ota_melia_1",
                "category": "HOTEL",
                "votes": [],
            }
        ],
    )

    ev_res = MagicMock()
    ev_res.scalar_one_or_none.return_value = event
    pl_res = MagicMock()
    pl_res.scalar_one_or_none.return_value = plan
    stops_res = MagicMock()
    stops_res.scalars.return_value.all.return_value = [stop]

    db = MagicMock()
    db.execute = AsyncMock(side_effect=[ev_res, pl_res, stops_res])
    db.commit = AsyncMock()

    class _CM:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *args):
            return False

    tool = build_add_stop_candidate_option_tool(lambda: _CM())
    # Compact schema exposes `candidates` array (not single-item top-level fields)
    schema_props = tool.tool_definition["function"]["parameters"]["properties"]
    assert "candidates" in schema_props
    assert schema_props["candidates"]["minItems"] == 1
    assert schema_props["candidates"]["maxItems"] == 5
    assert "place_name" not in schema_props

    state = AgentState(
        event_id="evt-batch-1",
        destination="Đà Nẵng",
        phase=AgentPhase.MICRO_CURATION,
        macro_locked=True,
        final_locked=False,
    )

    res = await tool(
        state,
        stop_id="stop-hotel-1",
        candidates=[
            {
                "place_name": "Meliá Vinpearl Danang Riverfront",
                "place_ref_id": "ota_melia_1",  # duplicate -> skipped cleanly
                "category": "HOTEL",
            },
            {
                "place_name": "Record Hotel Da Nang",
                "place_ref_id": "ota_record_2",
                "category": "HOTEL",
                "estimated_cost": 779231,
            },
            {
                "place_name": "Seahorse Signature Da Nang",
                "place_ref_id": "ota_seahorse_3",
                "category": "HOTEL",
                "estimated_cost": 680384,
            },
        ],
    )

    assert res["status"] == "reopened_and_added"
    assert res["added_count"] == 2
    assert len(res["added_candidate_ids"]) == 2
    assert len(res["skipped"]) == 1
    assert res["skipped"][0]["reason"] == "duplicate_candidate"
    assert res["candidates_count"] == 3
    assert res["reopened"] is True
    assert stop.stop_status == StopStatus.VOTING_OPEN
    db.commit.assert_awaited_once()
    broadcasts = state.turn_scratchpad.get("room_ui_broadcasts") or []
    assert len(broadcasts) == 1
    assert broadcasts[0]["payload"]["action"] == "stop_reopened_with_candidate"
    assert len(broadcasts[0]["payload"]["added_candidate_ids"]) == 2


# ---------------------------------------------------------------------------
# Issue 3: BackupOptionInputSchema alignment & normalization on commit_next_stop
# ---------------------------------------------------------------------------


def test_issue3_backup_option_schema_alignment_and_normalization():
    schema = BackupOptionInputSchema.model_json_schema()
    assert schema["properties"]["option_index"]["minimum"] == 2

    raw_payload = {
        "summary": "Đề xuất ăn sáng mì Quảng",
        "stop": {
            "day_number": 1,
            "stop_date": "2027-01-09",
            "time_slot": "MORNING",
            "start_time": "2027-01-09T09:45:00+07:00",
            "end_time": "2027-01-09T10:30:00+07:00",
            "duration_minutes": 45,
            "slot_title": "Ăn sáng muộn mì Quảng",
            "place_name": "Mỳ Quảng Cô Sáu",
            "place_ref_id": "gp-myquang-cosau",
            "address": "397 Trần Hưng Đạo, Đà Nẵng",
            "category": "RESTAURANT",
            "lat": 16.067,
            "lng": 108.231,
            "estimated_cost": 50000,
            "candidate_options": [
                {
                    "place_name": "Mỳ Quảng Cô Sáu",
                    "place_ref_id": "gp-myquang-cosau",
                    "category": "RESTAURANT",
                    "duration_minutes": 0,
                    "distance_km": -0.5,
                }
            ],
            "backup_options": [
                {
                    "option_index": 1,  # legacy 1-based LLM output
                    "place_name": "Bánh mỳ Nuôi",
                    "place_ref_id": "gp-banhmy-nuoi",
                    "category": "RESTAURANT",
                    # distance_km & estimated_cost omitted
                },
                {
                    "place_name": "Mì Quảng 1A",
                    "place_ref_id": "gp-miquang-1a",
                    "category": "RESTAURANT",
                    "distance_km": None,
                    "estimated_cost": None,
                },
            ],
        },
    }

    normalized = _normalize_next_stop_output_payload(raw_payload)
    validated = NextStopCurationOutput.model_validate(normalized)
    assert validated.stop.backup_options[0].option_index == 2
    assert validated.stop.backup_options[0].distance_km == 0.0
    assert validated.stop.backup_options[0].estimated_cost == 0.0
    assert validated.stop.backup_options[1].option_index == 3
    assert validated.stop.candidate_options[0].duration_minutes is None
    assert validated.stop.candidate_options[0].distance_km == 0.0


# ---------------------------------------------------------------------------
# Issue 4: Worker persists KV-cache telemetry & step_metrics_json
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue4_worker_record_metrics_persists_cache_and_steps():
    captured: dict = {}

    async def _fake_log(db, **kwargs):
        captured.update(kwargs)
        return None

    class _CM:
        async def __aenter__(self):
            return MagicMock()

        async def __aexit__(self, *args):
            return False

    runtime = AgentWorkerRuntime(
        model=MagicMock(),
        checkpoint_dal=MagicMock(),
        plan_persistence=MagicMock(),
        session_factory=lambda: _CM(),
    )

    usage_records = [
        {
            "input_tokens": 6000,
            "cached_input_tokens": 3600,
            "output_tokens": 400,
            "duration_ms": 1800,
            "tools": ["search_places"],
        },
        {
            "input_tokens": 9000,
            "cached_input_tokens": 7500,
            "output_tokens": 500,
            "duration_ms": 2100,
            "tools": [],
        },
    ]

    with patch.object(MetricsLogger, "log_agent_metrics", AsyncMock(side_effect=_fake_log)):
        await runtime._record_metrics(
            agent_name="tripmate_qa",
            usage_records=usage_records,
            tracker=LatencyTracker(),
            status="SUCCESS",
            event_id="evt-m4",
            user_id="u-1",
        )

    assert captured["llm_calls"] == 2
    assert captured["input_tokens"] == 15000
    assert captured["cached_input_tokens"] == 11100
    assert captured["output_tokens"] == 900
    assert len(captured["step_metrics"]) == 2
    assert captured["step_metrics"][0] == {
        "step": 1,
        "in": 6000,
        "hit": 3600,
        "miss": 2400,
        "hit_pct": 60.0,
        "out": 400,
        "tools": ["search_places"],
        "ms": 1800,
    }
    assert captured["step_metrics"][1]["hit_pct"] == 83.3
    assert captured["step_metrics"][1]["tools"] == []


# ---------------------------------------------------------------------------
# Issue 5: SSE stream_text preserves KV-cache tools prefix with tool_choice="none"
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue5_stream_text_forwards_tools_and_sse_preserves_prefix():
    sent_kwargs: dict = {}

    async def _fake_create(**kwargs):
        sent_kwargs.update(kwargs)

        async def _gen():
            chunk = MagicMock()
            choice = MagicMock()
            choice.delta.content = "OK"
            chunk.choices = [choice]
            yield chunk

        return _gen()

    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=_fake_create)
    llm = LLMModelAbstraction(
        providers=[LLMProviderConfig(name="deepseek", model="deepseek-chat", api_key="sk-test")],
        client_factory=lambda _p: client,
    )
    sample_tools = [
        {"type": "function", "function": {"name": "get_weather", "parameters": {"type": "object"}}}
    ]
    tokens = [
        tok
        async for tok in llm.stream_text(
            LlmRequest(
                instructions=["Sys"],
                contents=[Message(role="user", content="Hi")],
                tools=sample_tools,
                tool_choice="none",
            )
        )
    ]
    assert tokens == ["OK"]
    assert sent_kwargs["tools"] == sample_tools
    assert sent_kwargs["tool_choice"] == "none"

    # Also verify SSE endpoint forwards qa_tools + tool_choice="none" when tool loop hits max_steps
    captured_stream_req: list[LlmRequest] = []

    class _ExhaustLoopModel:
        providers = [True]

        async def generate(self, request: LlmRequest) -> LlmResponse:
            return LlmResponse(
                content=[
                    ToolCall(
                        tool_call_id="tc-1",
                        name="nonexistent_tool_for_loop",
                        arguments={},
                    )
                ],
                provider="deepseek",
                model="deepseek-chat",
            )

        async def stream_text(self, request: LlmRequest):
            captured_stream_req.append(request)
            yield "Final streamed answer"

        async def aclose(self) -> None:
            return None

    app.dependency_overrides[get_llm_model] = lambda: _ExhaustLoopModel()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
            resp = await http.get(
                "/api/v1/ai/chat/stream",
                params={"prompt": "Thời tiết Đà Nẵng?", "destination": "Đà Nẵng"},
            )
            assert resp.status_code == 200
            assert "Final streamed answer" in resp.text
            assert len(captured_stream_req) == 1
            assert len(captured_stream_req[0].tools) == 10
            assert captured_stream_req[0].tool_choice == "none"
    finally:
        app.dependency_overrides.pop(get_llm_model, None)
