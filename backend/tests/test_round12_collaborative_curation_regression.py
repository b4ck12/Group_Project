"""Regression tests for Round 12 Collaborative Pause-to-Discuss Curation, Initial Intercity Departure Milestone, & Realtime Honesty Boundaries (Issues 73, 74, 75)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import logging
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.ai_agents.dal import AgentCheckpointDAL
from app.ai_agents.grounding.geo_clustering import GeoClusteringService
from app.ai_agents.grounding.map_verifier import (
    PlaceVerificationResult,
    VerificationStatus,
)
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmRequest,
    LlmResponse,
    Message,
    ToolCall,
)
from app.ai_agents.persistence import AgentPlanPersistenceService
from app.ai_agents.state import (
    AgentPhase,
    AgentState,
    DailyThemeDTO,
    PlaceStopDTO,
    TransitInfoDTO,
)
from app.ai_agents.state_machine import (
    DEFAULT_MACRO_INSTRUCTIONS,
    DEFAULT_NEXT_STOP_INSTRUCTIONS,
    REALTIME_CAPABILITY_BOUNDARIES,
)
from app.ai_agents.toolkits import (
    _validate_stop_local_time_guards,
    build_commit_next_stop_tool,
    build_update_open_stop_tool,
)
from app.api.v1.ai import DEFAULT_STREAM_INSTRUCTIONS
from app.api.v1.dependencies import require_host
from app.api.v1.votes import build_post_lock_discussion_nudge
from app.core.database import Base, get_db
from app.main import app
from app.models.chat_message import ChatMessage
from app.models.enums import (
    ChatMessageType,
    ChatRole,
    EventRole,
    EventScope,
    PlanStatus,
    StopCategory,
    StopStatus,
    TimeSlot,
    TransportMode,
)
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.room_state import RoomLiveState
from app.models.stop import PlanStop
from app.schemas.place import RouteComputeResponse, TransitEstimate
from app.services.filter_service import (
    EventFilterContext,
    FilterDecision,
    InputFilterService,
)
from app.services.metrics_logger import LatencyTracker
from app.services.routing_and_reviews_service import GeoMasterService
from app.worker import AgentWorkerRuntime, BASE_QA_INSTRUCTIONS

_VN_TZ = timezone(timedelta(hours=7))


def _make_verified(stop_like) -> PlaceVerificationResult:
    return PlaceVerificationResult(
        status=VerificationStatus.VERIFIED,
        is_verified=True,
        verified_place_id=stop_like.place_ref_id,
        verified_name=stop_like.place_name,
        verified_address=stop_like.address,
        verified_lat=stop_like.lat,
        verified_lng=stop_like.lng,
        sources=["google_places"],
    )


# ---------------------------------------------------------------------------
# Issue 73 — Pause-to-Discuss After Stop Lock, Natural Nudge, recent_chat, Smart Routing
# ---------------------------------------------------------------------------


def test_issue_73_post_lock_nudge_adapts_by_time_and_remaining_days():
    """build_post_lock_discussion_nudge adapts cleanly across morning, midday, evening+next-day, and final evening."""
    roadmap = [
        {"day": 1, "theme": "Lên núi & thả lỏng"},
        {"day": 2, "theme": "Săn mây sớm & về muộn"},
    ]

    morning_stop = PlanStop(
        id="s1",
        plan_id="p1",
        day_number=1,
        order_index=2,
        time_slot=TimeSlot.MORNING,
        place_name="Nắng Homestay Tam Đảo",
        start_time=datetime(2027, 1, 2, 9, 0, tzinfo=_VN_TZ),
        end_time=datetime(2027, 1, 2, 10, 30, tzinfo=_VN_TZ),
    )
    msg_morning = build_post_lock_discussion_nudge(morning_stop, macro_roadmap=roadmap)
    assert "Nắng Homestay Tam Đảo" in msg_morning
    assert "09:00–10:30" in msg_morning
    assert "@TripMate" in msg_morning
    assert "Tìm điểm tiếp theo" in msg_morning

    evening_d1 = PlanStop(
        id="s2",
        plan_id="p1",
        day_number=1,
        order_index=4,
        time_slot=TimeSlot.EVENING,
        place_name="Nhà Hàng Phố Mây",
        start_time=datetime(2027, 1, 2, 18, 30, tzinfo=_VN_TZ),
        end_time=datetime(2027, 1, 2, 20, 0, tzinfo=_VN_TZ),
    )
    msg_d1_eve = build_post_lock_discussion_nudge(evening_d1, macro_roadmap=roadmap)
    assert "Ngày 2" in msg_d1_eve
    assert "Săn mây sớm & về muộn" in msg_d1_eve

    evening_final = PlanStop(
        id="s3",
        plan_id="p1",
        day_number=2,
        order_index=3,
        time_slot=TimeSlot.EVENING,
        place_name="Quán Gió Tam Đảo",
        start_time=datetime(2027, 1, 3, 18, 0, tzinfo=_VN_TZ),
        end_time=datetime(2027, 1, 3, 19, 30, tzinfo=_VN_TZ),
    )
    msg_final = build_post_lock_discussion_nudge(evening_final, macro_roadmap=roadmap)
    assert "Khóa lịch" in msg_final
    assert "@TripMate" in msg_final


@pytest.mark.asyncio
async def test_issue_73_lock_stop_persists_ai_nudge_and_does_not_auto_enqueue():
    """Locking the tail stop persists an AI reminder in core.chat_messages, broadcasts it, and never enqueues CURATE_NEXT_STOP."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        execution_options={"schema_translate_map": {"core": None, "checkpoints": None}},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ev_id = str(uuid.uuid4())
    plan_id = str(uuid.uuid4())
    stop_id = str(uuid.uuid4())
    host = EventMember(id="m-r12", event_id=ev_id, user_id="u-host", role=EventRole.HOST)

    async with session_factory() as db:
        db.add(Event(id=ev_id, name="Tam Đảo", destination="Tam Đảo", macro_locked=True, final_locked=False))
        db.add(
            Plan(
                id=plan_id,
                event_id=ev_id,
                version_number=1,
                title="Tam Đảo v1",
                status=PlanStatus.VOTING,
                is_active=True,
                macro_roadmap=[{"day": 1, "theme": "Lên núi & thả lỏng"}],
            )
        )
        db.add(
            PlanStop(
                id=stop_id,
                plan_id=plan_id,
                day_number=1,
                order_index=1,
                time_slot=TimeSlot.MORNING,
                start_time=datetime(2027, 1, 2, 9, 0, tzinfo=_VN_TZ),
                end_time=datetime(2027, 1, 2, 10, 30, tzinfo=_VN_TZ),
                place_name="Nhà Thờ Đá Tam Đảo",
                place_ref_id="ChIJNhaThoDaTamDao01",
                category=StopCategory.ATTRACTION,
                stop_status=StopStatus.VOTING_OPEN,
                candidate_options=[
                    {
                        "candidate_id": "cand-1",
                        "place_name": "Nhà Thờ Đá Tam Đảo",
                        "place_ref_id": "ChIJNhaThoDaTamDao01",
                        "lat": 21.4567,
                        "lng": 105.6458,
                    }
                ],
            )
        )
        await db.commit()

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_host] = lambda: host
    try:
        with patch(
            "app.services.room_socket_manager.room_socket_manager.broadcast_event",
            AsyncMock(),
        ) as mock_ws:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.post(
                    f"/api/v1/events/{ev_id}/plans/{plan_id}/stops/{stop_id}/lock",
                    json={"candidate_id": "cand-1"},
                )
            assert resp.status_code == 200, resp.text

            ws_events = [c.kwargs for c in mock_ws.await_args_list]
            assert any(
                e.get("event_type") == "chat:message"
                and e.get("user_id") == "ai_agent"
                and "Nhà Thờ Đá Tam Đảo" in (e.get("payload", {}).get("text") or "")
                for e in ws_events
            )
            assert not any(
                e.get("payload", {}).get("action") == "curating_next_stop"
                for e in ws_events
            )

        async with session_factory() as db:
            msgs = (
                await db.execute(select(ChatMessage).where(ChatMessage.event_id == ev_id))
            ).scalars().all()
            assert len(msgs) == 1
            assert msgs[0].role == ChatRole.AI
            assert "Nhà Thờ Đá Tam Đảo" in msgs[0].content
            assert "@TripMate" in msgs[0].content
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_73_curate_next_stop_injects_speaker_attributed_recent_chat():
    """_execute_curate_next_stop injects speaker-attributed recent_chat into curate_context."""
    captured_requests: list[LlmRequest] = []

    class _CaptureModel(LLMModelAbstraction):
        def __init__(self):
            pass

        async def generate(self, request: LlmRequest) -> LlmResponse:
            captured_requests.append(request)
            return LlmResponse(
                content=[Message(role="assistant", content="Đã đọc thảo luận của nhóm.")],
                provider="mock",
                model="mock-v1",
            )

    dal = MagicMock(spec=AgentCheckpointDAL)
    init_state = AgentState(
        event_id="ev-r12-chat",
        destination="Tam Đảo",
        phase=AgentPhase.MICRO_CURATION,
        macro_locked=True,
        daily_themes=[DailyThemeDTO(day=1, theme="Lên núi")],
        user_desires={
            "recent_chat": [
                {"role": "AI", "author": "@TripMate", "content": "Đã chốt Điểm #1!"},
                {"role": "USER", "author": "Minh", "content": "Chiều nay đi cafe ngắm mây lúc 2h đi"},
                {"role": "USER", "author": "Lan", "content": "Ok chốt cafe view núi nhé"},
            ]
        },
    )
    dal.recover_or_initialize_state = AsyncMock(return_value=(init_state, True))
    rec = MagicMock()
    rec.version = 2
    dal.save_checkpoint = AsyncMock(return_value=rec)

    runtime = AgentWorkerRuntime(model=_CaptureModel(), checkpoint_dal=dal)
    with patch("app.worker.publish_room_event", AsyncMock()):
        await runtime.execute_task(
            event_id="ev-r12-chat",
            task_type="CURATE_NEXT_STOP",
            payload={"event_id": "ev-r12-chat", "plan_id": "p-1"},
        )

    assert captured_requests
    joined = "\n".join(captured_requests[0].instructions)
    marker = "CURRENT PROGRESSIVE CURATION STATE (authoritative DB truth):\n"
    assert marker in joined
    ctx = json.loads(joined.split(marker, 1)[1].splitlines()[0])
    assert ctx["recent_chat"] == [
        "[@TripMate]: Đã chốt Điểm #1!",
        "[Minh]: Chiều nay đi cafe ngắm mây lúc 2h đi",
        "[Lan]: Ok chốt cafe view núi nhé",
    ]


