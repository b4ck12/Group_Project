"""
Unit and Integration Tests for TASK-303: Granular Stop Management & Ordering APIs.
Owner: Ta Quang Huy (Backend Core Dev & Two-Stage Consensus Architect).

Covers:
- PATCH /api/v1/events/{event_id}/plans/{plan_id}/stops
- Success: updates order_index, day_number, duration_minutes, and note partially, returns ordered list
- Role guard: VIEWER blocked with 403 Forbidden via require_member
- Event not found (404)
- Plan not found / IDOR protection (404)
- Finalized plan or final-locked event rejected (400)
- Stop ID not found in plan rejected (404)
"""

from unittest.mock import AsyncMock, MagicMock
import pytest
from fastapi import status
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.enums import EventRole, PlanStatus, StopStatus
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.api.v1.dependencies import require_member
from app.core.database import get_db


@pytest.fixture
def sample_event():
    return Event(
        id="evt_303_1",
        name="Chuyến đi Đà Nẵng 3N2Đ",
        macro_locked=True,
        final_locked=False,
    )


@pytest.fixture
def sample_plan():
    return Plan(
        id="pln_303_1",
        event_id="evt_303_1",
        title="Phương án 1",
        status=PlanStatus.VOTING,
    )


@pytest.fixture
def sample_stops():
    stop1 = PlanStop(
        id="stop_303_1",
        plan_id="pln_303_1",
        day_number=1,
        order_index=1,
        place_name="Bãi biển Mỹ Khê",
        duration_minutes=60,
        note="Mang đồ bơi",
        stop_status=StopStatus.INITIAL_PROPOSED,
        is_initial_stop=True,
        is_finalized_stop=False,
        up_votes=0,
        down_votes=0,
    )
    stop2 = PlanStop(
        id="stop_303_2",
        plan_id="pln_303_1",
        day_number=1,
        order_index=2,
        place_name="Cầu Rồng",
        duration_minutes=45,
        note=None,
        stop_status=StopStatus.INITIAL_PROPOSED,
        is_initial_stop=True,
        is_finalized_stop=False,
        up_votes=0,
        down_votes=0,
    )
    return [stop1, stop2]


@pytest.fixture
def member_actor():
    return EventMember(
        id="mem_303_1",
        event_id="evt_303_1",
        user_id="user_member_303",
        role=EventRole.MEMBER,
    )


