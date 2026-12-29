"""Unit and API integration tests for TASK-415 (Multi-Stage Plan History Service)."""

from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

from fastapi import HTTPException, status
from httpx import ASGITransport, AsyncClient
import pytest

from app.api.v1.dependencies import get_event_membership
from app.core.database import get_db
from app.main import app
from app.models.enums import EventRole, PlanStatus, StopCategory, StopStatus
from app.models.event import EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.services.plan_history_service import PlanHistoryService, _resolve_lineage_plans


def _make_scalar_result(value):
    result = MagicMock()
    result.scalar_one_or_none.return_value = value
    return result


def _make_scalars_all_result(values):
    result = MagicMock()
    scalars_mock = MagicMock()
    scalars_mock.all.return_value = values
    result.scalars.return_value = scalars_mock
    return result


def _make_mock_db(execute_side_effects):
    db = MagicMock()
    db.execute = AsyncMock(side_effect=execute_side_effects)
    return db


def _build_three_version_plans(event_id="evt_415"):
    t1 = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)
    t3 = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)

    v1 = Plan(
        id="pln_v1",
        event_id=event_id,
        version_number=1,
        parent_plan_id=None,
        title="Đà Nẵng 3N2Đ",
        status=PlanStatus.VOTING,
        is_ai_generated=True,
        is_active=False,
        total_budget=Decimal("4500000"),
        change_summary="AI initial draft",
        created_at=t1,
        locked_at=t2,
    )
    v2 = Plan(
        id="pln_v2",
        event_id=event_id,
        version_number=2,
        parent_plan_id="pln_v1",
        title="Đà Nẵng 3N2Đ",
        status=PlanStatus.FINALIZED,
        is_ai_generated=True,
        is_active=False,
        total_budget=Decimal("4200000"),
        change_summary="Finalized consensus snapshot",
        created_at=t2,
        locked_at=t2,
    )
    v3 = Plan(
        id="pln_v3",
        event_id=event_id,
        version_number=3,
        parent_plan_id="pln_v2",
        title="Đà Nẵng 3N2Đ",
        status=PlanStatus.ONGOING,
        is_ai_generated=True,
        is_active=True,
        total_budget=Decimal("4350000"),
        change_summary="Trời mưa lớn, đổi sang bảo tàng trong nhà",
        created_at=t3,
        locked_at=t3,
    )
    return v1, v2, v3


def _build_three_version_stops():
    s1_init = PlanStop(
        id="s1_init",
        plan_id="pln_v1",
        day_number=1,
        order_index=1,
        place_name="Bãi biển Mỹ Khê",
        category=StopCategory.ATTRACTION,
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        is_initial_stop=True,
        is_finalized_stop=False,
        up_votes=3,
        down_votes=0,
    )
    s1_rejected = PlanStop(
        id="s1_rejected",
        plan_id="pln_v1",
        day_number=1,
        order_index=2,
        place_name="Quán Bún Bò Cũ",
        category=StopCategory.RESTAURANT,
        stop_status=StopStatus.REJECTED_IN_VOTE,
        is_initial_stop=True,
        is_finalized_stop=False,
        replaced_by_stop_id="s1_swapped",
        change_reason="Bị vote đổi sang quán dự phòng",
        up_votes=0,
        down_votes=3,
    )
    s1_swapped = PlanStop(
        id="s1_swapped",
        plan_id="pln_v1",
        day_number=1,
        order_index=2,
        place_name="Bếp Cuốn Đà Nẵng",
        category=StopCategory.RESTAURANT,
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        is_initial_stop=False,
        is_finalized_stop=False,
        up_votes=4,
        down_votes=0,
    )

    s2_fin_1 = PlanStop(
        id="s2_fin_1",
        plan_id="pln_v2",
        day_number=1,
        order_index=1,
        place_name="Bãi biển Mỹ Khê",
        category=StopCategory.ATTRACTION,
        stop_status=StopStatus.FINALIZED_LOCKED,
        is_initial_stop=False,
        is_finalized_stop=True,
        up_votes=3,
        down_votes=0,
    )
    s2_fin_2 = PlanStop(
        id="s2_fin_2",
        plan_id="pln_v2",
        day_number=1,
        order_index=2,
        place_name="Bếp Cuốn Đà Nẵng",
        category=StopCategory.RESTAURANT,
        stop_status=StopStatus.FINALIZED_LOCKED,
        is_initial_stop=False,
        is_finalized_stop=True,
        up_votes=4,
        down_votes=0,
    )

    s3_skipped = PlanStop(
        id="s3_skipped",
        plan_id="pln_v3",
        day_number=1,
        order_index=1,
        place_name="Bãi biển Mỹ Khê",
        category=StopCategory.ATTRACTION,
        stop_status=StopStatus.SKIPPED_ON_TRIP,
        is_initial_stop=False,
        is_finalized_stop=False,
        replaced_by_stop_id="s3_adapted",
        change_reason="Trời mưa lớn",
        up_votes=3,
        down_votes=0,
    )
    s3_adapted = PlanStop(
        id="s3_adapted",
        plan_id="pln_v3",
        day_number=1,
        order_index=1,
        place_name="Bảo tàng Điêu khắc Chăm",
        category=StopCategory.ATTRACTION,
        stop_status=StopStatus.ADAPTED_ON_TRIP,
        is_initial_stop=False,
        is_finalized_stop=False,
        change_reason="Trời mưa lớn",
        up_votes=0,
        down_votes=0,
    )
    s3_ongoing = PlanStop(
        id="s3_ongoing",
        plan_id="pln_v3",
        day_number=1,
        order_index=2,
        place_name="Bếp Cuốn Đà Nẵng",
        category=StopCategory.RESTAURANT,
        stop_status=StopStatus.ONGOING_ACTIVE,
        is_initial_stop=False,
        is_finalized_stop=False,
        up_votes=4,
        down_votes=0,
    )
    return {
        "v1": [s1_rejected, s1_swapped, s1_init],
        "v2": [s2_fin_2, s2_fin_1],
        "v3": [s3_ongoing, s3_skipped, s3_adapted],
    }