def test_issue_73_stage3_routing_with_zero_open_stops_vs_qa_and_edits():
    """Stage 3 bare @TripMate and continuation phrases route to CURATE_NEXT_STOP when open_stops == 0, while Q&A/edit stay in AGENT_QA."""
    ctx_zero_open = EventFilterContext(
        destination="Tam Đảo",
        macro_locked=True,
        final_locked=False,
        open_stops_count=0,
    )

    for prompt in (
        "@TripMate",
        "@TripMate lên đi",
        "@TripMate tìm tiếp giúp nhóm nhé",
        "@TripMate sang ngày 2",
        "@TripMate triển nhé",
        "@TripMate tụi mình chốt đi cafe ngắm mây lúc 2h",
    ):
        res = InputFilterService.evaluate(
            content=prompt,
            message_type=ChatMessageType.CHAT,
            event_context=ctx_zero_open,
        )
        assert res.should_enqueue_ai is True, prompt
        assert res.task_type == "CURATE_NEXT_STOP", (prompt, res.task_type, res.filter_reason)

    # Explicit Q&A / edit / reschedule / reopen commands MUST stay in AGENT_QA
    for qa_prompt in (
        "@TripMate thời tiết Tam Đảo ngày mai thế nào?",
        "@TripMate đổi giờ điểm #1 sang 9h giúp mình",
        "@TripMate mở lại điểm #1 để chọn quán khác",
        "@TripMate tổng chi phí hiện tại bao nhiêu",
        "@TripMate đi xe máy từ đây sang Quán Gió mất bao lâu?",
    ):
        res = InputFilterService.evaluate(
            content=qa_prompt,
            message_type=ChatMessageType.CHAT,
            event_context=ctx_zero_open,
        )
        assert res.should_enqueue_ai is True, qa_prompt
        assert res.task_type == "AGENT_QA", (qa_prompt, res.task_type, res.filter_reason)

    # Casual member-to-member chat without mention NEVER triggers AI
    casual = InputFilterService.evaluate(
        content="ê ăn trưa xong đi cafe ngắm mây lúc 2h nhé",
        message_type=ChatMessageType.CHAT,
        event_context=ctx_zero_open,
    )
    assert casual.should_enqueue_ai is False
    assert casual.decision == FilterDecision.PASS_CHAT_ONLY

    # When an open voting stop already exists (open_stops_count == 1), bare @TripMate stays AGENT_QA
    ctx_one_open = EventFilterContext(
        destination="Tam Đảo",
        macro_locked=True,
        final_locked=False,
        open_stops_count=1,
    )
    res_open = InputFilterService.evaluate(
        content="@TripMate",
        message_type=ChatMessageType.CHAT,
        event_context=ctx_one_open,
    )
    assert res_open.task_type == "AGENT_QA"