@pytest.mark.asyncio
async def test_update_plan_stops_success(sample_event, sample_plan, sample_stops, member_actor):
    """
    Test partial update of stop ordering, duration, and notes:
    - Swaps order of stop_1 and stop_2
    - Updates note on stop_1 while preserving existing duration_minutes=60
    - Updates duration_minutes on stop_2
    - Returns ordered list (stop_2 first, stop_1 second)
    """
    stop1, stop2 = sample_stops

    mock_db = MagicMock()
    mock_db.execute = AsyncMock()
    mock_db.commit = AsyncMock()

    event_result = MagicMock()
    event_result.scalar_one_or_none.return_value = sample_event

    plan_result = MagicMock()
    plan_result.scalar_one_or_none.return_value = sample_plan

    existing_stops_result = MagicMock()
    existing_stops_result.scalars.return_value.all.return_value = [stop1, stop2]

    ordered_stops_result = MagicMock()
    ordered_stops_result.scalars.return_value.all.return_value = [stop2, stop1]

    mock_db.execute.side_effect = [
        event_result,
        plan_result,
        existing_stops_result,
        ordered_stops_result,
    ]

    async def override_get_db():
        yield mock_db

    async def override_require_member():
        return member_actor

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_member] = override_require_member

    try:
        payload = [
            {"id": stop1.id, "order": 2, "note": "Đi buổi chiều cho mát"},
            {"id": stop2.id, "order": 1, "duration_minutes": 90},
        ]
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": member_actor.user_id},
        ) as client:
            resp = await client.patch(
                f"/api/v1/events/{sample_event.id}/plans/{sample_plan.id}/stops",
                json=payload,
            )

            assert resp.status_code == status.HTTP_200_OK, resp.text
            data = resp.json()
            assert len(data) == 2

            # Returned list is ordered by order_index: stop2 (order 1) then stop1 (order 2)
            assert data[0]["id"] == stop2.id
            assert data[0]["order"] == 1
            assert data[0]["duration_minutes"] == 90

            assert data[1]["id"] == stop1.id
            assert data[1]["order"] == 2
            assert data[1]["note"] == "Đi buổi chiều cho mát"
            # Unset field preserved
            assert data[1]["duration_minutes"] == 60

            mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_update_plan_stops_forbidden_for_viewer():
    """
    Test that VIEWER role is blocked with 403 Forbidden via require_member.
    """
    mock_db = MagicMock()
    viewer_result = MagicMock()
    viewer_result.scalar_one_or_none.return_value = EventMember(
        id="mem_viewer_303",
        event_id="evt_303_1",
        user_id="user_viewer_303",
        role=EventRole.VIEWER,
    )
    mock_db.execute = AsyncMock(return_value=viewer_result)

    async def override_get_db():
        yield mock_db

    app.dependency_overrides[get_db] = override_get_db

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": "user_viewer_303"},
        ) as client:
            resp = await client.patch(
                "/api/v1/events/evt_303_1/plans/pln_303_1/stops",
                json=[{"id": "stop_1", "order": 1}],
            )
            assert resp.status_code == status.HTTP_403_FORBIDDEN
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_update_plan_stops_event_not_found(member_actor):
    """
    Test 404 when Event room is not found.
    """
    mock_db = MagicMock()
    event_result = MagicMock()
    event_result.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=event_result)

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
            resp = await client.patch(
                "/api/v1/events/missing_evt/plans/pln_303_1/stops",
                json=[{"id": "stop_1", "order": 1}],
            )
            assert resp.status_code == status.HTTP_404_NOT_FOUND
            assert resp.json()["detail"] == "Event room not found"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_update_plan_stops_plan_not_found(sample_event, member_actor):
    """
    Test 404 when Plan does not exist or belongs to another Event.
    """
    mock_db = MagicMock()
    event_result = MagicMock()
    event_result.scalar_one_or_none.return_value = sample_event

    plan_result = MagicMock()
    plan_result.scalar_one_or_none.return_value = None

    mock_db.execute = AsyncMock(side_effect=[event_result, plan_result])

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
            resp = await client.patch(
                f"/api/v1/events/{sample_event.id}/plans/missing_plan/stops",
                json=[{"id": "stop_1", "order": 1}],
            )
            assert resp.status_code == status.HTTP_404_NOT_FOUND
            assert resp.json()["detail"] == "Plan not found for this event"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_update_plan_stops_rejected_when_finalized(sample_event, sample_plan, member_actor):
    """
    Test 400 Bad Request when plan is FINALIZED or event is final_locked.
    """
    sample_plan.status = PlanStatus.FINALIZED

    mock_db = MagicMock()
    event_result = MagicMock()
    event_result.scalar_one_or_none.return_value = sample_event

    plan_result = MagicMock()
    plan_result.scalar_one_or_none.return_value = sample_plan

    mock_db.execute = AsyncMock(side_effect=[event_result, plan_result])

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
            resp = await client.patch(
                f"/api/v1/events/{sample_event.id}/plans/{sample_plan.id}/stops",
                json=[{"id": "stop_303_1", "order": 1}],
            )
            assert resp.status_code == status.HTTP_400_BAD_REQUEST
            assert "finalized" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_update_plan_stops_stop_not_found_in_plan(
    sample_event, sample_plan, sample_stops, member_actor
):
    """
    Test 404 when a provided stop_id does not belong to this plan.
    """
    mock_db = MagicMock()
    event_result = MagicMock()
    event_result.scalar_one_or_none.return_value = sample_event

    plan_result = MagicMock()
    plan_result.scalar_one_or_none.return_value = sample_plan

    existing_stops_result = MagicMock()
    existing_stops_result.scalars.return_value.all.return_value = sample_stops

    mock_db.execute = AsyncMock(side_effect=[event_result, plan_result, existing_stops_result])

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
            resp = await client.patch(
                f"/api/v1/events/{sample_event.id}/plans/{sample_plan.id}/stops",
                json=[{"id": "stop_belongs_to_other_plan", "order": 1}],
            )
            assert resp.status_code == status.HTTP_404_NOT_FOUND
            assert "not found in this plan" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()
