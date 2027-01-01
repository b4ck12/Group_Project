"""Regression tests for Round 16 (Issue 82): Unified Agent-Driven Chat Routing & Legacy Stage 3 Regex Cleanup."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from typing import Any, List
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.ai_agents.grounding.map_verifier import PlaceVerificationResult, VerificationStatus
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmRequest,
    LlmResponse,
    Message,
    ToolCall,
)
from app.ai_agents.state import AgentPhase, AgentState, DailyThemeDTO, PlaceStopDTO
from app.ai_agents.tools import FunctionTool
from app.models.base import Base
from app.models.enums import (
    ChatMessageType,
    PlanStatus,
    StopCategory,
    StopStatus,
    TimeSlot,
)
from app.models.event import Event
from app.models.plan import Plan
from app.models.room_state import RoomLiveState
from app.models.stop import PlanStop
from app.services.filter_service import (
    EventFilterContext,
    FilterDecision,
    InputFilterService,
)
from app.worker import AgentWorkerRuntime

_VN_TZ = timezone(timedelta(hours=7))


async def _create_sqlite_session_factory():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        execution_options={"schema_translate_map": {"core": None, "checkpoints": None}},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


# ---------------------------------------------------------------------------
# 1. InputFilterService: Unified AGENT_QA routing across Stages 3 & 4 (no regex hijacking)
# ---------------------------------------------------------------------------


def test_issue_82_stage3_chat_mentions_route_uniformly_to_agent_qa():
    """Bare @TripMate, weather questions, casual brainstorming, next-stop requests, and replies all route to AGENT_QA."""
    ctx_stage3 = EventFilterContext(
        destination="Tam Đảo",
        macro_locked=True,
        final_locked=False,
    )
    assert not hasattr(ctx_stage3, "open_stops_count")

    for prompt in (
        "@TripMate",
        "@TripMate vậy thời tiết buổi trưa như nào",
        "@TripMate kể vài điểm đi chơi chiều",
        "@TripMate gợi ý vài homestay tham khảo trước chứ chưa chốt",
        "@TripMate tìm điểm tiếp theo",
        "@TripMate lên lịch trình buổi chiều giúp mình",
        "@TripMate thử lại giúp mình nhé",
    ):
        res = InputFilterService.evaluate(
            content=prompt,
            message_type=ChatMessageType.CHAT,
            event_context=ctx_stage3,
        )
        assert res.decision == FilterDecision.ALLOW_AGENT_QA, prompt
        assert res.should_enqueue_ai is True, prompt
        assert res.task_type == "AGENT_QA", (prompt, res.task_type, res.filter_reason)

    # Even if awaiting_user_input=True from an earlier turn, Stage 3 chat mentions/replies stay AGENT_QA
    res_awaiting = InputFilterService.evaluate(
        content="@TripMate kể vài điểm đi chơi chiều",
        message_type=ChatMessageType.CHAT,
        event_context=ctx_stage3,
        awaiting_user_input=True,
    )
    assert res_awaiting.decision == FilterDecision.ALLOW_AGENT_QA
    assert res_awaiting.task_type == "AGENT_QA"

    res_reply_ai = InputFilterService.evaluate(
        content="vậy buổi trưa trời có mưa không",
        message_type=ChatMessageType.CHAT,
        event_context=ctx_stage3,
        awaiting_user_input=True,
        replied_to_ai=True,
    )
    assert res_reply_ai.decision == FilterDecision.ALLOW_AGENT_QA
    assert res_reply_ai.task_type == "AGENT_QA"

    # Stage 4 (final_locked=True) addressed chat also routes uniformly to AGENT_QA
    ctx_stage4 = EventFilterContext(
        destination="Tam Đảo",
        macro_locked=True,
        final_locked=True,
    )
    res_stage4 = InputFilterService.evaluate(
        content="@TripMate lên lịch trình mới đi",
        message_type=ChatMessageType.CHAT,
        event_context=ctx_stage4,
    )
    assert res_stage4.decision == FilterDecision.ALLOW_AGENT_QA
    assert res_stage4.task_type == "AGENT_QA"

    # Casual member-to-member chat still NEVER triggers AI
    casual = InputFilterService.evaluate(
        content="Vậy thời tiết buổi trưa như nào",
        message_type=ChatMessageType.CHAT,
        event_context=ctx_stage3,
    )
    assert casual.decision == FilterDecision.PASS_CHAT_ONLY
    assert casual.should_enqueue_ai is False


# ---------------------------------------------------------------------------
# 2. Stage 3 AGENT_QA injects next_slot_target when open_stops_count == 0
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_82_stage3_agent_qa_injects_next_slot_target_when_zero_open_stops():
    """Stage 3 AGENT_QA injects open_stops_count=0 & next_slot_target when all stops are confirmed, and omits next_slot_target when an open stop exists."""
    captured_requests: List[LlmRequest] = []

    class _CaptureModel(LLMModelAbstraction):
        def __init__(self) -> None:
            pass

        async def generate(self, request: LlmRequest) -> LlmResponse:
            captured_requests.append(request)
            return LlmResponse(
                content=[Message(role="assistant", content="Đã rõ câu hỏi của bạn!")],
                provider="deepseek",
                model="deepseek-chat",
                usage_metadata={"input_tokens": 100, "output_tokens": 20},
            )

    confirmed_breakfast = PlaceStopDTO(
        day_number=1,
        stop_date=date(2026, 12, 28),
        time_slot=TimeSlot.MORNING,
        order_index=2,
        start_time=datetime(2026, 12, 28, 8, 20, tzinfo=_VN_TZ),
        end_time=datetime(2026, 12, 28, 9, 30, tzinfo=_VN_TZ),
        duration_minutes=70,
        slot_title="Ăn sáng đặc sản",
        place_name="Phở Gà Lâm Quán",
        place_ref_id="ChIJPhoGaLamQuan",
        address="Thị trấn Tam Đảo, Vĩnh Phúc",
        category=StopCategory.RESTAURANT,
        lat=21.4565,
        lng=105.6432,
        estimated_cost=Decimal("100000"),
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
    )

    state_zero_open = AgentState(
        event_id="evt-r16-zero",
        destination="Tam Đảo",
        start_date=date(2026, 12, 28),
        end_date=date(2026, 12, 29),
        group_size=1,
        total_budget=Decimal("4000000"),
        macro_locked=True,
        final_locked=False,
        phase=AgentPhase.MICRO_CURATION,
        daily_themes=[
            DailyThemeDTO(day=1, theme="Lên núi thong thả", main_mission="Ăn sáng, check-in, ngắm mây"),
            DailyThemeDTO(day=2, theme="Săn mây & về", main_mission="Cafe sáng, mua đặc sản"),
        ],
        plan_stops=[confirmed_breakfast],
    )

    runtime = AgentWorkerRuntime(model=_CaptureModel(), checkpoint_dal=AsyncMock())
    runtime.checkpoint_dal.load_latest_checkpoint = AsyncMock(return_value=None)
    runtime.checkpoint_dal.load_latest_state = AsyncMock(return_value=None)
    runtime._hydrate_state_from_db = AsyncMock(return_value=state_zero_open)
    runtime._persist_with_session = AsyncMock(return_value=None)
    runtime._record_metrics = AsyncMock()

    await runtime.execute_task(
        event_id="evt-r16-zero",
        task_type="AGENT_QA",
        payload={"content": "@TripMate"},
    )

    assert len(captured_requests) == 1
    ctx_instr = next(
        i for i in captured_requests[0].instructions if i.startswith("Real Room Context:\n")
    )
    ctx_data = json.loads(ctx_instr.split("Real Room Context:\n", 1)[1])
    assert ctx_data["qa_stage"] == "stage3_detailed"
    assert ctx_data["open_stops_count"] == 0
    assert ctx_data["schedule_context"]["total_days"] == 2
    assert ctx_data["schedule_context"]["remaining_budget_vnd"] == "3900000"
    assert ctx_data["schedule_context"]["days"][0]["date"] == "2026-12-28"
    assert ctx_data["schedule_context"]["days"][0]["theme"] == "Lên núi thong thả"
    assert ctx_data["schedule_context"]["days"][0]["stops"][0]["place"] == "Phở Gà Lâm Quán"
    assert ctx_data["schedule_context"]["days"][0]["stops"][0]["time"] == "08:20–09:30"
    assert len(ctx_data["schedule_context"]["days"]) == 2
    assert "daily_themes" not in ctx_data
    assert "prep_state" not in ctx_data
    assert "group_readiness" not in ctx_data

    # When an open voting stop exists (open_stops_count == 1), next_slot_target is omitted
    open_cafe = confirmed_breakfast.model_copy(
        update={
            "order_index": 3,
            "place_name": "Quán Gió Tam Đảo",
            "place_ref_id": "ChIJQuanGio",
            "stop_status": StopStatus.VOTING_OPEN,
        }
    )
    state_one_open = state_zero_open.model_copy(update={"plan_stops": [confirmed_breakfast, open_cafe]})
    runtime._hydrate_state_from_db = AsyncMock(return_value=state_one_open)
    captured_requests.clear()

    await runtime.execute_task(
        event_id="evt-r16-zero",
        task_type="AGENT_QA",
        payload={"content": "@TripMate"},
    )
    ctx_instr_2 = next(
        i for i in captured_requests[0].instructions if i.startswith("Real Room Context:\n")
    )
    ctx_data_2 = json.loads(ctx_instr_2.split("Real Room Context:\n", 1)[1])
    assert ctx_data_2["open_stops_count"] == 1
    assert "schedule_context" not in ctx_data_2


# ---------------------------------------------------------------------------
# 3. Stage 3 AGENT_QA answers weather on bare @TripMate without mutating plan_stops,
#    AND can still insert a grounded VOTING_OPEN stop when explicitly requested
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_82_stage3_bare_mention_answers_weather_without_mutating_stops_and_supports_explicit_insert():
    """Bare @TripMate after a weather question calls get_weather with 0 stop mutations; explicit insert persists VOTING_OPEN stop."""
    engine, session_factory = await _create_sqlite_session_factory()
    try:
        ev_id = "evt-r16-e2e"
        plan_id = "plan-r16-e2e"
        async with session_factory() as db:
            db.add(
                Event(
                    id=ev_id,
                    name="Tam Đảo R16",
                    destination="Tam Đảo",
                    start_date=datetime(2026, 12, 28, tzinfo=timezone.utc),
                    end_date=datetime(2026, 12, 29, tzinfo=timezone.utc),
                    total_budget=Decimal("4000000"),
                    macro_locked=True,
                    final_locked=False,
                )
            )
            db.add(
                RoomLiveState(
                    event_id=ev_id,
                    invite_code="R16E2E",
                    plan_stage="detailed",
                )
            )
            db.add(
                Plan(
                    id=plan_id,
                    event_id=ev_id,
                    version_number=1,
                    status=PlanStatus.INITIAL,
                    is_active=True,
                    is_ai_generated=True,
                    title="Tam Đảo Chill",
                    total_budget=Decimal("4000000"),
                )
            )
            db.add(
                PlanStop(
                    id="stop-r16-1",
                    plan_id=plan_id,
                    day_number=1,
                    stop_date=date(2026, 12, 28),
                    order_index=1,
                    time_slot=TimeSlot.MORNING,
                    start_time=datetime(2026, 12, 28, 1, 20, tzinfo=timezone.utc),  # 08:20 VN
                    end_time=datetime(2026, 12, 28, 2, 30, tzinfo=timezone.utc),  # 09:30 VN
                    duration_minutes=70,
                    place_name="Phở Gà Lâm Quán",
                    place_ref_id="ChIJPhoGaLamQuan",
                    address="Thị trấn Tam Đảo",
                    category=StopCategory.RESTAURANT,
                    lat=21.4565,
                    lng=105.6432,
                    estimated_cost=Decimal("100000"),
                    stop_status=StopStatus.SELECTED_AFTER_VOTE,
                )
            )
            await db.commit()

        # Part A: Bare @TripMate after user forgot to tag on weather question -> calls get_weather, 0 plan_stops added
        weather_calls: List[str] = []

        async def _fake_get_weather(state: AgentState, city: str, days: int = 2) -> str:
            weather_calls.append(city)
            return json.dumps({"city": city, "summary": "18°C, nhiều mây, khô ráo buổi trưa"})

        weather_tool = FunctionTool(
            name="get_weather",
            func=_fake_get_weather,
            description="Get weather",
        )

        class _WeatherScriptedModel(LLMModelAbstraction):
            def __init__(self) -> None:
                self.calls = 0

            async def generate(self, request: LlmRequest) -> LlmResponse:
                self.calls += 1
                if self.calls == 1:
                    # Assert recent_chat carried the untagged weather question
                    joined_msgs = "\n".join(
                        m.content for m in request.contents if isinstance(m, Message) and m.content
                    )
                    assert "Vậy thời tiết buổi trưa như nào" in joined_msgs
                    return LlmResponse(
                        content=[
                            ToolCall(
                                tool_call_id="call_w1",
                                name="get_weather",
                                arguments={"city": "Tam Đảo", "days": 2},
                            )
                        ],
                        provider="deepseek",
                        model="deepseek-chat",
                    )
                return LlmResponse(
                    content=[
                        Message(
                            role="assistant",
                            content="Trưa mai ở Tam Đảo khoảng 18°C, nhiều mây và khô ráo, rất hợp đi chơi ngoài trời nhé!",
                        )
                    ],
                    provider="deepseek",
                    model="deepseek-chat",
                )

        runtime_a = AgentWorkerRuntime(
            model=_WeatherScriptedModel(),
            checkpoint_dal=AsyncMock(),
            session_factory=session_factory,
        )
        runtime_a.checkpoint_dal.load_latest_checkpoint = AsyncMock(return_value=None)
        runtime_a.checkpoint_dal.load_latest_state = AsyncMock(return_value=None)
        runtime_a._record_metrics = AsyncMock()
        runtime_a.qa_tools = [
            weather_tool if t.name == "get_weather" else t for t in runtime_a.qa_tools
        ]

        # Seed untagged recent_chat via hydrated state
        base_hydrated = await runtime_a._hydrate_state_from_db(
            ev_id, AgentState(event_id=ev_id)
        )
        base_hydrated = base_hydrated.model_copy(
            update={
                "user_desires": {
                    **(base_hydrated.user_desires or {}),
                    "recent_chat": [
                        {"role": "USER", "author": "Dương", "content": "Vậy thời tiết buổi trưa như nào"},
                        {"role": "USER", "author": "Dương", "content": "ơ quên chưa gọi agent"},
                    ],
                }
            }
        )
        runtime_a._hydrate_state_from_db = AsyncMock(return_value=base_hydrated)

        with patch("app.worker.publish_room_event", new_callable=AsyncMock) as mock_pub_a:
            res_a = await runtime_a.execute_task(
                event_id=ev_id,
                task_type="AGENT_QA",
                payload={"content": "@TripMate"},
            )

        assert res_a["status"] == "completed"
        assert weather_calls == ["Tam Đảo"]
        assert "18°C" in res_a["answer"]
        mock_pub_a.assert_not_awaited()

        async with session_factory() as db:
            stops_after_a = list((await db.execute(select(PlanStop))).scalars().all())
        assert len(stops_after_a) == 1

        # Part B: Explicit request to add the next lunch stop -> insert_plan_stop creates grounded VOTING_OPEN stop
        class _InsertScriptedModel(LLMModelAbstraction):
            def __init__(self) -> None:
                self.calls = 0

            async def generate(self, request: LlmRequest) -> LlmResponse:
                self.calls += 1
                if self.calls == 1:
                    return LlmResponse(
                        content=[
                            ToolCall(
                                tool_call_id="call_ins1",
                                name="insert_plan_stop",
                                arguments={
                                    "day_number": 1,
                                    "stop_date": "2026-12-28",
                                    "time_slot": "AFTERNOON",
                                    "start_time": "2026-12-28T11:45:00+07:00",
                                    "end_time": "2026-12-28T13:00:00+07:00",
                                    "slot_title": "Ăn trưa đặc sản",
                                    "place_name": "Nhà Hàng Không Gian Quán",
                                    "place_ref_id": "ChIJKhongGianQuanTamDao",
                                    "category": "RESTAURANT",
                                    "address": "Khu 1, Thị trấn Tam Đảo",
                                    "lat": 21.4570,
                                    "lng": 105.6438,
                                    "estimated_cost": 250000,
                                    "candidate_options": [
                                        {
                                            "place_name": "Nhà Hàng Hải Đăng Tam Đảo",
                                            "place_ref_id": "ChIJHaiDangTamDao",
                                            "category": "RESTAURANT",
                                            "address": "Thị trấn Tam Đảo",
                                            "lat": 21.4568,
                                            "lng": 105.6435,
                                            "estimated_cost": 260000,
                                        }
                                    ],
                                },
                            )
                        ],
                        provider="deepseek",
                        model="deepseek-chat",
                    )
                return LlmResponse(
                    content=[
                        Message(
                            role="assistant",
                            content="Mình đã thêm điểm ăn trưa lúc 11:45–13:00 kèm 2 lựa chọn để bạn chọn nhé!",
                        )
                    ],
                    provider="deepseek",
                    model="deepseek-chat",
                )

        runtime_b = AgentWorkerRuntime(
            model=_InsertScriptedModel(),
            checkpoint_dal=AsyncMock(),
            session_factory=session_factory,
        )
        runtime_b.checkpoint_dal.load_latest_checkpoint = AsyncMock(return_value=None)
        runtime_b.checkpoint_dal.load_latest_state = AsyncMock(return_value=None)
        runtime_b._record_metrics = AsyncMock()

        async def _fake_verify_stop(
            stop: PlaceStopDTO, destination: Any = None
        ) -> PlaceVerificationResult:
            return PlaceVerificationResult(
                status=VerificationStatus.VERIFIED,
                is_verified=True,
                verified_place_id=stop.place_ref_id,
                verified_name=stop.place_name,
                verified_lat=stop.lat,
                verified_lng=stop.lng,
                verified_address=stop.address,
            )

        with (
            patch(
                "app.ai_agents.grounding.map_verifier.MapVerifierService.verify_stop",
                new=AsyncMock(side_effect=_fake_verify_stop),
            ),
            patch("app.worker.publish_room_event", new_callable=AsyncMock) as mock_pub_b,
        ):
            res_b = await runtime_b.execute_task(
                event_id=ev_id,
                task_type="AGENT_QA",
                payload={"content": "@TripMate lên điểm ăn trưa tiếp theo giúp mình"},
            )

        assert res_b["status"] == "completed"
        assert any("insert_plan_stop -> ok" in step for step in res_b["agentTrace"])

        async with session_factory() as db:
            stops_after_b = list(
                (await db.execute(select(PlanStop).order_by(PlanStop.order_index.asc())))
                .scalars()
                .all()
            )
        assert len(stops_after_b) == 2
        assert stops_after_b[1].place_name == "Nhà Hàng Không Gian Quán"
        assert stops_after_b[1].stop_status == StopStatus.VOTING_OPEN
        assert stops_after_b[1].metadata_.get("slot_title") == "Ăn trưa đặc sản"
        assert len(stops_after_b[1].candidate_options or []) >= 2

        broadcast_actions = [
            call.kwargs.get("payload", {}).get("action")
            for call in mock_pub_b.await_args_list
            if call.kwargs.get("event_type") == "plan:updated"
        ]
        assert "stop_inserted" in broadcast_actions
    finally:
        await engine.dispose()
