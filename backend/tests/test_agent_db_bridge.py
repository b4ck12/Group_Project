"""Unit tests for AgentPlanPersistenceService and end-to-end plans <-> Redis <-> worker bridge."""

from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import ASGITransport, AsyncClient
import pytest

from app.ai_agents.dal import AgentCheckpointDAL, CheckpointNotFoundError, CheckpointRecord
from app.ai_agents.model_abstraction import LLMModelAbstraction, LlmResponse, Message
from app.ai_agents.nodes.adaptive_replanner import AdaptiveReplannerNode
from app.ai_agents.nodes.macro_planner import MacroPlannerNode
from app.ai_agents.nodes.micro_curator import MicroCuratorNode
from app.ai_agents.persistence import AgentPlanPersistenceService
from app.ai_agents.schemas import SingleStopAdaptationOutput, build_budget_breakdown
from app.ai_agents.state import (
    AgentPhase,
    AgentState,
    DailyThemeDTO,
    PlaceStopDTO,
)
from app.api.v1.dependencies import require_host, require_member
from app.core.database import get_db
from app.main import app
from app.models.enums import (
    ChatMessageType,
    ChatRole,
    EventRole,
    EventScope,
    PlanStatus,
    StopCategory,
    StopStatus,
    TimeSlot,
)
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.schemas.consensus import BackupOption, CandidateOption, StopAdaptationResponse
from app.worker import AgentWorkerRuntime


def _mock_result(*, scalar=None, scalars_list=None):
    res = MagicMock()
    res.scalar_one_or_none.return_value = scalar
    if scalars_list is not None:
        s = MagicMock()
        s.all.return_value = scalars_list
        res.scalars.return_value = s
    return res


def _sample_stop_dto(place_ref_id: str = "ChIJ_cafe_1", name: str = "Reply 1988 Cafe") -> PlaceStopDTO:
    return PlaceStopDTO(
        day_number=1,
        stop_date=date(2026, 12, 18),
        time_slot=TimeSlot.AFTERNOON,
        order_index=1,
        start_time=datetime(2026, 12, 18, 14, 0, tzinfo=timezone.utc),
        end_time=datetime(2026, 12, 18, 15, 30, tzinfo=timezone.utc),
        duration_minutes=90,
        place_name=name,
        place_ref_id=place_ref_id,
        address="Đà Nẵng",
        category=StopCategory.CAFE,
        lat=16.0677,
        lng=108.2216,
        price_level=1,
        estimated_cost=Decimal("110000"),
        cost_per_person=Decimal("55000"),
        candidate_options=[
            CandidateOption(
                candidate_id="cand_cafe_1",
                place_name=name,
                place_ref_id=place_ref_id,
                category=StopCategory.CAFE,
                estimated_cost=110000.0,
            )
        ],
        backup_options=[
            BackupOption(
                option_index=2,
                place_name="Backup Cafe",
                place_ref_id="ChIJ_cafe_2",
                category=StopCategory.CAFE,
                estimated_cost=100000.0,
                distance_km=0.4,
            )
        ],
    )


def _sample_state(
    event_id: str = "ev-1",
    *,
    phase: AgentPhase = AgentPhase.MACRO_PLANNING,
    macro_locked: bool = False,
    final_locked: bool = False,
) -> AgentState:
    breakdown = build_budget_breakdown(
        total_budget=Decimal("10000000"),
        scope=EventScope.VACATION,
        transit_mode="FLIGHT",
    )
    return AgentState(
        event_id=event_id,
        phase=phase,
        macro_locked=macro_locked,
        final_locked=final_locked,
        destination="Đà Nẵng",
        budget_breakdown=breakdown,
        running_cost=Decimal("1500000"),
        daily_themes=[DailyThemeDTO(day=1, theme="Biển Mỹ Khê & Hải sản")],
        plan_stops=[_sample_stop_dto()],
    )


