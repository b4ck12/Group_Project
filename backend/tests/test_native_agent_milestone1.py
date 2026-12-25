"""Unit tests for Milestone 1: Real DB context hydration, zero fake defaults, and ask_user."""

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.ai_agents.context_loader import AgentContextLoader, clean_optional_text
from app.ai_agents.dal import AgentCheckpointDAL, CheckpointRecord
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmResponse,
    ToolCall,
)
from app.ai_agents.nodes.macro_planner import MacroPlannerNode
from app.ai_agents.state import AgentPhase, AgentState
from app.ai_agents.state_machine import (
    ASK_USER_TOOL_NAME,
    TwoPhaseStateMachine,
    build_ask_user_tool,
)
from app.models.chat_message import ChatMessage
from app.models.enums import BudgetTier, ChatMessageType, ChatRole, EventRole, EventScope
from app.models.event import Event, EventMember
from app.models.room_state import RoomLiveState
from app.models.user import User
from app.worker import AgentWorkerRuntime, build_initial_agent_state


class _InMemoryDAL(AgentCheckpointDAL):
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


def _mock_result(*, scalar=None, scalars_list=None, all_rows=None):
    res = MagicMock()
    res.scalar_one_or_none.return_value = scalar
    if scalars_list is not None:
        s = MagicMock()
        s.all.return_value = scalars_list
        res.scalars.return_value = s
    if all_rows is not None:
        res.all.return_value = all_rows
    return res


def test_build_initial_agent_state_has_zero_fabricated_defaults():
    state = build_initial_agent_state("evt_blank", {})
    assert state.destination is None
    assert state.scope is None
    assert state.group_size is None
    assert state.budget_tier is None
    assert state.total_budget is None
    assert state.start_date is None
    assert state.end_date is None
    assert set(state.get_missing_macro_fields()) >= {"destination", "dates", "total_budget", "group_size"}


def test_clean_optional_text_rejects_ui_placeholders():
    assert clean_optional_text("Điểm đến mới") is None
    assert clean_optional_text("Linh hoạt") is None
    assert clean_optional_text("  ") is None
    assert clean_optional_text("Huế") == "Huế"


def test_macro_planner_guidance_never_invents_3_days_1m_or_flight():
    node = MacroPlannerNode(model=LLMModelAbstraction(providers=[]))
    state = AgentState(event_id="evt_missing", destination="Nha Trang")
    guidance = node._build_baseline_guidance(state)
    assert guidance["destination"] == "Nha Trang"
    assert guidance["duration_days"] is None
    assert guidance["total_budget"] is None
    assert guidance["suggested_transit_mode"] is None
    assert guidance["baseline_budget_breakdown"] is None
    assert "dates" in guidance["missing_fields"]
    assert "total_budget" in guidance["missing_fields"]


