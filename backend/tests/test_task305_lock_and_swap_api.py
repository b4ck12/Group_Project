"""
Unit and Integration Tests for TASK-305:
- POST /api/v1/events/{event_id}/plans/{plan_id}/stops/{stop_id}/lock (Host stop lock + progressive unlock)
- POST /api/v1/events/{event_id}/plans/{plan_id}/stops/auto-lock (Host quick full-plan auto-lock)
- POST /api/v1/events/{event_id}/plans/{plan_id}/stops/{stop_id}/swap (Non-destructive backup swap)
Owner: Ta Quang Huy (Backend Core Dev & Two-Stage Consensus Architect).
"""

from unittest.mock import AsyncMock, MagicMock
import pytest
from fastapi import status
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.enums import EventRole, PlanStatus, StopCategory, StopStatus
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.models.vote import PlanVote
from app.api.v1.dependencies import require_host, require_member
from app.core.database import get_db


@pytest.fixture
def sample_event():
    return Event(
        id="evt_305_1",
        name="Chuyến đi Đà Nẵng 3N2Đ",
        macro_locked=True,
        final_locked=False,
    )


@pytest.fixture
def sample_plan():
    return Plan(
        id="pln_305_1",
        event_id="evt_305_1",
        title="Phương án 1",
        status=PlanStatus.VOTING,
    )


@pytest.fixture
def host_actor():
    return EventMember(
        id="mem_host_305",
        event_id="evt_305_1",
        user_id="user_host_305",
        role=EventRole.HOST,
    )


@pytest.fixture
def member_actor():
    return EventMember(
        id="mem_member_305",
        event_id="evt_305_1",
        user_id="user_member_305",
        role=EventRole.MEMBER,
    )