@pytest.mark.asyncio
async def test_sync_macro_draft_creates_and_updates_plan_macro_roadmap():
    db = MagicMock()
    db.execute = AsyncMock(
        side_effect=[
            _mock_result(scalar=None),  # active plan lookup
            _mock_result(scalar=0),  # max version_number
        ]
    )
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()

    state = _sample_state()
    plan = await AgentPlanPersistenceService.sync_macro_draft_to_plan(db, "ev-1", state)

    assert plan.is_ai_generated is True
    assert plan.version_number == 1
    assert plan.status == PlanStatus.INITIAL
    assert plan.total_budget == 10000000.0
    assert plan.macro_roadmap is not None and plan.macro_roadmap[0]["day"] == 1
    db.add.assert_called_once()
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_sync_micro_stops_inserts_plan_stops_and_rejects_finalized_plan():
    draft_plan = Plan(
        id="p-1",
        event_id="ev-1",
        version_number=1,
        title="Da Nang",
        status=PlanStatus.VOTING,
        is_active=True,
    )
    added_objs = []
    db = MagicMock()
    db.execute = AsyncMock(
        side_effect=[
            _mock_result(scalar=draft_plan),  # resolve plan
            _mock_result(),  # delete INITIAL_PROPOSED
        ]
    )
    db.add = MagicMock(side_effect=added_objs.append)
    db.commit = AsyncMock()

    state = _sample_state(phase=AgentPhase.MICRO_CURATION, macro_locked=True)
    plan, inserted = await AgentPlanPersistenceService.sync_micro_stops_to_plan(db, "ev-1", state)
    assert plan.id == "p-1"
    assert inserted == 1
    assert isinstance(added_objs[0], PlanStop)
    assert added_objs[0].stop_status == StopStatus.VOTING_OPEN
    assert added_objs[0].place_ref_id == "ChIJ_cafe_1"
    assert len(added_objs[0].backup_options) == 1
    db.commit.assert_awaited_once()

    # Rejects FINALIZED plans to preserve immutability
    finalized_plan = Plan(
        id="p-2",
        event_id="ev-1",
        version_number=2,
        title="Da Nang v2",
        status=PlanStatus.FINALIZED,
        is_active=True,
    )
    db_final = MagicMock()
    db_final.execute = AsyncMock(return_value=_mock_result(scalar=finalized_plan))
    with pytest.raises(ValueError, match="finalized or ongoing"):
        await AgentPlanPersistenceService.sync_micro_stops_to_plan(db_final, "ev-1", state)


@pytest.mark.asyncio
async def test_sync_single_stop_adaptation_delegates_to_plan_service_adapt():
    v2 = Plan(
        id="p-v2",
        event_id="ev-1",
        version_number=2,
        title="Da Nang v2",
        status=PlanStatus.FINALIZED,
        is_active=True,
    )
    target_stop = PlanStop(
        id="s-beach",
        plan_id="p-v2",
        day_number=1,
        order_index=1,
        place_name="Bãi biển Mỹ Khê",
        place_ref_id="ChIJ_beach",
        stop_status=StopStatus.FINALIZED_LOCKED,
    )
    db = MagicMock()
    db.execute = AsyncMock(
        side_effect=[
            _mock_result(scalar=v2),
            _mock_result(scalar=target_stop),
        ]
    )
    adaptation = SingleStopAdaptationOutput(
        target_place_ref_id="ChIJ_beach",
        change_reason="Trời mưa lớn",
        is_indoor_replacement=True,
        summary="Swapped indoors.",
        replacement_stop=_sample_stop_dto("ChIJ_indoor", "Reply 1988 Cafe"),
    )
    expected = StopAdaptationResponse(
        previous_stop_id="s-beach",
        new_stop_id="s-new",
        new_place_name="Reply 1988 Cafe",
        new_place_ref_id="ChIJ_indoor",
        stop_status=StopStatus.ADAPTED_ON_TRIP,
        replaced_by_stop_id="s-new",
        change_reason="Trời mưa lớn",
        cloned_plan_id="p-v3",
        updated_at=datetime.now(timezone.utc),
    )

    with patch(
        "app.ai_agents.persistence.PlanService.adapt_stop_on_trip",
        AsyncMock(return_value=expected),
    ) as mock_adapt:
        result = await AgentPlanPersistenceService.sync_single_stop_adaptation_to_plan(
            db, "ev-1", adaptation, actor_user_id="u-1"
        )
    assert result == expected
    mock_adapt.assert_awaited_once()
    assert mock_adapt.call_args.kwargs["stop_id"] == "s-beach"
    assert mock_adapt.call_args.kwargs["plan_id"] == "p-v2"