@pytest.mark.asyncio
async def test_context_loader_hydrates_real_db_facts():
    now = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
    event = Event(
        id="evt_real",
        name="Hue Food Trip",
        destination="Huế",
        scope=EventScope.VACATION,
        start_date=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc),
        end_date=datetime(2026, 12, 22, 0, 0, tzinfo=timezone.utc),
        total_budget=15000000,
        budget_tier=BudgetTier.MODERATE,
        macro_locked=False,
        final_locked=False,
    )
    m1 = EventMember(id="m1", event_id="evt_real", user_id="u1", role=EventRole.HOST, dietary_notes="Không ăn cay")
    u1 = User(id="u1", email="a@test.com", full_name="An", dietary_preferences={"allergies": ["shrimp"]})
    m2 = EventMember(id="m2", event_id="evt_real", user_id="u2", role=EventRole.MEMBER, dietary_notes="Ăn chay")
    u2 = User(id="u2", email="b@test.com", full_name="Binh", dietary_preferences={"vegetarian": True})
    m3 = EventMember(id="m3", event_id="evt_real", user_id="u3", role=EventRole.MEMBER, dietary_notes=None)
    u3 = User(id="u3", email="c@test.com", full_name="Chi", dietary_preferences=None)

    rls = RoomLiveState(
        event_id="evt_real",
        invite_code="HUE123",
        prep_state_json={"theme": "Ẩm thực cố đô", "dest": "Điểm đến mới"},
        plan_stage="empty",
    )
    msg = ChatMessage(
        id="c1",
        event_id="evt_real",
        user_id="u1",
        role=ChatRole.USER,
        message_type=ChatMessageType.CHAT,
        content="Nhóm mình đi tàu hỏa từ Đà Nẵng ra Huế nhé",
        metadata_={"author_name": "An"},
        created_at=now,
    )

    db = MagicMock()
    db.execute = AsyncMock(
        side_effect=[
            _mock_result(scalar=event),
            _mock_result(all_rows=[(m1, u1), (m2, u2), (m3, u3)]),
            _mock_result(scalar=rls),
            _mock_result(scalar=None),  # active plan
            _mock_result(scalars_list=[msg]),  # recent chat
        ]
    )

    snapshot = await AgentContextLoader.load_room_context(db, "evt_real")
    assert snapshot is not None
    assert snapshot.destination == "Huế"
    assert snapshot.group_size == 3
    assert snapshot.total_budget == Decimal("15000000")
    assert snapshot.prep_state == {"theme": "Ẩm thực cố đô"}  # placeholder filtered out
    assert snapshot.dietary_preferences["allergies"] == ["shrimp"]
    assert snapshot.dietary_preferences["vegetarian"] is True
    assert "Không ăn cay" in snapshot.dietary_preferences["member_dietary_notes"]
    assert len(snapshot.recent_messages) == 1

    blank = build_initial_agent_state("evt_real", {})
    hydrated = AgentContextLoader.hydrate_agent_state(blank, snapshot)
    assert hydrated.destination == "Huế"
    assert hydrated.group_size == 3
    assert hydrated.start_date == date(2026, 12, 20)
    assert hydrated.end_date == date(2026, 12, 22)
    assert hydrated.total_budget == Decimal("15000000")
    assert hydrated.budget_tier == BudgetTier.MODERATE


@pytest.mark.asyncio
async def test_ask_user_tool_pauses_state_machine_and_worker_broadcasts_question():
    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(
        return_value=LlmResponse(
            content=[
                ToolCall(
                    tool_call_id="tc_ask_1",
                    name=ASK_USER_TOOL_NAME,
                    arguments={
                        "question": "Nhóm mình dự định đi đâu, từ ngày nào đến ngày nào và ngân sách khoảng bao nhiêu ạ?",
                        "missing_fields": ["destination", "dates", "total_budget"],
                        "suggested_options": ["Đà Lạt 3N2Đ", "Huế 2N1Đ"],
                    },
                )
            ],
            usage_metadata={"input_tokens": 60, "output_tokens": 35},
        )
    )

    sm = TwoPhaseStateMachine(
        model=mock_model,
        macro_tools=[build_ask_user_tool()],
    )
    dal = _InMemoryDAL()
    runtime = AgentWorkerRuntime(
        model=mock_model,
        checkpoint_dal=dal,
        state_machine=sm,
    )

    result = await runtime.execute_task(
        event_id="evt_ask",
        task_type="GENERATE_PLAN",
        payload={"content": "Lập lịch trình giúp nhóm mình"},
    )

    assert result["event_type"] == "chat:message"
    assert result["status"] == "awaiting_user_input"
    assert result["awaiting_user_input"] is True
    assert "destination" in result["missing_fields"]
    assert "dates" in result["missing_fields"]
    assert result["suggested_options"] == ["Đà Lạt 3N2Đ", "Huế 2N1Đ"]

    saved_state = dal.snapshots["evt_ask"][-1]
    assert saved_state.phase == AgentPhase.MACRO_PLANNING
    assert saved_state.missing_fields == ["destination", "dates", "total_budget"]
    assert len(saved_state.pending_questions) == 1
    assert json.loads(json.dumps(saved_state.to_checkpoint_dict()))["missing_fields"] == [
        "destination",
        "dates",
        "total_budget",
    ]
