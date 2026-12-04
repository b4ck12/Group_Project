"""Unit tests for TASK-210 Tier-2 Live Map Check Verification Service."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pybreaker
import pytest

from app.ai_agents import (
    AgentState,
    MapVerifierService,
    OSMNominatimClient,
    OSMPlaceMatch,
    PlaceCandidateInput,
    PlaceStopDTO,
    PlaceVerificationResult,
    VerificationStatus,
    build_verify_place_tool,
    haversine_km,
    is_valid_place_id,
)
from app.ai_agents.grounding.map_verifier import create_osm_breaker
from app.models.enums import StopCategory, TimeSlot, TransportMode
from app.schemas.place import POIItem, PlaceDetailResponse, PlaceSearchResponse
from app.services.places_service import PlaceNotFoundError


def _make_stop(
    *,
    place_name: str = "Bếp Cuốn Đà Nẵng",
    place_ref_id: str = "ChIJ1234567890abcdef",
    address: str = "31-33 Trần Bạch Đằng, Sơn Trà, Đà Nẵng",
    lat: float = 16.0518,
    lng: float = 108.2452,
    start_time: datetime = datetime(2026, 12, 4, 18, 0),
    end_time: datetime = datetime(2026, 12, 4, 19, 30),
    category: StopCategory = StopCategory.RESTAURANT,
) -> PlaceStopDTO:
    return PlaceStopDTO(
        day_number=1,
        stop_date=date(2026, 12, 4),
        time_slot=TimeSlot.EVENING,
        order_index=1,
        start_time=start_time,
        end_time=end_time,
        duration_minutes=90,
        place_name=place_name,
        place_ref_id=place_ref_id,
        address=address,
        category=category,
        lat=lat,
        lng=lng,
        price_level=2,
        estimated_cost=Decimal("450000"),
        cost_per_person=Decimal("225000"),
        transport_mode=TransportMode.TAXI_GRAB,
    )


def _make_google_poi(
    *,
    place_id: str = "ChIJ1234567890abcdef",
    name: str = "Bếp Cuốn Đà Nẵng",
    address: str = "31-33 Trần Bạch Đằng, Phước Mỹ, Sơn Trà, Đà Nẵng",
    lat: float = 16.0519,
    lng: float = 108.2453,
    open_now: bool | None = True,
    weekday_hours: list[str] | None = None,
    extra_meta: dict | None = None,
) -> POIItem:
    meta = {"weekday_hours": weekday_hours if weekday_hours is not None else []}
    if extra_meta:
        meta.update(extra_meta)
    return POIItem(
        place_id=place_id,
        name=name,
        address=address,
        lat=lat,
        lng=lng,
        category="restaurant",
        rating=4.8,
        user_ratings_total=6200,
        price_level=2,
        open_now=open_now,
        metadata=meta,
    )


def _make_osm_match(
    *,
    osm_id: str = "osm:node:99887766",
    name: str = "Bếp Cuốn Đà Nẵng",
    display_name: str = "Bếp Cuốn Đà Nẵng, Trần Bạch Đằng, Sơn Trà, Đà Nẵng",
    lat: float = 16.0520,
    lng: float = 108.2451,
    opening_hours: str | None = "Mo-Su 10:30-22:00",
) -> OSMPlaceMatch:
    return OSMPlaceMatch(
        osm_id=osm_id,
        name=name,
        display_name=display_name,
        lat=lat,
        lng=lng,
        opening_hours=opening_hours,
        category="amenity",
        place_type="restaurant",
    )


def _make_mocks():
    places_service = MagicMock()
    places_service.get_place_details = AsyncMock()
    places_service.search_places = AsyncMock(
        return_value=PlaceSearchResponse(results=[], total=0, provider="google_places")
    )
    osm_client = MagicMock()
    osm_client.search_place = AsyncMock(return_value=[])
    return places_service, osm_client


def test_is_valid_place_id_and_haversine():
    assert is_valid_place_id("ChIJN1t_tDeuEmsRUsoyG83frY4") is True
    assert is_valid_place_id("ChIJ_dn_my_khe_beach") is True
    assert is_valid_place_id("0x314219c5c0000001:0x123456789abcdef0") is True
    assert is_valid_place_id("osm:node:12345678") is True
    assert is_valid_place_id("osm:way:987654") is True

    assert is_valid_place_id("") is False
    assert is_valid_place_id("unknown") is False
    assert is_valid_place_id("gmaps_place") is False
    assert is_valid_place_id("bep_cuon_da_nang") is False
    assert is_valid_place_id("ChIJ space id") is False
    assert is_valid_place_id("ChIJN1t_tDeuEmsRUsoyG83frY4", {"is_fallback": True}) is False

    # Straight-line distance check (My Khe Beach -> Dragon Bridge is ~2.2 km)
    dist = haversine_km(16.0595, 108.2468, 16.0611, 108.2270)
    assert 1.8 < dist < 2.5


@pytest.mark.asyncio
async def test_verify_stop_happy_path_dual_source_and_apply_to_stop():
    places_service, osm_client = _make_mocks()
    google_poi = _make_google_poi(
        weekday_hours=[
            "Monday: 10:30 AM – 10:00 PM",
            "Tuesday: 10:30 AM – 10:00 PM",
            "Wednesday: 10:30 AM – 10:00 PM",
            "Thursday: 10:30 AM – 10:00 PM",
            "Friday: 10:30 AM – 10:00 PM",
            "Saturday: 10:30 AM – 10:00 PM",
            "Sunday: 10:30 AM – 10:00 PM",
        ]
    )
    places_service.get_place_details.return_value = PlaceDetailResponse(place=google_poi)
    osm_client.search_place.return_value = [_make_osm_match()]

    verifier = MapVerifierService(places_service=places_service, osm_client=osm_client)
    stop = _make_stop(
        start_time=datetime(2026, 12, 4, 18, 0), end_time=datetime(2026, 12, 4, 19, 30)
    )

    result = await verifier.verify_stop(stop, destination="Đà Nẵng")

    assert result.status == VerificationStatus.VERIFIED
    assert result.is_verified is True
    assert result.verified_place_id == "ChIJ1234567890abcdef"
    assert result.opening_hours_open is True
    assert result.opening_hours_source == "google_weekday_hours"
    assert set(result.sources_checked) == {"google_places", "osm"}
    assert result.gps_drift_km is not None and result.gps_drift_km < 0.1

    grounded_stop = result.apply_to_stop(stop)
    assert grounded_stop.place_ref_id == google_poi.place_id
    assert grounded_stop.address == google_poi.address
    assert grounded_stop.lat == google_poi.lat
    assert grounded_stop.lng == google_poi.lng


@pytest.mark.asyncio
async def test_verify_place_searches_by_name_and_matches_vietnamese_diacritics():
    places_service, osm_client = _make_mocks()
    google_poi = _make_google_poi(
        place_id="ChIJBepCuonRealId999",
        name="Bếp Cuốn Đà Nẵng",
        weekday_hours=["Friday: 10:00 AM – 10:00 PM"],
    )
    places_service.search_places.return_value = PlaceSearchResponse(
        results=[google_poi], total=1, provider="google_places"
    )
    osm_client.search_place.return_value = [_make_osm_match()]

    verifier = MapVerifierService(places_service=places_service, osm_client=osm_client)
    candidate = PlaceCandidateInput(
        place_name="Bep Cuon Da Nang",
        place_ref_id=None,
        destination="Da Nang",
        lat=16.0518,
        lng=108.2452,
        visit_start=datetime(2026, 12, 4, 12, 0),
        visit_end=datetime(2026, 12, 4, 13, 0),
    )

    result = await verifier.verify_place(candidate)

    assert result.status == VerificationStatus.VERIFIED
    assert result.is_verified is True
    assert result.verified_place_id == "ChIJBepCuonRealId999"
    places_service.get_place_details.assert_not_awaited()
    places_service.search_places.assert_awaited_once()


@pytest.mark.asyncio
async def test_verify_place_rejects_hallucinated_and_synthetic_fallback_ids():
    places_service, osm_client = _make_mocks()
    synthetic_slug_poi = _make_google_poi(
        place_id="bep_cuon_da_nang",
        weekday_hours=["Friday: 08:00 – 22:00"],
    )
    flagged_fallback_poi = _make_google_poi(
        place_id="ChIJRealLookingButFallback1",
        weekday_hours=["Friday: 08:00 – 22:00"],
        extra_meta={"is_fallback": True},
    )
    places_service.search_places.return_value = PlaceSearchResponse(
        results=[synthetic_slug_poi, flagged_fallback_poi],
        total=2,
        provider="google_places",
    )

    verifier = MapVerifierService(places_service=places_service, osm_client=osm_client)
    candidate = PlaceCandidateInput(
        place_name="Bếp Cuốn Đà Nẵng",
        place_ref_id="bep_cuon_da_nang",
        lat=16.0518,
        lng=108.2452,
        visit_start=datetime(2026, 12, 4, 18, 0),
        visit_end=datetime(2026, 12, 4, 19, 0),
    )

    result = await verifier.verify_place(candidate)

    assert result.status == VerificationStatus.NOT_FOUND
    assert result.is_verified is False
    assert any("synthetic" in r.lower() or "invalid" in r.lower() for r in result.rejection_reasons)

    with pytest.raises(ValueError):
        result.apply_to_stop(_make_stop())


@pytest.mark.asyncio
async def test_opening_hours_guard_closed_split_overnight_vietnamese_and_open_now():
    places_service, osm_client = _make_mocks()
    verifier = MapVerifierService(places_service=places_service, osm_client=osm_client)

    # 1. Closed day (Sunday)
    poi_sunday_closed = _make_google_poi(
        weekday_hours=[
            "Saturday: 09:00 – 22:00",
            "Sunday: Closed",
        ]
    )
    places_service.get_place_details.return_value = PlaceDetailResponse(place=poi_sunday_closed)
    res_sunday = await verifier.verify_place(
        PlaceCandidateInput(
            place_name="Bếp Cuốn Đà Nẵng",
            place_ref_id="ChIJ1234567890abcdef",
            visit_start=datetime(2026, 12, 6, 11, 0),  # Sunday
            visit_end=datetime(2026, 12, 6, 12, 30),
        )
    )
    assert res_sunday.status == VerificationStatus.CLOSED_AT_TIME
    assert res_sunday.is_verified is False

    # 2. Split lunch/dinner hours: 15:00 gap rejected, 18:30 dinner accepted
    poi_split = _make_google_poi(weekday_hours=["Friday: 11:00 AM – 2:00 PM, 5:00 PM – 10:00 PM"])
    places_service.get_place_details.return_value = PlaceDetailResponse(place=poi_split)
    res_gap = await verifier.verify_place(
        PlaceCandidateInput(
            place_name="Bếp Cuốn Đà Nẵng",
            place_ref_id="ChIJ1234567890abcdef",
            visit_start=datetime(2026, 12, 4, 15, 0),
            visit_end=datetime(2026, 12, 4, 16, 0),
        )
    )
    assert res_gap.status == VerificationStatus.CLOSED_AT_TIME

    res_dinner = await verifier.verify_place(
        PlaceCandidateInput(
            place_name="Bếp Cuốn Đà Nẵng",
            place_ref_id="ChIJ1234567890abcdef",
            visit_start=datetime(2026, 12, 4, 18, 30),
            visit_end=datetime(2026, 12, 4, 20, 0),
        )
    )
    assert res_dinner.status == VerificationStatus.VERIFIED

    # 3. Overnight span (Friday 6:00 PM - 2:00 AM -> Saturday 01:00 is still open!)
    poi_overnight = _make_google_poi(
        weekday_hours=[
            "Friday: 6:00 PM – 2:00 AM",
            "Saturday: 6:00 PM – 2:00 AM",
        ]
    )
    places_service.get_place_details.return_value = PlaceDetailResponse(place=poi_overnight)
    res_late_night = await verifier.verify_place(
        PlaceCandidateInput(
            place_name="Bếp Cuốn Đà Nẵng",
            place_ref_id="ChIJ1234567890abcdef",
            visit_start=datetime(2026, 12, 5, 1, 0),  # Saturday 01:00 AM
            visit_end=datetime(2026, 12, 5, 1, 45),
        )
    )
    assert res_late_night.status == VerificationStatus.VERIFIED

    res_after_close = await verifier.verify_place(
        PlaceCandidateInput(
            place_name="Bếp Cuốn Đà Nẵng",
            place_ref_id="ChIJ1234567890abcdef",
            visit_start=datetime(2026, 12, 5, 3, 0),
            visit_end=datetime(2026, 12, 5, 4, 0),
        )
    )
    assert res_after_close.status == VerificationStatus.CLOSED_AT_TIME

    # 4. Vietnamese weekday labels + Open 24 hours
    poi_vn = _make_google_poi(
        weekday_hours=[
            "Thứ Hai: 07:00–22:00",
            "Thứ Sáu: Mở cửa cả ngày",
            "Chủ Nhật: Đóng cửa",
        ]
    )
    places_service.get_place_details.return_value = PlaceDetailResponse(place=poi_vn)
    res_vn_open = await verifier.verify_place(
        PlaceCandidateInput(
            place_name="Bếp Cuốn Đà Nẵng",
            place_ref_id="ChIJ1234567890abcdef",
            visit_start=datetime(2026, 12, 4, 23, 0),  # Friday 24h
            visit_end=datetime(2026, 12, 4, 23, 45),
        )
    )
    assert res_vn_open.status == VerificationStatus.VERIFIED

    # 5. open_now=False fallback when weekday_hours are missing
    poi_closed_now = _make_google_poi(open_now=False, weekday_hours=[])
    places_service.get_place_details.return_value = PlaceDetailResponse(place=poi_closed_now)
    res_open_now_false = await verifier.verify_place(
        PlaceCandidateInput(
            place_name="Bếp Cuốn Đà Nẵng",
            place_ref_id="ChIJ1234567890abcdef",
            visit_start=datetime(2026, 12, 4, 18, 0),
            visit_end=datetime(2026, 12, 4, 19, 0),
        )
    )
    assert res_open_now_false.status == VerificationStatus.CLOSED_AT_TIME
    assert res_open_now_false.opening_hours_source == "google_open_now"


@pytest.mark.asyncio
async def test_keyless_gmaps_backfilled_by_osm_opening_hours():
    places_service, osm_client = _make_mocks()
    # GGMapsWebAdapter returns real ChIJ ID but open_now=None and weekday_hours=[]
    gmaps_web_poi = _make_google_poi(
        place_id="0x31421779f1111111:0x2222222222222222",
        open_now=None,
        weekday_hours=[],
    )
    places_service.get_place_details.return_value = PlaceDetailResponse(
        place=gmaps_web_poi, provider="gmaps_web"
    )
    osm_client.search_place.return_value = [
        _make_osm_match(opening_hours="Mo-Fr 07:00-22:00; Sa 08:00-23:00; Su off")
    ]

    verifier = MapVerifierService(places_service=places_service, osm_client=osm_client)
    res_open = await verifier.verify_place(
        PlaceCandidateInput(
            place_name="Bếp Cuốn Đà Nẵng",
            place_ref_id="0x31421779f1111111:0x2222222222222222",
            destination="Đà Nẵng",
            visit_start=datetime(2026, 12, 4, 19, 0),  # Friday
            visit_end=datetime(2026, 12, 4, 20, 30),
        )
    )
    assert res_open.status == VerificationStatus.VERIFIED
    assert res_open.is_verified is True
    assert res_open.opening_hours_source == "osm"

    res_sunday_off = await verifier.verify_place(
        PlaceCandidateInput(
            place_name="Bếp Cuốn Đà Nẵng",
            place_ref_id="0x31421779f1111111:0x2222222222222222",
            destination="Đà Nẵng",
            visit_start=datetime(2026, 12, 6, 12, 0),  # Sunday off
            visit_end=datetime(2026, 12, 6, 13, 0),
        )
    )
    assert res_sunday_off.status == VerificationStatus.CLOSED_AT_TIME
    assert res_sunday_off.is_verified is False


@pytest.mark.asyncio
async def test_unverified_hours_strict_vs_permissive():
    places_service, osm_client = _make_mocks()
    poi_no_hours = _make_google_poi(open_now=None, weekday_hours=[])
    places_service.get_place_details.return_value = PlaceDetailResponse(place=poi_no_hours)
    osm_client.search_place.return_value = [_make_osm_match(opening_hours=None)]

    candidate = PlaceCandidateInput(
        place_name="Bếp Cuốn Đà Nẵng",
        place_ref_id="ChIJ1234567890abcdef",
        visit_start=datetime(2026, 12, 4, 18, 0),
        visit_end=datetime(2026, 12, 4, 19, 0),
    )

    strict_verifier = MapVerifierService(
        places_service=places_service,
        osm_client=osm_client,
        require_verified_hours=True,
    )
    strict_res = await strict_verifier.verify_place(candidate)
    assert strict_res.status == VerificationStatus.UNVERIFIED_HOURS
    assert strict_res.is_verified is False

    permissive_verifier = MapVerifierService(
        places_service=places_service,
        osm_client=osm_client,
        require_verified_hours=False,
    )
    perm_res = await permissive_verifier.verify_place(candidate)
    assert perm_res.status == VerificationStatus.UNVERIFIED_HOURS
    assert perm_res.is_verified is True


@pytest.mark.asyncio
async def test_gps_drift_guard_rejects_distant_matches():
    places_service, osm_client = _make_mocks()
    # POI is in Hanoi (~21.02 N) while candidate expects Da Nang (~16.05 N)
    distant_poi = _make_google_poi(lat=21.0285, lng=105.8542, weekday_hours=["Friday: 08:00-22:00"])
    places_service.get_place_details.return_value = PlaceDetailResponse(place=distant_poi)
    places_service.search_places.return_value = PlaceSearchResponse(
        results=[distant_poi], total=1, provider="google_places"
    )

    verifier = MapVerifierService(
        places_service=places_service,
        osm_client=osm_client,
        max_distance_km=1.5,
    )
    res = await verifier.verify_place(
        PlaceCandidateInput(
            place_name="Bếp Cuốn Đà Nẵng",
            place_ref_id="ChIJ1234567890abcdef",
            lat=16.0518,
            lng=108.2452,
            visit_start=datetime(2026, 12, 4, 18, 0),
        )
    )
    assert res.status == VerificationStatus.NOT_FOUND
    assert res.is_verified is False
    assert any("GPS tolerance" in r for r in res.rejection_reasons)


@pytest.mark.asyncio
async def test_resilience_google_breaker_fallback_to_osm_and_double_failure():
    places_service, osm_client = _make_mocks()
    places_service.get_place_details.side_effect = pybreaker.CircuitBreakerError("open")
    osm_client.search_place.return_value = [_make_osm_match(opening_hours="24/7")]

    verifier = MapVerifierService(places_service=places_service, osm_client=osm_client)
    candidate = PlaceCandidateInput(
        place_name="Bếp Cuốn Đà Nẵng",
        place_ref_id="ChIJ1234567890abcdef",
        lat=16.0518,
        lng=108.2452,
        visit_start=datetime(2026, 12, 4, 18, 0),
    )

    res_osm_fallback = await verifier.verify_place(candidate)
    assert res_osm_fallback.status == VerificationStatus.VERIFIED
    assert res_osm_fallback.is_verified is True
    assert res_osm_fallback.verified_place_id == "osm:node:99887766"

    # When both Google and OSM fail -> PROVIDER_ERROR
    places_service.get_place_details.side_effect = PlaceNotFoundError("not found")
    places_service.search_places.side_effect = asyncio.TimeoutError("timeout")
    osm_client.search_place.side_effect = asyncio.TimeoutError("osm timeout")

    res_both_fail = await verifier.verify_place(candidate)
    assert res_both_fail.status == VerificationStatus.PROVIDER_ERROR
    assert res_both_fail.is_verified is False


@pytest.mark.asyncio
async def test_verify_stops_batch_preserves_order():
    places_service, osm_client = _make_mocks()

    async def _fake_details(place_id: str) -> PlaceDetailResponse:
        if place_id == "ChIJStop1111111":
            return PlaceDetailResponse(
                place=_make_google_poi(
                    place_id="ChIJStop1111111",
                    name="Stop One",
                    lat=16.0518,
                    lng=108.2452,
                    weekday_hours=["Friday: 08:00 – 22:00"],
                )
            )
        raise PlaceNotFoundError("not found")

    places_service.get_place_details.side_effect = _fake_details
    verifier = MapVerifierService(places_service=places_service, osm_client=osm_client)

    stops = [
        _make_stop(place_name="Stop One", place_ref_id="ChIJStop1111111"),
        _make_stop(place_name="Fake Stop Two", place_ref_id="ChIJMissing2222"),
    ]
    results = await verifier.verify_stops_batch(stops, destination="Đà Nẵng", max_concurrency=2)

    assert len(results) == 2
    assert results[0].status == VerificationStatus.VERIFIED
    assert results[1].status == VerificationStatus.NOT_FOUND


@pytest.mark.asyncio
async def test_build_verify_place_tool_schema_and_execution():
    places_service, osm_client = _make_mocks()
    places_service.get_place_details.return_value = PlaceDetailResponse(
        place=_make_google_poi(weekday_hours=["Friday: 08:00 – 22:00"])
    )
    verifier = MapVerifierService(places_service=places_service, osm_client=osm_client)
    map_tool = build_verify_place_tool(verifier)

    fn_schema = map_tool.tool_definition["function"]
    assert fn_schema["name"] == "verify_place_on_map"
    assert "place_name" in fn_schema["parameters"]["properties"]

    state = AgentState(event_id="evt-210", destination="Đà Nẵng")
    output = await map_tool.execute(
        state=state,
        place_name="Bếp Cuốn Đà Nẵng",
        place_ref_id="ChIJ1234567890abcdef",
        visit_start_iso="2026-12-04T18:00:00",
    )
    parsed = PlaceVerificationResult.model_validate(output)
    assert parsed.status == VerificationStatus.VERIFIED
    assert parsed.is_verified is True


@pytest.mark.asyncio
async def test_osm_nominatim_client_search_place_parses_extratags_and_headers():
    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()
    mock_response.json.return_value = [
        {
            "osm_type": "node",
            "osm_id": 555666777,
            "lat": "16.05185",
            "lon": "108.24525",
            "name": "Bếp Cuốn Đà Nẵng",
            "display_name": "Bếp Cuốn Đà Nẵng, Trần Bạch Đằng, Đà Nẵng",
            "category": "amenity",
            "type": "restaurant",
            "extratags": {"opening_hours": "Mo-Su 10:30-22:00"},
        },
        {
            "osm_type": "node",
            "osm_id": 999,
            "lat": "invalid_lat",
            "lon": "108.2",
        },
    ]

    mock_http_client = MagicMock()
    mock_http_client.get = AsyncMock(return_value=mock_response)

    osm_client = OSMNominatimClient(
        base_url="https://nominatim.example.org",
        timeout=2.0,
        user_agent="TripMateAI-Test/1.0",
        breaker=create_osm_breaker(),
        http_client=mock_http_client,
    )
    matches = await osm_client.search_place(
        "Bếp Cuốn Đà Nẵng",
        lat=16.0518,
        lng=108.2452,
        radius_km=3.0,
    )

    assert len(matches) == 1
    assert matches[0].osm_id == "osm:node:555666777"
    assert matches[0].opening_hours == "Mo-Su 10:30-22:00"

    call_kwargs = mock_http_client.get.await_args.kwargs
    assert call_kwargs["params"]["format"] == "jsonv2"
    assert call_kwargs["params"]["extratags"] == 1
    assert "viewbox" in call_kwargs["params"]
    assert call_kwargs["headers"]["User-Agent"] == "TripMateAI-Test/1.0"
