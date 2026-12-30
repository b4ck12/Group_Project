"""Regression tests for Round 10 Live-Demo Triage Fixes (Issues 66, 67, 68, 70, 71)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from typing import List
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.ai_agents.context_loader import AgentContextLoader
from app.ai_agents.grounding.geo_clustering import GeoClusteringService
from app.ai_agents.grounding.map_verifier import (
    PlaceVerificationResult,
    VerificationStatus,
)
from app.ai_agents.model_abstraction import LlmRequest, LlmResponse, Message
from app.ai_agents.persistence import AgentPlanPersistenceService
from app.ai_agents.state import AgentPhase, AgentState, PlaceStopDTO
from app.ai_agents.state_machine import DEFAULT_NEXT_STOP_INSTRUCTIONS
from app.ai_agents.toolkits import (
    build_insert_plan_stop_tool,
    build_update_open_stop_tool,
)
from app.api.v1.dependencies import require_member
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
from app.models.user import User
from app.schemas.plan import PlanStopResponse
from app.services.filter_service import FilterDecision, InputFilterService
from app.worker import (
    AgentWorkerRuntime,
    BASE_QA_INSTRUCTIONS,
    STAGE_1_PREP_QA_INSTRUCTIONS,
    resolve_qa_stage,
)

_VN_TZ = timezone(timedelta(hours=7))


class _CapturingModel:
    """Stub LLM model capturing LlmRequest payloads for stage & tool assertions."""

    def __init__(self, responses: List[LlmResponse]) -> None:
        self._responses = list(responses)
        self.requests: List[LlmRequest] = []
        self.providers = [object()]

    async def generate(self, request: LlmRequest) -> LlmResponse:
        self.requests.append(request)
        if not self._responses:
            return LlmResponse(
                content=[Message(role="assistant", content="OK")],
                provider="deepseek",
                model="deepseek-chat",
            )
        return self._responses.pop(0)

    async def stream_text(self, request: LlmRequest):
        self.requests.append(request)
        yield "OK"

    async def aclose(self) -> None:
        return None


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


async def _create_sqlite_session_factory():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        future=True,
        execution_options={"schema_translate_map": {"core": None, "checkpoints": None}},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    return engine, session_factory


# ---------------------------------------------------------------------------
# Issue 66 — Bare @TripMate mention routing vs casual non-mention chitchat
# ---------------------------------------------------------------------------


def test_issue_66_bare_mention_routes_to_agent_qa_while_casual_chitchat_stays_chat_only():
    """Standalone @TripMate / @agent routes to Worker AGENT_QA instead of falling back to SSE."""
    for raw in ("@TripMate", "@tripmate ", "@agent", "@TripMate?"):
        res = InputFilterService.evaluate(content=raw, message_type=ChatMessageType.CHAT)
        assert res.decision == FilterDecision.ALLOW_AGENT_QA, raw
        assert res.should_enqueue_ai is True, raw
        assert res.task_type == "AGENT_QA", raw
        assert res.filter_reason == "bare_agent_mention", raw

    # Casual member-to-member chat without mention still NEVER triggers AI
    for casual in ("cuối tuần sau đi tam đảo", "2 ngày 1 đêm", "ok nhé", "hello"):
        res = InputFilterService.evaluate(content=casual, message_type=ChatMessageType.CHAT)
        assert res.decision == FilterDecision.PASS_CHAT_ONLY, casual
        assert res.should_enqueue_ai is False, casual
        assert res.task_type is None, casual


# ---------------------------------------------------------------------------
# Issue 67 — Stage 1 Group Readiness Gate & 4-Stage Separated AGENT_QA
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_67_context_loader_readiness_and_stage1_backend_gates():
    """AgentContextLoader exposes group_readiness; Stage 1 blocks upsert_macro_proposal and /plans/generate until N/N ready."""
    engine, session_factory = await _create_sqlite_session_factory()
    ev_id = str(uuid.uuid4())
    u1_id = str(uuid.uuid4())
    u2_id = str(uuid.uuid4())
    try:
        async with session_factory() as db:
            db.add_all(
                [
                    User(id=u1_id, email="duong@r10.test", full_name="Dương", password_hash="x"),
                    User(id=u2_id, email="tung@r10.test", full_name="Tùng", password_hash="x"),
                    Event(
                        id=ev_id,
                        name="Tam Đảo Cuối Tuần",
                        destination="Tam Đảo",
                        total_budget=6000000.0,
                        macro_locked=False,
                        final_locked=False,
                    ),
                    EventMember(id=str(uuid.uuid4()), event_id=ev_id, user_id=u1_id, role=EventRole.HOST),
                    EventMember(id=str(uuid.uuid4()), event_id=ev_id, user_id=u2_id, role=EventRole.MEMBER),
                    RoomLiveState(
                        event_id=ev_id,
                        invite_code="R10GATE1",
                        plan_stage="empty",
                        ready_members_json={u1_id: True, u2_id: False},
                        prep_state_json={"dest": "Tam Đảo", "days": "2 ngày 1 đêm"},
                        proposals_json=[],
                    ),
                ]
            )
            await db.commit()

            # 1. Context loader reports 1/2 ready with unready_member_names = ["Tùng"]
            snapshot = await AgentContextLoader.load_room_context(db, ev_id)
            assert snapshot is not None
            assert snapshot.group_readiness is not None
            assert snapshot.group_readiness.ready_count == 1
            assert snapshot.group_readiness.total_members == 2
            assert snapshot.group_readiness.all_members_ready is False
            assert snapshot.group_readiness.unready_member_names == ["Tùng"]

            hydrated = AgentContextLoader.hydrate_agent_state(
                AgentState(event_id=ev_id), snapshot
            )
            assert hydrated.user_desires["group_readiness"]["all_members_ready"] is False
            assert hydrated.user_desires["group_readiness"]["unready_member_names"] == ["Tùng"]

            # 2. upsert_macro_proposal_in_room MUST be blocked while Tùng is unready
            with pytest.raises(ValueError, match="Tùng"):
                await AgentPlanPersistenceService.upsert_macro_proposal_in_room(
                    db,
                    ev_id,
                    title="Tam Đảo · Săn mây",
                    vibe="Nhẹ nhàng",
                )

        # 3. POST /events/{event_id}/plans/generate MUST return 400 naming Tùng and leave 0 orphan plans
        async def _override_get_db():
            async with session_factory() as sess:
                yield sess

        host_actor = EventMember(
            id=str(uuid.uuid4()), event_id=ev_id, user_id=u1_id, role=EventRole.HOST
        )
        app.dependency_overrides[get_db] = _override_get_db
        app.dependency_overrides[require_member] = lambda: host_actor
        try:
            with patch("app.api.v1.plans.enqueue_ai_task", new=AsyncMock()) as mock_enqueue:
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                    r_blocked = await client.post(
                        f"/api/v1/events/{ev_id}/plans/generate",
                        json={"destination": "Tam Đảo", "prompt": "Lên lịch trình Tam Đảo"},
                    )
                assert r_blocked.status_code == 400, r_blocked.text
                assert "Tùng" in r_blocked.text
                mock_enqueue.assert_not_awaited()

            async with session_factory() as db:
                plans_after_block = (
                    await db.execute(select(Plan).where(Plan.event_id == ev_id))
                ).scalars().all()
                assert plans_after_block == []

                # 4. Mark Tùng ready -> 2/2 ready -> BOTH upsert_macro_proposal and /plans/generate unlock cleanly!
                rls = (
                    await db.execute(select(RoomLiveState).where(RoomLiveState.event_id == ev_id))
                ).scalar_one()
                rls.ready_members_json = {u1_id: True, u2_id: True}
                await db.commit()

                snapshot_ready = await AgentContextLoader.load_room_context(db, ev_id)
                assert snapshot_ready is not None
                assert snapshot_ready.group_readiness is not None
                assert snapshot_ready.group_readiness.all_members_ready is True
                assert snapshot_ready.group_readiness.unready_member_names == []

            with patch("app.api.v1.plans.enqueue_ai_task", new=AsyncMock()) as mock_enqueue:
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                    r_ok = await client.post(
                        f"/api/v1/events/{ev_id}/plans/generate",
                        json={"destination": "Tam Đảo", "prompt": "Lên lịch trình Tam Đảo"},
                    )
                assert r_ok.status_code == 200, r_ok.text
                mock_enqueue.assert_awaited_once()
        finally:
            app.dependency_overrides.clear()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_67_four_stage_qa_prompt_and_tool_scoping_and_generate_plan_redirect():
    """AGENT_QA exposes ONLY stage-scoped tools & instructions across Stages 1–4, and redirects unready Stage 1 GENERATE_PLAN."""
    # Stage 1 unready: ONLY update_trip_facts (no upsert_macro_proposal / Stage 2-4 tools)
    s1_unready = AgentState(
        event_id="evt_stage_1",
        macro_locked=False,
        final_locked=False,
        user_desires={
            "plan_stage": "empty",
            "group_readiness": {
                "ready_count": 0,
                "total_members": 1,
                "all_members_ready": False,
                "unready_member_names": ["Dương"],
            },
        },
    )
    stage_id, stage_instr, write_tools = resolve_qa_stage(s1_unready)
    assert stage_id == "stage1_prep"
    assert write_tools == frozenset({"update_trip_facts"})
    assert "Xác nhận sẵn sàng" in stage_instr
    assert "Prep Form" in BASE_QA_INSTRUCTIONS and "bảng Chuẩn bị chuyến đi" in BASE_QA_INSTRUCTIONS
    assert "tổng hợp giúp mình" in STAGE_1_PREP_QA_INSTRUCTIONS

    # Stage 2 proposals: update_trip_facts + upsert_macro_proposal + upsert_day_theme_option
    s2 = AgentState(
        event_id="evt_stage_2",
        macro_locked=False,
        final_locked=False,
        user_desires={"plan_stage": "proposals"},
    )
    st2, _, wt2 = resolve_qa_stage(s2)
    assert st2 == "stage2_proposals"
    assert wt2 == frozenset({"update_trip_facts", "upsert_macro_proposal", "upsert_day_theme_option"})

    # Stage 3 detailed: add_stop_candidate_option + insert_plan_stop + update_open_stop + remove_open_stop (Issue 101)
    s3 = AgentState(event_id="evt_stage_3", macro_locked=True, final_locked=False)
    st3, _, wt3 = resolve_qa_stage(s3)
    assert st3 == "stage3_detailed"
    assert wt3 == frozenset(
        {"add_stop_candidate_option", "insert_plan_stop", "update_open_stop", "remove_open_stop"}
    )

    # Stage 4 finalized: adapt_finalized_stop ONLY
    s4 = AgentState(event_id="evt_stage_4", macro_locked=True, final_locked=True)
    st4, _, wt4 = resolve_qa_stage(s4)
    assert st4 == "stage4_finalized"
    assert wt4 == frozenset({"adapt_finalized_stop"})

    # Verify Worker AGENT_QA actually filters tools sent to LLM AND redirects unready GENERATE_PLAN -> Stage 1 AGENT_QA
    captured_model = _CapturingModel(
        [
            LlmResponse(
                content=[
                    Message(
                        role="assistant",
                        content="Bảng Chuẩn bị chuyến đi đã đủ thông tin. Dương bấm 'Xác nhận sẵn sàng' nhé!",
                    )
                ],
                provider="deepseek",
                model="deepseek-chat",
            )
        ]
    )
    mock_dal = MagicMock()
    mock_dal.load_latest_checkpoint = AsyncMock(return_value=None)
    mock_dal.load_latest_state = AsyncMock(return_value=None)
    mock_dal.recover_or_initialize_state = AsyncMock(return_value=(s1_unready, False))

    runtime = AgentWorkerRuntime(
        model=captured_model,  # type: ignore[arg-type]
        checkpoint_dal=mock_dal,
    )
    with patch.object(runtime, "_hydrate_state_from_db", new=AsyncMock(return_value=s1_unready)):
        res = await runtime.execute_task(
            event_id="evt_stage_1",
            task_type="GENERATE_PLAN",
            payload={"content": "@TripMate lên lịch Tam Đảo 2 ngày 1 đêm"},
        )

    assert res["event_type"] == "chat:message"
    assert len(captured_model.requests) == 1
    req = captured_model.requests[0]
    sent_tool_names = {t["function"]["name"] for t in (req.tools or [])}
    assert "update_trip_facts" in sent_tool_names
    assert "upsert_macro_proposal" not in sent_tool_names
    assert "upsert_day_theme_option" not in sent_tool_names
    assert "add_stop_candidate_option" not in sent_tool_names
    assert "adapt_finalized_stop" not in sent_tool_names

    ctx_instr = next(i for i in req.instructions if i.startswith("Real Room Context:"))
    ctx_data = json.loads(ctx_instr.split("Real Room Context:\n", 1)[1])
    assert ctx_data["qa_stage"] == "stage1_prep"
    assert ctx_data["group_readiness"]["all_members_ready"] is False
    assert ctx_data["group_readiness"]["unready_member_names"] == ["Dương"]


# ---------------------------------------------------------------------------
# Issue 68 — Unified AI-Driven Feedback for PlanStop & Day-Theme Suggestions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_68_stop_candidate_raw_text_and_day_theme_suggest_enqueue_agent_qa():
    """Inline PlanStop raw text ('đi chỗ khác đi') & Day-Theme feedback enqueue AGENT_QA without saving fake user_cand_*."""
    member = EventMember(
        id="mem_r10_68",
        event_id="evt_r10_68",
        user_id="user_duong",
        role=EventRole.MEMBER,
    )
    event = Event(
        id="evt_r10_68",
        name="Tam Đảo",
        destination="Tam Đảo",
        macro_locked=True,
        final_locked=False,
    )
    plan = Plan(
        id="pln_r10_68",
        event_id="evt_r10_68",
        version_number=1,
        title="Tam Đảo 2N1Đ",
        status=PlanStatus.VOTING,
        macro_roadmap=[{"day": 1, "theme": "Săn mây & nghỉ dưỡng"}],
    )
    stop = PlanStop(
        id="stop_r10_68",
        plan_id="pln_r10_68",
        day_number=1,
        order_index=2,
        start_time=datetime(2026, 12, 26, 15, 30, tzinfo=_VN_TZ),
        end_time=datetime(2026, 12, 26, 17, 0, tzinfo=_VN_TZ),
        place_name="La May Coffee & Tea",
        place_ref_id="ChIJLaMayTamDao01",
        category=StopCategory.CAFE,
        stop_status=StopStatus.VOTING_OPEN,
        candidate_options=[
            {
                "candidate_id": "cand-1",
                "place_name": "La May Coffee & Tea",
                "place_ref_id": "ChIJLaMayTamDao01",
                "category": "CAFE",
            }
        ],
    )

    mock_db = MagicMock()
    mock_db.commit = AsyncMock()
    ev_res = MagicMock()
    ev_res.scalar_one_or_none.return_value = event
    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = plan
    stop_res = MagicMock()
    stop_res.scalar_one_or_none.return_value = stop

    ev_id_res = MagicMock()
    ev_id_res.scalar_one_or_none.return_value = "evt_r10_68"
    plan_res_2 = MagicMock()
    plan_res_2.scalar_one_or_none.return_value = plan
    mock_db.execute = AsyncMock(
        side_effect=[ev_res, plan_res, stop_res, ev_id_res, plan_res_2]
    )

    async def override_get_db():
        yield mock_db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_member] = lambda: member
    try:
        with (
            patch("app.api.v1.plans.enqueue_ai_task", new=AsyncMock()) as mock_enqueue,
            patch("app.api.v1.plans.room_socket_manager.broadcast_event", new=AsyncMock()),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                # 1. PlanStop raw feedback without verified place_ref_id -> QUEUED_FOR_TRIPMATE, zero user_cand_*
                r_stop = await client.post(
                    f"/api/v1/events/evt_r10_68/plans/{plan.id}/stops/{stop.id}/candidates/suggest",
                    json={"place_name": "đi chỗ khác đi, tìm quán view núi"},
                )
                assert r_stop.status_code == 200, r_stop.text
                body_stop = r_stop.json()
                assert body_stop["status"] == "QUEUED_FOR_TRIPMATE"
                assert body_stop["added_candidate_id"] is None
                # Candidate list untouched — zero raw-text user_cand_* entry persisted!
                assert len(stop.candidate_options) == 1
                assert stop.candidate_options[0]["place_name"] == "La May Coffee & Tea"

                # 2. Day-Theme raw feedback -> QUEUED_FOR_TRIPMATE, macro_roadmap untouched before AI runs
                r_theme = await client.post(
                    f"/api/v1/events/evt_r10_68/plans/{plan.id}/day-themes/suggest",
                    json={
                        "day_number": 1,
                        "suggested_theme": "muốn ngày 1 nhẹ nhàng hơn chút",
                    },
                )
                assert r_theme.status_code == 200, r_theme.text
                assert r_theme.json()["status"] == "QUEUED_FOR_TRIPMATE"
                assert plan.macro_roadmap == [{"day": 1, "theme": "Săn mây & nghỉ dưỡng"}]

            assert mock_enqueue.await_count == 2
            call_stop = mock_enqueue.await_args_list[0].kwargs
            assert call_stop["task_type"] == "AGENT_QA"
            assert stop.id in call_stop["payload"]["content"]
            assert "đi chỗ khác đi" in call_stop["payload"]["content"]

            call_theme = mock_enqueue.await_args_list[1].kwargs
            assert call_theme["task_type"] == "AGENT_QA"
            assert "upsert_day_theme_option" in call_theme["payload"]["content"]
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Issues 70 & 71 — Confirmed-Stop Time Rescheduling & Activity slot_title
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_70_and_71_confirmed_stop_time_reschedule_and_slot_title_roundtrip():
    """Issue 70: Time-only update allowed on SELECTED_AFTER_VOTE preserving status & venue; venue edit still blocked.
    Issue 71: slot_title persists inside metadata['slot_title'] and round-trips through PlanStopResponse."""
    engine, session_factory = await _create_sqlite_session_factory()
    ev_id = str(uuid.uuid4())
    plan_id = str(uuid.uuid4())
    stop1_id = str(uuid.uuid4())
    stop2_id = str(uuid.uuid4())
    day1 = date(2026, 12, 26)
    try:
        # Verify PlaceStopDTO -> PlanStopCreate stores slot_title in metadata_
        dto = PlaceStopDTO(
            day_number=1,
            stop_date=day1,
            time_slot=TimeSlot.AFTERNOON,
            order_index=1,
            start_time=datetime(2026, 12, 26, 13, 0, tzinfo=_VN_TZ),
            end_time=datetime(2026, 12, 26, 15, 0, tzinfo=_VN_TZ),
            duration_minutes=120,
            slot_title="Check-in nhận phòng",
            place_name="Nắng Homestay Tam Đảo",
            place_ref_id="ChIJNangHomestay01",
            address="Thị trấn Tam Đảo, Vĩnh Phúc",
            category=StopCategory.HOTEL,
            lat=21.4565,
            lng=105.6442,
            estimated_cost=Decimal("900000"),
        )
        create_dto = dto.to_plan_stop_create()
        assert create_dto.metadata_ is not None
        assert create_dto.metadata_["slot_title"] == "Check-in nhận phòng"

        async with session_factory() as db:
            db.add_all(
                [
                    Event(
                        id=ev_id,
                        name="Tam Đảo R10",
                        destination="Tam Đảo",
                        macro_locked=True,
                        final_locked=False,
                    ),
                    RoomLiveState(
                        event_id=ev_id,
                        invite_code="R10STOP1",
                        plan_stage="detailed",
                        prep_state_json={"dest": "Tam Đảo"},
                        proposals_json=[],
                    ),
                    Plan(
                        id=plan_id,
                        event_id=ev_id,
                        version_number=1,
                        title="Tam Đảo Draft",
                        status=PlanStatus.VOTING,
                        is_active=True,
                        is_ai_generated=True,
                    ),
                    PlanStop(
                        id=stop1_id,
                        plan_id=plan_id,
                        day_number=1,
                        stop_date=day1,
                        time_slot=TimeSlot.AFTERNOON,
                        order_index=1,
                        start_time=datetime(2026, 12, 26, 13, 0, tzinfo=_VN_TZ),
                        end_time=datetime(2026, 12, 26, 15, 0, tzinfo=_VN_TZ),
                        duration_minutes=120,
                        place_name="Nắng Homestay Tam Đảo",
                        place_ref_id="ChIJNangHomestay01",
                        address="Thị trấn Tam Đảo, Vĩnh Phúc",
                        category=StopCategory.HOTEL,
                        lat=21.4565,
                        lng=105.6442,
                        estimated_cost=900000,
                        stop_status=StopStatus.SELECTED_AFTER_VOTE,
                        selected_candidate_id="cand-nang",
                        metadata_={"slot_title": "Check-in nhận phòng"},
                    ),
                    PlanStop(
                        id=stop2_id,
                        plan_id=plan_id,
                        day_number=1,
                        stop_date=day1,
                        time_slot=TimeSlot.AFTERNOON,
                        order_index=2,
                        start_time=datetime(2026, 12, 26, 16, 0, tzinfo=_VN_TZ),
                        end_time=datetime(2026, 12, 26, 17, 30, tzinfo=_VN_TZ),
                        duration_minutes=90,
                        place_name="La May Coffee & Tea",
                        place_ref_id="ChIJLaMayTamDao02",
                        address="Thị trấn Tam Đảo, Vĩnh Phúc",
                        category=StopCategory.CAFE,
                        lat=21.4572,
                        lng=105.6451,
                        estimated_cost=150000,
                        stop_status=StopStatus.VOTING_OPEN,
                        metadata_={"slot_title": "Cà phê chiều ngắm mây"},
                    ),
                ]
            )
            await db.commit()

        verifier = MagicMock()
        verifier.verify_stop = AsyncMock(side_effect=lambda s, **_: _make_verified_result(s))
        clustering = GeoClusteringService(geo_service=None, category_aware=True)
        update_tool = build_update_open_stop_tool(
            session_factory,
            map_verifier=verifier,
            geo_clustering=clustering,
        )
        insert_tool = build_insert_plan_stop_tool(
            session_factory,
            map_verifier=verifier,
            geo_clustering=clustering,
        )
        state = AgentState(
            event_id=ev_id,
            destination="Tam Đảo",
            phase=AgentPhase.MICRO_CURATION,
            macro_locked=True,
            final_locked=False,
        )

        # 1. Time-only update on confirmed Stop #1 (13:00-15:00 -> 14:00-15:30) MUST SUCCEED
        #    and keep stop_status == SELECTED_AFTER_VOTE + confirmed venue intact!
        res_shift = await update_tool(
            state,
            stop_id=stop1_id,
            start_time="2026-12-26T14:00:00+07:00",
            end_time="2026-12-26T15:30:00+07:00",
            time_slot="AFTERNOON",
            slot_title="Check-in & nghỉ ngơi",
        )
        assert res_shift["status"] == "updated"
        assert res_shift["stop_status"] == "SELECTED_AFTER_VOTE"
        assert res_shift["place_name"] == "Nắng Homestay Tam Đảo"
        assert res_shift["slot_title"] == "Check-in & nghỉ ngơi"
        assert res_shift["start_time"].startswith("2026-12-26T14:00:00+07:00")
        assert res_shift["end_time"].startswith("2026-12-26T15:30:00+07:00")

        # 2. Attempting to change the confirmed venue via update_open_stop MUST STILL BE REJECTED
        with pytest.raises(ValueError, match="already confirmed"):
            await update_tool(
                state,
                stop_id=stop1_id,
                place_name="Homestay Khác",
                place_ref_id="ChIJOtherHotel99",
            )

        # 3. Insert a new evening stop with slot_title and verify PlanStopResponse serializes metadata.slot_title
        res_ins = await insert_tool(
            state,
            day_number=1,
            time_slot="EVENING",
            start_time="2026-12-26T18:30:00+07:00",
            end_time="2026-12-26T20:00:00+07:00",
            slot_title="Ăn tối đặc sản gà đồi",
            place_name="Nhà Hàng Tuấn Hương Tam Đảo",
            place_ref_id="ChIJTuanHuongTamDao03",
            category="RESTAURANT",
            address="Trung tâm Tam Đảo",
            lat=21.4568,
            lng=105.6448,
            estimated_cost=500000,
        )
        assert res_ins["slot_title"] == "Ăn tối đặc sản gà đồi"

        async with session_factory() as db:
            db_stop1 = (
                await db.execute(select(PlanStop).where(PlanStop.id == stop1_id))
            ).scalar_one()
            assert db_stop1.stop_status == StopStatus.SELECTED_AFTER_VOTE
            assert db_stop1.place_name == "Nắng Homestay Tam Đảo"
            resp1 = PlanStopResponse.model_validate(db_stop1)
            dumped1 = resp1.model_dump(by_alias=True)
            assert dumped1["metadata"]["slot_title"] == "Check-in & nghỉ ngơi"

            db_stop3 = (
                await db.execute(select(PlanStop).where(PlanStop.id == res_ins["stop_id"]))
            ).scalar_one()
            resp3 = PlanStopResponse.model_validate(db_stop3)
            dumped3 = resp3.model_dump(by_alias=True)
            assert dumped3["metadata"]["slot_title"] == "Ăn tối đặc sản gà đồi"

        # 4. Verify DEFAULT_NEXT_STOP_INSTRUCTIONS forbids announcing new VOTING_OPEN stops as "Đã chốt"
        assert "NEVER announce it with '✅ Đã chốt'" in DEFAULT_NEXT_STOP_INSTRUCTIONS
        assert "slot_title" in DEFAULT_NEXT_STOP_INSTRUCTIONS
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_68_worker_agent_qa_accepts_long_internal_feedback_prompt():
    """Server-wrapped STOP_CANDIDATE feedback prompts (>500 chars) execute cleanly in AGENT_QA,
    while direct user AGENT_QA >500 chars returns a structured error envelope without crashing."""
    engine, session_factory = await _create_sqlite_session_factory()
    ev_id = str(uuid.uuid4())
    try:
        async with session_factory() as db:
            db.add_all(
                [
                    Event(
                        id=ev_id,
                        name="Tam Đảo Feedback",
                        destination="Tam Đảo",
                        macro_locked=True,
                        final_locked=False,
                    ),
                    RoomLiveState(
                        event_id=ev_id,
                        invite_code="R10FB001",
                        plan_stage="detailed",
                        prep_state_json={"dest": "Tam Đảo"},
                        proposals_json=[],
                    ),
                ]
            )
            await db.commit()

        class _FakeModel:
            async def generate(self, request):
                return LlmResponse(
                    content=[
                        Message(
                            role="assistant",
                            content="Mình đã tìm thêm phương án mới cho điểm này rồi nhé!",
                        )
                    ],
                    provider="deepseek",
                    model="deepseek-chat",
                )

            async def aclose(self):
                return None

        checkpoint_dal = MagicMock()
        checkpoint_dal.load_latest_checkpoint = AsyncMock(return_value=None)
        checkpoint_dal.load_latest_state = AsyncMock(return_value=None)

        runtime = AgentWorkerRuntime(
            model=_FakeModel(),  # type: ignore[arg-type]
            checkpoint_dal=checkpoint_dal,
            session_factory=session_factory,
        )

        # >500-char system-wrapped STOP_CANDIDATE prompt (exact shape from suggest_stop_candidate)
        long_internal_prompt = (
            "Thành viên vừa bấm '+ Đề xuất khác' tại Điểm #1 Ngày 1 "
            f"(stop_id='{uuid.uuid4()}', khung giờ 09:30–10:45, địa điểm hiện tại: 'Cổng Trời Tam Đảo', "
            "các phương án hiện có: ['Cổng Trời Tam Đảo', 'Quảng trường Tam Đảo', 'Nhà thờ Tam Đảo']) "
            "với yêu cầu: \"recommend chỗ khác nữa đi\". "
            "Hãy gọi `search_places` để tìm 1–2 địa điểm thật phù hợp gần khu vực này "
            "(KHÔNG trùng các phương án hiện có và KHÔNG tự bịa place_id), sau đó gọi "
            f"`add_stop_candidate_option` (truyền đúng `stop_id='{uuid.uuid4()}'`) để thêm phương án "
            "mới vào danh sách bình chọn — hoặc gọi `update_open_stop` nếu người dùng yêu cầu đổi giờ/hoạt động."
        )
        assert len(long_internal_prompt) > 500

        res_ok = await runtime.execute_task(
            event_id=ev_id,
            task_type="AGENT_QA",
            payload={
                "event_id": ev_id,
                "feedback_type": "STOP_CANDIDATE",
                "content": long_internal_prompt,
            },
        )
        assert res_ok["status"] == "completed"
        assert "phương án mới" in (res_ok.get("answer") or "")

        # Direct user chat >500 chars (no feedback_type) returns a clean error envelope, never crashes
        res_err = await runtime.execute_task(
            event_id=ev_id,
            task_type="AGENT_QA",
            payload={
                "event_id": ev_id,
                "content": "a" * 550,
            },
        )
        assert res_err["status"] == "error"
        assert "500" in (res_err.get("error_message") or "")
    finally:
        await engine.dispose()
