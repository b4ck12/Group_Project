"""Regression tests for Round 5 Progressive Per-PlanStop Curation & Retry (Issues 55 & 56)."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.ai_agents.dal import AgentCheckpointDAL
from app.ai_agents.grounding.map_verifier import (
    PlaceVerificationResult,
    VerificationStatus,
)
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmRequest,
    LlmResponse,
    ToolCall,
)
from app.ai_agents.persistence import AgentPlanPersistenceService
from app.ai_agents.state import AgentPhase, AgentState, DailyThemeDTO, PlaceStopDTO
from app.ai_agents.toolkits import build_commit_next_stop_tool
from app.api.v1.dependencies import require_host, require_member
from app.core.database import Base, get_db
from app.main import app
from app.models.enums import (
    ChatMessageType,
    EventRole,
    PlanStatus,
    StopCategory,
    StopStatus,
    TimeSlot,
)
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.room_state import RoomLiveState
from app.models.stop import PlanStop
from app.services.filter_service import EventFilterContext, FilterDecision, InputFilterService
from app.worker import AgentWorkerRuntime


def _make_verified_result(stop_like) -> PlaceVerificationResult:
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


def _sample_stop_payload(
    *,
    day_number: int = 1,
    time_slot: str = "MORNING",
    start_iso: str = "2026-05-01T08:30:00+07:00",
    end_iso: str = "2026-05-01T10:00:00+07:00",
    place_name: str = "Bánh Đa Cua Bà Cụ",
    place_ref_id: str = "ChIJRealHaiphongStop001",
    category: str = "RESTAURANT",
    lat: float = 20.8561,
    lng: float = 106.6822,
    estimated_cost: str = "120000",
    unnormalized_nested: bool = False,
) -> dict:
    return {
        "day_number": day_number,
        "stop_date": "2026-05-01",
        "time_slot": time_slot,
        "order_index": 1,
        "start_time": start_iso,
        "end_time": end_iso,
        "duration_minutes": 90,
        "place_name": place_name,
        "place_ref_id": place_ref_id,
        "address": "179 Cầu Đất, Ngô Quyền, Hải Phòng",
        "category": category,
        "lat": lat,
        "lng": lng,
        "estimated_cost": estimated_cost,
        "cost_per_person": "60000",
        "recommended_dishes": [
            {
                "dish_name": "Bánh đa cua thập cẩm",
                "estimated_price": "50k" if unnormalized_nested else "50000",
                "tags": ["Đặc sản"],
            }
        ],
        "backup_options": [
            {
                "option_index": 2,
                "place_name": "Bánh Đa Cua Cô Yến",
                "place_ref_id": "ChIJRealHaiphongBackup02",
                "category": "restaurant" if unnormalized_nested else "RESTAURANT",
                "estimated_cost": "45.000đ" if unnormalized_nested else 45000.0,
                "distance_km": 0.6,
            }
        ],
    }


@pytest.mark.asyncio
async def test_issue_55_56_commit_next_stop_validation_anchoring_and_no_overwrite():
    """commit_next_stop validates 1 stop, anchors Tier-3 to confirmed stops in same half-day, and preserves prior stops."""
    verifier = MagicMock()
    verifier.verify_stop = AsyncMock(side_effect=lambda stop, destination=None: _make_verified_result(stop))
    tool_fn = build_commit_next_stop_tool(map_verifier=verifier)

    stop1 = PlaceStopDTO.model_validate(
        {
            **_sample_stop_payload(
                place_name="Nhà Hát Lớn Hải Phòng",
                place_ref_id="ChIJRealHaiphongStop001",
                category="ATTRACTION",
                lat=20.8561,
                lng=106.6822,
                estimated_cost="0",
            ),
            "stop_status": StopStatus.SELECTED_AFTER_VOTE,
        }
    )
    state = AgentState(
        event_id="ev-r5-1",
        destination="Hải Phòng",
        phase=AgentPhase.MICRO_CURATION,
        macro_locked=True,
        final_locked=False,
        total_budget=Decimal("2000000"),
        daily_themes=[DailyThemeDTO(day=1, theme="Foodtour Hải Phòng")],
        plan_stops=[stop1],
    )

    # 1. Invalid StopCategory fails with concise actionable enum message (Issue 56)
    bad_cat_payload = _sample_stop_payload(
        place_name="Tour Hải Phòng",
        place_ref_id="ChIJRealHaiphongBadCat01",
        category="TOUR",
        lat=20.8570,
        lng=106.6830,
    )
    with pytest.raises(ValueError, match="Allowed StopCategory"):
        await tool_fn(
            state,
            output={"summary": "Điểm 2", "stop": bad_cat_payload},
        )

    # 2. Outlier > 2.5 km in the SAME half-day (MORNING) is rejected against Stop #1's coordinates
    far_stop_payload = _sample_stop_payload(
        place_name="Đồ Sơn Xa",
        place_ref_id="ChIJRealHaiphongFar00002",
        category="ATTRACTION",
        lat=20.7000,
        lng=106.7900,
        time_slot="MORNING",
        start_iso="2026-05-01T10:30:00+07:00",
        end_iso="2026-05-01T11:30:00+07:00",
    )
    with pytest.raises(ValueError, match="Tier-3 Distance Guard failed"):
        await tool_fn(
            state,
            output={"summary": "Điểm xa", "stop": far_stop_payload},
        )

    # 3. Nearby stop (<= 2.5 km) with lowercase enum & "50k"/"45.000đ" prices passes,
    # auto-assigns order_index=2, pre-populates candidate_options, and preserves Stop #1!
    near_stop_payload = _sample_stop_payload(
        place_name="Bánh Đa Cua Bà Cụ",
        place_ref_id="ChIJRealHaiphongNear0002",
        category=" restaurant ",
        time_slot=" morning ",
        lat=20.8585,
        lng=106.6840,
        start_iso="2026-05-01T10:15:00+07:00",
        end_iso="2026-05-01T11:15:00+07:00",
        estimated_cost="120.000đ",
        unnormalized_nested=True,
    )
    res = await tool_fn(
        state,
        output={
            "summary": "Đã chọn Điểm #2 gần Nhà Hát Lớn.",
            "stop": near_stop_payload,
            "is_day_complete": False,
            "is_itinerary_complete": False,
        },
    )
    assert res["status"] == "committed"
    assert res["order_index"] == 2
    assert res["candidates_count"] >= 2
    assert len(state.plan_stops) == 2
    assert state.plan_stops[0].place_ref_id == "ChIJRealHaiphongStop001"
    assert state.plan_stops[0].stop_status == StopStatus.SELECTED_AFTER_VOTE
    assert state.plan_stops[1].place_ref_id == "ChIJRealHaiphongNear0002"
    assert state.plan_stops[1].stop_status == StopStatus.VOTING_OPEN
    assert state.plan_stops[1].order_index == 2
    assert len(state.plan_stops[1].candidate_options) == 2


@pytest.mark.asyncio
async def test_issue_55_append_curated_stop_to_plan_preserves_confirmed_stops():
    """append_curated_stop_to_plan appends Stop #2 without deleting or touching confirmed Stop #1."""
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
        db.add(Event(id=ev_id, name="HP Trip", destination="Hải Phòng", macro_locked=True, final_locked=False))
        db.add(RoomLiveState(event_id=ev_id, invite_code="HP-R5-001", plan_stage="detailed", prep_state_json={}))
        db.add(Plan(id=plan_id, event_id=ev_id, version_number=1, title="HP v1", status=PlanStatus.VOTING, is_active=True))
        db.add(
            PlanStop(
                id="stop-confirmed-1",
                plan_id=plan_id,
                day_number=1,
                order_index=1,
                time_slot=TimeSlot.MORNING,
                place_name="Nhà Hát Lớn",
                place_ref_id="ChIJRealStop1",
                category=StopCategory.ATTRACTION,
                lat=20.8561,
                lng=106.6822,
                stop_status=StopStatus.SELECTED_AFTER_VOTE,
            )
        )
        await db.commit()

        state = AgentState(
            event_id=ev_id,
            destination="Hải Phòng",
            phase=AgentPhase.MICRO_CURATION,
            macro_locked=True,
        )
        stop2_dto = PlaceStopDTO.model_validate(
            _sample_stop_payload(
                place_name="Bánh Đa Cua Bà Cụ",
                place_ref_id="ChIJRealStop2",
                category="RESTAURANT",
                lat=20.8585,
                lng=106.6840,
            )
        )
        saved_plan, saved_stop = await AgentPlanPersistenceService.append_curated_stop_to_plan(
            db, ev_id, state, stop2_dto, plan_id=plan_id
        )
        assert saved_plan.id == plan_id
        assert saved_stop.order_index == 2
        assert saved_stop.stop_status == StopStatus.VOTING_OPEN

        rows = (
            await db.execute(
                select(PlanStop)
                .where(PlanStop.plan_id == plan_id)
                .order_by(PlanStop.order_index.asc())
            )
        ).scalars().all()
        assert len(rows) == 2
        assert rows[0].id == "stop-confirmed-1"
        assert rows[0].stop_status == StopStatus.SELECTED_AFTER_VOTE
        assert rows[1].place_name == "Bánh Đa Cua Bà Cụ"
        assert len(rows[1].candidate_options or []) == 2

    await engine.dispose()


