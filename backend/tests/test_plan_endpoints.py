"""Unit tests for the 6 completed Plan endpoints replacing prior 501 skeletons."""

from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import ASGITransport, AsyncClient
import pytest

from app.api.v1.dependencies import (
    get_event_membership,
    require_host,
    require_member,
)
from app.api.v1.plans import get_places_service
from app.core.database import get_db
from app.main import app
from app.models.enums import EventRole, PlanStatus, StopCategory, StopStatus
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.schemas.place import POIItem, PlaceSearchResponse


def _mock_result(*, scalar=None, scalars_list=None):
    result = MagicMock()
    result.scalar_one_or_none.return_value = scalar
    if scalars_list is not None:
        s = MagicMock()
        s.all.return_value = scalars_list
        result.scalars.return_value = s
    return result


def _make_member(role: EventRole = EventRole.HOST, user_id: str = "u-host") -> EventMember:
    return EventMember(id="m-1", event_id="ev-1", user_id=user_id, role=role)


def _make_event(event_id: str = "ev-1") -> Event:
    now = datetime.now(timezone.utc)
    return Event(
        id=event_id,
        name="Da Nang Trip",
        destination="Đà Nẵng",
        start_date=now,
        end_date=now,
        macro_locked=False,
        final_locked=False,
        created_at=now,
        updated_at=now,
    )


def _make_plan(
    plan_id: str = "p-1",
    *,
    version_number: int = 1,
    status: PlanStatus = PlanStatus.INITIAL,
    is_active: bool = True,
) -> Plan:
    return Plan(
        id=plan_id,
        event_id="ev-1",
        version_number=version_number,
        title="Da Nang v1",
        status=status,
        is_ai_generated=False,
        is_active=is_active,
        total_budget=10000000.0,
        created_at=datetime.now(timezone.utc),
    )


def _make_stop(
    stop_id: str = "s-1",
    plan_id: str = "p-1",
    *,
    category: StopCategory = StopCategory.RESTAURANT,
    lat: float = 16.0544,
    lng: float = 108.2450,
    recommended_dishes: list | None = None,
    backup_options: list | None = None,
) -> PlanStop:
    return PlanStop(
        id=stop_id,
        plan_id=plan_id,
        day_number=1,
        order_index=1,
        place_name="Bếp Cuốn Đà Nẵng",
        place_ref_id="ChIJ_bep_cuon",
        category=category,
        lat=lat,
        lng=lng,
        estimated_cost=Decimal("400000"),
        stop_status=StopStatus.VOTING_OPEN,
        is_initial_stop=True,
        is_finalized_stop=False,
        up_votes=0,
        down_votes=0,
        recommended_dishes=recommended_dishes,
        backup_options=backup_options,
    )


def _clear_overrides():
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_create_plan_assigns_next_version_and_deactivates_previous():
    db = MagicMock()
    db.execute = AsyncMock(
        side_effect=[
            _mock_result(scalar=_make_event()),
            _mock_result(scalar=2),  # current max version_number
            _mock_result(),  # UPDATE is_active=False
        ]
    )
    db.add = MagicMock()
    db.commit = AsyncMock()

    app.dependency_overrides[require_member] = lambda: _make_member(EventRole.MEMBER, "u-1")
    app.dependency_overrides[get_db] = lambda: db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/events/ev-1/plans",
                json={"title": "Da Nang Draft", "total_budget": 12000000},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["version_number"] == 3
        assert body["status"] == "INITIAL"
        assert body["is_active"] is True
        assert body["created_by_id"] == "u-1"
        db.add.assert_called_once()
        db.commit.assert_awaited_once()
    finally:
        _clear_overrides()


