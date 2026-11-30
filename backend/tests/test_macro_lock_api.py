"""
Unit and Integration Tests for TASK-302: Macro Consensus Lock API (Checkpoint 1).
Owner: Ta Quang Huy (Backend Core Dev & Two-Stage Consensus Architect).

Covers:
- POST /api/v1/events/{event_id}/plans/{plan_id}/macro-lock
- Host permission requirement (require_host rejects non-hosts with 403)
- Event not found (404)
- Plan not found or does not belong to Event (404 IDOR protection)
- Event already final-locked rejects with 400
- Success: sets event.macro_locked = True, plan.status = VOTING, returns MacroLockResponse
"""

from unittest.mock import AsyncMock, MagicMock
import pytest
from fastapi import status
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.enums import EventRole, PlanStatus
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.api.v1.dependencies import require_host
from app.core.database import get_db


@pytest.fixture
def sample_event():
    return Event(
        id="evt_macro_123",
        name="Chuyến đi Đà Nẵng 3N2Đ",
        macro_locked=False,
        final_locked=False,
    )


@pytest.fixture
def sample_plan():
    return Plan(
        id="pln_macro_456",
        event_id="evt_macro_123",
        title="Phương án 1: Thong thả ngắm cảnh & Ẩm thực",
        status=PlanStatus.INITIAL,
        macro_roadmap=[
            {"day": 1, "theme": "Check-in & Biển Mỹ Khê", "area": "Sơn Trà"},
            {"day": 2, "theme": "Khám phá Bà Nà Hills", "area": "Hòa Vang"},
        ],
    )


@pytest.fixture
def host_member():
    return EventMember(
        id="mem_host_123",
        event_id="evt_macro_123",
        user_id="user_host_1",
        role=EventRole.HOST,
    )


@pytest.fixture
def regular_member():
    return EventMember(
        id="mem_regular_123",
        event_id="evt_macro_123",
        user_id="user_member_1",
        role=EventRole.MEMBER,
    )


# =====================================================================
# Unit / Mock Integration Tests for macro_lock_plan Endpoint
# =====================================================================

@pytest.mark.asyncio
async def test_macro_lock_success(sample_event, sample_plan, host_member):
    """
    Test successful macro-lock by host:
    - Event.macro_locked becomes True
    - Plan.status becomes PlanStatus.VOTING
    - Returns 200 with MacroLockResponse containing parsed roadmap_themes
    """
    mock_db = MagicMock()
    mock_db.execute = AsyncMock()
    mock_db.commit = AsyncMock()
    mock_db.refresh = AsyncMock()

    # Query 1 returns Event, Query 2 returns Plan
    event_result = MagicMock()
    event_result.scalar_one_or_none.return_value = sample_event

    plan_result = MagicMock()
    plan_result.scalar_one_or_none.return_value = sample_plan

    mock_db.execute.side_effect = [event_result, plan_result]

    async def override_get_db():
        yield mock_db

    async def override_require_host():
        return host_member

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_host] = override_require_host

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": "user_host_1"},
        ) as client:
            resp = await client.post(
                f"/api/v1/events/{sample_event.id}/plans/{sample_plan.id}/macro-lock"
            )

            assert resp.status_code == status.HTTP_200_OK, resp.text
            data = resp.json()
            assert data["event_id"] == sample_event.id
            assert data["macro_locked"] is True
            assert data["locked_at"] is not None
            assert len(data["roadmap_themes"]) == 2
            assert data["roadmap_themes"][0]["day"] == 1
            assert data["roadmap_themes"][0]["theme"] == "Check-in & Biển Mỹ Khê"

            # Assert database mutations
            assert sample_event.macro_locked is True
            assert sample_plan.status == PlanStatus.VOTING
            assert sample_plan.locked_at is not None
            mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_macro_lock_forbidden_for_non_host():
    """
    Test that non-host member receives 403 Forbidden via require_host dependency.
    """
    mock_db = MagicMock()

    async def override_get_db():
        yield mock_db

    # Real require_host dependency logic test
    mock_membership_result = MagicMock()
    mock_membership_result.scalar_one_or_none.return_value = EventMember(
        id="mem_non_host",
        event_id="evt_test",
        user_id="user_non_host",
        role=EventRole.MEMBER,
    )
    mock_db.execute = AsyncMock(return_value=mock_membership_result)

    app.dependency_overrides[get_db] = override_get_db

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": "user_non_host"},
        ) as client:
            resp = await client.post("/api/v1/events/evt_test/plans/pln_1/macro-lock")
            assert resp.status_code == status.HTTP_403_FORBIDDEN
            assert "This action requires Host privileges" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_macro_lock_event_not_found(sample_plan, host_member):
    """
    Test 404 when Event is not found in database.
    """
    mock_db = MagicMock()
    mock_db.execute = AsyncMock()

    event_result = MagicMock()
    event_result.scalar_one_or_none.return_value = None
    mock_db.execute.return_value = event_result

    async def override_get_db():
        yield mock_db

    async def override_require_host():
        return host_member

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_host] = override_require_host

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": "user_host_1"},
        ) as client:
            resp = await client.post(
                f"/api/v1/events/non_existent_evt/plans/{sample_plan.id}/macro-lock"
            )
            assert resp.status_code == status.HTTP_404_NOT_FOUND
            assert resp.json()["detail"] == "Event room not found"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_macro_lock_rejected_when_already_final_locked(sample_event, sample_plan, host_member):
    """
    Test 400 Bad Request when Event.final_locked is already True.
    """
    sample_event.final_locked = True

    mock_db = MagicMock()
    mock_db.execute = AsyncMock()

    event_result = MagicMock()
    event_result.scalar_one_or_none.return_value = sample_event
    mock_db.execute.return_value = event_result

    async def override_get_db():
        yield mock_db

    async def override_require_host():
        return host_member

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_host] = override_require_host

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": "user_host_1"},
        ) as client:
            resp = await client.post(
                f"/api/v1/events/{sample_event.id}/plans/{sample_plan.id}/macro-lock"
            )
            assert resp.status_code == status.HTTP_400_BAD_REQUEST
            assert "already final-locked" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_macro_lock_plan_not_found_or_idor(sample_event, host_member):
    """
    Test 404 when Plan does not exist or does not belong to the Event (IDOR protection).
    """
    mock_db = MagicMock()
    mock_db.execute = AsyncMock()

    event_result = MagicMock()
    event_result.scalar_one_or_none.return_value = sample_event

    plan_result = MagicMock()
    plan_result.scalar_one_or_none.return_value = None

    mock_db.execute.side_effect = [event_result, plan_result]

    async def override_get_db():
        yield mock_db

    async def override_require_host():
        return host_member

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_host] = override_require_host

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": "user_host_1"},
        ) as client:
            resp = await client.post(
                f"/api/v1/events/{sample_event.id}/plans/non_existent_plan/macro-lock"
            )
            assert resp.status_code == status.HTTP_404_NOT_FOUND
            assert "Plan not found for this event" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()