@pytest.mark.asyncio
async def test_lock_stop_selection_success(sample_event, sample_plan, host_actor):
    """
    Host locks a stop (picks top-voted candidate) and unlocks the next INITIAL_PROPOSED stop.
    """
    current_stop = PlanStop(
        id="stop_305_1",
        plan_id=sample_plan.id,
        day_number=1,
        order_index=1,
        place_name="Bữa trưa Ngày 1",
        stop_status=StopStatus.VOTING_OPEN,
        candidate_options=[
            {"candidate_id": "cand_a", "place_name": "Quán Bà Mua", "lat": 16.05, "lng": 108.22},
            {"candidate_id": "cand_b", "place_name": "Bún Chả Cá 109"},
        ],
    )
    next_stop = PlanStop(
        id="stop_305_2",
        plan_id=sample_plan.id,
        day_number=1,
        order_index=2,
        place_name="Cà phê chiều",
        stop_status=StopStatus.INITIAL_PROPOSED,
    )

    mock_db = MagicMock()
    mock_db.commit = AsyncMock()

    event_res = MagicMock()
    event_res.scalar_one_or_none.return_value = sample_event
    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = sample_plan
    stop_res = MagicMock()
    stop_res.scalar_one_or_none.return_value = current_stop

    vote_1 = PlanVote(
        id="v1",
        stop_id=current_stop.id,
        user_id="user_host_305",
        candidate_id="cand_a",
    )
    tally_res = MagicMock()
    tally_res.all.return_value = [(vote_1, "Huy")]

    next_res = MagicMock()
    next_res.scalar_one_or_none.return_value = next_stop

    mock_db.execute = AsyncMock(side_effect=[event_res, plan_res, stop_res, tally_res, next_res])

    async def override_get_db():
        yield mock_db

    async def override_require_host():
        return host_actor

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_host] = override_require_host

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": host_actor.user_id},
        ) as client:
            resp = await client.post(
                f"/api/v1/events/{sample_event.id}/plans/{sample_plan.id}/stops/{current_stop.id}/lock"
            )
            assert resp.status_code == status.HTTP_200_OK, resp.text
            data = resp.json()
            assert data["selected_candidate_id"] == "cand_a"
            assert data["stop_status"] == StopStatus.SELECTED_AFTER_VOTE.value
            assert data["next_unlocked_stop_id"] == next_stop.id
            assert current_stop.place_name == "Quán Bà Mua"
            assert next_stop.stop_status == StopStatus.VOTING_OPEN
            mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_lock_stop_selection_forbidden_for_non_host():
    """
    Regular MEMBER cannot lock a stop (requires Host -> 403 Forbidden).
    """
    mock_db = MagicMock()
    member_res = MagicMock()
    member_res.scalar_one_or_none.return_value = EventMember(
        id="mem_regular",
        event_id="evt_305_1",
        user_id="user_regular",
        role=EventRole.MEMBER,
    )
    mock_db.execute = AsyncMock(return_value=member_res)

    async def override_get_db():
        yield mock_db

    app.dependency_overrides[get_db] = override_get_db

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": "user_regular"},
        ) as client:
            resp = await client.post(
                "/api/v1/events/evt_305_1/plans/pln_305_1/stops/stop_305_1/lock"
            )
            assert resp.status_code == status.HTTP_403_FORBIDDEN
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_auto_lock_all_stops_success(sample_event, sample_plan, host_actor):
    """
    Host quick-locks all pending stops in a plan at once.
    """
    stop1 = PlanStop(
        id="stop_auto_1",
        plan_id=sample_plan.id,
        day_number=1,
        order_index=1,
        place_name="Trạm 1",
        stop_status=StopStatus.VOTING_OPEN,
        candidate_options=[
            {"candidate_id": "c1", "place_name": "Quán 1"},
            {"candidate_id": "c2", "place_name": "Quán 2"},
        ],
    )
    stop2 = PlanStop(
        id="stop_auto_2",
        plan_id=sample_plan.id,
        day_number=1,
        order_index=2,
        place_name="Trạm 2",
        stop_status=StopStatus.INITIAL_PROPOSED,
        candidate_options=[
            {"candidate_id": "c3", "place_name": "Quán 3"},
        ],
    )

    mock_db = MagicMock()
    mock_db.commit = AsyncMock()

    event_res = MagicMock()
    event_res.scalar_one_or_none.return_value = sample_event
    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = sample_plan
    stops_res = MagicMock()
    stops_res.scalars.return_value.all.return_value = [stop1, stop2]
    votes_res = MagicMock()
    votes_res.scalars.return_value.all.return_value = [
        PlanVote(id="v1", stop_id=stop1.id, user_id="u1", candidate_id="c2")
    ]

    mock_db.execute = AsyncMock(side_effect=[event_res, plan_res, stops_res, votes_res])

    async def override_get_db():
        yield mock_db

    async def override_require_host():
        return host_actor

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_host] = override_require_host

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": host_actor.user_id},
        ) as client:
            resp = await client.post(
                f"/api/v1/events/{sample_event.id}/plans/{sample_plan.id}/stops/auto-lock"
            )
            assert resp.status_code == status.HTTP_200_OK, resp.text
            data = resp.json()
            assert data["locked_stops_count"] == 2
            assert data["locked_stop_ids"] == ["stop_auto_1", "stop_auto_2"]
            assert stop1.selected_candidate_id == "c2"
            assert stop1.place_name == "Quán 2"
            assert stop2.selected_candidate_id == "c3"
            assert stop2.place_name == "Quán 3"
            mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_swap_plan_stop_by_target_ref_id(sample_event, sample_plan, member_actor):
    """
    Non-destructive swap using target_backup_place_ref_id marks old stop REJECTED_IN_VOTE
    and creates a new stop linked via replaced_by_stop_id.
    """
    old_stop = PlanStop(
        id="stop_old_1",
        plan_id=sample_plan.id,
        day_number=1,
        order_index=1,
        place_name="Quán Cũ",
        category=StopCategory.RESTAURANT,
        lat=16.0,
        lng=108.2,
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        backup_options=[
            {
                "option_index": 2,
                "place_name": "Quán Dự Phòng 2",
                "place_ref_id": "ref_backup_2",
                "category": StopCategory.RESTAURANT,
                "estimated_cost": 120000.0,
                "lat": 16.06,
                "lng": 108.21,
            }
        ],
    )

    mock_db = MagicMock()
    mock_db.add = MagicMock()
    mock_db.flush = AsyncMock()
    mock_db.commit = AsyncMock()

    event_res = MagicMock()
    event_res.scalar_one_or_none.return_value = sample_event
    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = sample_plan
    stop_res = MagicMock()
    stop_res.scalar_one_or_none.return_value = old_stop

    mock_db.execute = AsyncMock(side_effect=[event_res, plan_res, stop_res])

    async def override_get_db():
        yield mock_db

    async def override_require_member():
        return member_actor

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_member] = override_require_member

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": member_actor.user_id},
        ) as client:
            resp = await client.post(
                f"/api/v1/events/{sample_event.id}/plans/{sample_plan.id}/stops/{old_stop.id}/swap",
                json={"target_backup_place_ref_id": "ref_backup_2", "change_reason": "Đông quá"},
            )
            assert resp.status_code == status.HTTP_200_OK, resp.text
            data = resp.json()
            assert data["previous_stop_id"] == old_stop.id
            assert data["new_place_name"] == "Quán Dự Phòng 2"
            assert data["stop_status"] == StopStatus.SELECTED_AFTER_VOTE.value
            assert old_stop.stop_status == StopStatus.REJECTED_IN_VOTE
            assert old_stop.replaced_by_stop_id == data["new_stop_id"]
            mock_db.add.assert_called_once()
            mock_db.flush.assert_awaited_once()
            mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_swap_plan_stop_rejected_when_finalized(sample_event, sample_plan, member_actor):
    """
    Swap is rejected with 400 Bad Request when plan is already FINALIZED.
    """
    sample_plan.status = PlanStatus.FINALIZED

    mock_db = MagicMock()
    event_res = MagicMock()
    event_res.scalar_one_or_none.return_value = sample_event
    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = sample_plan
    mock_db.execute = AsyncMock(side_effect=[event_res, plan_res])

    async def override_get_db():
        yield mock_db

    async def override_require_member():
        return member_actor

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_member] = override_require_member

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": member_actor.user_id},
        ) as client:
            resp = await client.post(
                f"/api/v1/events/{sample_event.id}/plans/{sample_plan.id}/stops/stop_1/swap",
                json={"cycle_next": True},
            )
            assert resp.status_code == status.HTTP_400_BAD_REQUEST
    finally:
        app.dependency_overrides.clear()