@pytest.mark.asyncio
async def test_generate_plan_validates_input_creates_ai_plan_and_enqueues_task():
    db = MagicMock()
    db.execute = AsyncMock(
        side_effect=[
            _mock_result(scalar=_make_event()),
            _mock_result(scalar=0),
            _mock_result(),
        ]
    )
    db.add = MagicMock()
    db.commit = AsyncMock()

    app.dependency_overrides[require_member] = lambda: _make_member(EventRole.MEMBER, "u-gen")
    app.dependency_overrides[get_db] = lambda: db
    try:
        with patch(
            "app.api.v1.plans.enqueue_ai_task",
            AsyncMock(return_value="1700000000000-0"),
        ) as mock_enqueue:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post(
                    "/api/v1/events/ev-1/plans/generate",
                    json={
                        "destination": "Đà Nẵng",
                        "start_date": "2026-12-20",
                        "end_date": "2026-12-22",
                        "prompt": "Lên lịch trình 3 ngày ở Đà Nẵng",
                    },
                )
        assert resp.status_code == 200
        body = resp.json()
        assert body["is_ai_generated"] is True
        assert body["version_number"] == 1
        mock_enqueue.assert_awaited_once()
        assert mock_enqueue.call_args.kwargs["task_type"] == "GENERATE_PLAN"
    finally:
        _clear_overrides()


@pytest.mark.asyncio
async def test_clone_plan_version_deep_copies_stops_without_mutating_source():
    source_plan = _make_plan("p-1", version_number=1, status=PlanStatus.VOTING)
    source_stop = _make_stop("s-1", "p-1")
    db = MagicMock()
    db.execute = AsyncMock(
        side_effect=[
            _mock_result(scalar=_make_event()),
            _mock_result(scalar=source_plan),
            _mock_result(scalar=1),
            _mock_result(scalars_list=[source_stop]),
        ]
    )
    db.add = MagicMock()
    db.commit = AsyncMock()

    app.dependency_overrides[require_member] = lambda: _make_member(EventRole.HOST, "u-host")
    app.dependency_overrides[get_db] = lambda: db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/events/ev-1/plans/p-1/clone-version",
                json={"target_status": "FINALIZED", "change_summary": "Snapshot v2"},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["version_number"] == 2
        assert body["parent_plan_id"] == "p-1"
        assert body["status"] == "FINALIZED"
        assert len(body["stops"]) == 1
        assert body["stops"][0]["id"] != "s-1"
        assert body["stops"][0]["is_finalized_stop"] is True
        assert source_plan.is_active is False
        assert source_stop.plan_id == "p-1"  # Source stop untouched
    finally:
        _clear_overrides()


@pytest.mark.asyncio
async def test_update_plan_status_host_only_and_enforces_valid_transitions():
    plan_initial = _make_plan("p-1", status=PlanStatus.INITIAL)
    stop = _make_stop("s-1", "p-1")
    db_ok = MagicMock()
    db_ok.execute = AsyncMock(
        side_effect=[
            _mock_result(scalar=_make_event()),
            _mock_result(scalar=plan_initial),
            _mock_result(scalars_list=[stop]),
        ]
    )
    db_ok.commit = AsyncMock()

    app.dependency_overrides[require_host] = lambda: _make_member(EventRole.HOST)
    app.dependency_overrides[get_db] = lambda: db_ok
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ok_resp = await client.patch(
                "/api/v1/events/ev-1/plans/p-1/status",
                json={"status": "VOTING", "change_summary": "Open poll"},
            )
        assert ok_resp.status_code == 200
        assert ok_resp.json()["status"] == "VOTING"

        # Invalid jump: INITIAL -> COMPLETED
        plan_bad = _make_plan("p-2", status=PlanStatus.INITIAL)
        db_bad = MagicMock()
        db_bad.execute = AsyncMock(
            side_effect=[
                _mock_result(scalar=_make_event()),
                _mock_result(scalar=plan_bad),
            ]
        )
        app.dependency_overrides[get_db] = lambda: db_bad
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            bad_resp = await client.patch(
                "/api/v1/events/ev-1/plans/p-2/status",
                json={"status": "COMPLETED"},
            )
        assert bad_resp.status_code == 400
    finally:
        _clear_overrides()