# ---------------------------------------------------------------------------
# Issue 74 — Dual Initial Intercity Departure Milestone (Mốc #1 TRANSPORT + Mốc #2 VOTING_OPEN)
# ---------------------------------------------------------------------------


def test_issue_74_early_morning_transport_passes_time_guard():
    """04:30+07:00 MORNING TRANSPORT passes local time guard while 04:30 ATTRACTION is rejected."""
    dep_stop = PlaceStopDTO(
        day_number=1,
        stop_date=date(2027, 1, 2),
        time_slot=TimeSlot.MORNING,
        order_index=1,
        start_time=datetime(2027, 1, 2, 4, 30, tzinfo=_VN_TZ),
        end_time=datetime(2027, 1, 2, 6, 30, tzinfo=_VN_TZ),
        duration_minutes=120,
        slot_title="Khởi hành & Di chuyển",
        place_name="Hà Nội → Tam Đảo",
        place_ref_id="intercity-departure-test-d1",
        address="Hà Nội → Tam Đảo",
        category=StopCategory.TRANSPORT,
        lat=21.0285,
        lng=105.8542,
    )
    validated = _validate_stop_local_time_guards(dep_stop)
    assert validated.start_time.hour == 4 and validated.start_time.minute == 30

    early_attr = dep_stop.model_copy(
        update={
            "category": StopCategory.ATTRACTION,
            "place_name": "Điểm tham quan sớm",
            "place_ref_id": "ChIJRealAttraction01",
        }
    )
    with pytest.raises(ValueError, match="Time-slot mismatch"):
        _validate_stop_local_time_guards(early_attr)


