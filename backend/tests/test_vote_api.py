"""
Unit and Integration Tests for TASK-304: Candidate Stop Voting API (Multi-Choice Poll).
Owner: Ta Quang Huy (Backend Core Dev & Two-Stage Consensus Architect).

Covers:
- POST /api/v1/events/{event_id}/plans/{plan_id}/stops/{stop_id}/vote
- GET /api/v1/events/{event_id}/plans/{plan_id}/votes
- Atomic UPSERT execution and candidate vote tallying (preserving 0-vote options)
- Role guards: require_member blocks VIEWER (403); get_event_membership blocks non-members (403)
- State guards: rejects voting when plan is INITIAL or FINALIZED (400)
- Validation: rejects unknown candidate_id (400) and missing stop/plan (404)
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
import pytest
from fastapi import status
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.enums import EventRole, PlanStatus, StopStatus
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.models.vote import PlanVote
from app.api.v1.dependencies import get_event_membership, require_member
from app.core.database import get_db


@pytest.fixture
def sample_event():
    return Event(
        id="evt_304_1",
        name="Chuyến đi Đà Nẵng 3N2Đ",
        macro_locked=True,
        final_locked=False,
    )


@pytest.fixture
def sample_plan():
    return Plan(
        id="pln_304_1",
        event_id="evt_304_1",
        title="Phương án 1",
        status=PlanStatus.VOTING,
    )


@pytest.fixture
def sample_stop():
    return PlanStop(
        id="stop_304_1",
        plan_id="pln_304_1",
        day_number=1,
        order_index=1,
        place_name="Bữa trưa Ngày 1",
        stop_status=StopStatus.VOTING_OPEN,
        candidate_options=[
            {"candidate_id": "cand_ba_mua", "place_name": "Quán Bà Mua"},
            {"candidate_id": "cand_bun_cha_ca", "place_name": "Bún Chả Cá 109"},
            {"candidate_id": "cand_be_man", "place_name": "Hải Sản Bé Mặn"},
        ],
    )


@pytest.fixture
def member_actor():
    return EventMember(
        id="mem_304_1",
        event_id="evt_304_1",
        user_id="user_huy",
        role=EventRole.MEMBER,
    )


@pytest.mark.asyncio
async def test_vote_stop_candidate_success(sample_event, sample_plan, sample_stop, member_actor):
    """
    Test casting a candidate vote succeeds:
    - Executes Event, Plan, PlanStop checks + UPSERT + Commit + Tally query
    - Returns 200 OK with StopVoteResponse aggregating votes_count & voters
    """
    mock_db = MagicMock()
    mock_db.execute = AsyncMock()
    mock_db.commit = AsyncMock()

    event_result = MagicMock()
    event_result.scalar_one_or_none.return_value = sample_event

    plan_result = MagicMock()
    plan_result.scalar_one_or_none.return_value = sample_plan

    stop_result = MagicMock()
    stop_result.scalar_one_or_none.return_value = sample_stop

    upsert_result = MagicMock()

    vote_1 = PlanVote(
        id="vote_1",
        stop_id=sample_stop.id,
        user_id="user_huy",
        candidate_id="cand_ba_mua",
        candidate_name="Quán Bà Mua",
        comment="Gần biển",
    )
    vote_2 = PlanVote(
        id="vote_2",
        stop_id=sample_stop.id,
        user_id="user_lan_vy",
        candidate_id="cand_bun_cha_ca",
        candidate_name="Bún Chả Cá 109",
    )
    tally_result = MagicMock()
    tally_result.all.return_value = [
        (vote_1, "Tạ Quang Huy"),
        (vote_2, "Lan Vy"),
    ]

    eligible_result = MagicMock()
    eligible_result.scalar_one.return_value = 3

    mock_db.execute.side_effect = [
        event_result,
        plan_result,
        stop_result,
        upsert_result,
        tally_result,
        eligible_result,
    ]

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
                f"/api/v1/events/{sample_event.id}/plans/{sample_plan.id}/stops/{sample_stop.id}/vote",
                json={"candidate_id": "cand_ba_mua", "comment": "Gần biển"},
            )

            assert resp.status_code == status.HTTP_200_OK, resp.text
            data = resp.json()
            assert data["stop_id"] == sample_stop.id
            assert len(data["candidates"]) == 3

            assert data["candidates"][0]["candidate_id"] == "cand_ba_mua"
            assert data["candidates"][0]["votes_count"] == 1
            assert data["candidates"][0]["voters"] == ["Tạ Quang Huy"]

            assert data["candidates"][1]["candidate_id"] == "cand_bun_cha_ca"
            assert data["candidates"][1]["votes_count"] == 1
            assert data["candidates"][1]["voters"] == ["Lan Vy"]

            # Zero-vote option still preserved
            assert data["candidates"][2]["candidate_id"] == "cand_be_man"
            assert data["candidates"][2]["votes_count"] == 0
            assert data["candidates"][2]["voters"] == []

            mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_vote_stop_candidate_forbidden_for_viewer():
    """
    Test that VIEWER role is blocked with 403 Forbidden via require_member.
    """
    mock_db = MagicMock()
    viewer_result = MagicMock()
    viewer_result.scalar_one_or_none.return_value = EventMember(
        id="mem_viewer_304",
        event_id="evt_304_1",
        user_id="user_viewer_304",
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
            headers={"X-User-Id": "user_viewer_304"},
        ) as client:
            resp = await client.post(
                "/api/v1/events/evt_304_1/plans/pln_304_1/stops/stop_304_1/vote",
                json={"candidate_id": "cand_ba_mua"},
            )
            assert resp.status_code == status.HTTP_403_FORBIDDEN
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_vote_stop_candidate_invalid_candidate_rejected(
    sample_event, sample_plan, sample_stop, member_actor
):
    """
    Test 400 Bad Request when candidate_id is not in stop.candidate_options.
    """
    mock_db = MagicMock()
    event_result = MagicMock()
    event_result.scalar_one_or_none.return_value = sample_event
    plan_result = MagicMock()
    plan_result.scalar_one_or_none.return_value = sample_plan
    stop_result = MagicMock()
    stop_result.scalar_one_or_none.return_value = sample_stop

    mock_db.execute = AsyncMock(side_effect=[event_result, plan_result, stop_result])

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
                f"/api/v1/events/{sample_event.id}/plans/{sample_plan.id}/stops/{sample_stop.id}/vote",
                json={"candidate_id": "non_existent_cand"},
            )
            assert resp.status_code == status.HTTP_400_BAD_REQUEST
            assert "not a valid option" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_vote_stop_candidate_rejected_when_plan_not_voting(
    sample_event, sample_plan, member_actor
):
    """
    Test 400 Bad Request when plan is still in INITIAL status (not macro-locked yet).
    """
    sample_plan.status = PlanStatus.INITIAL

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
            resp = await client.post(
                f"/api/v1/events/{sample_event.id}/plans/{sample_plan.id}/stops/stop_304_1/vote",
                json={"candidate_id": "cand_ba_mua"},
            )
            assert resp.status_code == status.HTTP_400_BAD_REQUEST
            assert "VOTING status" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_vote_stop_candidate_stop_not_found(sample_event, sample_plan, member_actor):
    """
    Test 404 Not Found when PlanStop does not exist in this plan.
    """
    mock_db = MagicMock()
    event_result = MagicMock()
    event_result.scalar_one_or_none.return_value = sample_event
    plan_result = MagicMock()
    plan_result.scalar_one_or_none.return_value = sample_plan
    stop_result = MagicMock()
    stop_result.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(side_effect=[event_result, plan_result, stop_result])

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
                f"/api/v1/events/{sample_event.id}/plans/{sample_plan.id}/stops/missing_stop/vote",
                json={"candidate_id": "cand_ba_mua"},
            )
            assert resp.status_code == status.HTTP_404_NOT_FOUND
            assert "PlanStop not found" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_list_plan_votes_success(sample_event, sample_plan):
    """
    Test GET /events/{event_id}/plans/{plan_id}/votes returns all votes in chronological order.
    """
    now = datetime.now(timezone.utc)
    viewer_actor = EventMember(
        id="mem_viewer_list",
        event_id=sample_event.id,
        user_id="user_viewer_list",
        role=EventRole.VIEWER,
    )

    mock_db = MagicMock()
    plan_result = MagicMock()
    plan_result.scalar_one_or_none.return_value = sample_plan

    votes_result = MagicMock()
    votes_result.scalars.return_value.all.return_value = [
        PlanVote(
            id="v1",
            stop_id="stop_304_1",
            user_id="user_huy",
            candidate_id="cand_ba_mua",
            candidate_name="Quán Bà Mua",
            comment="Ngon",
            created_at=now,
        )
    ]
    mock_db.execute = AsyncMock(side_effect=[plan_result, votes_result])

    async def override_get_db():
        yield mock_db

    async def override_get_membership():
        return viewer_actor

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_event_membership] = override_get_membership

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": viewer_actor.user_id},
        ) as client:
            resp = await client.get(
                f"/api/v1/events/{sample_event.id}/plans/{sample_plan.id}/votes"
            )
            assert resp.status_code == status.HTTP_200_OK, resp.text
            data = resp.json()
            assert len(data) == 1
            assert data[0]["candidate_id"] == "cand_ba_mua"
            assert data[0]["candidate_name"] == "Quán Bà Mua"
            assert data[0]["comment"] == "Ngon"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_list_plan_votes_forbidden_for_non_member():
    """
    Test that non-members are blocked with 403 Forbidden when listing plan votes.
    """
    mock_db = MagicMock()
    membership_result = MagicMock()
    membership_result.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=membership_result)

    async def override_get_db():
        yield mock_db

    app.dependency_overrides[get_db] = override_get_db

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": "outsider_user"},
        ) as client:
            resp = await client.get("/api/v1/events/evt_304_1/plans/pln_304_1/votes")
            assert resp.status_code == status.HTTP_403_FORBIDDEN
    finally:
        app.dependency_overrides.clear()