def _viewer_member(event_id="evt_415"):
    return EventMember(
        id="mem_viewer_415",
        event_id=event_id,
        user_id="usr_viewer_415",
        role=EventRole.VIEWER,
    )


@pytest.mark.asyncio
async def test_list_plans_api_returns_ordered_versions_and_sorted_stops():
    v1, v2, v3 = _build_three_version_plans()
    stops_by_ver = _build_three_version_stops()

    day2_stop = PlanStop(
        id="s1_day2",
        plan_id="pln_v1",
        day_number=2,
        order_index=1,
        place_name="Chùa Linh Ứng",
        stop_status=StopStatus.INITIAL_PROPOSED,
        is_initial_stop=True,
        is_finalized_stop=False,
        up_votes=0,
        down_votes=0,
    )
    v1.stops = [day2_stop, stops_by_ver["v1"][0], stops_by_ver["v1"][2]]
    v2.stops = stops_by_ver["v2"]
    v3.stops = stops_by_ver["v3"]

    mock_db = _make_mock_db(
        [
            _make_scalar_result("evt_415"),
            _make_scalars_all_result([v1, v2, v3]),
        ]
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_event_membership] = lambda: _viewer_member()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/v1/events/evt_415/plans")

        assert resp.status_code == status.HTTP_200_OK, resp.text
        data = resp.json()
        assert [item["version_number"] for item in data] == [1, 2, 3]
        assert data[1]["parent_plan_id"] == "pln_v1"
        assert data[2]["status"] == PlanStatus.ONGOING.value

        v1_stops = data[0]["stops"]
        assert [(s["day_number"], s["order"]) for s in v1_stops] == [
            (1, 1),
            (1, 2),
            (2, 1),
        ]
        assert v1_stops[0]["place_name"] == "Bãi biển Mỹ Khê"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_list_plans_api_returns_empty_list_when_no_plans():
    mock_db = _make_mock_db(
        [
            _make_scalar_result("evt_415"),
            _make_scalars_all_result([]),
        ]
    )
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_event_membership] = lambda: _viewer_member()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/v1/events/evt_415/plans")

        assert resp.status_code == status.HTTP_200_OK
        assert resp.json() == []
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_get_plan_detail_api_success_and_idor_404():
    _, v2, _ = _build_three_version_plans()
    stops_by_ver = _build_three_version_stops()
    v2.stops = stops_by_ver["v2"]

    mock_db = _make_mock_db(
        [
            _make_scalar_result("evt_415"),
            _make_scalar_result(v2),
            _make_scalar_result("evt_415"),
            _make_scalar_result(None),
        ]
    )
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_event_membership] = lambda: _viewer_member()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            ok_resp = await client.get("/api/v1/events/evt_415/plans/pln_v2")
            missing_resp = await client.get(
                "/api/v1/events/evt_415/plans/pln_other_evt"
            )

        assert ok_resp.status_code == status.HTTP_200_OK, ok_resp.text
        detail = ok_resp.json()
        assert detail["id"] == "pln_v2"
        assert detail["version_number"] == 2
        assert [s["order"] for s in detail["stops"]] == [1, 2]

        assert missing_resp.status_code == status.HTTP_404_NOT_FOUND
        assert missing_resp.json()["detail"] == "Plan not found for this event"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_get_plan_history_v3_aggregates_all_4_stages_non_destructively():
    v1, v2, v3 = _build_three_version_plans()
    stops_by_ver = _build_three_version_stops()
    all_lineage_stops = stops_by_ver["v1"] + stops_by_ver["v2"] + stops_by_ver["v3"]

    mock_db = _make_mock_db(
        [
            _make_scalar_result("evt_415"),
            _make_scalars_all_result([v1, v2, v3]),
            _make_scalars_all_result(all_lineage_stops),
        ]
    )
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_event_membership] = lambda: _viewer_member()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/v1/events/evt_415/plans/pln_v3/history")

        assert resp.status_code == status.HTTP_200_OK, resp.text
        body = resp.json()

        assert body["plan_id"] == "pln_v3"
        assert body["event_id"] == "evt_415"
        assert body["version_number"] == 3
        assert body["current_status"] == PlanStatus.ONGOING.value

        assert [v["id"] for v in body["version_chain"]] == [
            "pln_v1",
            "pln_v2",
            "pln_v3",
        ]
        assert body["version_chain"][1]["parent_plan_id"] == "pln_v1"
        assert body["version_chain"][2]["is_active"] is True

        assert [s["id"] for s in body["initial_stops"]] == ["s1_init", "s1_rejected"]
        assert [s["id"] for s in body["finalized_stops"]] == ["s2_fin_1", "s2_fin_2"]
        assert [s["id"] for s in body["ongoing_stops"]] == [
            "s3_adapted",
            "s3_ongoing",
        ]
        rejected = body["rejected_or_skipped_stops"]
        assert [s["id"] for s in rejected] == ["s1_rejected", "s3_skipped"]
        assert rejected[0]["replaced_by_stop_id"] == "s1_swapped"
        assert rejected[1]["replaced_by_stop_id"] == "s3_adapted"
        assert rejected[1]["change_reason"] == "Trời mưa lớn"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_get_plan_history_for_v2_stops_before_v3_and_keeps_full_version_chain():
    v1, v2, v3 = _build_three_version_plans()
    stops_by_ver = _build_three_version_stops()

    mock_db = _make_mock_db(
        [
            _make_scalar_result("evt_415"),
            _make_scalars_all_result([v1, v2, v3]),
            _make_scalars_all_result(stops_by_ver["v1"] + stops_by_ver["v2"]),
        ]
    )
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_event_membership] = lambda: _viewer_member()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/v1/events/evt_415/plans/pln_v2/history")

        assert resp.status_code == status.HTTP_200_OK, resp.text
        body = resp.json()
        assert body["version_number"] == 2
        assert body["current_status"] == PlanStatus.FINALIZED.value
        assert [v["id"] for v in body["version_chain"]] == [
            "pln_v1",
            "pln_v2",
            "pln_v3",
        ]
        assert [s["id"] for s in body["initial_stops"]] == ["s1_init", "s1_rejected"]
        assert [s["id"] for s in body["finalized_stops"]] == ["s2_fin_1", "s2_fin_2"]
        assert body["ongoing_stops"] == []
        assert [s["id"] for s in body["rejected_or_skipped_stops"]] == ["s1_rejected"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_history_service_supports_completed_stop_and_cycle_safe_lineage():
    v1 = Plan(
        id="p1",
        event_id="evt_c",
        version_number=1,
        parent_plan_id="p2",
        title="Cyclic Guard",
        status=PlanStatus.ONGOING,
        is_ai_generated=True,
        is_active=True,
        created_at=datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc),
    )
    v2 = Plan(
        id="p2",
        event_id="evt_c",
        version_number=2,
        parent_plan_id="p1",
        title="Cyclic Guard",
        status=PlanStatus.ONGOING,
        is_ai_generated=True,
        is_active=True,
        created_at=datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc),
    )
    assert [p.id for p in _resolve_lineage_plans([v1, v2], v2)] == ["p1", "p2"]

    completed_stop = PlanStop(
        id="s_done",
        plan_id="p2",
        day_number=1,
        order_index=1,
        place_name="Cầu Rồng",
        stop_status=StopStatus.COMPLETED,
        is_initial_stop=False,
        is_finalized_stop=False,
        up_votes=2,
        down_votes=0,
    )
    finalized_only_by_status = PlanStop(
        id="s_fin_status",
        plan_id="p1",
        day_number=1,
        order_index=2,
        place_name="Chợ Hàn",
        stop_status=StopStatus.FINALIZED_LOCKED,
        is_initial_stop=False,
        is_finalized_stop=False,
        up_votes=2,
        down_votes=0,
    )

    mock_db = _make_mock_db(
        [
            _make_scalar_result("evt_c"),
            _make_scalars_all_result([v1, v2]),
            _make_scalars_all_result([completed_stop, finalized_only_by_status]),
        ]
    )
    history = await PlanHistoryService.get_plan_stage_history(
        db=mock_db, event_id="evt_c", plan_id="p2"
    )
    assert [s.id for s in history.finalized_stops] == ["s_fin_status"]
    assert [s.id for s in history.ongoing_stops] == ["s_done"]


