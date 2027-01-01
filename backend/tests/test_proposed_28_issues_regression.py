"""Regression test suite verifying fixes for the 28 demo issues in playground/changes-proposed.md."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from httpx import ASGITransport, AsyncClient
import pytest

from app.ai_agents.context_loader import (
    AgentContextLoader,
    clean_optional_text,
    normalize_transit_mode,
    parse_budget_text_vnd,
    parse_duration_days_text,
)
from app.ai_agents.dal import AgentCheckpointDAL, CheckpointRecord
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmRequest,
    LlmResponse,
    Message,
    ToolCall,
)
from app.ai_agents.state import AgentPhase, AgentState
from app.ai_agents.state_machine import TwoPhaseStateMachine, get_vietnam_now_context
from app.ai_agents.toolkits import (
    build_calculate_budget_matrix_tool,
    build_check_travel_feasibility_tool,
    build_macro_toolkit,
    build_update_trip_facts_tool,
)
from app.api.v1.ai import get_llm_model
from app.main import app
from app.models.chat_message import ChatMessage
from app.models.enums import ChatMessageType, ChatRole, EventScope
from app.models.event import Event
from app.schemas.event import EventCreate
from app.schemas.place import POIItem, PlaceSearchResponse
from app.services import cache_service
from app.services.cache_service import InMemoryCache
from app.services.currency_service import CurrencyService, create_currency_breaker
from app.services.filter_service import FilterDecision, InputFilterService
from app.services.places_service import (
    GooglePlacesService,
    _map_to_google_included_type,
    create_places_breaker,
)
from app.services.weather_service import WeatherService, create_weather_breaker
from app.worker import AgentWorkerRuntime


class _MemDAL(AgentCheckpointDAL):
    def __init__(self) -> None:
        super().__init__(session_factory=None)
        self.snapshots: dict[str, list[AgentState]] = {}

    async def load_latest_state(self, event_id: str, *, session=None):
        items = self.snapshots.get(event_id, [])
        return items[-1].model_copy(deep=True) if items else None

    async def save_checkpoint(self, state: AgentState, *, metadata=None, session=None):
        items = self.snapshots.setdefault(state.event_id, [])
        items.append(state.model_copy(deep=True))
        now = datetime.now(timezone.utc)
        return CheckpointRecord(
            id=f"ckpt-{len(items)}",
            event_id=state.event_id,
            version=len(items),
            phase=state.phase,
            step_count=state.step_count,
            macro_locked=state.macro_locked,
            final_locked=state.final_locked,
            is_latest=True,
            created_at=now,
            updated_at=now,
            metadata=metadata,
            state=state.model_copy(deep=True),
        )


def test_issue_3_and_21_nullable_event_dates_and_placeholder_stripping():
    req = EventCreate(
        name="Chuyến đi mới",
        destination="Chưa chốt điểm đến",
        location="Undecided",
        start_date=None,
        end_date=None,
    )
    assert req.start_date is None
    assert req.end_date is None
    assert req.destination is None
    assert req.location is None

    assert clean_optional_text("Chưa chốt điểm đến") is None
    assert clean_optional_text("Chưa chốt") is None
    assert clean_optional_text("Undecided") is None
    assert clean_optional_text("Flexible") is None
    assert clean_optional_text("Hội An") == "Hội An"


def test_issue_17_and_18_budget_and_duration_parsing_rejects_fragments():
    # Mid-typing single digit must NOT become a budget
    assert parse_budget_text_vnd("2", group_size=2) is None
    assert parse_budget_text_vnd("30", group_size=2) is None
    # Per-person converts using real group_size
    assert parse_budget_text_vnd("3 triệu / người", group_size=2) == Decimal("6000000")
    assert parse_budget_text_vnd("3 triệu", group_size=2, budget_mode="per_person") == Decimal("6000000")
    # Group total stays exact
    assert parse_budget_text_vnd("6 triệu", group_size=2, budget_mode="total") == Decimal("6000000")
    assert parse_budget_text_vnd("6.000.000") == Decimal("6000000")
    assert parse_duration_days_text("2 ngày 1 đêm") == 2
    assert parse_duration_days_text("3N2Đ") == 3
    assert normalize_transit_mode("Máy bay") == "FLIGHT"
    assert normalize_transit_mode("Tàu hỏa") == "TRAIN"


def test_issue_2_vietnam_timezone_context_and_no_redundant_time_tool():
    now_ctx = get_vietnam_now_context()
    assert now_ctx["timezone"] == "Asia/Ho_Chi_Minh"
    assert now_ctx["utc_offset"] == "+07:00"
    assert "UTC+7" in now_ctx["human_vi"]
    # Frozen timestamp is injected into system instructions directly; no redundant get_current_time tool
    assert "get_current_time" not in {t.name for t in build_macro_toolkit()}


@pytest.mark.asyncio
async def test_issue_6_and_7_live_provider_failover_and_valid_included_type(monkeypatch):
    mem_cache = InMemoryCache()
    monkeypatch.setattr(cache_service, "_get_active_cache", lambda: mem_cache)

    # Issue 7: unmapped categories return None (stay in textQuery only)
    assert _map_to_google_included_type("RESTAURANT") == "restaurant"
    assert _map_to_google_included_type("food") == "restaurant"
    assert _map_to_google_included_type("quán ăn ngon ở Huế") is None
    assert _map_to_google_included_type("đặc sản") is None

    # Issue 6a: WeatherService 401 -> Open-Meteo failover
    req_owm = httpx.Request("GET", "https://api.openweathermap.org/data/2.5/forecast")
    resp_401 = httpx.Response(401, request=req_owm)
    mock_owm_resp = MagicMock()
    mock_owm_resp.raise_for_status.side_effect = httpx.HTTPStatusError(
        "401 Unauthorized", request=req_owm, response=resp_401
    )
    mock_om_resp = MagicMock()
    mock_om_resp.raise_for_status = MagicMock()
    mock_om_resp.json.return_value = {
        "timezone": "Asia/Ho_Chi_Minh",
        "current": {"temperature_2m": 25.0, "weather_code": 0, "precipitation": 0.0},
        "daily": {
            "time": ["2026-12-25"],
            "weather_code": [0],
            "temperature_2m_min": [22.0],
            "temperature_2m_max": [28.0],
            "precipitation_sum": [0.0],
            "precipitation_probability_max": [10],
        },
    }
    mock_weather_client = AsyncMock()
    mock_weather_client.get = AsyncMock(side_effect=[mock_owm_resp, mock_om_resp])
    ws = WeatherService(api_key="invalid-real-looking-key", breaker=create_weather_breaker())
    with patch("app.services.weather_service.get_http_client", return_value=mock_weather_client):
        w_res = await ws.get_weather(15.88, 108.34, days=1)
    assert w_res.provider == "open_meteo"
    assert w_res.current.temperature_c == 25.0

    # Issue 6b: CurrencyService 403 -> open.er-api.com failover
    req_er = httpx.Request("GET", "https://v6.exchangerate-api.com/v6/bad/latest/USD")
    resp_403 = httpx.Response(403, request=req_er)
    mock_er_resp = MagicMock()
    mock_er_resp.raise_for_status.side_effect = httpx.HTTPStatusError(
        "403 Forbidden", request=req_er, response=resp_403
    )
    mock_open_er_resp = MagicMock()
    mock_open_er_resp.raise_for_status = MagicMock()
    mock_open_er_resp.json.return_value = {
        "result": "success",
        "rates": {"USD": 1.0, "VND": 25400.0},
    }
    mock_curr_client = AsyncMock()
    mock_curr_client.get = AsyncMock(side_effect=[mock_er_resp, mock_open_er_resp])
    cs = CurrencyService(api_key="invalid-er-key", breaker=create_currency_breaker())
    with patch("app.services.currency_service.get_http_client", return_value=mock_curr_client):
        c_res = await cs.get_exchange_rates(base="USD", target="VND", amount=10)
    assert c_res.provider == "open_er_api"
    assert c_res.conversion is not None and c_res.conversion.converted_amount == 254000.0

    # Issue 6c: GooglePlacesService 400 -> keyless live GG_Place failover
    req_gp = httpx.Request("POST", "https://places.googleapis.com/v1/places:searchText")
    resp_400 = httpx.Response(400, request=req_gp)
    mock_gp_resp = MagicMock()
    mock_gp_resp.raise_for_status.side_effect = httpx.HTTPStatusError(
        "400 Bad Request", request=req_gp, response=resp_400
    )
    mock_gp_client = AsyncMock()
    mock_gp_client.post = AsyncMock(return_value=mock_gp_resp)
    fake_web_adapter = MagicMock()
    fake_web_adapter.search_places = AsyncMock(
        return_value=PlaceSearchResponse(
            results=[POIItem(place_id="ChIJ_live_1", name="Cơm Gà Bà Buội", lat=15.88, lng=108.33)],
            total=1,
            provider="gg_place_web",
        )
    )
    ps = GooglePlacesService(
        api_key="invalid-gp-key",
        breaker=create_places_breaker(),
        web_adapter=fake_web_adapter,
        use_web_fallback=True,
    )
    with patch("app.services.places_service.get_http_client", return_value=mock_gp_client):
        p_res = await ps.search_places(keyword="Cơm gà Hội An", category="quán ăn")
    assert p_res.provider == "gg_place_web"
    assert p_res.results[0].name == "Cơm Gà Bà Buội"


@pytest.mark.asyncio
async def test_issue_16_update_trip_facts_updates_state_and_clears_missing():
    tool_fn = build_update_trip_facts_tool()
    state = AgentState(event_id="evt_facts")
    res = await tool_fn(
        state,
        destination="Hội An",
        origin_city="Hà Nội",
        duration_days=2,
        total_budget_vnd=6000000,
        transit_mode="FLIGHT",
        is_transit_prebooked=False,
        group_size=2,
    )
    assert res["status"] == "updated"
    assert state.destination == "Hội An"
    assert state.origin_city == "Hà Nội"
    assert state.total_budget == Decimal("6000000")
    assert state.transit_info is not None
    assert state.transit_info.transit_mode == "FLIGHT"
    assert state.get_turn_value("confirmed_facts_updated") is True
    assert state.missing_fields == []


def test_issue_25_travel_feasibility_flags_hanoi_hoian_2d1n_train_bus_and_low_budget():
    feas_tool = build_check_travel_feasibility_tool()
    res = feas_tool.func(
        origin_city="Hà Nội",
        destination="Hội An",
        duration_days=2,
        total_budget_vnd=6000000,
        group_size=2,
        is_transit_prebooked=False,
    )
    assert res["known_route"] is True
    assert res["feasible_intercity_modes"] == ["FLIGHT"]
    assert res["mode_analysis"]["TRAIN"]["feasible"] is False
    assert res["mode_analysis"]["INTERCITY_BUS"]["feasible"] is False
    assert res["mode_analysis"]["MOTORBIKE_INTERCITY"]["feasible"] is False
    assert len(res["warnings"]) >= 2
    assert len(res["tradeoff_suggestions"]) >= 2


def test_issue_12_22_23_strict_trigger_and_no_qa_hijack():
    # Issue 12: Casual @TripMate mention goes to AGENT_QA (never GENERATE_PLAN)
    casual_tag = InputFilterService.evaluate(
        content="@TripMate yêu bạn",
        message_type=ChatMessageType.CHAT,
    )
    assert casual_tag.decision == FilterDecision.ALLOW_AGENT_QA
    assert casual_tag.task_type == "AGENT_QA"

    # Issue 12: Q&A question during awaiting_user_input goes to AGENT_QA, not ask_user hijack
    qa_during_wait = InputFilterService.evaluate(
        content="@TripMate Bạn có recommend gì cho thời gian đi trong điểm đến ko?",
        message_type=ChatMessageType.CHAT,
        awaiting_user_input=True,
    )
    assert qa_during_wait.decision == FilterDecision.ALLOW_AGENT_QA
    assert qa_during_wait.task_type == "AGENT_QA"

    # Issue 22: Casual member-to-member chat NEVER triggers AI even when awaiting_user_input=True
    member_chat = InputFilterService.evaluate(
        content="Chắc là chốt những thông tin chuẩn trong phiếu",
        message_type=ChatMessageType.CHAT,
        awaiting_user_input=True,
    )
    assert member_chat.decision == FilterDecision.PASS_CHAT_ONLY
    assert member_chat.should_enqueue_ai is False

    # Issue 23: Replying directly to an AI message triggers AI even without @TripMate
    reply_ai = InputFilterService.evaluate(
        content="Mình đi từ Hà Nội, 2 ngày 1 đêm nhé",
        message_type=ChatMessageType.CHAT,
        awaiting_user_input=True,
        replied_to_ai=True,
    )
    assert reply_ai.decision == FilterDecision.ALLOW_PLAN_TRIGGER
    assert reply_ai.task_type == "GENERATE_PLAN"


@pytest.mark.asyncio
async def test_issue_27_per_turn_step_cap_never_deadlocks_room_after_15_steps():
    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(
        return_value=LlmResponse(
            content=[Message(role="assistant", content="Đã ghi nhận thông tin mới của nhóm!")],
            usage_metadata={"input_tokens": 30, "output_tokens": 15},
        )
    )
    sm = TwoPhaseStateMachine(model=mock_model, max_steps=15)
    # Simulate room that already accumulated 25 lifetime steps across earlier turns
    state = AgentState(event_id="evt_long", destination="Hội An", step_count=25)
    result = await sm.run(state, user_input="Chốt thêm thông tin mới")

    assert result.status == "awaiting_macro_lock"
    assert result.output == "Đã ghi nhận thông tin mới của nhóm!"
    assert result.state.step_count == 26


@pytest.mark.asyncio
async def test_issue_24_and_27_and_28_worker_persists_text_reply_and_trace():
    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(
        side_effect=[
            LlmResponse(
                content=[
                    ToolCall(
                        tool_call_id="tc_budget",
                        name="calculate_budget_matrix",
                        arguments={
                            "total_budget_vnd": 8000000,
                            "scope": "VACATION",
                            "duration_days": 2,
                            "group_size": 4,
                            "transit_mode": "FLIGHT",
                            "is_transit_prebooked": False,
                        },
                    )
                ],
                usage_metadata={"input_tokens": 20, "output_tokens": 10},
            ),
            LlmResponse(
                content=[Message(role="assistant", content="Bây giờ là giờ Việt Nam (UTC+7).")],
                usage_metadata={"input_tokens": 40, "output_tokens": 20},
            ),
        ]
    )

    persisted_replies: list[tuple[str, dict]] = []

    class _FakePersistence:
        async def persist_agent_chat_reply(self, db, event_id, content, *, message_type=None, metadata=None):
            persisted_replies.append((content, dict(metadata or {})))
            return ChatMessage(
                id="msg_persisted_1",
                event_id=event_id,
                role=ChatRole.AI,
                message_type=message_type or ChatMessageType.AGENT_QA,
                content=content,
                metadata_=metadata,
                created_at=datetime.now(timezone.utc),
            )

        async def sync_confirmed_facts_to_room(self, db, event_id, state):
            return False

    class _FakeSessionCtx:
        async def __aenter__(self):
            return MagicMock()

        async def __aexit__(self, *args):
            return False

    dal = _MemDAL()
    sm = TwoPhaseStateMachine(model=mock_model, macro_tools=[build_calculate_budget_matrix_tool()])
    runtime = AgentWorkerRuntime(
        model=mock_model,
        checkpoint_dal=dal,
        state_machine=sm,
        plan_persistence=_FakePersistence(),  # type: ignore[arg-type]
        session_factory=lambda: _FakeSessionCtx(),
    )

    res = await runtime.execute_task(
        event_id="evt_persist",
        task_type="GENERATE_PLAN",
        payload={"content": "Bây giờ là mấy giờ?"},
    )

    # Text-only reply emits chat:message, persists to DB, and populates agentTrace (Issues 24 & 28)
    assert res["event_type"] == "chat:message"
    assert res["chat_message_id"] == "msg_persisted_1"
    assert "UTC+7" in res["answer"]
    assert any("calculate_budget_matrix -> ok" in entry for entry in res["agentTrace"])
    assert len(persisted_replies) == 1
    assert any("calculate_budget_matrix -> ok" in entry for entry in persisted_replies[0][1]["agentTrace"])


@pytest.mark.asyncio
async def test_issue_15_sse_stream_reads_latest_checkpoint_state():
    ckpt_state = AgentState(
        event_id="evt_sse_ckpt",
        destination="Hội An",
        origin_city="Hà Nội",
        total_budget=Decimal("6000000"),
        pending_questions=["Nhóm đã đặt vé máy bay chưa?"],
        missing_fields=["transit_mode"],
    )
    captured_requests: list[LlmRequest] = []

    async def fake_generate(req: LlmRequest) -> LlmResponse:
        captured_requests.append(req)
        return LlmResponse(
            content=[Message(role="assistant", content="Mình đã ghi nhận điểm đến Hội An từ phiên trước.")],
        )

    mock_model = MagicMock(spec=LLMModelAbstraction)
    mock_model.providers = [MagicMock()]
    mock_model.generate = fake_generate
    mock_model.aclose = AsyncMock()

    app.dependency_overrides[get_llm_model] = lambda: mock_model
    try:
        with (
            patch("app.api.v1.ai._load_room_snapshot_best_effort", AsyncMock(return_value=None)),
            patch("app.api.v1.ai._load_latest_checkpoint_best_effort", AsyncMock(return_value=ckpt_state)),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.get(
                    "/api/v1/ai/chat/stream",
                    params={"prompt": "Tóm tắt trạng thái hiện tại", "event_id": "evt_sse_ckpt"},
                )
        assert resp.status_code == 200
        assert "Hội An" in resp.text
        assert "agentTrace" in resp.text
        joined_instructions = "\n".join(captured_requests[0].instructions)
        assert "Hội An" in joined_instructions
        assert "Asia/Ho_Chi_Minh" in joined_instructions
    finally:
        app.dependency_overrides.pop(get_llm_model, None)
