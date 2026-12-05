"""
Unit and Integration Tests for TASK-306:
Final Plan Confirmation & Auto-Clone Snapshot API (Consensus Checkpoint 2).
Owner: Ta Quang Huy (Backend Core Dev & Two-Stage Consensus Architect).

Covers:
- POST /api/v1/events/{event_id}/plans/{plan_id}/final-lock
- Deep-copy snapshot: v1 frozen (is_active=False), v2 created (FINALIZED, version+1, parent_plan_id=v1.id)
- Stops cloned via new INSERTs (new IDs, is_finalized_stop=True, FINALIZED_LOCKED), v1 stops untouched
- Budget recalculated accurately from valid stops
- Role guard: regular MEMBER rejected with 403 Forbidden
- State guards: rejects already final-locked event (400) or INITIAL plan (400)
- Anti-IDOR / Not Found: missing Event or Plan rejected with 404
"""

from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
import pytest
from fastapi import status
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.enums import EventRole, PlanStatus, StopCategory, StopStatus
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.api.v1.dependencies import require_host
from app.core.database import get_db


@pytest.fixture
def sample_event():
    return Event(
        id="evt_306_1",
        name="Chuyến đi Đà Nẵng 3N2Đ",
        macro_locked=True,
        final_locked=False,
    )


@pytest.fixture
def sample_v1_plan():
    return Plan(
        id="pln_v1_306",
        event_id="evt_306_1",
        version_number=1,
        title="Lịch trình Đà Nẵng",
        status=PlanStatus.VOTING,
        is_ai_generated=True,
        is_active=True,
        macro_roadmap=[{"day": 1, "theme": "Biển & Ẩm thực"}],
    )


@pytest.fixture
def sample_valid_stops():
    stop1 = PlanStop(
        id="stop_v1_1",
        plan_id="pln_v1_306",
        day_number=1,
        order_index=1,
        place_name="Quán Bà Mua",
        place_ref_id="ChIJ_ba_mua",
        category=StopCategory.RESTAURANT,
        lat=16.05,
        lng=108.22,
        estimated_cost=Decimal("150000"),
        transit_cost=Decimal("50000"),
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        is_initial_stop=True,
        is_finalized_stop=False,
        up_votes=3,
        down_votes=0,
    )
    stop2 = PlanStop(
        id="stop_v1_2",
        plan_id="pln_v1_306",
        day_number=1,
        order_index=2,
        place_name="Cầu Rồng",
        place_ref_id="ChIJ_cau_rong",
        category=StopCategory.ATTRACTION,
        lat=16.06,
        lng=108.23,
        estimated_cost=Decimal("200000"),
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        is_initial_stop=True,
        is_finalized_stop=False,
        up_votes=4,
        down_votes=0,
    )
    return [stop1, stop2]


@pytest.fixture
def host_actor():
    return EventMember(
        id="mem_host_306",
        event_id="evt_306_1",
        user_id="user_host_306",
        role=EventRole.HOST,
    )