@pytest.mark.asyncio
async def test_history_service_raises_404_when_event_missing():
    mock_db = _make_mock_db([_make_scalar_result(None)])
    with pytest.raises(HTTPException) as exc:
        await PlanHistoryService.get_plan_stage_history(
            db=mock_db, event_id="evt_missing", plan_id="pln_1"
        )
    assert exc.value.status_code == status.HTTP_404_NOT_FOUND
    assert exc.value.detail == "Event room not found"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/events/evt_415/plans",
        "/api/v1/events/evt_415/plans/pln_v1",
        "/api/v1/events/evt_415/plans/pln_v1/history",
    ],
)
async def test_plan_history_endpoints_block_non_members_with_403(path: str):
    mock_db = _make_mock_db([_make_scalar_result(None)])
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": "usr_outsider"},
        ) as client:
            resp = await client.get(path)

        assert resp.status_code == status.HTTP_403_FORBIDDEN
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_stage_history_enriches_candidate_voters_across_v1_and_cloned_v2():
    """Verify get_plan_stage_history populates PlanVote voter names on v1 and cloned v2 stops."""
    from types import SimpleNamespace

    v1, v2, _ = _build_three_version_plans(event_id="evt_votes")
    cand_opts = [
        {
            "candidate_id": "cand_1",
            "place_name": "Ba Villa - nhà của Hạnh Phúc",
            "place_ref_id": "ChIJ_ba_villa",
            "category": "HOTEL",
            "estimated_cost": 1200000.0,
            "votes": [],
        },
        {
            "candidate_id": "cand_2",
            "place_name": "Melia Ba Vi Mountain Retreat",
            "place_ref_id": "ChIJ_melia",
            "category": "HOTEL",
            "estimated_cost": 2500000.0,
            "votes": [],
        },
    ]
    s1 = PlanStop(
        id="s_v1_hotel",
        plan_id="pln_v1",
        day_number=1,
        order_index=1,
        place_name="Ba Villa - nhà của Hạnh Phúc",
        category=StopCategory.HOTEL,
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        is_initial_stop=True,
        is_finalized_stop=False,
        selected_candidate_id="cand_1",
        candidate_options=cand_opts,
        up_votes=2,
        down_votes=0,
    )
    s2_cloned = PlanStop(
        id="s_v2_hotel_clone",
        plan_id="pln_v2",
        day_number=1,
        order_index=1,
        place_name="Ba Villa - nhà của Hạnh Phúc",
        category=StopCategory.HOTEL,
        stop_status=StopStatus.FINALIZED_LOCKED,
        is_initial_stop=False,
        is_finalized_stop=True,
        selected_candidate_id="cand_1",
        candidate_options=cand_opts,
        up_votes=2,
        down_votes=0,
    )

    votes_res = MagicMock()
    votes_res.all.return_value = [
        (SimpleNamespace(stop_id="s_v1_hotel", candidate_id="cand_1", user_id="u1"), "Ánh Dương"),
        (SimpleNamespace(stop_id="s_v1_hotel", candidate_id="cand_1", user_id="u2"), "Minh Đức"),
        (SimpleNamespace(stop_id="s_v1_hotel", candidate_id="cand_2", user_id="u3"), "Tùng Dương"),
    ]

    mock_db = _make_mock_db(
        [
            _make_scalar_result("evt_votes"),
            _make_scalars_all_result([v1, v2]),
            _make_scalars_all_result([s1, s2_cloned]),
            votes_res,
        ]
    )

    hist = await PlanHistoryService.get_plan_stage_history(
        db=mock_db, event_id="evt_votes", plan_id="pln_v2"
    )
    assert len(hist.initial_stops) == 1
    assert hist.initial_stops[0].candidate_options[0].votes == ["Ánh Dương", "Minh Đức"]
    assert hist.initial_stops[0].candidate_options[1].votes == ["Tùng Dương"]

    # Cloned v2 stop inherits slot vote history cleanly even though its stop_id is new
    assert len(hist.finalized_stops) == 1
    assert hist.finalized_stops[0].candidate_options[0].votes == ["Ánh Dương", "Minh Đức"]
    assert hist.finalized_stops[0].candidate_options[1].votes == ["Tùng Dương"]

