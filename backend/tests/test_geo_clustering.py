"""Unit tests for TASK-211 Tier-3 Haversine Geo-Clustering & Distance Guard."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pybreaker
import pytest

from app.ai_agents import (
    DEFAULT_BACKUP_MAX_RADIUS_KM,
    DEFAULT_MAX_RADIUS_KM,
    DEFAULT_MAX_TRANSIT_MINUTES,
    AgentState,
    GeoClusteringService,
    PlaceStopDTO,
    build_geo_cluster_tool,
    filter_backup_options_within_radius,
    filter_candidates_within_radius,
    get_half_day_bucket,
    haversine_km,
    optimize_route_order,
)
from app.models.enums import StopCategory, TimeSlot, TransportMode
from app.schemas.place import POIItem, RouteMatrixCell, RouteMatrixResponse


def _make_stop(
    *,
    day_number: int = 1,
    time_slot: TimeSlot = TimeSlot.MORNING,
    order_index: int = 1,
    place_name: str = "Stop",
    place_ref_id: str = "ChIJ1234567890",
    lat: float = 16.0595,
    lng: float = 108.2468,
    category: StopCategory = StopCategory.ATTRACTION,
) -> PlaceStopDTO:
    base_dt = datetime(2026, 12, 18 + (day_number - 1), 9, 0) + timedelta(minutes=order_index * 10)
    return PlaceStopDTO(
        day_number=day_number,
        stop_date=date(2026, 12, 18 + (day_number - 1)),
        time_slot=time_slot,
        order_index=order_index,
        start_time=base_dt,
        end_time=base_dt + timedelta(minutes=60),
        duration_minutes=60,
        place_name=place_name,
        place_ref_id=place_ref_id,
        address="Đà Nẵng",
        category=category,
        lat=lat,
        lng=lng,
        price_level=1,
        estimated_cost=Decimal("200000"),
        cost_per_person=Decimal("100000"),
        transport_mode=TransportMode.TAXI_GRAB,
    )


def _route_path_km(stops: list[PlaceStopDTO]) -> float:
    return sum(
        haversine_km(stops[i].lat, stops[i].lng, stops[i + 1].lat, stops[i + 1].lng)
        for i in range(len(stops) - 1)
    )


def test_half_day_bucket_mapping_and_compact_da_nang_cluster():
    assert get_half_day_bucket(TimeSlot.MORNING) == "FIRST_HALF"
    assert get_half_day_bucket(TimeSlot.AFTERNOON) == "SECOND_HALF"
    assert get_half_day_bucket(TimeSlot.EVENING) == "SECOND_HALF"

    # Compact My Khe Beach corridor stops from mock_places.json (all within ~1.8 km)
    stops = [
        _make_stop(
            time_slot=TimeSlot.AFTERNOON,
            order_index=1,
            place_name="Bãi biển Mỹ Khê",
            place_ref_id="ChIJ_dn_my_khe_beach",
            lat=16.0595,
            lng=108.2468,
        ),
        _make_stop(
            time_slot=TimeSlot.AFTERNOON,
            order_index=2,
            place_name="Bếp Cuốn Đà Nẵng",
            place_ref_id="ChIJ_dn_bep_cuon",
            lat=16.0518,
            lng=108.2452,
            category=StopCategory.RESTAURANT,
        ),
        _make_stop(
            time_slot=TimeSlot.EVENING,
            order_index=3,
            place_name="Nhà hàng Hải sản Bé Mặn",
            place_ref_id="ChIJ_dn_seafood_be_man",
            lat=16.0682,
            lng=108.2435,
            category=StopCategory.RESTAURANT,
        ),
    ]

    service = GeoClusteringService()
    report = service.enforce_distance_guard(stops)

    assert report.passed is True
    assert report.max_radius_km == DEFAULT_MAX_RADIUS_KM
    assert report.max_transit_minutes == DEFAULT_MAX_TRANSIT_MINUTES
    assert len(report.clusters) == 1
    assert report.clusters[0].bucket == "SECOND_HALF"
    assert report.clusters[0].max_radius_from_centroid_km <= DEFAULT_MAX_RADIUS_KM
    assert report.clusters[0].passed_guard is True
    assert [s.order_index for s in report.ordered_stops] == [1, 2, 3]
    assert len(report.clusters[0].hops) == 2
    assert all(hop.within_guard for hop in report.clusters[0].hops)
    assert report.ordered_stops[1].transit_distance_km is not None


def test_cross_city_outlier_rejected():
    stops = [
        _make_stop(
            time_slot=TimeSlot.MORNING,
            order_index=1,
            place_name="Bãi biển Mỹ Khê",
            place_ref_id="ChIJ_dn_my_khe_beach",
            lat=16.0595,
            lng=108.2468,
        ),
        _make_stop(
            time_slot=TimeSlot.MORNING,
            order_index=2,
            place_name="Mường Thanh Luxury",
            place_ref_id="ChIJ_dn_muong_thanh_luxury",
            lat=16.0544,
            lng=108.2478,
        ),
        _make_stop(
            time_slot=TimeSlot.MORNING,
            order_index=3,
            place_name="Bếp Cuốn Đà Nẵng",
            place_ref_id="ChIJ_dn_bep_cuon",
            lat=16.0518,
            lng=108.2452,
        ),
        _make_stop(
            time_slot=TimeSlot.MORNING,
            order_index=4,
            place_name="Bà Nà Hills (Outlier ~28 km)",
            place_ref_id="ChIJ_dn_ba_na_hills_far",
            lat=15.9977,
            lng=107.9881,
        ),
    ]

    service = GeoClusteringService()
    report = service.enforce_distance_guard(stops)

    assert report.passed is False
    assert len(report.ordered_stops) == 3
    assert len(report.rejected_stops) == 1
    assert report.rejected_stops[0].place_ref_id == "ChIJ_dn_ba_na_hills_far"
    assert any("Outlier" in v or "outlier" in v for v in report.violations)
    assert report.clusters[0].passed_guard is False


def test_anti_zigzag_route_optimization_preserves_time_slot_order():
    # Deliberately zigzagging within a ~1.8 km North-South corridor in AFTERNOON
    north = _make_stop(
        time_slot=TimeSlot.AFTERNOON,
        order_index=1,
        place_name="North A",
        place_ref_id="ChIJ_north_a_001",
        lat=16.0680,
        lng=108.2450,
    )
    south = _make_stop(
        time_slot=TimeSlot.AFTERNOON,
        order_index=2,
        place_name="South B",
        place_ref_id="ChIJ_south_b_002",
        lat=16.0520,
        lng=108.2450,
    )
    north_near = _make_stop(
        time_slot=TimeSlot.AFTERNOON,
        order_index=3,
        place_name="North Near C",
        place_ref_id="ChIJ_north_c_003",
        lat=16.0660,
        lng=108.2452,
    )
    south_near = _make_stop(
        time_slot=TimeSlot.AFTERNOON,
        order_index=4,
        place_name="South Near D",
        place_ref_id="ChIJ_south_d_004",
        lat=16.0540,
        lng=108.2452,
    )
    evening_stop = _make_stop(
        time_slot=TimeSlot.EVENING,
        order_index=5,
        place_name="Evening Dinner",
        place_ref_id="ChIJ_evening_005",
        lat=16.0535,
        lng=108.2455,
    )

    zigzag = [north, south, north_near, south_near, evening_stop]
    optimized = optimize_route_order(zigzag, preserve_time_slot_order=True)

    afternoon_before = _route_path_km(zigzag[:4])
    afternoon_after = _route_path_km(optimized[:4])
    assert afternoon_after < afternoon_before * 0.5
    # EVENING must stay strictly after AFTERNOON even though it is geographically near south_near
    assert optimized[-1].time_slot == TimeSlot.EVENING


def test_validate_itinerary_distances_non_mutating():
    stops = [
        _make_stop(
            time_slot=TimeSlot.MORNING,
            order_index=1,
            place_name="My Khe",
            place_ref_id="ChIJ_my_khe_001",
            lat=16.0595,
            lng=108.2468,
        ),
        _make_stop(
            time_slot=TimeSlot.MORNING,
            order_index=2,
            place_name="Far Stop",
            place_ref_id="ChIJ_far_002",
            lat=16.1003,
            lng=108.2775,  # Linh Ung Pagoda (~5.6 km away)
        ),
    ]
    service = GeoClusteringService()
    report = service.validate_itinerary_distances(stops)

    assert report.passed is False
    assert len(report.ordered_stops) == 2
    assert len(report.rejected_stops) == 0
    assert report.ordered_stops[1].place_ref_id == "ChIJ_far_002"
    assert len(report.violations) >= 1


@pytest.mark.asyncio
async def test_async_osrm_duration_guard_and_fallback_resilience():
    stops = [
        _make_stop(
            time_slot=TimeSlot.MORNING,
            order_index=1,
            place_name="Stop A",
            place_ref_id="ChIJ_osrm_a_001",
            lat=16.0595,
            lng=108.2468,
        ),
        _make_stop(
            time_slot=TimeSlot.MORNING,
            order_index=2,
            place_name="Stop B",
            place_ref_id="ChIJ_osrm_b_002",
            lat=16.0518,
            lng=108.2452,
        ),
    ]

    # 1. Mock OSRM reporting 28 minutes travel time even though Haversine is ~0.87 km
    geo_service = MagicMock()
    geo_service.compute_route_matrix = AsyncMock(
        return_value=RouteMatrixResponse(
            cells=[
                RouteMatrixCell(
                    origin_index=0,
                    destination_index=1,
                    distance_km=2.1,
                    duration_minutes=28.0,
                )
            ],
            total=1,
            mode="driving",
            provider="osrm",
        )
    )

    service = GeoClusteringService(geo_service=geo_service)
    slow_report = await service.enforce_distance_guard_async(stops, use_osrm=True)

    assert slow_report.passed is False
    assert slow_report.clusters[0].hops[0].source == "osrm"
    assert slow_report.clusters[0].hops[0].duration_minutes == 28
    assert slow_report.clusters[0].hops[0].within_guard is False

    # 2. CircuitBreakerError / TimeoutError falls back cleanly to Haversine
    geo_service.compute_route_matrix.side_effect = pybreaker.CircuitBreakerError("open")
    fallback_report = await service.enforce_distance_guard_async(stops, use_osrm=True)

    assert fallback_report.passed is True
    assert fallback_report.clusters[0].hops[0].source == "haversine"

    geo_service.compute_route_matrix.side_effect = asyncio.TimeoutError("timeout")
    timeout_report = await service.enforce_distance_guard_async(stops, use_osrm=True)
    assert timeout_report.passed is True
    assert timeout_report.clusters[0].hops[0].source == "haversine"


def test_candidate_and_backup_radius_filters():
    anchor_lat, anchor_lng = 16.0595, 108.2468  # My Khe Beach
    nearby_570m = POIItem(
        place_id="ChIJ_muong_thanh",
        name="Mường Thanh Luxury",
        lat=16.0544,
        lng=108.2478,
    )
    medium_1800m = POIItem(
        place_id="ChIJ_reply_1988",
        name="Cafe Trung Tâm",
        lat=16.0677,
        lng=108.2320,
    )
    far_5600m = POIItem(
        place_id="ChIJ_linh_ung",
        name="Chùa Linh Ứng",
        lat=16.1003,
        lng=108.2775,
    )
    missing_coords = POIItem(place_id="ChIJ_missing", name="No GPS")

    candidates = [far_5600m, missing_coords, medium_1800m, nearby_570m]

    within_2_5 = filter_candidates_within_radius(anchor_lat, anchor_lng, candidates)
    assert [c.place_id for c in within_2_5] == ["ChIJ_muong_thanh", "ChIJ_reply_1988"]

    # Section 6.4 1-Click Swap backup options must lie within 1.0 km
    within_1_0 = filter_backup_options_within_radius(
        anchor_lat,
        anchor_lng,
        candidates,
        max_radius_km=DEFAULT_BACKUP_MAX_RADIUS_KM,
    )
    assert [c.place_id for c in within_1_0] == ["ChIJ_muong_thanh"]


def test_edge_cases_empty_single_multiday_and_time_slot_grouping():
    service = GeoClusteringService()
    empty_report = service.enforce_distance_guard([])
    assert empty_report.passed is True
    assert empty_report.ordered_stops == []

    single = [_make_stop(day_number=1, time_slot=TimeSlot.MORNING, place_ref_id="ChIJ_only_01")]
    single_report = service.enforce_distance_guard(single)
    assert single_report.passed is True
    assert single_report.clusters[0].hops == []
    assert single_report.clusters[0].max_radius_from_centroid_km == 0.0

    # Multi-day + afternoon/evening slot separation check
    multiday = [
        _make_stop(
            day_number=1,
            time_slot=TimeSlot.MORNING,
            order_index=1,
            place_ref_id="ChIJ_d1_m",
            lat=16.0595,
            lng=108.2468,
        ),
        _make_stop(
            day_number=1,
            time_slot=TimeSlot.AFTERNOON,
            order_index=2,
            place_ref_id="ChIJ_d1_a",
            lat=16.0544,
            lng=108.2478,
        ),
        _make_stop(
            day_number=1,
            time_slot=TimeSlot.EVENING,
            order_index=3,
            place_ref_id="ChIJ_d1_e",
            lat=16.0518,
            lng=108.2452,
        ),
        _make_stop(
            day_number=2,
            time_slot=TimeSlot.MORNING,
            order_index=1,
            place_ref_id="ChIJ_d2_m",
            lat=16.1003,
            lng=108.2775,
        ),
    ]
    half_day_report = service.enforce_distance_guard(multiday)
    assert half_day_report.passed is True
    # Day 1 FIRST_HALF (1 stop) + Day 1 SECOND_HALF (2 stops) + Day 2 FIRST_HALF (1 stop)
    assert len(half_day_report.clusters) == 3
    day1_orders = [s.order_index for s in half_day_report.ordered_stops if s.day_number == 1]
    day2_orders = [s.order_index for s in half_day_report.ordered_stops if s.day_number == 2]
    assert day1_orders == [1, 2, 3]
    assert day2_orders == [1]

    slot_service = GeoClusteringService(group_by="time_slot")
    slot_report = slot_service.enforce_distance_guard(multiday)
    assert len(slot_report.clusters) == 4


@pytest.mark.asyncio
async def test_build_geo_cluster_tool_schema_and_execution():
    geo_tool = build_geo_cluster_tool()
    fn_schema = geo_tool.tool_definition["function"]
    assert fn_schema["name"] == "evaluate_distance_guard"
    assert "anchor_lat" in fn_schema["parameters"]["properties"]

    state = AgentState(event_id="evt-211", destination="Đà Nẵng")
    near_res = await geo_tool.execute(
        state=state,
        anchor_lat=16.0595,
        anchor_lng=108.2468,
        target_lat=16.0544,
        target_lng=108.2478,
    )
    assert near_res["within_guard"] is True
    assert near_res["haversine_km"] < 1.0

    far_res = await geo_tool.execute(
        state=state,
        anchor_lat=16.0595,
        anchor_lng=108.2468,
        target_lat=15.9977,
        target_lng=107.9881,
    )
    assert far_res["within_guard"] is False
    assert far_res["haversine_km"] > 20.0