@pytest.mark.asyncio
async def test_fetch_more_backups_returns_clarification_after_three_rejections_without_notes():
    db = MagicMock()
    db.execute = AsyncMock(
        side_effect=[
            _mock_result(scalar=_make_event()),
            _mock_result(scalar=_make_plan()),
            _mock_result(scalar=_make_stop()),
        ]
    )
    app.dependency_overrides[require_member] = lambda: _make_member(EventRole.MEMBER)
    app.dependency_overrides[get_db] = lambda: db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/events/ev-1/plans/p-1/stops/s-1/backup-options/fetch-more",
                json={"exclude_place_ref_ids": ["p1", "p2", "p3"]},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["needs_clarification"] is True
        assert body["backup_options"] == []
        assert body["clarification_question"]
    finally:
        _clear_overrides()


@pytest.mark.asyncio
async def test_fetch_more_backups_queries_places_enforces_radius_and_appends_options():
    stop = _make_stop(
        backup_options=[
            {
                "option_index": 2,
                "place_name": "Existing Backup",
                "place_ref_id": "ChIJ_existing",
                "category": "RESTAURANT",
                "estimated_cost": 350000.0,
                "distance_km": 0.4,
            }
        ]
    )
    db = MagicMock()
    db.execute = AsyncMock(
        side_effect=[
            _mock_result(scalar=_make_event()),
            _mock_result(scalar=_make_plan()),
            _mock_result(scalar=stop),
        ]
    )
    db.commit = AsyncMock()

    mock_places = MagicMock()
    mock_places.search_places = AsyncMock(
        return_value=PlaceSearchResponse(
            results=[
                POIItem(
                    place_id="ChIJ_existing",
                    name="Existing Backup",
                    lat=16.0548,
                    lng=108.2452,
                    price_level=2,
                ),
                POIItem(
                    place_id="ChIJ_far",
                    name="Too Far Diner",
                    lat=16.1500,
                    lng=108.2450,
                    price_level=2,
                ),
                POIItem(
                    place_id="ChIJ_new_near",
                    name="Quán Nướng Yên Tĩnh",
                    lat=16.0560,
                    lng=108.2460,
                    price_level=2,
                ),
            ],
            total=3,
        )
    )

    app.dependency_overrides[require_member] = lambda: _make_member(EventRole.MEMBER)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_places_service] = lambda: mock_places
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/events/ev-1/plans/p-1/stops/s-1/backup-options/fetch-more",
                json={"clarification_notes": "Prefer quiet BBQ"},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["needs_clarification"] is False
        assert len(body["backup_options"]) == 1
        assert body["backup_options"][0]["place_ref_id"] == "ChIJ_new_near"
        assert body["backup_options"][0]["option_index"] == 3
        assert len(stop.backup_options) == 2
        db.commit.assert_awaited_once()
    finally:
        _clear_overrides()


@pytest.mark.asyncio
async def test_get_stop_dishes_applies_event_member_dietary_notes():
    stop = _make_stop(
        recommended_dishes=[
            {
                "dish_name": "Tôm sú nướng mọi",
                "estimated_price": "220000",
                "tags": ["Hải sản", "Đặc sản"],
                "dietary_match": True,
            },
            {
                "dish_name": "Gỏi cuốn nấm chay",
                "estimated_price": "95000",
                "tags": ["Ăn chay được", "Không cay"],
                "dietary_match": True,
            },
        ]
    )
    db = MagicMock()
    db.execute = AsyncMock(
        side_effect=[
            _mock_result(scalar="ev-1"),  # _get_plan_in_event: Event.id
            _mock_result(scalar=_make_plan()),  # _get_plan_in_event: Plan
            _mock_result(scalar=stop),  # PlanStop
            _mock_result(scalars_list=["Ăn chay, không cay", "Dị ứng hải sản"]),
        ]
    )
    app.dependency_overrides[get_event_membership] = lambda: _make_member(EventRole.MEMBER)
    app.dependency_overrides[get_db] = lambda: db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/api/v1/events/ev-1/plans/p-1/stops/s-1/dishes")
        assert resp.status_code == 200
        body = resp.json()
        assert body["dietary_notes_applied"] == ["Ăn chay", "không cay", "Dị ứng hải sản"]
        by_name = {d["dish_name"]: d["dietary_match"] for d in body["recommended_dishes"]}
        assert by_name["Tôm sú nướng mọi"] is False
        assert by_name["Gỏi cuốn nấm chay"] is True
    finally:
        _clear_overrides()