@pytest.mark.asyncio
async def test_persist_agent_chat_reply_writes_ai_chat_message():
    db = MagicMock()
    db.add = MagicMock()
    db.commit = AsyncMock()

    msg = await AgentPlanPersistenceService.persist_agent_chat_reply(
        db, "ev-1", "Mì Quảng là đặc sản Đà Nẵng!", metadata={"provider": "deepseek"}
    )
    assert msg.role == ChatRole.AI
    assert msg.message_type == ChatMessageType.AGENT_QA
    assert msg.event_id == "ev-1"
    db.add.assert_called_once_with(msg)
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_worker_runtime_persists_macro_micro_adapt_qa_and_sync_locks():
    now = datetime.now(timezone.utc)
    fake_session = MagicMock()
    fake_session.__aenter__ = AsyncMock(return_value=fake_session)
    fake_session.__aexit__ = AsyncMock(return_value=None)

    def _session_factory():
        return fake_session

    mock_dal = MagicMock(spec=AgentCheckpointDAL)
    mock_dal.recover_or_initialize_state = AsyncMock(
        return_value=(_sample_state("ev-b"), False)
    )
    mock_dal.save_checkpoint = AsyncMock(
        return_value=CheckpointRecord(
            id="ck-1",
            event_id="ev-b",
            version=1,
            phase=AgentPhase.MACRO_PLANNING,
            step_count=1,
            macro_locked=False,
            final_locked=False,
            is_latest=True,
            created_at=now,
            updated_at=now,
            state=_sample_state("ev-b"),
        )
    )
    mock_dal.sync_consensus_locks = AsyncMock(
        side_effect=CheckpointNotFoundError("not found")
    )

    mock_persistence = MagicMock(spec=AgentPlanPersistenceService)
    mock_persistence.sync_macro_draft_to_plan = AsyncMock(
        return_value=Plan(id="p-macro", event_id="ev-b", version_number=1, title="Draft")
    )
    mock_persistence.sync_micro_stops_to_plan = AsyncMock(
        return_value=(Plan(id="p-micro", event_id="ev-b", version_number=1, title="Draft"), 1)
    )
    mock_persistence.sync_single_stop_adaptation_to_plan = AsyncMock(
        return_value=StopAdaptationResponse(
            previous_stop_id="s-old",
            new_stop_id="s-new",
            new_place_name="Reply 1988 Cafe",
            new_place_ref_id="ChIJ_indoor",
            stop_status=StopStatus.ADAPTED_ON_TRIP,
            replaced_by_stop_id="s-new",
            change_reason="Rain",
            cloned_plan_id="p-v3",
            updated_at=now,
        )
    )
    saved_chat = MagicMock()
    saved_chat.id = "chat-ai-1"
    mock_persistence.persist_agent_chat_reply = AsyncMock(return_value=saved_chat)

    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(
        return_value=LlmResponse(
            provider="deepseek",
            model="deepseek-chat",
            content=[Message(role="assistant", content="Bánh xèo rất ngon.")],
        )
    )
    mock_macro = MagicMock(spec=MacroPlannerNode)
    mock_macro.last_usage_records = []
    mock_macro.side_effect = AsyncMock(return_value=_sample_state("ev-b"))

    mock_micro = MagicMock(spec=MicroCuratorNode)
    mock_micro.last_usage_records = []
    mock_micro.side_effect = AsyncMock(
        return_value=_sample_state("ev-b", phase=AgentPhase.MICRO_CURATION, macro_locked=True)
    )

    mock_adapt = MagicMock(spec=AdaptiveReplannerNode)
    mock_adapt.last_usage_records = []
    adapt_out = SingleStopAdaptationOutput(
        target_place_ref_id="ChIJ_cafe_1",
        change_reason="Rain",
        summary="Swapped",
        replacement_stop=_sample_stop_dto("ChIJ_indoor", "Reply 1988 Cafe"),
    )
    mock_adapt.adapt_single_stop = AsyncMock(
        return_value=(
            _sample_state("ev-b", phase=AgentPhase.FINALIZED, macro_locked=True, final_locked=True),
            adapt_out,
        )
    )

    runtime = AgentWorkerRuntime(
        model=mock_model,
        checkpoint_dal=mock_dal,
        macro_node=mock_macro,
        micro_node=mock_micro,
        adaptive_node=mock_adapt,
        plan_persistence=mock_persistence,
        session_factory=_session_factory,
    )

    # 1. SYNC_LOCKS when no prior checkpoint exists -> initializes and saves
    lock_res = await runtime.execute_task(
        event_id="ev-b",
        task_type="SYNC_LOCKS",
        payload={"macro_locked": True, "final_locked": True},
    )
    assert lock_res["event_type"] == "ai:sync_locks:ack"
    mock_dal.save_checkpoint.assert_awaited()

    # 2. AGENT_QA persists AI reply to chat_messages
    qa_res = await runtime.execute_task(
        event_id="ev-b",
        task_type="AGENT_QA",
        payload={"content": "Đặc sản Đà Nẵng?"},
    )
    assert qa_res["chat_message_id"] == "chat-ai-1"
    mock_persistence.persist_agent_chat_reply.assert_awaited_once()

    # 3. GENERATE_PLAN persists macro draft to core.plans
    macro_res = await runtime.execute_task(
        event_id="ev-b",
        task_type="GENERATE_PLAN",
        payload={"destination": "Đà Nẵng", "content": "Lên khung 1 ngày"},
    )
    assert macro_res["plan_id"] == "p-macro"
    mock_persistence.sync_macro_draft_to_plan.assert_awaited_once()

    # 4. MICRO_CURATION persists stops to core.plan_stops
    micro_res = await runtime.execute_task(
        event_id="ev-b",
        task_type="MICRO_CURATION",
        payload={"macro_locked": True, "content": "Chọn quán"},
    )
    assert micro_res["plan_id"] == "p-micro"
    assert micro_res["persisted_stops_count"] == 1
    mock_persistence.sync_micro_stops_to_plan.assert_awaited_once()

    # 5. ADAPT_STOP delegates to PlanService.adapt_stop_on_trip
    adapt_res = await runtime.execute_task(
        event_id="ev-b",
        task_type="ADAPT_STOP",
        payload={"target_place_ref_id": "ChIJ_cafe_1", "content": "Trời mưa"},
    )
    assert adapt_res["cloned_plan_id"] == "p-v3"
    assert adapt_res["new_stop_id"] == "s-new"
    mock_persistence.sync_single_stop_adaptation_to_plan.assert_awaited_once()