@pytest.mark.asyncio
async def test_issue_74_intercity_initial_curation_persists_two_stops_and_excludes_transport_from_distance_guard():
    """Hà Nội -> Tam Đảo initial CURATE_NEXT_STOP creates Mốc #1 (TRANSPORT SELECTED_AFTER_VOTE) + Mốc #2 (VOTING_OPEN), and Mốc #3 ignores Hanoi coords."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        execution_options={"schema_translate_map": {"core": None, "checkpoints": None}},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ev_id = str(uuid.uuid4())
    plan_id = str(uuid.uuid4())
    async with session_factory() as db:
        db.add(
            Event(
                id=ev_id,
                name="Tam Đảo 2N1Đ",
                destination="Tam Đảo",
                start_date=datetime(2027, 1, 2, 0, 0, tzinfo=timezone.utc),
                end_date=datetime(2027, 1, 3, 23, 59, tzinfo=timezone.utc),
                macro_locked=True,
                final_locked=False,
                total_budget=5000000,
            )
        )
        db.add(
            RoomLiveState(
                event_id=ev_id,
                invite_code="TD-R12-01",
                plan_stage="detailed",
                prep_state_json={
                    "dest": "Tam Đảo",
                    "originCity": "Hà Nội",
                    "transitMode": "NONE",
                    "transitNote": "xe máy tự có",
                },
            )
        )
        db.add(
            Plan(
                id=plan_id,
                event_id=ev_id,
                version_number=1,
                title="Tam Đảo v1",
                status=PlanStatus.VOTING,
                is_active=True,
                macro_roadmap=[{"day": 1, "theme": "Lên núi & thả lỏng"}],
            )
        )
        await db.commit()

    fake_route = RouteComputeResponse(
        origin="21.0285,105.8542",
        destination="21.4567,105.6458",
        origin_coords=(21.0285, 105.8542),
        destination_coords=(21.4567, 105.6458),
        mode="two_wheeler",
        distance_km=73.04,
        duration_minutes=109.0,
        duration_text="1 giờ 49 phút",
        transit_estimate=TransitEstimate(
            transport_mode=TransportMode.MOTORBIKE,
            transit_distance_km=73.04,
            transit_duration_minutes=109,
            transit_cost=Decimal("0"),
        ),
    )

    class _DualInitModel(LLMModelAbstraction):
        def __init__(self):
            self.calls = 0

        async def generate(self, request: LlmRequest) -> LlmResponse:
            self.calls += 1
            if self.calls == 1:
                return LlmResponse(
                    content=[
                        ToolCall(
                            tool_call_id="tc-commit-1",
                            name="commit_next_stop",
                            arguments={
                                "output": {
                                    "summary": "Đã chuẩn bị chặng khởi hành và điểm dừng đầu tiên tại Tam Đảo.",
                                    "departure_start_time": "2027-01-02T06:30:00+07:00",
                                    "departure_note": "Xuất phát sớm bằng xe máy từ Hà Nội lên Tam Đảo.",
                                    "stop": {
                                        "day_number": 1,
                                        "stop_date": "2027-01-02",
                                        "time_slot": "MORNING",
                                        "order_index": 2,
                                        "start_time": "2027-01-02T09:00:00+07:00",
                                        "end_time": "2027-01-02T10:30:00+07:00",
                                        "duration_minutes": 90,
                                        "slot_title": "Check-in nhận phòng",
                                        "place_name": "Nắng Homestay Tam Đảo",
                                        "place_ref_id": "ChIJNangHomestayTamDao01",
                                        "address": "Thị trấn Tam Đảo, Vĩnh Phúc",
                                        "category": "HOTEL",
                                        "lat": 21.4565,
                                        "lng": 105.6455,
                                        "estimated_cost": "1200000",
                                        "backup_options": [
                                            {
                                                "option_index": 2,
                                                "place_name": "90s Homestay Tam Đảo",
                                                "place_ref_id": "ChIJ90sHomestayTamDao02",
                                                "category": "HOTEL",
                                                "estimated_cost": 1100000.0,
                                                "distance_km": 0.4,
                                            }
                                        ],
                                    },
                                }
                            },
                        )
                    ],
                    provider="mock",
                    model="mock-v1",
                )
            return LlmResponse(
                content=[Message(role="assistant", content="Đã đề xuất điểm dừng đầu tiên để nhóm bình chọn!")],
                provider="mock",
                model="mock-v1",
            )

    dal = MagicMock(spec=AgentCheckpointDAL)
    init_state = AgentState(
        event_id=ev_id,
        destination="Tam Đảo",
        origin_city="Hà Nội",
        start_date=date(2027, 1, 2),
        end_date=date(2027, 1, 3),
        phase=AgentPhase.MICRO_CURATION,
        macro_locked=True,
        total_budget=Decimal("5000000"),
        transit_info=TransitInfoDTO(
            transit_mode="NONE",
            is_prebooked=True,
            carrier_hint="xe máy tự có",
        ),
        daily_themes=[DailyThemeDTO(day=1, theme="Lên núi & thả lỏng")],
    )
    dal.recover_or_initialize_state = AsyncMock(return_value=(init_state, True))
    ckpt_rec = MagicMock()
    ckpt_rec.version = 3
    dal.save_checkpoint = AsyncMock(return_value=ckpt_rec)

    runtime = AgentWorkerRuntime(
        model=_DualInitModel(),
        checkpoint_dal=dal,
        session_factory=session_factory,
        plan_persistence=AgentPlanPersistenceService(),
    )

    with (
        patch.object(
            GeoMasterService,
            "compute_route",
            new=AsyncMock(return_value=fake_route),
        ),
        patch(
            "app.ai_agents.grounding.map_verifier.MapVerifierService.verify_stop",
            new=AsyncMock(side_effect=lambda stop, destination=None: _make_verified(stop)),
        ),
        patch("app.worker.publish_room_event", AsyncMock()),
    ):
        res = await runtime.execute_task(
            event_id=ev_id,
            task_type="CURATE_NEXT_STOP",
            payload={"event_id": ev_id, "plan_id": plan_id},
        )

    assert res["action"] == "stop_curated"
    assert res["stops_count"] == 2
    assert res.get("departure_stop_id")

    async with session_factory() as db:
        rows = (
            await db.execute(
                select(PlanStop)
                .where(PlanStop.plan_id == plan_id)
                .order_by(PlanStop.order_index.asc())
            )
        ).scalars().all()
        assert len(rows) == 2
        m1, m2 = rows[0], rows[1]
        assert m1.order_index == 1
        assert m1.category == StopCategory.TRANSPORT
        assert m1.stop_status == StopStatus.SELECTED_AFTER_VOTE
        assert m1.place_name == "Hà Nội → Tam Đảo"
        assert (m1.metadata_ or {}).get("slot_title") == "Khởi hành & Di chuyển"
        assert m1.candidate_options == []
        assert m1.transit_distance_km == pytest.approx(73.04, rel=1e-2)
        assert m1.transit_duration_minutes == 109

        assert m2.order_index == 2
        assert m2.stop_status == StopStatus.VOTING_OPEN
        assert m2.place_name == "Nắng Homestay Tam Đảo"
        assert len(m2.candidate_options or []) == 2

    # Verify Mốc #3 in the SAME MORNING half-day is checked ONLY against Mốc #2 (Tam Đảo), NOT Mốc #1 (Hà Nội 73 km away!)
    verifier = MagicMock()
    verifier.verify_stop = AsyncMock(side_effect=lambda stop, destination=None: _make_verified(stop))
    clustering = GeoClusteringService(geo_service=None, category_aware=True)
    commit_tool = build_commit_next_stop_tool(map_verifier=verifier, geo_clustering=clustering)

    state_after_m2 = AgentState(
        event_id=ev_id,
        destination="Tam Đảo",
        origin_city="Hà Nội",
        phase=AgentPhase.MICRO_CURATION,
        macro_locked=True,
        total_budget=Decimal("5000000"),
        plan_stops=[
            PlaceStopDTO(
                day_number=1,
                stop_date=date(2027, 1, 2),
                time_slot=TimeSlot.MORNING,
                order_index=1,
                start_time=datetime(2027, 1, 2, 6, 30, tzinfo=_VN_TZ),
                end_time=datetime(2027, 1, 2, 8, 19, tzinfo=_VN_TZ),
                duration_minutes=109,
                slot_title="Khởi hành & Di chuyển",
                place_name="Hà Nội → Tam Đảo",
                place_ref_id="intercity-departure-test-d1",
                address="Hà Nội → Tam Đảo",
                category=StopCategory.TRANSPORT,
                lat=21.0285,
                lng=105.8542,
                stop_status=StopStatus.SELECTED_AFTER_VOTE,
            ),
            PlaceStopDTO(
                day_number=1,
                stop_date=date(2027, 1, 2),
                time_slot=TimeSlot.MORNING,
                order_index=2,
                start_time=datetime(2027, 1, 2, 9, 0, tzinfo=_VN_TZ),
                end_time=datetime(2027, 1, 2, 10, 30, tzinfo=_VN_TZ),
                duration_minutes=90,
                slot_title="Check-in nhận phòng",
                place_name="Nắng Homestay Tam Đảo",
                place_ref_id="ChIJNangHomestayTamDao01",
                address="Tam Đảo",
                category=StopCategory.HOTEL,
                lat=21.4565,
                lng=105.6455,
                stop_status=StopStatus.SELECTED_AFTER_VOTE,
            ),
        ],
    )
    res_m3 = await commit_tool(
        state_after_m2,
        output={
            "summary": "Đề xuất Điểm #3 gần Nắng Homestay.",
            "stop": {
                "day_number": 1,
                "stop_date": "2027-01-02",
                "time_slot": "MORNING",
                "order_index": 3,
                "start_time": "2027-01-02T10:45:00+07:00",
                "end_time": "2027-01-02T11:45:00+07:00",
                "duration_minutes": 60,
                "slot_title": "Cà phê sáng ngắm mây",
                "place_name": "Quán Gió Tam Đảo",
                "place_ref_id": "ChIJQuanGioTamDao03",
                "address": "Thị trấn Tam Đảo",
                "category": "CAFE",
                "lat": 21.4572,
                "lng": 105.6460,
                "estimated_cost": "100000",
            },
        },
    )
    assert res_m3["status"] == "committed"
    assert res_m3["order_index"] == 3

    # Verify shifting Mốc #1 departure time via update_open_stop succeeds and keeps SELECTED_AFTER_VOTE
    update_tool = build_update_open_stop_tool(
        session_factory,
        map_verifier=verifier,
        geo_clustering=clustering,
    )
    shift_res = await update_tool(
        state_after_m2,
        stop_id=m1.id,
        start_time="2027-01-02T05:30:00+07:00",
        end_time="2027-01-02T07:19:00+07:00",
        time_slot="MORNING",
    )
    assert shift_res["status"] == "updated"
    assert shift_res["stop_status"] == "SELECTED_AFTER_VOTE"
    assert shift_res["start_time"].startswith("2027-01-02T05:30:00+07:00")

    await engine.dispose()


@pytest.mark.asyncio
async def test_issue_74_same_city_trip_persists_only_one_initial_stop():
    """Same-city or DAY_HANGOUT initial CURATE_NEXT_STOP skips Mốc #1 and persists only 1 stop."""
    captured_requests: list[LlmRequest] = []

    class _OneStopModel(LLMModelAbstraction):
        def __init__(self):
            self.calls = 0

        async def generate(self, request: LlmRequest) -> LlmResponse:
            captured_requests.append(request)
            self.calls += 1
            if self.calls == 1:
                return LlmResponse(
                    content=[
                        ToolCall(
                            tool_call_id="tc-same-1",
                            name="commit_next_stop",
                            arguments={
                                "output": {
                                    "summary": "Điểm đầu tiên tại Hà Nội.",
                                    "stop": {
                                        "day_number": 1,
                                        "stop_date": "2027-01-02",
                                        "time_slot": "MORNING",
                                        "order_index": 1,
                                        "start_time": "2027-01-02T08:30:00+07:00",
                                        "end_time": "2027-01-02T10:00:00+07:00",
                                        "duration_minutes": 90,
                                        "slot_title": "Cà phê sáng phố cổ",
                                        "place_name": "Cà Phê Giảng",
                                        "place_ref_id": "ChIJCaPheGiangHN01",
                                        "address": "39 Nguyễn Hữu Huân, Hà Nội",
                                        "category": "CAFE",
                                        "lat": 21.0334,
                                        "lng": 105.8539,
                                        "estimated_cost": "80000",
                                    },
                                }
                            },
                        )
                    ],
                    provider="mock",
                    model="mock-v1",
                )
            return LlmResponse(
                content=[Message(role="assistant", content="Đã đề xuất Điểm #1!")],
                provider="mock",
                model="mock-v1",
            )

    dal = MagicMock(spec=AgentCheckpointDAL)
    init_state = AgentState(
        event_id="ev-same-city",
        destination="Hà Nội",
        origin_city="Hà Nội",
        scope=EventScope.DAY_HANGOUT,
        start_date=date(2027, 1, 2),
        end_date=date(2027, 1, 2),
        phase=AgentPhase.MICRO_CURATION,
        macro_locked=True,
        daily_themes=[DailyThemeDTO(day=1, theme="Foodtour phố cổ")],
    )
    dal.recover_or_initialize_state = AsyncMock(return_value=(init_state, True))
    ckpt_rec = MagicMock()
    ckpt_rec.version = 2
    dal.save_checkpoint = AsyncMock(return_value=ckpt_rec)

    runtime = AgentWorkerRuntime(model=_OneStopModel(), checkpoint_dal=dal)
    with (
        patch(
            "app.ai_agents.grounding.map_verifier.MapVerifierService.verify_stop",
            new=AsyncMock(side_effect=lambda stop, destination=None: _make_verified(stop)),
        ),
        patch("app.worker.publish_room_event", AsyncMock()),
    ):
        res = await runtime.execute_task(
            event_id="ev-same-city",
            task_type="CURATE_NEXT_STOP",
            payload={"event_id": "ev-same-city", "plan_id": "p-same"},
        )

    assert res["action"] == "stop_curated"
    assert res["stops_count"] == 1
    assert "departure_stop_id" not in res
    joined = "\n".join(captured_requests[0].instructions)
    marker = "CURRENT PROGRESSIVE CURATION STATE (authoritative DB truth):\n"
    ctx = json.loads(joined.split(marker, 1)[1].splitlines()[0])
    assert ctx["intercity_departure_route"] is None


