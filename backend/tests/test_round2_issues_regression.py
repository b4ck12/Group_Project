"""Regression tests for Round 2 live-demo issues (Issues 30, 32, 36, 37, 38, 39, 41)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from typing import Any, List
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import status
from httpx import ASGITransport, AsyncClient
import pytest

from app.ai_agents.context_loader import (
    AgentContextLoader,
    RoomChatHistoryItem,
    RoomContextSnapshot,
    RoomMemberContext,
)
from app.ai_agents.model_abstraction import LlmRequest, LlmResponse, Message, ToolCall
from app.ai_agents.state import AgentState, PlaceStopDTO
from app.ai_agents.toolkits import _sort_stops_chronologically
from app.api.v1.dependencies import require_host, require_member
from app.core.database import get_db
from app.main import app
from app.models.enums import EventRole, PlanStatus, StopCategory, StopStatus, TimeSlot
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.room_state import RoomLiveState
from app.models.stop import PlanStop
from app.models.vote import PlanVote
from app.services.plan_history_service import PlanHistoryService, _sort_stops
from app.worker import AgentWorkerRuntime, DEFAULT_QA_INSTRUCTIONS


class _CapturingModel:
    """Stub LLM model capturing LlmRequest payloads and returning scripted responses."""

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


@pytest.mark.asyncio
async def test_issue_30_qa_prompt_includes_members_and_speaker_prefixes() -> None:
    """Issue 30: AGENT_QA prompt includes room members and [SpeakerName] chat prefixes."""
    captured_model = _CapturingModel(
        [
            LlmResponse(
                content=[Message(role="assistant", content="Phòng có 2 thành viên: Duong và Tung.")],
                provider="deepseek",
                model="deepseek-chat",
            )
        ]
    )
    mock_dal = MagicMock()
    mock_dal.load_latest_state = AsyncMock(return_value=None)

    snapshot = RoomContextSnapshot(
        event_id="evt_r2_30",
        event_name="Đi chơi",
        destination="Tam Đảo",
        group_size=2,
        members=[
            RoomMemberContext(user_id="u1", full_name="Duong", role="HOST"),
            RoomMemberContext(user_id="u2", full_name="Tung", role="MEMBER", dietary_notes="Không ăn cay"),
        ],
        recent_messages=[
            RoomChatHistoryItem(id="m1", role="USER", author_name="Tung", content="Ơ tưởng đi Ba Vì?"),
            RoomChatHistoryItem(id="m2", role="USER", author_name="Duong", content="@TripMate Bạn có biết tên các member không?"),
        ],
    )

    runtime = AgentWorkerRuntime(
        model=captured_model,  # type: ignore[arg-type]
        checkpoint_dal=mock_dal,
    )

    with patch.object(
        runtime,
        "_hydrate_state_from_db",
        new=AsyncMock(
            side_effect=lambda _eid, st: AgentContextLoader.hydrate_agent_state(st, snapshot)
        ),
    ):
        res = await runtime.execute_task(
            event_id="evt_r2_30",
            task_type="AGENT_QA",
            payload={
                "content": "@TripMate Bạn có biết tên các member không?",
                "author_name": "Duong",
            },
        )

    assert res["status"] == "completed"
    assert len(captured_model.requests) == 1
    req = captured_model.requests[0]

    # Verify members list is present in Real Room Context JSON
    ctx_instruction = next(i for i in req.instructions if i.startswith("Real Room Context:"))
    ctx_json = json.loads(ctx_instruction.split("Real Room Context:\n", 1)[1])
    assert isinstance(ctx_json["members"], list)
    assert [m["full_name"] for m in ctx_json["members"]] == ["Duong", "Tung"]

    # Verify user chat messages carry [SpeakerName]: prefix
    user_texts = [
        item.content for item in req.contents if isinstance(item, Message) and item.role == "user"
    ]
    assert any("[Tung]: Ơ tưởng đi Ba Vì?" in t for t in user_texts)
    assert any("[Duong]:" in t for t in user_texts)


@pytest.mark.asyncio
async def test_issue_32_qa_update_trip_facts_persists_to_room_db() -> None:
    """Issue 32: AGENT_QA can call update_trip_facts and sync confirmed facts to DB, and instructions forbid fake save claims."""
    assert "NEVER claim that you updated, saved, or persisted" in DEFAULT_QA_INSTRUCTIONS

    captured_model = _CapturingModel(
        [
            LlmResponse(
                content=[
                    ToolCall(
                        tool_call_id="tc_update_1",
                        name="update_trip_facts",
                        arguments={
                            "destination": "Tam Đảo",
                            "origin_city": "Hà Nội",
                            "transit_mode": "NONE",
                            "duration_days": 2,
                        },
                    )
                ],
                provider="deepseek",
                model="deepseek-chat",
            ),
            LlmResponse(
                content=[
                    Message(
                        role="assistant",
                        content="Mình đã cập nhật điểm đến Tam Đảo, xuất phát từ Hà Nội (tự túc xe máy), 2 ngày 1 đêm.",
                    )
                ],
                provider="deepseek",
                model="deepseek-chat",
            ),
        ]
    )
    mock_dal = MagicMock()
    mock_dal.load_latest_state = AsyncMock(return_value=None)

    sync_called: List[AgentState] = []

    class _FakePersistence:
        async def sync_confirmed_facts_to_room(self, _db: Any, _eid: str, state: AgentState) -> bool:
            sync_called.append(state)
            return True

        async def persist_agent_chat_reply(self, _db: Any, _eid: str, _content: str, **_kw: Any) -> Any:
            return MagicMock(id="msg_qa_32")

    class _FakeSessionCtx:
        async def __aenter__(self) -> Any:
            return MagicMock()

        async def __aexit__(self, *_args: Any) -> None:
            return None

    runtime = AgentWorkerRuntime(
        model=captured_model,  # type: ignore[arg-type]
        checkpoint_dal=mock_dal,
        plan_persistence=_FakePersistence(),  # type: ignore[arg-type]
        session_factory=lambda: _FakeSessionCtx(),
    )
    with patch.object(runtime, "_hydrate_state_from_db", new=AsyncMock(side_effect=lambda _eid, st: st)):
        res = await runtime.execute_task(
            event_id="evt_r2_32",
            task_type="AGENT_QA",
            payload={"content": "@TripMate cập nhật đi Tam Đảo 2N1Đ từ Hà Nội tự lái"},
        )

    assert res["status"] == "completed"
    assert len(sync_called) == 1
    assert sync_called[0].destination == "Tam Đảo"
    assert sync_called[0].origin_city == "Hà Nội"
    assert any("update_trip_facts -> ok" in t for t in res["agentTrace"])


@pytest.mark.asyncio
async def test_issue_36_suggest_stop_candidate_seeds_original_and_broadcasts_ws() -> None:
    """Issue 36: suggest_stop_candidate seeds original AI stop as Candidate #1 when empty and broadcasts plan:updated."""
    member = EventMember(
        id="mem_r2_36",
        event_id="evt_r2_36",
        user_id="user_duong",
        role=EventRole.MEMBER,
    )
    plan = Plan(
        id="pln_r2_36",
        event_id="evt_r2_36",
        version_number=1,
        title="Tam Đảo 2N1Đ",
        status=PlanStatus.VOTING,
    )
    stop = PlanStop(
        id="stop_r2_36",
        plan_id="pln_r2_36",
        day_number=1,
        order_index=0,
        place_name="Nhà Hàng Tuấn Hương Tam Đảo",
        place_ref_id="ChIJ_tuan_huong",
        category=StopCategory.RESTAURANT,
        address="Trung tâm Tam Đảo",
        lat=21.4567,
        lng=105.6458,
        estimated_cost=Decimal("120000"),
        note="Đặc sản gà đồi & su su",
        candidate_options=[],
    )

    mock_db = MagicMock()
    mock_db.commit = AsyncMock()
    ev_res = MagicMock()
    ev_res.scalar_one_or_none.return_value = "evt_r2_36"
    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = plan
    stop_res = MagicMock()
    stop_res.scalar_one_or_none.return_value = stop
    mock_db.execute = AsyncMock(side_effect=[ev_res, plan_res, stop_res])

    async def override_get_db():
        yield mock_db

    async def override_require_member():
        return member

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_member] = override_require_member

    try:
        with patch(
            "app.api.v1.plans.room_socket_manager.broadcast_event",
            new=AsyncMock(),
        ) as mock_broadcast:
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
                headers={"X-User-Id": member.user_id},
            ) as client:
                resp = await client.post(
                    f"/api/v1/events/evt_r2_36/plans/{plan.id}/stops/{stop.id}/candidates/suggest",
                    json={
                        "place_name": "Quán Gió Tam Đảo",
                        "place_ref_id": "ChIJQuanGioTamDao36",
                        "category": "CAFE",
                    },
                )
            assert resp.status_code == status.HTTP_200_OK, resp.text
            assert len(stop.candidate_options) == 2
            assert stop.candidate_options[0]["place_name"] == "Nhà Hàng Tuấn Hương Tam Đảo"
            assert stop.candidate_options[0]["place_ref_id"] == "ChIJ_tuan_huong"
            assert stop.candidate_options[1]["place_name"] == "Quán Gió Tam Đảo"

            mock_broadcast.assert_awaited_once()
            _, kwargs = mock_broadcast.call_args
            assert kwargs["room_id"] == "evt_r2_36"
            assert kwargs["event_type"] == "plan:updated"
            assert kwargs["payload"]["action"] == "stop_candidate_suggested"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_issue_37_and_38_vote_and_lock_broadcast_and_hydrate_votes() -> None:
    """Issues 37 & 38: voting & locking broadcast plan:updated and PlanHistoryService hydrates persisted candidate votes."""
    event = Event(id="evt_r2_37", name="Tam Đảo", macro_locked=True, final_locked=False)
    plan = Plan(
        id="pln_r2_37",
        event_id="evt_r2_37",
        version_number=1,
        title="Tam Đảo",
        status=PlanStatus.VOTING,
        is_ai_generated=True,
        is_active=True,
        created_at=datetime(2026, 12, 25, 2, 0, tzinfo=timezone.utc),
    )
    stop = PlanStop(
        id="stop_r2_37",
        plan_id="pln_r2_37",
        day_number=1,
        order_index=1,
        place_name="Nhà Hàng Tuấn Hương",
        stop_status=StopStatus.VOTING_OPEN,
        is_initial_stop=True,
        is_finalized_stop=False,
        up_votes=0,
        down_votes=0,
        candidate_options=[
            {
                "candidate_id": "orig_1",
                "place_name": "Nhà Hàng Tuấn Hương",
                "place_ref_id": "ChIJ_th",
                "category": "RESTAURANT",
            },
            {
                "candidate_id": "cand_2",
                "place_name": "Quán Gió Tam Đảo",
                "place_ref_id": "user_cand_2",
                "category": "CAFE",
            },
        ],
    )
    plan.stops = [stop]

    # Verify PlanHistoryService hydrates PlanVote voters onto candidate_options
    ev_exists = MagicMock()
    ev_exists.scalar_one_or_none.return_value = "evt_r2_37"
    plans_res = MagicMock()
    plans_res.scalars.return_value.all.return_value = [plan]
    vote_row = PlanVote(
        id="v_r2_1",
        stop_id=stop.id,
        user_id="u_tung",
        candidate_id="cand_2",
        candidate_name="Quán Gió Tam Đảo",
    )
    votes_res = MagicMock()
    votes_res.all.return_value = [(vote_row, "Tung")]

    db_hist = MagicMock()
    db_hist.execute = AsyncMock(side_effect=[ev_exists, plans_res, votes_res])
    listed = await PlanHistoryService.list_event_plans(db_hist, "evt_r2_37")
    assert len(listed) == 1
    cands = listed[0].stops[0].candidate_options
    assert cands is not None
    assert cands[0].votes == []
    assert cands[1].votes == ["Tung"]

    # Verify POST /vote broadcasts plan:updated via room_socket_manager
    member = EventMember(id="m1", event_id="evt_r2_37", user_id="u_tung", role=EventRole.MEMBER)
    mock_db = MagicMock()
    mock_db.commit = AsyncMock()
    r_ev = MagicMock()
    r_ev.scalar_one_or_none.return_value = event
    r_pl = MagicMock()
    r_pl.scalar_one_or_none.return_value = plan
    r_st = MagicMock()
    r_st.scalar_one_or_none.return_value = stop
    r_up = MagicMock()
    r_ta = MagicMock()
    r_ta.all.return_value = [(vote_row, "Tung")]
    r_el = MagicMock()
    r_el.scalar_one.return_value = 2
    mock_db.execute = AsyncMock(side_effect=[r_ev, r_pl, r_st, r_up, r_ta, r_el])

    async def override_get_db():
        yield mock_db

    async def override_require_member():
        return member

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_member] = override_require_member
    try:
        with patch(
            "app.api.v1.votes.room_socket_manager.broadcast_event",
            new=AsyncMock(),
        ) as mock_vote_ws:
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
                headers={"X-User-Id": member.user_id},
            ) as client:
                resp = await client.post(
                    f"/api/v1/events/{event.id}/plans/{plan.id}/stops/{stop.id}/vote",
                    json={"candidate_id": "cand_2"},
                )
            assert resp.status_code == status.HTTP_200_OK, resp.text
            mock_vote_ws.assert_awaited_once()
            _, kw = mock_vote_ws.call_args
            assert kw["event_type"] == "plan:updated"
            assert kw["payload"]["action"] == "stop_voted"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_issue_39_final_lock_updates_room_stage_and_broadcasts_ws() -> None:
    """Issue 39: final_lock_plan updates RoomLiveState.plan_stage='finalized' and broadcasts WS events."""
    event = Event(id="evt_r2_39", name="Tam Đảo", macro_locked=True, final_locked=False)
    v1 = Plan(
        id="pln_r2_39",
        event_id="evt_r2_39",
        version_number=1,
        title="Tam Đảo 2N1Đ",
        status=PlanStatus.VOTING,
        is_ai_generated=True,
        is_active=True,
    )
    rls = RoomLiveState(
        event_id="evt_r2_39",
        invite_code="TM-393939",
        invite_policy="OPEN_FRIENDS",
        plan_stage="detailed",
    )
    host = EventMember(id="h1", event_id="evt_r2_39", user_id="u_host", role=EventRole.HOST)

    mock_db = MagicMock()
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock()
    r_ev = MagicMock()
    r_ev.scalar_one_or_none.return_value = event
    r_pl = MagicMock()
    r_pl.scalar_one_or_none.return_value = v1
    r_stops = MagicMock()
    r_stops.scalars.return_value.all.return_value = []
    r_rls = MagicMock()
    r_rls.scalar_one_or_none.return_value = rls
    mock_db.execute = AsyncMock(side_effect=[r_ev, r_pl, r_stops, r_rls])

    async def override_get_db():
        yield mock_db

    async def override_require_host():
        return host

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_host] = override_require_host
    try:
        with patch(
            "app.api.v1.plans.room_socket_manager.broadcast_event",
            new=AsyncMock(),
        ) as mock_ws:
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
                headers={"X-User-Id": host.user_id},
            ) as client:
                resp = await client.post(
                    f"/api/v1/events/{event.id}/plans/{v1.id}/final-lock",
                    json={},
                )
            assert resp.status_code == status.HTTP_200_OK, resp.text
            assert rls.plan_stage == "finalized"
            event_types = [call.kwargs["event_type"] for call in mock_ws.call_args_list]
            assert "plan:updated" in event_types
            assert "room:state_updated" in event_types
    finally:
        app.dependency_overrides.clear()


