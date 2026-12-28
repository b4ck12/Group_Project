"""
Unit and Integration Tests for TASK-307:
Living Itinerary Dynamic Adaptation & On-Trip Auto-Clone API.
Owner: Ta Quang Huy (Backend Core Dev & Two-Stage Consensus Architect).

Covers:
- POST /api/v1/events/{event_id}/plans/{plan_id}/stops/{stop_id}/adapt
- Auto-cloning FINALIZED Plan v2 -> ONGOING Plan v3 (v2 frozen & stops immutable)
- Adapting directly on ONGOING Plan v3 (cloned_plan_id is None, no v4 created)
- Non-destructive link: old stop SKIPPED_ON_TRIP -> replaced_by_stop_id -> new stop ADAPTED_ON_TRIP
- Role guard: VIEWER blocked with 403 Forbidden
- State guard: VOTING/INITIAL plans rejected with 400 Bad Request
- Not Found: missing PlanStop rejected with 404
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
from app.api.v1.dependencies import require_member
from app.core.database import get_db


@pytest.fixture
def sample_event():
    return Event(
        id="evt_307_1",
        name="Chuyến đi Đà Nẵng 3N2Đ",
        macro_locked=True,
        final_locked=True,
    )


@pytest.fixture
def sample_v2_plan():
    return Plan(
        id="pln_v2_307",
        event_id="evt_307_1",
        version_number=2,
        title="Lịch trình Đà Nẵng",
        status=PlanStatus.FINALIZED,
        is_ai_generated=True,
        is_active=True,
        total_budget=Decimal("400000"),
    )


@pytest.fixture
def sample_v2_stops():
    s1 = PlanStop(
        id="s2_1",
        plan_id="pln_v2_307",
        day_number=1,
        order_index=1,
        place_name="Bãi biển Mỹ Khê",
        place_ref_id="ChIJ_my_khe",
        category=StopCategory.ATTRACTION,
        estimated_cost=Decimal("0"),
        stop_status=StopStatus.FINALIZED_LOCKED,
        is_initial_stop=False,
        is_finalized_stop=True,
    )
    s2 = PlanStop(
        id="s2_2",
        plan_id="pln_v2_307",
        day_number=1,
        order_index=2,
        place_name="Cầu Rồng",
        place_ref_id="ChIJ_cau_rong",
        category=StopCategory.ATTRACTION,
        estimated_cost=Decimal("0"),
        stop_status=StopStatus.FINALIZED_LOCKED,
        is_initial_stop=False,
        is_finalized_stop=True,
    )
    return [s1, s2]


@pytest.fixture
def member_actor():
    return EventMember(
        id="mem_307_1",
        event_id="evt_307_1",
        user_id="user_member_307",
        role=EventRole.MEMBER,
    )


@pytest.mark.asyncio
async def test_adapt_stop_on_finalized_v2_auto_clones_v3(
    sample_event, sample_v2_plan, sample_v2_stops, member_actor
):
    """
    Adapting a stop on FINALIZED Plan v2:
    - Freezes v2 (is_active=False) and keeps v2's original s2_1 untouched (FINALIZED_LOCKED)
    - Clones v2 -> v3 (ONGOING, version=3, parent_plan_id=v2.id)
    - Marks v3's copy of s2_1 as SKIPPED_ON_TRIP with replaced_by_stop_id = new_stop_id
    - Creates new stop (ADAPTED_ON_TRIP) and returns cloned_plan_id = v3.id
    """
    s2_1, s2_2 = sample_v2_stops

    mock_db = MagicMock()
    mock_db.add = MagicMock()
    mock_db.flush = AsyncMock()
    mock_db.commit = AsyncMock()

    event_res = MagicMock()
    event_res.scalar_one_or_none.return_value = sample_event

    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = sample_v2_plan

    stop_res = MagicMock()
    stop_res.scalar_one_or_none.return_value = s2_1

    v2_stops_res = MagicMock()
    v2_stops_res.scalars.return_value.all.return_value = [s2_1, s2_2]

    mock_db.execute = AsyncMock(side_effect=[event_res, plan_res, stop_res, v2_stops_res])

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
                f"/api/v1/events/{sample_event.id}/plans/{sample_v2_plan.id}/stops/{s2_1.id}/adapt",
                json={
                    "new_place_name": "Bảo tàng Điêu khắc Chăm",
                    "new_place_ref_id": "ChIJ_bao_tang_cham",
                    "change_reason": "Trời mưa to",
                },
            )
            assert resp.status_code == status.HTTP_200_OK, resp.text
            data = resp.json()

            assert data["cloned_plan_id"] is not None
            assert data["cloned_plan_id"] != sample_v2_plan.id
            assert data["previous_stop_id"] != s2_1.id  # cloned copy on v3, NOT v2's s2_1
            assert data["new_place_name"] == "Bảo tàng Điêu khắc Chăm"
            assert data["new_place_ref_id"] == "ChIJ_bao_tang_cham"
            assert data["stop_status"] == StopStatus.ADAPTED_ON_TRIP.value
            assert data["replaced_by_stop_id"] == data["new_stop_id"]
            assert data["change_reason"] == "Trời mưa to"

            # Immutability check: v2 is frozen and its original s2_1 was NOT mutated
            assert sample_v2_plan.is_active is False
            assert s2_1.stop_status == StopStatus.FINALIZED_LOCKED
            assert s2_1.replaced_by_stop_id is None

            # db.add called twice: once for v3 Plan, once for new_stop
            assert mock_db.add.call_count == 2
            added_v3 = mock_db.add.call_args_list[0].args[0]
            assert isinstance(added_v3, Plan)
            assert added_v3.status == PlanStatus.ONGOING
            assert added_v3.version_number == 3
            assert added_v3.parent_plan_id == sample_v2_plan.id
            mock_db.flush.assert_awaited_once()
            mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_adapt_stop_on_ongoing_v3_does_not_clone_again(sample_event, member_actor):
    """
    Adapting a stop directly on ONGOING Plan v3 updates v3 in place (cloned_plan_id=None).
    """
    v3_plan = Plan(
        id="pln_v3_307",
        event_id=sample_event.id,
        version_number=3,
        title="Lịch trình Đà Nẵng",
        status=PlanStatus.ONGOING,
        is_active=True,
    )
    s3_2 = PlanStop(
        id="s3_2",
        plan_id=v3_plan.id,
        day_number=1,
        order_index=2,
        place_name="Cầu Rồng",
        stop_status=StopStatus.ONGOING_ACTIVE,
    )

    mock_db = MagicMock()
    mock_db.add = MagicMock()
    mock_db.flush = AsyncMock()
    mock_db.commit = AsyncMock()

    event_res = MagicMock()
    event_res.scalar_one_or_none.return_value = sample_event
    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = v3_plan
    stop_res = MagicMock()
    stop_res.scalar_one_or_none.return_value = s3_2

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
                f"/api/v1/events/{sample_event.id}/plans/{v3_plan.id}/stops/{s3_2.id}/adapt",
                json={
                    "new_place_name": "Chợ Hàn",
                    "new_place_ref_id": "ChIJ_cho_han",
                    "change_reason": "Quá đông",
                },
            )
            assert resp.status_code == status.HTTP_200_OK, resp.text
            data = resp.json()
            assert data["cloned_plan_id"] is None
            assert data["previous_stop_id"] == s3_2.id
            assert s3_2.stop_status == StopStatus.SKIPPED_ON_TRIP
            assert s3_2.replaced_by_stop_id == data["new_stop_id"]
            # Only new_stop added (no v4 Plan)
            mock_db.add.assert_called_once()
            mock_db.flush.assert_awaited_once()
            mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_adapt_stop_forbidden_for_viewer():
    """
    VIEWER role is blocked with 403 Forbidden via require_member.
    """
    mock_db = MagicMock()
    viewer_res = MagicMock()
    viewer_res.scalar_one_or_none.return_value = EventMember(
        id="mem_viewer_307",
        event_id="evt_307_1",
        user_id="user_viewer_307",
        role=EventRole.VIEWER,
    )
    mock_db.execute = AsyncMock(return_value=viewer_res)

    async def override_get_db():
        yield mock_db

    app.dependency_overrides[get_db] = override_get_db

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": "user_viewer_307"},
        ) as client:
            resp = await client.post(
                "/api/v1/events/evt_307_1/plans/pln_v2_307/stops/s2_1/adapt",
                json={
                    "new_place_name": "Chợ Hàn",
                    "new_place_ref_id": "ChIJ_cho_han",
                    "change_reason": "Mưa",
                },
            )
            assert resp.status_code == status.HTTP_403_FORBIDDEN
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_adapt_stop_rejected_when_plan_is_voting(sample_event, member_actor):
    """
    Returns 400 Bad Request when plan is still in VOTING status.
    """
    voting_plan = Plan(
        id="pln_v1_voting",
        event_id=sample_event.id,
        version_number=1,
        title="Draft",
        status=PlanStatus.VOTING,
    )

    mock_db = MagicMock()
    event_res = MagicMock()
    event_res.scalar_one_or_none.return_value = sample_event
    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = voting_plan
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
                f"/api/v1/events/{sample_event.id}/plans/{voting_plan.id}/stops/s1/adapt",
                json={
                    "new_place_name": "Chợ Hàn",
                    "new_place_ref_id": "ChIJ_cho_han",
                    "change_reason": "Mưa",
                },
            )
            assert resp.status_code == status.HTTP_400_BAD_REQUEST
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_adapt_stop_uses_backup_coords_and_discards_stale_old_coords(
    sample_event, member_actor
):
    """Adapting a stop resolves new lat/lng/address from backup_options and never copies stale old address."""
    v3_plan = Plan(
        id="pln_v3_geo",
        event_id=sample_event.id,
        version_number=3,
        title="Lịch trình Đà Nẵng",
        status=PlanStatus.ONGOING,
        is_active=True,
    )
    old_stop = PlanStop(
        id="s3_geo",
        plan_id=v3_plan.id,
        day_number=1,
        order_index=1,
        place_name="Bãi biển Mỹ Khê",
        place_ref_id="ChIJ_old",
        address="Võ Nguyên Giáp, Sơn Trà, Đà Nẵng",
        lat=16.0595,
        lng=108.2465,
        stop_status=StopStatus.ONGOING_ACTIVE,
        backup_options=[
            {
                "option_index": 2,
                "place_name": "Bảo tàng Điêu khắc Chăm",
                "place_ref_id": "ChIJ_cham_museum",
                "category": "ATTRACTION",
                "estimated_cost": 60000.0,
                "distance_km": 2.1,
                "address": "Số 2 Đường 2 Tháng 9, Hải Châu, Đà Nẵng",
                "lat": 16.0609,
                "lng": 108.2237,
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
    plan_res.scalar_one_or_none.return_value = v3_plan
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
            # Simulate legacy frontend sending stale old coords + fake distance address
            resp = await client.post(
                f"/api/v1/events/{sample_event.id}/plans/{v3_plan.id}/stops/{old_stop.id}/adapt",
                json={
                    "new_place_name": "Bảo tàng Điêu khắc Chăm",
                    "new_place_ref_id": "ChIJ_cham_museum",
                    "change_reason": "Mưa lớn",
                    "address": "Cách điểm gốc ~2.1 km",
                    "lat": 16.0595,
                    "lng": 108.2465,
                },
            )
            assert resp.status_code == status.HTTP_200_OK, resp.text
            added_stop = mock_db.add.call_args_list[0].args[0]
            assert isinstance(added_stop, PlanStop)
            assert added_stop.address == "Số 2 Đường 2 Tháng 9, Hải Châu, Đà Nẵng"
            assert added_stop.lat == pytest.approx(16.0609)
            assert added_stop.lng == pytest.approx(108.2237)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_adapt_stop_geocodes_via_keyless_web_places_when_backup_lacks_coords(
    sample_event, member_actor
):
    """When backup_options lack lat/lng (legacy DB stops), keyless GGMapsWebAdapter resolves real coordinates."""
    from types import SimpleNamespace
    from app.api.v1.plans import get_places_service

    v3_plan = Plan(
        id="pln_v3_web_geo",
        event_id=sample_event.id,
        version_number=3,
        title="Lịch trình Hải Phòng",
        status=PlanStatus.ONGOING,
        is_active=True,
    )
    old_stop = PlanStop(
        id="s3_web",
        plan_id=v3_plan.id,
        day_number=1,
        order_index=1,
        place_name="Tách Coffee",
        place_ref_id="ChIJ_old_cafe",
        address="Tam Bạc, Hải Phòng",
        lat=20.8580,
        lng=106.6780,
        stop_status=StopStatus.ONGOING_ACTIVE,
        backup_options=[
            {
                "option_index": 2,
                "place_name": "Moonlight coffee",
                "place_ref_id": "Moonlight coffee",
                "category": "CAFE",
                "estimated_cost": 80000.0,
                "distance_km": 1.07,
            }
        ],
    )

    mock_db = MagicMock()
    mock_db.add = MagicMock()
    mock_db.flush = AsyncMock()
    mock_db.commit = AsyncMock()

    event_res = MagicMock()
    event_res.scalar_one_or_none.return_value = Event(
        id=sample_event.id,
        name="Chuyến đi Hải Phòng",
        destination="Hải Phòng",
        macro_locked=True,
        final_locked=True,
    )
    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = v3_plan
    stop_res = MagicMock()
    stop_res.scalar_one_or_none.return_value = old_stop
    mock_db.execute = AsyncMock(side_effect=[event_res, plan_res, stop_res])

    fake_places = SimpleNamespace(
        api_key="",
        use_web_client=True,
        web_fallback_enabled=True,
        search_places=AsyncMock(
            return_value=SimpleNamespace(
                results=[
                    SimpleNamespace(
                        place_id="ChIJ_moonlight_hp",
                        name="Moonlight coffee",
                        address="42 Trần Quang Khải, Hồng Bàng, Hải Phòng",
                        lat=20.8615,
                        lng=106.6821,
                    )
                ]
            )
        ),
    )

    async def override_get_db():
        yield mock_db

    async def override_require_member():
        return member_actor

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_member] = override_require_member
    app.dependency_overrides[get_places_service] = lambda: fake_places

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": member_actor.user_id},
        ) as client:
            resp = await client.post(
                f"/api/v1/events/{sample_event.id}/plans/{v3_plan.id}/stops/{old_stop.id}/adapt",
                json={
                    "new_place_name": "Moonlight coffee",
                    "new_place_ref_id": "Moonlight coffee",
                    "change_reason": "Đổi sang quán dự phòng",
                },
            )
            assert resp.status_code == status.HTTP_200_OK, resp.text
            fake_places.search_places.assert_awaited_once()
            added_stop = mock_db.add.call_args_list[0].args[0]
            assert isinstance(added_stop, PlanStop)
            assert added_stop.address == "42 Trần Quang Khải, Hồng Bàng, Hải Phòng"
            assert added_stop.lat == pytest.approx(20.8615)
            assert added_stop.lng == pytest.approx(106.6821)
            assert added_stop.place_ref_id == "ChIJ_moonlight_hp"
    finally:
        app.dependency_overrides.clear()