# ---------------------------------------------------------------------------
# Issue 75 — Realtime Honesty Boundaries & Prompt-Cache Telemetry Cleanup
# ---------------------------------------------------------------------------


def test_issue_75_realtime_capability_boundaries_and_stream_tools():
    """All core agent prompts include REALTIME_CAPABILITY_BOUNDARIES and DEFAULT_STREAM_INSTRUCTIONS lists get_travel_route."""
    assert "REALTIME DATA HONESTY BOUNDARIES" in REALTIME_CAPABILITY_BOUNDARIES
    assert REALTIME_CAPABILITY_BOUNDARIES in BASE_QA_INSTRUCTIONS
    assert REALTIME_CAPABILITY_BOUNDARIES in DEFAULT_STREAM_INSTRUCTIONS
    assert REALTIME_CAPABILITY_BOUNDARIES in DEFAULT_MACRO_INSTRUCTIONS
    assert REALTIME_CAPABILITY_BOUNDARIES in DEFAULT_NEXT_STOP_INSTRUCTIONS
    assert "get_travel_route" in DEFAULT_STREAM_INSTRUCTIONS


@pytest.mark.asyncio
async def test_issue_75_record_metrics_logs_cached_input_tokens_and_ratio(caplog):
    """_record_metrics aggregates cached_input_tokens and logs cache_hit_ratio_pct cleanly."""
    fake_model = MagicMock(spec=LLMModelAbstraction)
    fake_dal = MagicMock(spec=AgentCheckpointDAL)
    runtime = AgentWorkerRuntime(model=fake_model, checkpoint_dal=fake_dal)

    tracker = LatencyTracker()
    tracker.mark_first_token()

    with caplog.at_level(logging.INFO, logger="app.worker"):
        await runtime._record_metrics(
            agent_name="tripmate_qa",
            usage_records=[
                {"input_tokens": 10000, "cached_input_tokens": 8000, "output_tokens": 400},
                {"input_tokens": 10000, "cached_input_tokens": 7000, "output_tokens": 300},
            ],
            tracker=tracker,
            status="SUCCESS",
            event_id="ev-metrics-r12",
            user_id="u-1",
        )

    metrics_logs = [rec.getMessage() for rec in caplog.records if "agent_metrics" in rec.getMessage()]
    assert len(metrics_logs) == 1
    line = metrics_logs[0]
    assert "input_tokens=20000" in line
    assert "cached_input_tokens=15000" in line
    assert "cache_hit_ratio_pct=75.0" in line
    assert "output_tokens=700" in line