@pytest.mark.asyncio
async def test_final_lock_success_clones_v2_and_freezes_v1(
    sample_event, sample_v1_plan, sample_valid_stops, host_actor
):
    """
    Host final-locks Plan v1:
    - v1 becomes is_active=False, its original stops STILL keep plan_id == v1.id
    - v2 is created with version_number=2, parent_plan_id=v1.id, status=FINALIZED
    - v2 stops are brand-new rows with is_finalized_stop=True, FINALIZED_LOCKED
    - event.final_locked becomes True
    - total_budget = 150000 + 50000 + 200000 = 400000
    """
    mock_db = MagicMock()
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock()

    event_res = MagicMock()
    event_res.scalar_one_or_none.return_value = sample_event

    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = sample_v1_plan

    stops_res = MagicMock()
    stops_res.scalars.return_value.all.return_value = sample_valid_stops

    mock_db.execute = AsyncMock(side_effect=[event_res, plan_res, stops_res])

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
                f"/api/v1/events/{sample_event.id}/plans/{sample_v1_plan.id}/final-lock",
                json={},
            )
            assert resp.status_code == status.HTTP_200_OK, resp.text
            data = resp.json()

            # Verify v2 Plan attributes
            assert data["id"] != sample_v1_plan.id
            assert data["version_number"] == 2
            assert data["parent_plan_id"] == sample_v1_plan.id
            assert data["status"] == PlanStatus.FINALIZED.value
            assert data["is_active"] is True
            assert Decimal(str(data["total_budget"])) == Decimal("400000")

            # Verify cloned stops on v2 are brand-new records
            assert len(data["stops"]) == 2
            for idx, cloned_stop in enumerate(data["stops"]):
                orig_stop = sample_valid_stops[idx]
                assert cloned_stop["id"] != orig_stop.id
                assert cloned_stop["plan_id"] == data["id"]
                assert cloned_stop["place_name"] == orig_stop.place_name
                assert cloned_stop["is_finalized_stop"] is True
                assert cloned_stop["is_initial_stop"] is False
                assert cloned_stop["stop_status"] == StopStatus.FINALIZED_LOCKED.value
                # Original stop MUST remain untouched on v1 (immutability guarantee)
                assert orig_stop.plan_id == sample_v1_plan.id

            # Verify v1 frozen & event final_locked
            assert sample_v1_plan.is_active is False
            assert sample_v1_plan.locked_at is not None
            assert sample_event.final_locked is True
            mock_db.add.assert_called_once()
            mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_final_lock_forbidden_for_regular_member():
    """
    Regular MEMBER receives 403 Forbidden via require_host.
    """
    mock_db = MagicMock()
    member_res = MagicMock()
    member_res.scalar_one_or_none.return_value = EventMember(
        id="mem_reg_306",
        event_id="evt_306_1",
        user_id="user_reg_306",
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
            headers={"X-User-Id": "user_reg_306"},
        ) as client:
            resp = await client.post(
                "/api/v1/events/evt_306_1/plans/pln_v1_306/final-lock"
            )
            assert resp.status_code == status.HTTP_403_FORBIDDEN
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_final_lock_rejected_when_already_final_locked(
    sample_event, sample_v1_plan, host_actor
):
    """
    Returns 400 Bad Request if event.final_locked is already True.
    """
    sample_event.final_locked = True

    mock_db = MagicMock()
    event_res = MagicMock()
    event_res.scalar_one_or_none.return_value = sample_event
    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = sample_v1_plan
    mock_db.execute = AsyncMock(side_effect=[event_res, plan_res])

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
                f"/api/v1/events/{sample_event.id}/plans/{sample_v1_plan.id}/final-lock"
            )
            assert resp.status_code == status.HTTP_400_BAD_REQUEST
            assert "already final-locked" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_final_lock_rejected_when_plan_still_initial(
    sample_event, sample_v1_plan, host_actor
):
    """
    Returns 400 Bad Request if plan is still in INITIAL status (not macro-locked yet).
    """
    sample_v1_plan.status = PlanStatus.INITIAL

    mock_db = MagicMock()
    event_res = MagicMock()
    event_res.scalar_one_or_none.return_value = sample_event
    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = sample_v1_plan
    mock_db.execute = AsyncMock(side_effect=[event_res, plan_res])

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
                f"/api/v1/events/{sample_event.id}/plans/{sample_v1_plan.id}/final-lock"
            )
            assert resp.status_code == status.HTTP_400_BAD_REQUEST
            assert "VOTING status" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_final_lock_plan_not_found(sample_event, host_actor):
    """
    Returns 404 Not Found when Plan does not exist or belongs to another Event.
    """
    mock_db = MagicMock()
    event_res = MagicMock()
    event_res.scalar_one_or_none.return_value = sample_event
    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(side_effect=[event_res, plan_res])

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
                f"/api/v1/events/{sample_event.id}/plans/missing_plan/final-lock"
            )
            assert resp.status_code == status.HTTP_404_NOT_FOUND
            assert "Plan not found" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()
