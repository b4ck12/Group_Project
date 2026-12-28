"""Regression tests for Round 8 Curation Quality Guards (Issues 61, 62, 63)."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

import pybreaker
import pytest

from app.ai_agents.dal import AgentCheckpointDAL
from app.ai_agents.grounding.geo_clustering import (
    DEFAULT_ATTRACTION_MAX_RADIUS_KM,
    DEFAULT_ATTRACTION_MAX_TRANSIT_MINUTES,
    GeoClusteringService,
    RouteMatrixProvider,
    build_geo_cluster_tool,
)
from app.ai_agents.grounding.map_verifier import (
    PlaceVerificationResult,
    VerificationStatus,
)
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmRequest,
    LlmResponse,
    Message,
)
from app.ai_agents.state import AgentPhase, AgentState, DailyThemeDTO, PlaceStopDTO
from app.ai_agents.state_machine import (
    DEFAULT_MICRO_INSTRUCTIONS,
    DEFAULT_NEXT_STOP_INSTRUCTIONS,
    VN_TIMEZONE,
)
from app.ai_agents.toolkits import (
    balance_poi_pool_by_category,
    build_commit_micro_plan_tool,
    build_commit_next_stop_tool,
    build_read_only_travel_tools,
)
from app.models.enums import StopCategory, StopStatus, TimeSlot
from app.schemas.place import (
    POIItem,
    PlaceSearchResponse,
    RouteMatrixCell,
    RouteMatrixRequest,
    RouteMatrixResponse,
)
from app.worker import AgentWorkerRuntime


def _verified_result(stop_like) -> PlaceVerificationResult:
    return PlaceVerificationResult(
        status=VerificationStatus.VERIFIED,
        is_verified=True,
        verified_place_id=stop_like.place_ref_id,
        verified_name=stop_like.place_name,
        verified_address=stop_like.address,
        verified_lat=stop_like.lat,
        verified_lng=stop_like.lng,
        sources=["google_places"],
    )


def _stop_payload(
    *,
    day_number: int = 1,
    stop_date: str = "2026-12-27",
    time_slot: str = "MORNING",
    order_index: int = 1,
    start_time: str = "2026-12-27T08:00:00+07:00",
    end_time: str = "2026-12-27T09:30:00+07:00",
    place_name: str = "Cổng Trời Tam Đảo",
    place_ref_id: str = "ChIJCongTroiTamDao01",
    category: str = "ATTRACTION",
    lat: float = 21.4560,
    lng: float = 105.6430,
) -> dict:
    return {
        "day_number": day_number,
        "stop_date": stop_date,
        "time_slot": time_slot,
        "order_index": order_index,
        "start_time": start_time,
        "end_time": end_time,
        "duration_minutes": 90,
        "place_name": place_name,
        "place_ref_id": place_ref_id,
        "address": "Thị trấn Tam Đảo, Vĩnh Phúc",
        "category": category,
        "lat": lat,
        "lng": lng,
        "estimated_cost": "100000",
        "cost_per_person": "50000",
        "candidate_options": [],
        "backup_options": [],
    }


def _make_mock_geo_service(
    *,
    distance_km: float = 7.2,
    duration_minutes: float = 15.0,
    provider: str = "osrm",
) -> MagicMock:
    geo = MagicMock()

    async def _matrix(req: RouteMatrixRequest) -> RouteMatrixResponse:
        cells = []
        for i in range(len(req.origins)):
            for j in range(len(req.destinations)):
                if i == j:
                    cells.append(
                        RouteMatrixCell(
                            origin_index=i,
                            destination_index=j,
                            distance_km=0.0,
                            duration_minutes=0.0,
                        )
                    )
                else:
                    cells.append(
                        RouteMatrixCell(
                            origin_index=i,
                            destination_index=j,
                            distance_km=distance_km,
                            duration_minutes=duration_minutes,
                        )
                    )
        return RouteMatrixResponse(
            cells=cells,
            total=len(cells),
            mode=req.mode,
            provider=provider,
        )

    geo.compute_route_matrix = AsyncMock(side_effect=_matrix)
    return geo


# ---------------------------------------------------------------------------
# Issue 61: Local-Time (+07:00), Chronological, & Time-Slot Realism Guards
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_61_commit_next_stop_local_time_and_chronological_guards():
    """Reject 04:00 AM lunch, UTC date mismatch, time_slot mismatch, and backwards timestamps; accept valid +07:00 stops."""
    verifier = MagicMock()
    verifier.verify_stop = AsyncMock(side_effect=lambda stop, destination=None: _verified_result(stop))
    geo = _make_mock_geo_service(distance_km=1.2, duration_minutes=5.0)
    tool_fn = build_commit_next_stop_tool(map_verifier=verifier, geo_service=geo)

    state = AgentState(
        event_id=str(uuid.uuid4()),
        destination="Tam Đảo",
        macro_locked=True,
        final_locked=False,
        phase=AgentPhase.MICRO_CURATION,
        total_budget=Decimal("6000000"),
    )

    # 1. Exact live Tam Dao bug: 2026-12-26T21:00:00Z == 2026-12-27 04:00+07:00 RESTAURANT labeled AFTERNOON
    with pytest.raises(ValueError, match="00:00–05:30"):
        await tool_fn(
            state,
            output={
                "summary": "Bữa trưa 4h sáng (lỗi UTC)",
                "stop": _stop_payload(
                    day_number=2,
                    stop_date="2026-12-27",
                    time_slot="AFTERNOON",
                    start_time="2026-12-26T21:00:00Z",
                    end_time="2026-12-26T22:30:00Z",
                    place_name="Nhà hàng Thạch Bàn Tam Đảo",
                    place_ref_id="ChIJThachBan0001",
                    category="RESTAURANT",
                ),
            },
        )

    # 2. Local date != stop_date (2026-12-27T21:00:00Z is 2026-12-28 04:00+07:00)
    with pytest.raises(ValueError, match="does not match stop_date"):
        await tool_fn(
            state,
            output={
                "summary": "Sai ngày vì UTC",
                "stop": _stop_payload(
                    day_number=2,
                    stop_date="2026-12-27",
                    time_slot="EVENING",
                    start_time="2026-12-27T21:00:00Z",
                    end_time="2026-12-27T22:00:00Z",
                    place_name="Quảng trường đêm",
                    place_ref_id="ChIJQuangTruongDem01",
                    category="ATTRACTION",
                ),
            },
        )

    # 3. 08:00+07:00 declared as AFTERNOON -> time_slot mismatch
    with pytest.raises(ValueError, match="Time-slot mismatch"):
        await tool_fn(
            state,
            output={
                "summary": "Nông Trại Bản Mây buổi sáng bị gán AFTERNOON",
                "stop": _stop_payload(
                    day_number=2,
                    stop_date="2026-12-27",
                    time_slot="AFTERNOON",
                    start_time="2026-12-27T08:00:00+07:00",
                    end_time="2026-12-27T09:30:00+07:00",
                    place_name="Nông Trại Bản Mây",
                    place_ref_id="ChIJBanMay0001",
                    category="ATTRACTION",
                ),
            },
        )

    # 4. Valid MORNING stop succeeds
    res1 = await tool_fn(
        state,
        output={
            "summary": "Sáng tham quan Cổng Trời",
            "stop": _stop_payload(
                day_number=2,
                stop_date="2026-12-27",
                time_slot="MORNING",
                start_time="2026-12-27T08:00:00+07:00",
                end_time="2026-12-27T09:30:00+07:00",
                place_name="Cổng Trời Tam Đảo",
                place_ref_id="ChIJCongTroi0001",
                category="ATTRACTION",
            ),
        },
    )
    assert res1["status"] == "committed"

    # 5. Same-day backwards timestamp (09:00 < prev end_time 09:30) rejected with actionable local time
    with pytest.raises(ValueError, match="09:30"):
        await tool_fn(
            state,
            output={
                "summary": "Điểm trùng giờ trước",
                "stop": _stop_payload(
                    day_number=2,
                    stop_date="2026-12-27",
                    time_slot="MORNING",
                    start_time="2026-12-27T09:00:00+07:00",
                    end_time="2026-12-27T10:30:00+07:00",
                    place_name="Nhà Thờ Đá Tam Đảo",
                    place_ref_id="ChIJNhaThoDa0002",
                    category="ATTRACTION",
                    lat=21.4570,
                    lng=105.6440,
                ),
            },
        )

    # 6. Valid sequential AFTERNOON lunch (11:30–13:00+07:00) succeeds cleanly
    res2 = await tool_fn(
        state,
        output={
            "summary": "Bữa trưa tại Nhà hàng Thạch Bàn",
            "stop": _stop_payload(
                day_number=2,
                stop_date="2026-12-27",
                time_slot="AFTERNOON",
                start_time="2026-12-27T11:30:00+07:00",
                end_time="2026-12-27T13:00:00+07:00",
                place_name="Nhà hàng Thạch Bàn Tam Đảo",
                place_ref_id="ChIJThachBan0001",
                category="RESTAURANT",
                lat=21.4565,
                lng=105.6435,
            ),
        },
    )
    assert res2["status"] == "committed"
    assert res2["order_index"] == 2

    # 7. Explicit user request for late-night dining permits 05:00+07:00 RESTAURANT
    late_state = state.model_copy(
        update={
            "plan_stops": [],
            "user_desires": {"theme": "Phố cổ ăn đêm và ăn khuya"},
        }
    )
    res_late = await tool_fn(
        late_state,
        output={
            "summary": "Bún chả rạng sáng theo yêu cầu ăn đêm",
            "stop": _stop_payload(
                day_number=1,
                stop_date="2026-12-26",
                time_slot="MORNING",
                start_time="2026-12-26T05:15:00+07:00",
                end_time="2026-12-26T06:00:00+07:00",
                place_name="Quán Phở Đêm",
                place_ref_id="ChIJPhoDem0001",
                category="RESTAURANT",
            ),
        },
    )
    assert res_late["status"] == "committed"


@pytest.mark.asyncio
async def test_issue_61_commit_micro_plan_enforces_local_time_guards():
    """Bulk commit_micro_plan also rejects pre-dawn dining and time_slot mismatches."""
    verifier = MagicMock()
    verifier.verify_stops_batch = AsyncMock(
        side_effect=lambda stops, destination=None: [_verified_result(s) for s in stops]
    )
    geo = _make_mock_geo_service(distance_km=1.0, duration_minutes=4.0)
    tool_fn = build_commit_micro_plan_tool(map_verifier=verifier, geo_service=geo)
    state = AgentState(
        event_id=str(uuid.uuid4()),
        destination="Tam Đảo",
        macro_locked=True,
        phase=AgentPhase.MICRO_CURATION,
        total_budget=Decimal("5000000"),
    )

    with pytest.raises(ValueError, match="Time-slot mismatch"):
        await tool_fn(
            state,
            output={
                "summary": "Bulk draft with wrong time slot",
                "stops": [
                    _stop_payload(
                        day_number=1,
                        stop_date="2026-12-27",
                        time_slot="EVENING",
                        start_time="2026-12-27T09:00:00+07:00",
                        end_time="2026-12-27T10:30:00+07:00",
                        place_name="Cổng Trời Tam Đảo",
                        place_ref_id="ChIJCongTroi0001",
                    )
                ],
            },
        )


@pytest.mark.asyncio
async def test_issue_61_62_worker_curate_context_local_times_and_balanced_pool():
    """Worker sends existing stops in +07:00 local time, day_category_counts, and category-balanced cached_poi_pool."""
    event_id = str(uuid.uuid4())
    plan_id = str(uuid.uuid4())
    captured_instructions: list[str] = []

    class _InspectingModel(LLMModelAbstraction):
        def __init__(self) -> None:
            pass

        async def generate(self, request: LlmRequest) -> LlmResponse:
            joined = (
                "\n".join(request.instructions)
                if isinstance(request.instructions, list)
                else str(request.instructions or "")
            )
            captured_instructions.append(joined)
            return LlmResponse(
                content=[Message(role="assistant", content="Không cần thêm điểm.")],
                provider="deepseek",
                model="deepseek-chat",
                usage_metadata={"input_tokens": 10, "output_tokens": 5},
            )

    # Store Stop #1 with UTC timestamp (01:00Z == 08:00+07:00)
    day1_stop = PlaceStopDTO(
        day_number=1,
        stop_date=date(2026, 12, 27),
        time_slot=TimeSlot.MORNING,
        order_index=1,
        start_time=datetime(2026, 12, 27, 1, 0, tzinfo=timezone.utc),
        end_time=datetime(2026, 12, 27, 2, 30, tzinfo=timezone.utc),
        duration_minutes=90,
        place_name="Cổng Trời Tam Đảo",
        place_ref_id="ChIJUsedStop0001",
        address="Tam Đảo",
        category=StopCategory.ATTRACTION,
        lat=21.4560,
        lng=105.6430,
        estimated_cost=Decimal("50000"),
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
    )

    # Heavy cafe-biased cached_poi_pool: 4 attractions + 4 restaurants + 25 newer cafes
    raw_pool = [
        {"place_id": f"ChIJAttr{i:02d}", "name": f"Attraction {i}", "search_category": "ATTRACTION"}
        for i in range(4)
    ] + [
        {"place_id": f"ChIJRest{i:02d}", "name": f"Restaurant {i}", "search_category": "RESTAURANT"}
        for i in range(4)
    ] + [
        {"place_id": f"ChIJCafe{i:02d}", "name": f"Cafe {i}", "search_category": "CAFE"}
        for i in range(25)
    ]

    initial_state = AgentState(
        event_id=event_id,
        destination="Tam Đảo",
        macro_locked=True,
        final_locked=False,
        phase=AgentPhase.MICRO_CURATION,
        daily_themes=[DailyThemeDTO(day=1, theme="Khám phá Tam Đảo")],
        plan_stops=[day1_stop],
        user_desires={"cached_poi_pool": raw_pool},
    )

    mock_dal = MagicMock(spec=AgentCheckpointDAL)
    mock_dal.recover_or_initialize_state = AsyncMock(return_value=(initial_state, True))
    mock_dal.save_checkpoint = AsyncMock(return_value=MagicMock(version=2))

    runtime = AgentWorkerRuntime(
        model=_InspectingModel(),
        checkpoint_dal=mock_dal,
        session_factory=None,
    )
    runtime._hydrate_state_from_db = AsyncMock(side_effect=lambda _eid, st: st)  # type: ignore[method-assign]
    runtime._persist_with_session = AsyncMock(return_value=None)  # type: ignore[method-assign]
    runtime._record_metrics = AsyncMock(return_value=None)  # type: ignore[method-assign]

    with (
        patch("app.worker.publish_room_event", new_callable=AsyncMock),
        patch("app.worker.release_curate_next_stop_lock", new_callable=AsyncMock),
    ):
        await runtime.execute_task(
            event_id=event_id,
            task_type="CURATE_NEXT_STOP",
            payload={"plan_id": plan_id},
        )

    assert captured_instructions
    marker = "CURRENT PROGRESSIVE CURATION STATE (authoritative DB truth):\n"
    ctx_json = captured_instructions[0].split(marker, 1)[1].splitlines()[0]
    ctx = json.loads(ctx_json)

    # Issue 61: existing stop times converted to +07:00 (08:00 & 09:30)
    assert ctx["existing_active_stops"][0]["start_time"] == "2026-12-27T08:00:00+07:00"
    assert ctx["existing_active_stops"][0]["end_time"] == "2026-12-27T09:30:00+07:00"

    # Issue 62: day_category_counts present and cached_poi_pool balanced (cafes capped at 6!)
    assert ctx["day_category_counts"] == {"1": {"ATTRACTION": 1}}
    pool_cats = [p.get("search_category") for p in ctx["cached_poi_pool"]]
    assert pool_cats.count("CAFE") <= 6
    assert pool_cats.count("ATTRACTION") == 4
    assert pool_cats.count("RESTAURANT") == 4


# ---------------------------------------------------------------------------
# Issue 62: Category-Balanced cached_poi_pool & Anti-Cafe-Bias Prompt Rules
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_62_balance_poi_pool_and_search_places_category_quota():
    """Heavy cafe search results never crowd out ATTRACTION, RESTAURANT, or HOTEL entries in cached_poi_pool."""
    seed_pool = (
        [
            {"place_id": f"ChIJAttr{i}", "name": f"Điểm tham quan {i}", "search_category": "ATTRACTION"}
            for i in range(5)
        ]
        + [
            {"place_id": f"ChIJRest{i}", "name": f"Nhà hàng {i}", "search_category": "RESTAURANT"}
            for i in range(5)
        ]
        + [
            {"place_id": f"ChIJHotel{i}", "name": f"Khách sạn {i}", "search_category": "HOTEL"}
            for i in range(2)
        ]
        + [
            {"place_id": f"ChIJCafe{i}", "name": f"Quán Cafe {i}", "search_category": "CAFE"}
            for i in range(30)
        ]
    )

    balanced_40 = balance_poi_pool_by_category(seed_pool, max_total=40, max_per_category=8)
    cats_40 = [p["search_category"] for p in balanced_40]
    assert cats_40.count("CAFE") == 8
    assert cats_40.count("ATTRACTION") == 5
    assert cats_40.count("RESTAURANT") == 5
    assert cats_40.count("HOTEL") == 2

    balanced_25 = balance_poi_pool_by_category(seed_pool, max_total=25, max_per_category=6)
    cats_25 = [p["search_category"] for p in balanced_25]
    assert cats_25.count("CAFE") == 6
    assert cats_25.count("ATTRACTION") == 5
    assert cats_25.count("RESTAURANT") == 5
    assert cats_25.count("HOTEL") == 2

    # Also verify live search_places tool applies per-category cap and infers category from POI when omitted
    mock_places = MagicMock()
    mock_places.search_places = AsyncMock(
        return_value=PlaceSearchResponse(
            results=[
                POIItem(
                    place_id=f"ChIJCafeNew{i}",
                    name=f"New Cafe {i}",
                    address="Đà Lạt",
                    lat=11.94 + i * 0.001,
                    lng=108.44,
                    category="CAFE",
                )
                for i in range(12)
            ],
            total=12,
            provider="gmaps_web",
        )
    )
    tools = {t.name: t for t in build_read_only_travel_tools(places_service=mock_places)}
    search_tool = tools["search_places"]
    state = AgentState(
        event_id="ev-62",
        destination="Đà Lạt",
        user_desires={
            "cached_poi_pool": [
                {"place_id": f"ChIJAttrOld{i}", "name": f"Thác {i}", "search_category": "ATTRACTION"}
                for i in range(5)
            ]
        },
    )

    await search_tool.execute(state=state, query="cafe view đẹp Đà Lạt")
    stored_pool = state.user_desires["cached_poi_pool"]
    stored_cats = [p.get("search_category") for p in stored_pool]
    assert stored_cats.count("CAFE") == 8
    assert stored_cats.count("ATTRACTION") == 5

    # Prompt sanity checks
    assert "AT MOST 1 `CAFE`" in DEFAULT_NEXT_STOP_INSTRUCTIONS
    assert "explicit `category`" in DEFAULT_NEXT_STOP_INSTRUCTIONS
    assert "+07:00" in DEFAULT_NEXT_STOP_INSTRUCTIONS
    assert "+07:00" in DEFAULT_MICRO_INSTRUCTIONS


# ---------------------------------------------------------------------------
# Issue 63: Category- & Travel-Time-Aware Distance Guard + OSRM Wiring
# ---------------------------------------------------------------------------


def _make_stop_vn(
    *,
    order_index: int,
    place_name: str,
    place_ref_id: str,
    category: StopCategory,
    lat: float,
    lng: float,
    time_slot: TimeSlot = TimeSlot.MORNING,
    hour: int = 8,
) -> PlaceStopDTO:
    start = datetime(2026, 12, 27, hour, 0, tzinfo=VN_TIMEZONE)
    return PlaceStopDTO(
        day_number=1,
        stop_date=date(2026, 12, 27),
        time_slot=time_slot,
        order_index=order_index,
        start_time=start,
        end_time=start + timedelta(minutes=90),
        duration_minutes=90,
        place_name=place_name,
        place_ref_id=place_ref_id,
        address="Đà Lạt, Lâm Đồng",
        category=category,
        lat=lat,
        lng=lng,
        estimated_cost=Decimal("100000"),
        cost_per_person=Decimal("50000"),
    )


@pytest.mark.asyncio
async def test_issue_63_category_aware_osrm_distance_guard_thresholds_and_provider_abstraction():
    """6 km / 15 min ATTRACTION hop passes; 6 km CAFE hop fails; 40 min outlier fails; Google Routes provider plugs in cleanly."""
    # Two stops ~6.0 km straight-line apart in Da Lat
    downtown_lat, downtown_lng = 11.9404, 108.4383
    six_km_lat, six_km_lng = 11.9944, 108.4383  # ~6.00 km North
    fifteen_km_lat, fifteen_km_lng = 12.0754, 108.4383  # ~15.01 km North

    # 1. 6 km / 15 min ATTRACTION -> ATTRACTION passes with OSRM
    fast_osrm = _make_mock_geo_service(distance_km=7.4, duration_minutes=15.0, provider="osrm")
    assert isinstance(fast_osrm, RouteMatrixProvider)
    service = GeoClusteringService(geo_service=fast_osrm, category_aware=True)
    assert service.attraction_max_radius_km == DEFAULT_ATTRACTION_MAX_RADIUS_KM
    assert service.attraction_max_transit_minutes == DEFAULT_ATTRACTION_MAX_TRANSIT_MINUTES

    attr_pair = [
        _make_stop_vn(
            order_index=1,
            place_name="Quảng trường Lâm Viên",
            place_ref_id="ChIJLamVien01",
            category=StopCategory.ATTRACTION,
            lat=downtown_lat,
            lng=downtown_lng,
            hour=8,
        ),
        _make_stop_vn(
            order_index=2,
            place_name="Thung Lũng Tình Yêu",
            place_ref_id="ChIJThungLung02",
            category=StopCategory.ATTRACTION,
            lat=six_km_lat,
            lng=six_km_lng,
            hour=10,
        ),
    ]
    ok_report = await service.enforce_distance_guard_async(attr_pair, use_osrm=True)
    assert ok_report.passed is True
    assert len(ok_report.rejected_stops) == 0
    assert ok_report.clusters[0].hops[0].source == "osrm"
    assert ok_report.clusters[0].hops[0].duration_minutes == 15
    assert ok_report.clusters[0].hops[0].within_guard is True

    # 2. Same 6 km / 15 min distance for a CAFE hop is REJECTED (tight locality <= 2.5 km)
    cafe_pair = [
        _make_stop_vn(
            order_index=1,
            place_name="Quảng trường Lâm Viên",
            place_ref_id="ChIJLamVien01",
            category=StopCategory.ATTRACTION,
            lat=downtown_lat,
            lng=downtown_lng,
            hour=8,
        ),
        _make_stop_vn(
            order_index=2,
            place_name="Quán Cafe Xa 6km",
            place_ref_id="ChIJCafeXa002",
            category=StopCategory.CAFE,
            lat=six_km_lat,
            lng=six_km_lng,
            hour=10,
        ),
    ]
    cafe_report = await service.enforce_distance_guard_async(cafe_pair, use_osrm=True)
    assert cafe_report.passed is False
    assert len(cafe_report.rejected_stops) == 1
    assert cafe_report.rejected_stops[0].place_ref_id == "ChIJCafeXa002"

    # 3. Same 6 km ATTRACTION hop taking 40 min via OSRM is REJECTED (> 30 min road travel time)
    slow_osrm = _make_mock_geo_service(distance_km=9.8, duration_minutes=40.0, provider="osrm")
    slow_service = GeoClusteringService(geo_service=slow_osrm, category_aware=True)
    slow_report = await slow_service.enforce_distance_guard_async(attr_pair, use_osrm=True)
    assert slow_report.passed is False
    assert slow_report.clusters[0].hops[0].duration_minutes == 40
    assert slow_report.clusters[0].hops[0].within_guard is False

    # 4. 15 km ATTRACTION hop is REJECTED even if OSRM says 20 min (> 12 km soft distance cap)
    far_attr_pair = [
        attr_pair[0],
        _make_stop_vn(
            order_index=2,
            place_name="Đồi Chè Cầu Đất Xa",
            place_ref_id="ChIJCauDat15km",
            category=StopCategory.ATTRACTION,
            lat=fifteen_km_lat,
            lng=fifteen_km_lng,
            hour=10,
        ),
    ]
    far_report = await service.enforce_distance_guard_async(far_attr_pair, use_osrm=True)
    assert far_report.passed is False
    assert len(far_report.rejected_stops) == 1

    # 5. Graceful Haversine fallback when OSRM times out or circuit breaker opens
    flaky_osrm = MagicMock()
    flaky_osrm.compute_route_matrix = AsyncMock(side_effect=asyncio.TimeoutError("osrm timeout"))
    fallback_service = GeoClusteringService(geo_service=flaky_osrm, category_aware=True)
    fallback_report = await fallback_service.enforce_distance_guard_async(attr_pair, use_osrm=True)
    assert fallback_report.passed is True
    assert fallback_report.clusters[0].hops[0].source == "haversine"

    flaky_osrm.compute_route_matrix = AsyncMock(side_effect=pybreaker.CircuitBreakerError("open"))
    breaker_report = await fallback_service.enforce_distance_guard_async(attr_pair, use_osrm=True)
    assert breaker_report.passed is True
    assert breaker_report.clusters[0].hops[0].source == "haversine"

    # 6. Pluggable Google Routes adapter works through RouteMatrixProvider with zero guard changes
    google_routes = _make_mock_geo_service(
        distance_km=7.1, duration_minutes=14.0, provider="google_routes"
    )
    gr_service = GeoClusteringService(geo_service=google_routes, category_aware=True)
    gr_report = await gr_service.enforce_distance_guard_async(attr_pair, use_osrm=True)
    assert gr_report.passed is True
    assert gr_report.clusters[0].hops[0].source == "google_routes"


@pytest.mark.asyncio
async def test_issue_63_commit_next_stop_and_eval_tool_use_osrm_category_aware_guard():
    """commit_next_stop and evaluate_distance_guard wire OSRM + category-aware limits end-to-end."""
    verifier = MagicMock()
    verifier.verify_stop = AsyncMock(side_effect=lambda stop, destination=None: _verified_result(stop))
    osrm_mock = _make_mock_geo_service(distance_km=7.2, duration_minutes=15.0, provider="osrm")

    tool_fn = build_commit_next_stop_tool(map_verifier=verifier, geo_service=osrm_mock)

    stop1 = _make_stop_vn(
        order_index=1,
        place_name="Quảng trường Lâm Viên",
        place_ref_id="ChIJLamVien01",
        category=StopCategory.ATTRACTION,
        lat=11.9404,
        lng=108.4383,
        hour=8,
    ).model_copy(update={"stop_status": StopStatus.SELECTED_AFTER_VOTE})

    state = AgentState(
        event_id=str(uuid.uuid4()),
        destination="Đà Lạt",
        macro_locked=True,
        final_locked=False,
        phase=AgentPhase.MICRO_CURATION,
        total_budget=Decimal("6000000"),
        plan_stops=[stop1],
    )

    # 6 km CAFE in same MORNING half-day is rejected
    with pytest.raises(ValueError, match="Tier-3 Distance Guard failed"):
        await tool_fn(
            state,
            output={
                "summary": "Cafe xa 6km",
                "stop": _stop_payload(
                    day_number=1,
                    stop_date="2026-12-27",
                    time_slot="MORNING",
                    start_time="2026-12-27T10:00:00+07:00",
                    end_time="2026-12-27T11:15:00+07:00",
                    place_name="Cafe Xa 6km",
                    place_ref_id="ChIJCafeXa002",
                    category="CAFE",
                    lat=11.9944,
                    lng=108.4383,
                ),
            },
        )

    # 6 km / 15 min ATTRACTION in same MORNING half-day succeeds and persists OSRM transit metrics
    res = await tool_fn(
        state,
        output={
            "summary": "Tham quan Thung Lũng Tình Yêu (15 phút xe)",
            "stop": _stop_payload(
                day_number=1,
                stop_date="2026-12-27",
                time_slot="MORNING",
                start_time="2026-12-27T10:00:00+07:00",
                end_time="2026-12-27T11:30:00+07:00",
                place_name="Thung Lũng Tình Yêu",
                place_ref_id="ChIJThungLung02",
                category="ATTRACTION",
                lat=11.9944,
                lng=108.4383,
            ),
        },
    )
    assert res["status"] == "committed"
    added = state.plan_stops[-1]
    assert added.transit_duration_minutes == 15
    assert added.transit_distance_km == 7.2

    # evaluate_distance_guard tool honors target_category with OSRM
    eval_tool = build_geo_cluster_tool(
        GeoClusteringService(geo_service=osrm_mock, category_aware=True)
    )
    attr_eval = await eval_tool.execute(
        state=state,
        anchor_lat=11.9404,
        anchor_lng=108.4383,
        target_lat=11.9944,
        target_lng=108.4383,
        target_category="ATTRACTION",
    )
    assert attr_eval["within_guard"] is True
    assert attr_eval["source"] == "osrm"
    assert attr_eval["max_transit_minutes"] == 30

    cafe_eval = await eval_tool.execute(
        state=state,
        anchor_lat=11.9404,
        anchor_lng=108.4383,
        target_lat=11.9944,
        target_lng=108.4383,
        target_category="CAFE",
    )
    assert cafe_eval["within_guard"] is False
    assert cafe_eval["max_radius_km"] == 2.5