def test_issue_41_chronological_stop_sorting_preserves_time_order() -> None:
    """Issue 41: Stops with inverted order_index (19:45 before 18:00) sort chronologically with monotonic order_index."""
    late_stop = PlaceStopDTO(
        day_number=1,
        stop_date=date(2026, 12, 26),
        time_slot=TimeSlot.EVENING,
        order_index=1,
        place_name="Quảng trường Tam Đảo",
        place_ref_id="ChIJ_quang_truong",
        address="Trung tâm Tam Đảo",
        category=StopCategory.ATTRACTION,
        lat=21.4567,
        lng=105.6458,
        duration_minutes=105,
        start_time=datetime(2026, 12, 26, 12, 45, tzinfo=timezone.utc),  # 19:45 VN
        end_time=datetime(2026, 12, 26, 14, 30, tzinfo=timezone.utc),
    )
    earlier_stop = PlaceStopDTO(
        day_number=1,
        stop_date=date(2026, 12, 26),
        time_slot=TimeSlot.EVENING,
        order_index=2,
        place_name="Nhà Hàng Thông Đỏ Tam Đảo",
        place_ref_id="ChIJ_thong_do",
        address="Thị trấn Tam Đảo",
        category=StopCategory.RESTAURANT,
        lat=21.4560,
        lng=105.6450,
        duration_minutes=90,
        start_time=datetime(2026, 12, 26, 11, 0, tzinfo=timezone.utc),  # 18:00 VN
        end_time=datetime(2026, 12, 26, 12, 30, tzinfo=timezone.utc),
    )

    sorted_dtos = _sort_stops_chronologically([late_stop, earlier_stop])
    assert [s.place_name for s in sorted_dtos] == [
        "Nhà Hàng Thông Đỏ Tam Đảo",
        "Quảng trường Tam Đảo",
    ]
    assert [s.order_index for s in sorted_dtos] == [1, 2]

    # Also verify PlanHistoryService._sort_stops sorts ORM PlanStops chronologically
    orm_late = PlanStop(
        id="s_late",
        plan_id="p1",
        day_number=1,
        order_index=0,
        place_name="Quảng trường Tam Đảo",
        start_time=datetime(2026, 12, 26, 12, 45, tzinfo=timezone.utc),
    )
    orm_early = PlanStop(
        id="s_early",
        plan_id="p1",
        day_number=1,
        order_index=1,
        place_name="Nhà Hàng Thông Đỏ Tam Đảo",
        start_time=datetime(2026, 12, 26, 11, 0, tzinfo=timezone.utc),
    )
    sorted_orm = _sort_stops([orm_late, orm_early])
    assert [s.place_name for s in sorted_orm] == [
        "Nhà Hàng Thông Đỏ Tam Đảo",
        "Quảng trường Tam Đảo",
    ]
