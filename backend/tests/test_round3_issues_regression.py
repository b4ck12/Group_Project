"""Regression tests for Round 3 live-demo triage fixes (Issues 43-48)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
import json
from typing import Any, List
from unittest.mock import AsyncMock, MagicMock, patch

from pydantic import ValidationError
import pytest

from app.ai_agents.dal import CheckpointRecord
from app.ai_agents.grounding.geo_clustering import DistanceGuardReport
from app.ai_agents.grounding.map_verifier import PlaceVerificationResult, VerificationStatus
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmRequest,
    LlmResponse,
    Message,
    ToolCall,
)
from app.ai_agents.persistence import AgentPlanPersistenceService
from app.ai_agents.state import AgentPhase, AgentState, PlaceStopDTO, TransitInfoDTO
from app.ai_agents.state_machine import TwoPhaseStateMachine
from app.ai_agents.toolkits import (
    build_add_stop_candidate_option_tool,
    build_commit_micro_plan_tool,
    build_update_trip_facts_tool,
    build_upsert_day_theme_option_tool,
    build_upsert_macro_proposal_tool,
)
from app.ai_agents.tools import tool
from app.models.enums import EventScope, PlanStatus, StopCategory, StopStatus, TimeSlot
from app.models.event import Event
from app.models.plan import Plan
from app.models.room_state import RoomLiveState
from app.models.stop import PlanStop
from app.worker import AgentWorkerRuntime


def _make_fake_session_factory(mock_db: Any):
    @asynccontextmanager
    async def _factory():
        yield mock_db

    return _factory


# ---------------------------------------------------------------------------
# Issue 43: Schema-first update_trip_facts & zero silent FLIGHT fallback
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_43_update_trip_facts_strict_schema_and_zero_flight_fallback() -> None:
    """Issue 43: strict Literal enums in schema, no default 'FLIGHT' on TransitInfoDTO, clear error on invalid mode."""
    with pytest.raises(ValidationError):
        TransitInfoDTO()  # type: ignore[call-arg]

    update_tool = build_update_trip_facts_tool()
    params = update_tool.tool_definition["function"]["parameters"]["properties"]
    assert params["transit_mode"]["enum"] == ["FLIGHT", "TRAIN", "INTERCITY_BUS", "NONE"]
    assert params["scope"]["enum"] == ["VACATION", "DAY_HANGOUT"]

    state = AgentState(event_id="evt-r3-43", group_size=2)

    # 1. Self-drive motorbike -> NONE + transit_note preserved in carrier_hint
    res = await update_tool(
        state,
        destination="Đà Nẵng",
        origin_city="Hà Nội",
        duration_days=2,
        budget_per_person_vnd=800000,
        transit_mode="NONE",
        transit_note="xe máy tự có",
        is_transit_prebooked=False,
        available_window="Cuối tuần này",
        theme="Thư giãn & biển",
    )
    assert res["status"] == "updated"
    assert state.transit_info is not None
    assert state.transit_info.transit_mode == "NONE"
    assert state.transit_info.carrier_hint == "xe máy tự có"
    assert state.total_budget == Decimal("1600000")
    assert state.user_desires["budget_mode"] == "per_person"
    assert state.user_desires["available_window"] == "Cuối tuần này"
    assert state.user_desires["theme"] == "Thư giãn & biển"

    # 2. Invalid enum value raises clear ValueError instead of silently defaulting to FLIGHT
    fresh_state = AgentState(event_id="evt-r3-43b")
    with pytest.raises(ValueError, match="Allowed values: FLIGHT, TRAIN, INTERCITY_BUS, NONE"):
        await update_tool(fresh_state, transit_mode="MOTORBIKE", is_transit_prebooked=False)
    assert fresh_state.transit_info is None

    # 3. Prebooked-only without transit_mode never fabricates FLIGHT
    prebooked_state = AgentState(event_id="evt-r3-43c")
    res_pre = await update_tool(prebooked_state, is_transit_prebooked=True)
    assert res_pre["status"] == "updated"
    assert prebooked_state.transit_info is None
    assert prebooked_state.user_desires["is_transit_prebooked"] is True


# ---------------------------------------------------------------------------
# Issue 44: Full Prep Form sync + live room:state_updated WS broadcast
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_44_sync_confirmed_facts_full_prep_and_ws_broadcast_ai_agent() -> None:
    """Issue 44: sync_confirmed_facts_to_room persists all Prep fields and worker broadcasts user_id='ai_agent'."""
    event = Event(
        id="evt-r3-44",
        name="Chuyến đi mới",
        scope=EventScope.VACATION,
        macro_locked=False,
        final_locked=False,
    )
    rls = RoomLiveState(
        event_id="evt-r3-44",
        invite_code="TEST44",
        prep_state_json={},
        proposals_json=[],
        plan_stage="empty",
    )

    ev_res = MagicMock()
    ev_res.scalar_one_or_none.return_value = event
    rls_res = MagicMock()
    rls_res.scalar_one_or_none.return_value = rls
    mock_db = MagicMock()
    mock_db.execute = AsyncMock(side_effect=[ev_res, rls_res])
    mock_db.commit = AsyncMock()

    state = AgentState(
        event_id="evt-r3-44",
        destination="Đà Nẵng",
        origin_city="Hà Nội",
        group_size=2,
        total_budget=Decimal("1600000"),
        transit_info=TransitInfoDTO(
            transit_mode="NONE",
            is_prebooked=False,
            carrier_hint="xe máy tự có",
        ),
        user_desires={
            "duration_days": 2,
            "budget_per_person_vnd": "800000",
            "budget_mode": "per_person",
            "available_window": "Cuối tuần này",
            "theme": "Biển & Ẩm thực",
        },
    )

    updated_prep = await AgentPlanPersistenceService.sync_confirmed_facts_to_room(
        mock_db, "evt-r3-44", state
    )
    assert isinstance(updated_prep, dict)
    assert updated_prep["dest"] == "Đà Nẵng"
    assert updated_prep["originCity"] == "Hà Nội"
    assert updated_prep["transitMode"] == "NONE"
    assert updated_prep["transitNote"] == "xe máy tự có"
    assert updated_prep["isTransitPrebooked"] is False
    assert updated_prep["days"] == "2 ngày 1 đêm"
    assert updated_prep["budget"] == "800.000đ"
    assert updated_prep["budgetMode"] == "per_person"
    assert updated_prep["availableWindow"] == "Cuối tuần này"
    assert updated_prep["theme"] == "Biển & Ẩm thực"
    mock_db.commit.assert_awaited_once()

    # Verify worker AGENT_QA publishes room:state_updated with user_id="ai_agent"
    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(
        side_effect=[
            LlmResponse(
                content=[
                    ToolCall(
                        tool_call_id="tc-44",
                        name="update_trip_facts",
                        arguments={
                            "destination": "Đà Nẵng",
                            "origin_city": "Hà Nội",
                            "duration_days": 2,
                            "budget_per_person_vnd": 800000,
                            "transit_mode": "NONE",
                            "transit_note": "xe máy tự có",
                        },
                    )
                ],
                provider="deepseek",
                model="deepseek-chat",
            ),
            LlmResponse(
                content=[Message(role="assistant", content="Đã điền thông tin Đà Nẵng vào bảng chuẩn bị!")],
                provider="deepseek",
                model="deepseek-chat",
            ),
        ]
    )

    class _FakePersistence:
        async def sync_confirmed_facts_to_room(self, _db: Any, _eid: str, _s: AgentState) -> dict:
            return dict(updated_prep)

        async def persist_agent_chat_reply(self, _db: Any, _eid: str, _txt: str, **_kw: Any) -> Any:
            return MagicMock(id="msg-44")

    mock_dal = MagicMock()
    mock_dal.load_latest_checkpoint = AsyncMock(return_value=None)
    mock_dal.load_latest_state = AsyncMock(return_value=None)

    runtime = AgentWorkerRuntime(
        model=mock_model,
        checkpoint_dal=mock_dal,
        plan_persistence=_FakePersistence(),  # type: ignore[arg-type]
        session_factory=_make_fake_session_factory(MagicMock()),
    )
    runtime._hydrate_state_from_db = AsyncMock(side_effect=lambda _eid, st: st)  # type: ignore[method-assign]
    runtime._record_metrics = AsyncMock()  # type: ignore[method-assign]

    with patch("app.worker.publish_room_event", new=AsyncMock()) as mock_pub:
        await runtime.execute_task(
            event_id="evt-r3-44",
            task_type="AGENT_QA",
            payload={"content": "@TripMate điền điểm đến là Đà Nẵng", "user_id": "u-host"},
        )
        assert mock_pub.await_count >= 1
        call_kwargs = mock_pub.await_args_list[0].kwargs
        assert call_kwargs["event_type"] == "room:state_updated"
        assert call_kwargs["user_id"] == "ai_agent"
        assert call_kwargs["payload"]["prep_state"]["dest"] == "Đà Nẵng"
        assert call_kwargs["payload"]["prep_state"]["transitMode"] == "NONE"


# ---------------------------------------------------------------------------
# Issue 45: Guarded agent tools for Macro Proposals, Day Themes & Stop Candidates
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_45_upsert_proposals_day_themes_and_stop_candidates_with_locks() -> None:
    """Issue 45: Agent inserts votable options while unlocked and is blocked once locked."""
    event = Event(
        id="evt-r3-45",
        name="Đà Nẵng",
        destination="Đà Nẵng",
        scope=EventScope.VACATION,
        macro_locked=False,
        final_locked=False,
    )
    plan = Plan(
        id="plan-45",
        event_id="evt-r3-45",
        version_number=1,
        title="Đà Nẵng 2N1Đ",
        status=PlanStatus.INITIAL,
        is_active=True,
        total_budget=1600000.0,
        macro_roadmap=[
            {"day": 1, "theme": "Khám phá Trung tâm", "summary": "Ẩm thực & cầu Rồng"},
            {"day": 2, "theme": "Sơn Trà & Mua quà", "summary": "Chùa Linh Ứng"},
        ],
    )
    rls = RoomLiveState(
        event_id="evt-r3-45",
        invite_code="TEST45",
        prep_state_json={"dest": "Đà Nẵng"},
        proposals_json=[],
        plan_stage="proposals",
    )

    def _make_db_for_macro():
        ev_r = MagicMock()
        ev_r.scalar_one_or_none.return_value = event
        pl_r = MagicMock()
        pl_r.scalar_one_or_none.return_value = plan
        rls_r = MagicMock()
        rls_r.scalar_one_or_none.return_value = rls
        db = MagicMock()
        db.execute = AsyncMock(side_effect=[ev_r, pl_r, rls_r])
        db.commit = AsyncMock()
        return db

    # 1. Append Day 1 theme option ("Về với biển") preserving original ("Khám phá Trung tâm")
    state = AgentState(event_id="evt-r3-45", macro_locked=False, final_locked=False)
    day_tool = build_upsert_day_theme_option_tool(_make_fake_session_factory(_make_db_for_macro()))
    res_day = await day_tool(
        state,
        day_number=1,
        theme_title="Về với biển",
        main_mission="Tắm biển Mỹ Khê và ăn hải sản tối",
    )
    assert res_day["status"] == "updated"
    assert res_day["action"] == "added"
    assert len(rls.proposals_json) == 1
    day1_opts = rls.proposals_json[0]["daysOverview"][0]["themeOptions"]
    assert len(day1_opts) == 2
    assert day1_opts[0]["themeTitle"] == "Khám phá Trung tâm"
    assert day1_opts[1]["themeTitle"] == "Về với biển"
    assert len(plan.macro_roadmap[0]["theme_options"]) == 2

    # 2. Append Option B under Phần 1 preserving Option A
    macro_tool = build_upsert_macro_proposal_tool(_make_fake_session_factory(_make_db_for_macro()))
    res_macro = await macro_tool(
        state,
        title="Đà Nẵng · Nghỉ dưỡng nhẹ nhàng",
        vibe="Nhịp chậm, ít di chuyển, ưu tiên quán cà phê biển",
        tag="Thư giãn",
    )
    assert res_macro["proposal_key"] == "B"
    assert res_macro["proposals_count"] == 2
    assert [p["key"] for p in rls.proposals_json] == ["A", "B"]
    assert any(
        b["event_type"] == "room:state_updated"
        for b in state.user_desires.get("room_ui_broadcasts", [])
    )

    # 3. Lock guard: macro_locked=True blocks macro & day-theme writes
    locked_state = state.model_copy(update={"macro_locked": True})
    with pytest.raises(ValueError, match="already locked"):
        await macro_tool(locked_state, title="Blocked", vibe="Blocked")
    with pytest.raises(ValueError, match="already locked"):
        await day_tool(locked_state, day_number=1, theme_title="Blocked")

    # 4. Stop candidate insert works ONLY when macro_locked=True and final_locked=False
    event.macro_locked = True
    plan.status = PlanStatus.VOTING
    stop = PlanStop(
        id="stop-45-1",
        plan_id="plan-45",
        day_number=1,
        order_index=1,
        place_name="Bãi biển Mỹ Khê",
        place_ref_id="gp_mykhe",
        category=StopCategory.ATTRACTION,
        lat=16.0596,
        lng=108.2471,
        estimated_cost=Decimal("0"),
        stop_status=StopStatus.VOTING_OPEN,
        candidate_options=[],
    )
    ev_r2 = MagicMock()
    ev_r2.scalar_one_or_none.return_value = event
    pl_r2 = MagicMock()
    pl_r2.scalar_one_or_none.return_value = plan
    stops_r = MagicMock()
    stops_r.scalars.return_value.all.return_value = [stop]
    db_stop = MagicMock()
    db_stop.execute = AsyncMock(side_effect=[ev_r2, pl_r2, stops_r])
    db_stop.commit = AsyncMock()

    cand_tool = build_add_stop_candidate_option_tool(_make_fake_session_factory(db_stop))
    with pytest.raises(ValueError, match="before the macro plan is locked"):
        await cand_tool(state, place_name="Non Nước", place_ref_id="gp_nonnuoc")

    res_cand = await cand_tool(
        locked_state,
        place_name="Bãi biển Non Nước",
        place_ref_id="gp_nonnuoc",
        day_number=1,
        order_index=1,
        lat=16.0021,
        lng=108.2683,
    )
    assert res_cand["status"] == "added"
    assert res_cand["candidates_count"] == 2
    assert stop.candidate_options[0]["place_name"] == "Bãi biển Mỹ Khê"
    assert stop.candidate_options[1]["place_name"] == "Bãi biển Non Nước"

    final_state = locked_state.model_copy(update={"final_locked": True})
    with pytest.raises(ValueError, match="final-locked"):
        await cand_tool(final_state, place_name="Blocked", place_ref_id="gp_blk")


# ---------------------------------------------------------------------------
# Issue 46: Duplicate order_index normalization, Decimal quirks & Circuit Breaker
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_46_commit_micro_plan_normalizes_duplicate_order_and_decimal_quirks() -> None:
    """Issue 46: Duplicate (day, order_index) and null/comma Decimal strings auto-normalize cleanly."""
    mock_verifier = MagicMock()

    async def _fake_verify_batch(stops: List[PlaceStopDTO], destination: Any = None):
        return [
            PlaceVerificationResult(
                status=VerificationStatus.VERIFIED,
                is_verified=True,
                verified_place_id=s.place_ref_id,
                verified_name=s.place_name,
                verified_address=s.address,
                verified_lat=s.lat,
                verified_lng=s.lng,
            )
            for s in stops
        ]

    mock_verifier.verify_stops_batch = AsyncMock(side_effect=_fake_verify_batch)

    mock_clustering = MagicMock()

    async def _fake_guard(stops: List[PlaceStopDTO]):
        return DistanceGuardReport(
            passed=True,
            max_radius_km=2.5,
            max_transit_minutes=20,
            ordered_stops=stops,
            rejected_stops=[],
            violations=[],
        )

    mock_clustering.enforce_distance_guard_async = AsyncMock(side_effect=_fake_guard)

    commit_tool = build_commit_micro_plan_tool(
        map_verifier=mock_verifier, geo_clustering=mock_clustering
    )
    state = AgentState(
        event_id="evt-r3-46",
        destination="Tam Đảo",
        macro_locked=True,
        total_budget=Decimal("2000000"),
    )

    raw_llm_payload = {
        "summary": "Lịch trình 2 ngày Tam Đảo đã kiểm chứng.",
        "airport_transfer_cost": None,
        "stops": [
            {
                "day_number": 2,
                "stop_date": "2026-12-27",
                "time_slot": "MORNING",
                "order_index": 1,  # duplicate order_index=1 on day 2
                "start_time": "2026-12-27T09:30:00+07:00",
                "end_time": "2026-12-27T11:00:00+07:00",
                "duration_minutes": 90,
                "place_name": "Thác Bạc Tam Đảo",
                "place_ref_id": "gp_thacbac",
                "address": "Thị trấn Tam Đảo",
                "category": "ATTRACTION",
                "lat": 21.4561,
                "lng": 105.6451,
                "estimated_cost": "120,000đ",
                "cost_per_person": "60.000 VNĐ",
                "transit_cost": None,
            },
            {
                "day_number": 2,
                "stop_date": "2026-12-27",
                "time_slot": "MORNING",
                "order_index": 1,  # duplicate order_index=1 on day 2, earlier time!
                "start_time": "2026-12-27T08:00:00+07:00",
                "end_time": "2026-12-27T09:00:00+07:00",
                "duration_minutes": 60,
                "place_name": "Nhà thờ đá Tam Đảo",
                "place_ref_id": "gp_nhatho",
                "address": "Trung tâm Tam Đảo",
                "category": "ATTRACTION",
                "lat": 21.4567,
                "lng": 105.6458,
                "estimated_cost": None,
                "cost_per_person": "",
                "transit_cost": "0",
            },
        ],
    }

    res = await commit_tool(state, output=raw_llm_payload)
    assert res["status"] == "committed"
    assert res["stops_count"] == 2
    assert [s.place_name for s in state.plan_stops] == [
        "Nhà thờ đá Tam Đảo",
        "Thác Bạc Tam Đảo",
    ]
    assert [s.order_index for s in state.plan_stops] == [1, 2]
    assert state.plan_stops[1].estimated_cost == Decimal("120000")
    assert state.plan_stops[1].cost_per_person == Decimal("60000")


@pytest.mark.asyncio
async def test_issue_46_circuit_breaker_breaks_repeated_identical_tool_error() -> None:
    """Issue 46: 3 identical failures inject SYSTEM GUARD; 4th trips cleanly without burning 40 steps."""

    @tool(name="always_fail_tool", description="Always fails with identical error.")
    def always_fail_tool(x: str) -> str:
        raise ValueError("Identical validation failure on field x")

    captured_requests: List[LlmRequest] = []

    async def _fake_generate(req: LlmRequest) -> LlmResponse:
        captured_requests.append(req)
        return LlmResponse(
            content=[
                ToolCall(
                    tool_call_id=f"tc-{len(captured_requests)}",
                    name="always_fail_tool",
                    arguments={"x": "bad"},
                )
            ],
            provider="deepseek",
            model="deepseek-chat",
        )

    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(side_effect=_fake_generate)

    sm = TwoPhaseStateMachine(
        model=mock_model,
        tools=[always_fail_tool],
        max_steps=40,
    )
    state = AgentState(event_id="evt-r3-46-cb", macro_locked=True)
    result = await sm.run(state, user_input="Curate stops")

    assert result.status == "error"
    assert "Circuit breaker tripped" in (result.error_message or "")
    # Stopped right at step 4 instead of burning 40 steps
    assert len(captured_requests) == 4
    # 4th LLM request saw the [SYSTEM GUARD] recovery message injected after failure #3
    assert any(
        isinstance(item, Message) and "[SYSTEM GUARD]" in item.content
        for item in captured_requests[3].contents
    )


# ---------------------------------------------------------------------------
# Issue 47 & 48: Phase 2 failure broadcast + accurate lock/phase status in AGENT_QA
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_47_micro_curation_failure_broadcasts_plan_updated_error() -> None:
    """Issue 47: When MICRO_CURATION hits max_steps_reached/error with 0 stops, broadcast plan:updated failure."""
    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_sm = MagicMock()
    failed_state = AgentState(
        event_id="evt-r3-47",
        destination="Tam Đảo",
        phase=AgentPhase.MICRO_CURATION,
        macro_locked=True,
        plan_stops=[],
    )
    mock_sm.run = AsyncMock(
        return_value=MagicMock(
            state=failed_state,
            output=None,
            status="max_steps_reached",
            error_message=None,
            pending_question=None,
            missing_fields=[],
            suggested_options=[],
            usage_records=[],
            agent_trace=["commit_micro_plan -> error (1ms)"],
        )
    )

    mock_dal = MagicMock()
    mock_dal.recover_or_initialize_state = AsyncMock(return_value=(failed_state, True))
    mock_dal.save_checkpoint = AsyncMock(return_value=MagicMock(version=3))

    runtime = AgentWorkerRuntime(
        model=mock_model,
        checkpoint_dal=mock_dal,
        state_machine=mock_sm,
        plan_persistence=None,
        session_factory=None,
    )

    with patch("app.worker.publish_room_event", new=AsyncMock()) as mock_pub:
        res = await runtime.execute_task(
            event_id="evt-r3-47",
            task_type="MICRO_CURATION",
            payload={"event_id": "evt-r3-47", "plan_id": "plan-47", "macro_locked": True},
        )
        assert res["event_type"] == "chat:message"
        assert res["execution_status"] == "max_steps_reached"
        assert mock_pub.await_count == 1
        pub_kw = mock_pub.await_args.kwargs
        assert pub_kw["event_type"] == "plan:updated"
        assert pub_kw["user_id"] == "ai_agent"
        assert pub_kw["payload"]["action"] == "micro_curation_failed"
        assert pub_kw["payload"]["execution_status"] == "max_steps_reached"
        assert pub_kw["payload"]["phase"] == "MICRO_CURATION"


@pytest.mark.asyncio
async def test_issue_48_agent_qa_includes_phase_lock_and_execution_status() -> None:
    """Issue 48: AGENT_QA context includes phase, macro_locked, final_locked, plan_stage, plan_stops_count, last_execution_status."""
    captured_requests: List[LlmRequest] = []

    async def _fake_generate(req: LlmRequest) -> LlmResponse:
        captured_requests.append(req)
        return LlmResponse(
            content=[Message(role="assistant", content="Khung chính đã được chốt, đang tìm điểm dừng.")],
            provider="deepseek",
            model="deepseek-chat",
        )

    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(side_effect=_fake_generate)

    locked_state = AgentState(
        event_id="evt-r3-48",
        destination="Tam Đảo",
        phase=AgentPhase.MICRO_CURATION,
        macro_locked=True,
        final_locked=False,
        start_date=date(2026, 12, 26),
        end_date=date(2026, 12, 27),
        user_desires={"plan_stage": "detailed"},
    )
    now = datetime.now(timezone.utc)
    ckpt_record = CheckpointRecord(
        id="ckpt-48",
        event_id="evt-r3-48",
        version=5,
        phase=AgentPhase.MICRO_CURATION,
        step_count=12,
        macro_locked=True,
        final_locked=False,
        is_latest=True,
        created_at=now,
        updated_at=now,
        metadata={"execution_status": "max_steps_reached"},
        state=locked_state,
    )

    mock_dal = MagicMock()
    mock_dal.load_latest_checkpoint = AsyncMock(return_value=ckpt_record)

    runtime = AgentWorkerRuntime(
        model=mock_model,
        checkpoint_dal=mock_dal,
        plan_persistence=None,
        session_factory=None,
    )

    await runtime.execute_task(
        event_id="evt-r3-48",
        task_type="AGENT_QA",
        payload={"content": "@TripMate đang bị đơ à?"},
    )
    assert len(captured_requests) == 1
    ctx_instruction = next(
        ins for ins in captured_requests[0].instructions if ins.startswith("Real Room Context:\n")
    )
    ctx_data = json.loads(ctx_instruction.split("\n", 1)[1])
    assert ctx_data["phase"] == "MICRO_CURATION"
    assert ctx_data["macro_locked"] is True
    assert ctx_data["final_locked"] is False
    assert ctx_data["plan_stage"] == "detailed"
    assert ctx_data["plan_stops_count"] == 0
    assert ctx_data["last_execution_status"] == "max_steps_reached"