@pytest.mark.asyncio
async def test_macro_lock_final_lock_and_suggest_enqueue_ai_tasks():
    event = Event(
        id="ev-t",
        name="Da Nang",
        destination="Đà Nẵng",
        macro_locked=False,
        final_locked=False,
    )
    plan = Plan(
        id="p-t",
        event_id="ev-t",
        version_number=1,
        title="Da Nang v1",
        status=PlanStatus.INITIAL,
        macro_roadmap=[{"day": 1, "theme": "Beach"}],
    )
    host = EventMember(id="m-h", event_id="ev-t", user_id="u-h", role=EventRole.HOST)

    db_macro = MagicMock()
    db_macro.execute = AsyncMock(
        side_effect=[_mock_result(scalar=event), _mock_result(scalar=plan)]
    )
    db_macro.commit = AsyncMock()
    db_macro.refresh = AsyncMock()

    app.dependency_overrides[get_db] = lambda: db_macro
    app.dependency_overrides[require_host] = lambda: host
    app.dependency_overrides[require_member] = lambda: host
    try:
        with patch("app.api.v1.plans.enqueue_ai_task", AsyncMock(return_value="1-0")) as mock_eq:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r1 = await client.post("/api/v1/events/ev-t/plans/p-t/macro-lock")
                assert r1.status_code == 200
                assert mock_eq.call_args.kwargs["task_type"] == "CURATE_NEXT_STOP"

                # final-lock -> SYNC_LOCKS
                cloned = Plan(
                    id="p-v2",
                    event_id="ev-t",
                    version_number=2,
                    parent_plan_id="p-t",
                    title="Da Nang v2",
                    status=PlanStatus.FINALIZED,
                    is_ai_generated=True,
                    is_active=True,
                    created_at=datetime.now(timezone.utc),
                    stops=[],
                )
                with patch(
                    "app.api.v1.plans.PlanService.final_lock_and_clone_snapshot",
                    AsyncMock(return_value=cloned),
                ):
                    r2 = await client.post("/api/v1/events/ev-t/plans/p-t/final-lock")
                    assert r2.status_code == 200
                    assert mock_eq.call_args.kwargs["task_type"] == "SYNC_LOCKS"

                # suggest_macro_option -> MACRO_PLAN
                db_sug = MagicMock()
                db_sug.execute = AsyncMock(
                    side_effect=[_mock_result(scalar="ev-t"), _mock_result(scalar=plan)]
                )
                db_sug.commit = AsyncMock()
                app.dependency_overrides[get_db] = lambda: db_sug
                r3 = await client.post(
                    "/api/v1/events/ev-t/plans/p-t/macro-options/suggest",
                    json={"feedback": "Prefer chill cafes", "vote": "UP"},
                )
                assert r3.status_code == 200
                assert mock_eq.call_args.kwargs["task_type"] == "MACRO_PLAN"

                # suggest_day_theme -> AGENT_QA (Issue 68: routes cleanly through upsert_day_theme_option)
                db_day = MagicMock()
                db_day.execute = AsyncMock(
                    side_effect=[_mock_result(scalar="ev-t"), _mock_result(scalar=plan)]
                )
                db_day.commit = AsyncMock()
                app.dependency_overrides[get_db] = lambda: db_day
                r4 = await client.post(
                    "/api/v1/events/ev-t/plans/p-t/day-themes/suggest",
                    json={"day_number": 1, "suggested_theme": "Heritage & Coffee"},
                )
                assert r4.status_code == 200
                assert mock_eq.call_args.kwargs["task_type"] == "AGENT_QA"
    finally:
        app.dependency_overrides.clear()