@pytest.mark.asyncio
async def test_issue_55_lock_stop_and_curate_next_stop_endpoints():
    """Locking the last open stop auto-enqueues CURATE_NEXT_STOP, and POST /curate-next-stop queues manually."""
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
    host = EventMember(id="m-h", event_id=ev_id, user_id="u-host", role=EventRole.HOST)

    async with session_factory() as db:
        db.add(Event(id=ev_id, name="HP Trip", destination="Hải Phòng", macro_locked=True, final_locked=False))
        db.add(Plan(id=plan_id, event_id=ev_id, version_number=1, title="HP v1", status=PlanStatus.VOTING, is_active=True))
        db.add(
            PlanStop(
                id=stop_id,
                plan_id=plan_id,
                day_number=1,
                order_index=1,
                time_slot=TimeSlot.MORNING,
                place_name="Stop 1",
                place_ref_id="ChIJRealStop1",
                category=StopCategory.ATTRACTION,
                stop_status=StopStatus.VOTING_OPEN,
                candidate_options=[
                    {"candidate_id": "cand-1", "place_name": "Stop 1", "place_ref_id": "ChIJRealStop1", "lat": 20.856, "lng": 106.682}
                ],
            )
        )
        await db.commit()

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_host] = lambda: host
    app.dependency_overrides[require_member] = lambda: host
    try:
        with (
            patch("app.api.v1.plans.enqueue_ai_task", AsyncMock(return_value="2-0")) as mock_plans_eq,
            patch("app.services.room_socket_manager.room_socket_manager.broadcast_event", AsyncMock()) as mock_votes_ws,
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                # 1. Confirm Stop #1 -> Round 12 pause-to-discuss: posts AI chat nudge, does NOT auto-enqueue CURATE_NEXT_STOP
                r_lock = await client.post(
                    f"/api/v1/events/{ev_id}/plans/{plan_id}/stops/{stop_id}/lock",
                    json={"candidate_id": "cand-1"},
                )
                assert r_lock.status_code == 200, r_lock.text
                assert any(
                    c.kwargs.get("event_type") == "chat:message"
                    and c.kwargs.get("user_id") == "ai_agent"
                    and "@TripMate" in (c.kwargs.get("payload", {}).get("text") or "")
                    for c in mock_votes_ws.await_args_list
                )
                assert not any(
                    c.kwargs.get("payload", {}).get("action") == "curating_next_stop"
                    for c in mock_votes_ws.await_args_list
                )

                # 2. Manual POST /curate-next-stop endpoint queues CURATE_NEXT_STOP
                r_curate = await client.post(
                    f"/api/v1/events/{ev_id}/plans/{plan_id}/curate-next-stop",
                    json={"target_day": 1, "note": "Tìm quán ăn trưa gần đó"},
                )
                assert r_curate.status_code == 200, r_curate.text
                assert r_curate.json()["status"] == "QUEUED"
                mock_plans_eq.assert_awaited_once()
                assert mock_plans_eq.call_args.kwargs["task_type"] == "CURATE_NEXT_STOP"
                assert mock_plans_eq.call_args.kwargs["payload"]["target_day"] == 1
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_56_worker_curate_next_stop_always_broadcasts_failed_on_ask_user():
    """When CURATE_NEXT_STOP exits via ask_user without committing a stop, worker broadcasts curate_stop_failed."""

    class _AskUserModel(LLMModelAbstraction):
        def __init__(self):
            pass

        async def generate(self, request: LlmRequest) -> LlmResponse:
            return LlmResponse(
                content=[
                    ToolCall(
                        tool_call_id="tc-ask-1",
                        name="ask_user",
                        arguments={
                            "question": "Nhóm muốn ăn hải sản hay bánh đa cua cho bữa trưa?",
                            "missing_fields": ["lunch_preference"],
                        },
                    )
                ],
                provider="mock",
                model="mock-v1",
            )

    dal = MagicMock(spec=AgentCheckpointDAL)
    init_state = AgentState(
        event_id="ev-fail-ask",
        destination="Hải Phòng",
        phase=AgentPhase.MICRO_CURATION,
        macro_locked=True,
        daily_themes=[DailyThemeDTO(day=1, theme="Foodtour")],
    )
    dal.recover_or_initialize_state = AsyncMock(return_value=(init_state, True))
    ckpt_rec = MagicMock()
    ckpt_rec.version = 3
    dal.save_checkpoint = AsyncMock(return_value=ckpt_rec)

    runtime = AgentWorkerRuntime(
        model=_AskUserModel(),
        checkpoint_dal=dal,
    )

    with patch("app.worker.publish_room_event", AsyncMock()) as mock_pub:
        res = await runtime.execute_task(
            event_id="ev-fail-ask",
            task_type="CURATE_NEXT_STOP",
            payload={"event_id": "ev-fail-ask", "plan_id": "p-1"},
        )

    assert res["event_type"] == "chat:message"
    assert res["execution_status"] == "awaiting_user_input"
    mock_pub.assert_awaited()
    failed_events = [
        c.kwargs
        for c in mock_pub.await_args_list
        if c.kwargs.get("event_type") == "plan:updated"
        and c.kwargs.get("payload", {}).get("action") == "curate_stop_failed"
    ]
    assert len(failed_events) == 1
    assert failed_events[0]["user_id"] == "ai_agent"
    assert failed_events[0]["payload"]["execution_status"] == "awaiting_user_input"


def test_issue_56_filter_routes_retry_and_next_stop_to_curate_next_stop():
    """Issue 82 supersedes legacy Stage 3 regex routing: chat mentions route to AGENT_QA, casual chat stays PASS_CHAT_ONLY."""
    ev_ctx = EventFilterContext(
        destination="Hải Phòng",
        macro_locked=True,
        final_locked=False,
    )
    r_retry = InputFilterService.evaluate(
        content="@TripMate thử lại giúp mình nhé",
        message_type=ChatMessageType.CHAT,
        event_context=ev_ctx,
    )
    assert r_retry.decision == FilterDecision.ALLOW_AGENT_QA
    assert r_retry.should_enqueue_ai is True
    assert r_retry.task_type == "AGENT_QA"

    r_next = InputFilterService.evaluate(
        content="@TripMate tìm điểm tiếp theo cho ngày 1",
        message_type=ChatMessageType.CHAT,
        event_context=ev_ctx,
    )
    assert r_next.decision == FilterDecision.ALLOW_AGENT_QA
    assert r_next.should_enqueue_ai is True
    assert r_next.task_type == "AGENT_QA"

    # Casual member-to-member chat (no mention, no reply_to AI) still NEVER triggers AI!
    r_casual = InputFilterService.evaluate(
        content="thử lại quán hôm qua đi mọi người",
        message_type=ChatMessageType.CHAT,
        event_context=ev_ctx,
    )
    assert r_casual.should_enqueue_ai is False
    assert r_casual.decision == FilterDecision.PASS_CHAT_ONLY
