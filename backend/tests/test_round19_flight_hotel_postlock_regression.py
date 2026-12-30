"""Round 19 regression tests covering Issues 91-96 & 18.5 (Flight & Hotel-First Planning, hotel_api v2, plane_ticket v0.4.0, Post-Lock & Backups)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

import pytest

from app.ai_agents.context_loader import (
    ActivePlanSnapshot,
    AgentContextLoader,
    RoomContextSnapshot,
)
from app.ai_agents.persistence import (
    backfill_stop_backup_options_on_lock,
    ensure_real_backup_options,
)
from app.ai_agents.state import (
    AgentPhase,
    AgentState,
    DailyThemeDTO,
    PlaceStopDTO,
    TransitInfoDTO,
)
from app.ai_agents.state_machine import (
    REALTIME_CAPABILITY_BOUNDARIES,
    TwoPhaseStateMachine,
    VN_TIMEZONE,
)
from app.ai_agents.toolkits import (
    build_commit_next_stop_tool,
    build_macro_toolkit,
    build_read_only_travel_tools,
    build_search_flights_tool,
    build_update_trip_facts_tool,
)
from app.api.v1.plans import _build_final_lock_announcement, fetch_more_backup_options
from app.models.enums import EventScope, PlanStatus, StopCategory, StopStatus, TimeSlot, TransportMode
from app.models.event import Event
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.schemas.consensus import CandidateOption, FetchMoreBackupsRequest
from app.schemas.place import PlaceSearchResponse
from app.services.external_travel_service import (
    ExternalTravelService,
    create_hotel_api_breaker,
)
from app.services.flight_service import (
    FlightService,
    create_flight_api_breaker,
    resolve_airport_iata,
)
from app.services.vote_service import (
    _maybe_auto_anchor_hotel_checkout,
    _sync_candidate_to_stop,
)
from app.worker import (
    _build_votable_flight_stop_dto,
    _compute_next_slot_target,
    _parse_time_window_hhmm,
    _precompute_intercity_departure_route,
)


class _InMemoryCache:
    def __init__(self) -> None:
        self.store: dict[str, object] = {}

    async def get(self, key: str):
        return self.store.get(key)

    async def set(self, key: str, value, ttl: int = 300):
        self.store[key] = value


def _make_stop_dto(
    *,
    day_number: int = 1,
    order_index: int = 1,
    stop_date: date = date(2027, 2, 14),
    start_hour: int = 9,
    end_hour: int = 10,
    place_name: str = "Cầu Rồng Đà Nẵng",
    place_ref_id: str = "ChIJCauRongDaNang0001",
    category: StopCategory = StopCategory.ATTRACTION,
    lat: float = 16.0611,
    lng: float = 108.2272,
    estimated_cost: Decimal = Decimal("0"),
    stop_status: StopStatus = StopStatus.SELECTED_AFTER_VOTE,
    candidate_options: list[CandidateOption] | None = None,
    metadata: dict | None = None,
    slot_title: str | None = None,
) -> PlaceStopDTO:
    start_dt = datetime(stop_date.year, stop_date.month, stop_date.day, start_hour, 0, tzinfo=VN_TIMEZONE)
    end_dt = datetime(stop_date.year, stop_date.month, stop_date.day, end_hour, 0, tzinfo=VN_TIMEZONE)
    slot = TimeSlot.MORNING if start_hour < 12 else TimeSlot.AFTERNOON if start_hour < 18 else TimeSlot.EVENING
    return PlaceStopDTO(
        day_number=day_number,
        stop_date=stop_date,
        time_slot=slot,
        order_index=order_index,
        start_time=start_dt,
        end_time=end_dt,
        duration_minutes=max(30, (end_hour - start_hour) * 60),
        slot_title=slot_title,
        place_name=place_name,
        place_ref_id=place_ref_id,
        address="Đà Nẵng, Việt Nam",
        category=category,
        lat=lat,
        lng=lng,
        estimated_cost=estimated_cost,
        stop_status=stop_status,
        candidate_options=candidate_options or [],
        metadata=metadata or {},
    )


# ---------------------------------------------------------------------------
# Issue 96 — Final Lock Announcement, Guaranteed Backup Pool, open_now Fix, Cleanup
# ---------------------------------------------------------------------------


def test_issue_96_final_lock_announcement_and_repo_cleanup():
    solo_msg = _build_final_lock_announcement(
        plan_title="Đà Nẵng 2N1Đ",
        version_number=2,
        group_size=1,
    )
    group_msg = _build_final_lock_announcement(
        plan_title="Đà Nẵng 2N1Đ",
        version_number=2,
        group_size=4,
    )
    assert "Bản 2" in solo_msg and "Xuất PDF" in solo_msg and ".ics" in solo_msg
    assert "Rổ dự phòng" in solo_msg and "@TripMate" in solo_msg and "Bản 3" in solo_msg
    assert "Bạn đã có thể" in solo_msg
    assert "Cả nhóm đã có thể" in group_msg

    # Verify accidental hotel_api/AGENTS.md is deleted
    repo_root = Path(__file__).resolve().parents[2]
    assert not (repo_root / "hotel_api" / "AGENTS.md").exists()


def test_issue_96_ensure_and_backfill_real_backup_options():
    c1 = CandidateOption(
        candidate_id="c1",
        place_name="Bánh Mì Bà Lan",
        place_ref_id="ChIJBanhMiBaLan000001",
        category=StopCategory.RESTAURANT,
        address="62 Trưng Nữ Vương, Đà Nẵng",
        lat=16.0605,
        lng=108.2215,
        estimated_cost=40000,
    )
    c2 = CandidateOption(
        candidate_id="c2",
        place_name="Mì Quảng Bà Mua",
        place_ref_id="ChIJMiQuangBaMua00002",
        category=StopCategory.RESTAURANT,
        address="19 Trần Bình Trọng, Đà Nẵng",
        lat=16.0630,
        lng=108.2205,
        estimated_cost=50000,
    )
    stop_dto = _make_stop_dto(
        place_name=c1.place_name,
        place_ref_id=c1.place_ref_id,
        category=StopCategory.RESTAURANT,
        lat=16.0605,
        lng=108.2215,
        candidate_options=[c1, c2],
    )
    backups = ensure_real_backup_options(stop_dto)
    assert len(backups) == 1
    assert backups[0].place_ref_id == c2.place_ref_id
    assert backups[0].address == c2.address
    assert backups[0].lat == c2.lat
    assert backups[0].lng == c2.lng

    # TRANSPORT & fixed checkout stops must receive empty backups
    transport_dto = _make_stop_dto(category=StopCategory.TRANSPORT, candidate_options=[c1, c2])
    assert ensure_real_backup_options(transport_dto) == []
    checkout_dto = _make_stop_dto(
        category=StopCategory.HOTEL,
        metadata={"fixed_anchor": True, "is_hotel_checkout": True},
        candidate_options=[c1, c2],
    )
    assert ensure_real_backup_options(checkout_dto) == []

    # Locking a stop promotes losing candidate_options into backup_options & strips winner
    orm_stop = PlanStop(
        id=str(uuid.uuid4()),
        plan_id="plan-1",
        day_number=1,
        order_index=1,
        place_name=c2.place_name,
        place_ref_id=c2.place_ref_id,
        address=c2.address,
        lat=c2.lat,
        lng=c2.lng,
        category=StopCategory.RESTAURANT,
        candidate_options=[c1.model_dump(mode="json"), c2.model_dump(mode="json")],
        backup_options=[
            {
                "option_index": 2,
                "place_name": c2.place_name,
                "place_ref_id": c2.place_ref_id,
                "category": "RESTAURANT",
                "estimated_cost": 50000,
                "distance_km": 0.3,
            }
        ],
    )
    backfill_stop_backup_options_on_lock(orm_stop)
    assert len(orm_stop.backup_options) == 1
    assert orm_stop.backup_options[0]["place_ref_id"] == c1.place_ref_id
    assert orm_stop.backup_options[0]["address"] == c1.address


@pytest.mark.asyncio
async def test_issue_96_fetch_more_backups_open_now_only_when_ongoing():
    async def _run_for_status(status: PlanStatus) -> bool:
        ev = SimpleNamespace(id="ev-1", destination="Đà Nẵng")
        pl = SimpleNamespace(id="pl-1", event_id="ev-1", status=status)
        st = SimpleNamespace(
            id="st-1",
            plan_id="pl-1",
            place_name="Cầu Rồng",
            place_ref_id="ChIJCauRong001",
            address="Đà Nẵng",
            category=StopCategory.ATTRACTION,
            lat=16.0611,
            lng=108.2272,
            estimated_cost=0,
            backup_options=[],
        )
        db = AsyncMock()
        res_ev = MagicMock()
        res_ev.scalar_one_or_none.return_value = ev
        res_pl = MagicMock()
        res_pl.scalar_one_or_none.return_value = pl
        res_st = MagicMock()
        res_st.scalar_one_or_none.return_value = st
        db.execute = AsyncMock(side_effect=[res_ev, res_pl, res_st])

        places_mock = MagicMock()
        places_mock.search_places = AsyncMock(
            return_value=PlaceSearchResponse(results=[], total=0, provider="google_places")
        )
        await fetch_more_backup_options(
            event_id="ev-1",
            plan_id="pl-1",
            stop_id="st-1",
            request=FetchMoreBackupsRequest(exclude_place_ref_ids=[]),
            _member=MagicMock(),
            db=db,
            places_svc=places_mock,
        )
        return bool(places_mock.search_places.call_args.kwargs["open_now"])

    assert await _run_for_status(PlanStatus.VOTING) is False
    assert await _run_for_status(PlanStatus.FINALIZED) is False
    assert await _run_for_status(PlanStatus.ONGOING) is True


# ---------------------------------------------------------------------------
# Issue 92 — plane_ticket v0.4.0 Wiring & Exact-Only Global IATA Fallback
# ---------------------------------------------------------------------------


def test_issue_92_group_size_cap_and_exact_only_iata_fallback():
    state = AgentState(event_id="evt-large", group_size=100)
    assert state.group_size == 100
    with pytest.raises(Exception):
        AgentState(event_id="evt-too-large", group_size=101)

    # Exact global cities from plane_ticket.airports resolve cleanly
    assert resolve_airport_iata("Paris") == "CDG"
    assert resolve_airport_iata("London") == "LHR"
    assert resolve_airport_iata("Sydney") == "SYD"
    # Non-airport mountain towns must NEVER false-match via substring containment
    assert resolve_airport_iata("Tam Đảo") is None
    assert resolve_airport_iata("Sa Pa") is None
    assert resolve_airport_iata("Sơn Tây") is None


@pytest.mark.asyncio
async def test_issue_92_flight_service_v04_group_batching_filters_and_tool_default_adults():
    fake_opt = SimpleNamespace(
        airlines=["Vietnam Airlines"],
        origin="HAN",
        destination="DAD",
        departure_date="2027-02-14",
        departure_time="08:15",
        arrival_date="2027-02-14",
        arrival_time="09:35",
        duration_minutes=80,
        duration_text="1h 20m",
        stops=0,
        price=14400000,
        price_per_person=1200000,
        currency="VND",
        is_best=True,
        booking_link="https://www.google.com/travel/flights?q=HAN+DAD",
        segments=[SimpleNamespace(flight_number="VN 163")],
        layovers=[SimpleNamespace(airport="SGN", duration_minutes=45, duration_text="45m")],
    )
    fake_group_info = SimpleNamespace(
        is_group_booking=True,
        max_verified_seats=9,
        seats_confirmed=False,
        batches=[
            SimpleNamespace(adults=9, children=0, infants=0),
            SimpleNamespace(adults=3, children=0, infants=0),
        ],
        note="Split into 2 bookings ([9, 3]).",
    )
    fake_search = MagicMock(
        return_value=SimpleNamespace(
            origin="HAN",
            destination="DAD",
            departure_date="2027-02-14",
            return_date=None,
            currency="VND",
            search_url="https://www.google.com/travel/flights?q=HAN+DAD",
            flights=[fake_opt],
            group_info=fake_group_info,
        )
    )
    svc = FlightService(search_fn=fake_search, breaker=create_flight_api_breaker(), enabled=True)
    tool_fn = build_search_flights_tool(flight_service=svc)
    room_state = AgentState(event_id="evt-12pax", group_size=12)

    with patch("app.services.cache_service._get_active_cache", return_value=_InMemoryCache()):
        out = await tool_fn.execute(
            room_state,
            origin="Hà Nội",
            destination="Đà Nẵng",
            departure_date="2027-02-14",
            departure_after="07:00",
            departure_before="10:30",
            nonstop=True,
            max_stops=0,
            max_price_vnd=20000000,
            sort_by="departure",
        )

    assert out["available"] is True
    assert out["adults"] == 12
    assert out["total_passengers"] == 12
    assert out["lowest_price_per_person"] == 1200000
    assert out["group_batching"]["is_group_booking"] is True
    assert len(out["group_batching"]["batches"]) == 2
    assert out["flights"][0]["layovers"][0]["airport"] == "SGN"

    call_kwargs = fake_search.call_args.kwargs
    assert call_kwargs["adults"] == 12
    assert call_kwargs["departure_after"] == "07:00"
    assert call_kwargs["departure_before"] == "10:30"
    assert call_kwargs["max_stops"] == 0
    assert call_kwargs["max_price"] == 20000000
    assert call_kwargs["sort_by"] == "departure"


# ---------------------------------------------------------------------------
# Issue 91 — hotel_api v2 (+ PR #114) Wiring & OTA Hotel Grounding Bridge
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_91_hotel_api_v2_and_ota_grounding_bridge_in_commit_next_stop():
    fake_listing = SimpleNamespace(
        provider="google_hotels",
        hotel_id="gh_danang_01",
        name="Sala Danang Beach Hotel",
        address="36-38 Lâm Hoành, Sơn Trà, Đà Nẵng",
        latitude=16.0608,
        longitude=108.2452,
        star_rating=4.0,
        rating=4.6,
        rating_scale=5.0,
        review_count=1280,
        price_per_night=1450000.0,
        total_price=1450000.0,
        currency="VND",
        is_available=True,
        available_rooms=4,
        booking_url="https://www.google.com/travel/hotels/entity/gh_danang_01",
        check_in_time="14:00",
        check_out_time="12:00",
        schedule=SimpleNamespace(check_in_time="14:00", check_out_time="12:00", is_default_time=False),
        amenities=["Hồ bơi vô cực", "Wi-Fi miễn phí", "Bữa sáng", "Gần biển", "A", "B", "C", "D", "E", "F"],
        quality_score=91.4,
    )
    fake_listing_2 = SimpleNamespace(
        provider="agoda",
        hotel_id="ag_998877",
        name="Haian Beach Hotel & Spa",
        address="278 Võ Nguyên Giáp, Ngũ Hành Sơn, Đà Nẵng",
        latitude=16.0540,
        longitude=108.2470,
        star_rating=4.0,
        rating=8.9,
        rating_scale=10.0,
        review_count=850,
        price_per_night=1550000.0,
        total_price=1550000.0,
        currency="VND",
        is_available=True,
        available_rooms=2,
        booking_url="https://www.agoda.com/haian-beach/hotel/da-nang-vn.html",
        check_in_time="14:00",
        check_out_time="12:00",
        schedule=SimpleNamespace(check_in_time="14:00", check_out_time="12:00", is_default_time=True),
        amenities=["Hồ bơi"],
        quality_score=89.0,
    )
    fake_client = MagicMock()
    fake_client.search.return_value = [fake_listing, fake_listing_2]

    travel_svc = ExternalTravelService(
        places_service=MagicMock(api_key="", use_web_client=False),
        hotel_client=fake_client,
        hotel_breaker=create_hotel_api_breaker(),
        use_hotel_api=True,
    )
    tools_map = {t.name: t for t in build_read_only_travel_tools(travel_service=travel_svc)}
    state = AgentState(
        event_id="evt-hotel-v2",
        destination="Đà Nẵng",
        start_date=date(2027, 2, 14),
        end_date=date(2027, 2, 15),
        group_size=20,
        macro_locked=True,
        phase=AgentPhase.MICRO_CURATION,
        total_budget=Decimal("30000000"),
    )

    with patch("app.services.cache_service._get_active_cache", return_value=_InMemoryCache()):
        res = await tools_map["search_hotels"].execute(
            state,
            destination="Đà Nẵng",
            checkin="2027-02-14",
            checkout="2027-02-15",
            children=4,
            rooms=6,
            min_stars=4.0,
        )

    assert res["source"] == "hotel_api"
    assert res["providers_queried"] == ["google_hotels", "agoda", "ivivu"]
    assert res["guests"] == 20
    assert res["children"] == 4
    assert res["rooms"] == 6
    assert fake_client.search.call_args.kwargs["deduplicate"] is True
    passed_q = fake_client.search.call_args.args[0]
    assert passed_q.sort_by == "quality_desc"
    assert passed_q.filters.min_stars == 4.0

    h0 = res["hotels"][0]
    assert h0["place_ref_id"] == "google_hotels:gh_danang_01"
    assert h0["check_in_time"] == "14:00"
    assert h0["check_out_time"] == "12:00"
    assert h0["check_in_out_is_default"] is False
    assert len(h0["amenities"]) == 8  # capped at 8
    assert h0["quality_score"] == 91.4
    assert len(state.user_desires["cached_hotel_pool"]) == 2

    # Commit StopCategory.HOTEL using canonical OTA ID — MUST pass WITHOUT calling MapVerifier
    verifier_mock = MagicMock()
    verifier_mock.verify_stop = AsyncMock(side_effect=AssertionError("MapVerifier should not run for cached OTA hotel"))
    commit_tool = build_commit_next_stop_tool(map_verifier=verifier_mock)
    commit_res = await commit_tool(
        state,
        output={
            "summary": "Check-in Sala Danang",
            "stop": {
                "day_number": 1,
                "stop_date": "2027-02-14",
                "time_slot": "AFTERNOON",
                "order_index": 1,
                "start_time": "2027-02-14T14:00:00+07:00",
                "end_time": "2027-02-14T15:00:00+07:00",
                "duration_minutes": 60,
                "slot_title": "Nhận phòng & nghỉ ngơi",
                "place_name": "Sala Danang Beach Hotel",
                "place_ref_id": "google_hotels:gh_danang_01",
                "address": "36-38 Lâm Hoành, Đà Nẵng",
                "category": "HOTEL",
                "lat": 16.0608,
                "lng": 108.2452,
                "estimated_cost": 1450000,
                "candidate_options": [
                    {
                        "candidate_id": "h1",
                        "place_name": "Sala Danang Beach Hotel",
                        "place_ref_id": "google_hotels:gh_danang_01",
                        "category": "HOTEL",
                        "estimated_cost": 1450000,
                        "distance_km": 0.0,
                    },
                    {
                        "candidate_id": "h2",
                        "place_name": "Haian Beach Hotel & Spa",
                        "place_ref_id": "agoda:ag_998877",
                        "category": "HOTEL",
                        "estimated_cost": 1550000,
                        "distance_km": 0.8,
                    },
                ],
            },
            "is_day_complete": False,
            "is_itinerary_complete": False,
        },
    )
    assert commit_res["status"] == "committed"
    saved = state.plan_stops[-1]
    assert saved.place_ref_id == "google_hotels:gh_danang_01"
    assert saved.metadata["check_in_time"] == "14:00"
    assert saved.metadata["check_out_time"] == "12:00"
    assert saved.metadata["check_in_out_is_default"] is False
    assert len(saved.metadata["amenities"]) == 8
    assert len(saved.candidate_options) == 2
    assert len(saved.backup_options) == 1  # backfilled from Haian Beach
    assert "check_in_out_is_default=False" in REALTIME_CAPABILITY_BOUNDARIES


@pytest.mark.asyncio
async def test_issue_91_inspect_hotel_preserves_contact_checkin_checkout_times():
    fake_detail = SimpleNamespace(
        provider="agoda",
        hotel_id="123456",
        name="Sala Danang Beach Hotel",
        address="36-38 Lâm Hoành",
        phone="0236 3658 555",
        website="https://saladanangbeach.com",
        booking_url="https://www.agoda.com/sala",
        rooms=[],
        booking_offers=[],
        reviews=None,
        check_in_time=None,
        check_out_time=None,
        schedule=None,
        amenities=[],
    )
    fake_contact = SimpleNamespace(
        check_in_time="14:00",
        check_out_time="12:00",
        schedule=SimpleNamespace(check_in_time="14:00", check_out_time="12:00", is_default_time=False),
        amenities=["Hồ bơi", "Wi-Fi"],
    )
    fake_client = MagicMock()
    fake_client.inspect_hotel.return_value = fake_detail
    fake_client.find_contact.return_value = fake_contact

    travel_svc = ExternalTravelService(
        places_service=MagicMock(api_key="", use_web_client=False),
        hotel_client=fake_client,
        hotel_breaker=create_hotel_api_breaker(),
        use_hotel_api=True,
    )
    with patch("app.services.cache_service._get_active_cache", return_value=_InMemoryCache()):
        out = await travel_svc.inspect_hotel(agoda_hotel_id="123456", destination="Đà Nẵng")
    assert out["found"] is True
    assert out["check_in_time"] == "14:00"
    assert out["check_out_time"] == "12:00"
    assert out["check_in_out_is_default"] is False
    assert out["amenities"] == ["Hồ bơi", "Wi-Fi"]


# ---------------------------------------------------------------------------
# Issue 93 & Issue 18.5 — Overview Preferences, trip_theme, & Macro Toolkit Boundary
# ---------------------------------------------------------------------------


def test_issue_93_and_18_5_overview_preferences_and_trip_theme_in_state_context():
    # Macro toolkit must NOT include search_hotels / inspect_hotel (zero schema bloat)
    macro_names = {t.name for t in build_macro_toolkit()}
    assert "search_hotels" not in macro_names
    assert "inspect_hotel" not in macro_names

    state = AgentState(event_id="evt-overview", destination="Đà Nẵng")
    update_tool = build_update_trip_facts_tool()
    res = update_tool.func(
        state,
        theme="Nhẹ nhàng · Nghỉ dưỡng | ăn chay, tránh leo dốc",
        outbound_time_window="sáng 08:00-10:00",
        return_time_window="chiều 16:00-18:00",
        flight_trip_type="ROUND_TRIP",
        hotel_preference="khách sạn 4 sao gần biển ~1.5tr/đêm",
        is_hotel_prebooked=False,
    )
    assert res["updated_fields"]["outbound_time_window"] == "sáng 08:00-10:00"
    assert res["updated_fields"]["flight_trip_type"] == "ROUND_TRIP"
    assert res["updated_fields"]["hotel_preference"] == "khách sạn 4 sao gần biển ~1.5tr/đêm"
    assert res["updated_fields"]["is_hotel_prebooked"] is False

    sm = TwoPhaseStateMachine(model=MagicMock())
    req = sm._build_llm_request(
        state=state,
        events=[],
        prior_history=[],
        active_tools=[],
        instructions="static",
    )
    ctx_msg = next(i for i in req.instructions if i.startswith("Current TripMate AgentState Context:\n"))
    ctx_data = json.loads(ctx_msg.split("Current TripMate AgentState Context:\n", 1)[1])
    assert ctx_data["trip_theme"] == "Nhẹ nhàng · Nghỉ dưỡng | ăn chay, tránh leo dốc"
    assert ctx_data["outbound_time_window"] == "sáng 08:00-10:00"
    assert ctx_data["return_time_window"] == "chiều 16:00-18:00"
    assert ctx_data["flight_trip_type"] == "ROUND_TRIP"
    assert ctx_data["hotel_preference"] == "khách sạn 4 sao gần biển ~1.5tr/đêm"

    # ContextLoader hydration preserves prep_state preferences + stop metadata
    snap = RoomContextSnapshot(
        event_id="evt-overview",
        destination="Đà Nẵng",
        prep_state={
            "theme": "Cân bằng | ưu tiên hải sản",
            "outboundTimeWindow": "07:30",
            "returnTimeWindow": "17:00",
            "flightTripType": "ONE_WAY",
            "hotelPreference": "gần biển Mỹ Khê",
            "isHotelPrebooked": True,
        },
        active_plan=ActivePlanSnapshot(
            plan_id="p1",
            version_number=1,
            status="VOTING",
            stops=[
                {
                    "id": "s1",
                    "day_number": 1,
                    "order_index": 1,
                    "place_name": "Sala Hotel",
                    "place_ref_id": "google_hotels:gh_1",
                    "category": "HOTEL",
                    "metadata": {"check_in_time": "14:00", "check_out_time": "12:00"},
                }
            ],
        ),
    )
    hydrated = AgentContextLoader.hydrate_agent_state(AgentState(event_id="evt-overview"), snap)
    assert hydrated.user_desires["theme"] == "Cân bằng | ưu tiên hải sản"
    assert hydrated.user_desires["outbound_time_window"] == "07:30"
    assert hydrated.user_desires["flight_trip_type"] == "ONE_WAY"
    assert hydrated.user_desires["is_hotel_prebooked"] is True
    assert hydrated.plan_stops[0].metadata["check_out_time"] == "12:00"


# ---------------------------------------------------------------------------
# Issue 94 — Votable Mốc #1 Flights with Time-Sync, Departure Windows, & Return Leg
# ---------------------------------------------------------------------------


def test_issue_94_time_window_parser_and_candidate_time_sync_on_lock():
    assert _parse_time_window_hhmm("sáng 08:00-10:00") == ("08:00", "08:00", "10:00")
    assert _parse_time_window_hhmm("2h chiều")[0] == "14:00"
    assert _parse_time_window_hhmm("chiều") == ("14:00", "13:00", "17:30")

    cand_start = datetime(2027, 2, 14, 14, 15, tzinfo=VN_TIMEZONE)
    cand_end = datetime(2027, 2, 14, 15, 35, tzinfo=VN_TIMEZONE)
    cand = CandidateOption(
        candidate_id="cand-f2",
        place_name="VietJet Air (VJ 515) · 14:15–15:35",
        place_ref_id="flight-outbound-evt-d1-2",
        category=StopCategory.TRANSPORT,
        start_time=cand_start,
        end_time=cand_end,
        duration_minutes=80,
    )
    orm_stop = PlanStop(
        id="stop-f1",
        plan_id="plan-1",
        day_number=1,
        order_index=1,
        time_slot=TimeSlot.MORNING,
        place_name="Vietnam Airlines (VN 163) · 08:15–09:35",
        place_ref_id="flight-outbound-evt-d1-1",
        category=StopCategory.TRANSPORT,
        start_time=datetime(2027, 2, 14, 8, 15, tzinfo=VN_TIMEZONE),
        end_time=datetime(2027, 2, 14, 9, 35, tzinfo=VN_TIMEZONE),
        duration_minutes=80,
    )
    _sync_candidate_to_stop(orm_stop, cand.model_dump(mode="json"))
    assert orm_stop.place_name == cand.place_name
    assert orm_stop.start_time == cand_start
    assert orm_stop.end_time == cand_end
    assert orm_stop.duration_minutes == 80
    assert orm_stop.time_slot == TimeSlot.AFTERNOON


@pytest.mark.asyncio
async def test_issue_94_votable_outbound_flight_and_return_leg_commit():
    f1 = SimpleNamespace(
        airlines=["Vietnam Airlines"],
        origin="HAN",
        destination="DAD",
        departure_date="2027-02-14",
        departure_time="08:15",
        arrival_date="2027-02-14",
        arrival_time="09:35",
        duration_minutes=80,
        duration_text="1h 20m",
        stops=0,
        price=2600000,
        price_per_person=1300000,
        currency="VND",
        is_best=True,
        booking_link="https://google.com/flights",
        segments=[SimpleNamespace(flight_number="VN 163")],
        layovers=[],
    )
    f2 = SimpleNamespace(
        airlines=["VietJet Air"],
        origin="HAN",
        destination="DAD",
        departure_date="2027-02-14",
        departure_time="09:40",
        arrival_date="2027-02-14",
        arrival_time="11:00",
        duration_minutes=80,
        duration_text="1h 20m",
        stops=0,
        price=2100000,
        price_per_person=1050000,
        currency="VND",
        is_best=False,
        booking_link="https://google.com/flights",
        segments=[SimpleNamespace(flight_number="VJ 511")],
        layovers=[],
    )
    flight_svc = FlightService(
        search_fn=MagicMock(
            return_value=SimpleNamespace(
                origin="HAN",
                destination="DAD",
                departure_date="2027-02-14",
                return_date=None,
                currency="VND",
                search_url="https://google.com/flights",
                flights=[f1, f2],
                group_info=None,
            )
        ),
        breaker=create_flight_api_breaker(),
        enabled=True,
    )
    state = AgentState(
        event_id="evt-flight-vote",
        origin_city="Hà Nội",
        destination="Đà Nẵng",
        scope=EventScope.VACATION,
        start_date=date(2027, 2, 14),
        end_date=date(2027, 2, 15),
        group_size=2,
        macro_locked=True,
        phase=AgentPhase.MICRO_CURATION,
        total_budget=Decimal("8000000"),
        transit_info=TransitInfoDTO(
            transit_mode="FLIGHT",
            is_prebooked=False,
            total_transit_cost=Decimal("4000000"),
        ),
        user_desires={"outbound_time_window": "sáng 08:00-10:00"},
    )
    with patch("app.services.cache_service._get_active_cache", return_value=_InMemoryCache()):
        route = await _precompute_intercity_departure_route(state, flight_service=flight_svc)
    assert route is not None
    assert len(route["flight_candidates"]) == 2
    assert route["preferred_departure_hhmm"] == "08:00"

    votable = _build_votable_flight_stop_dto(
        state=state,
        route_info=route,
        day_number=1,
        stop_date=date(2027, 2, 14),
        leg="outbound",
    )
    assert votable is not None
    assert votable.stop_status == StopStatus.VOTING_OPEN
    # Issue 97: Votable flight candidates display real per-person fare (never "Miễn phí")
    assert votable.estimated_cost == Decimal("1300000")
    assert votable.candidate_options[0].estimated_cost == 1300000.0
    assert votable.candidate_options[1].estimated_cost == 1050000.0
    assert len(votable.candidate_options) == 2
    assert votable.candidate_options[0].start_time.strftime("%H:%M") == "08:15"
    assert votable.candidate_options[1].start_time.strftime("%H:%M") == "09:40"

    # Day N return TRANSPORT bypasses MapVerifier AND does not double-count transit_info budget
    verifier_mock = MagicMock()
    verifier_mock.verify_stop = AsyncMock(side_effect=AssertionError("MapVerifier must not run on TRANSPORT"))
    commit_tool = build_commit_next_stop_tool(map_verifier=verifier_mock)
    ret_res = await commit_tool(
        state,
        output={
            "summary": "Chuyến bay về Đà Nẵng -> Hà Nội",
            "stop": {
                "day_number": 2,
                "stop_date": "2027-02-15",
                "time_slot": "AFTERNOON",
                "order_index": 1,
                "start_time": "2027-02-15T16:30:00+07:00",
                "end_time": "2027-02-15T17:50:00+07:00",
                "duration_minutes": 80,
                "slot_title": "Chuyến bay về Hà Nội",
                "place_name": "Vietnam Airlines (VN 178) · 16:30–17:50",
                "place_ref_id": "flight-return-evt-d2-1",
                "address": "Đà Nẵng → Hà Nội",
                "category": "TRANSPORT",
                "lat": 16.0544,
                "lng": 108.2022,
                "estimated_cost": 4500000,  # would exceed 8M budget if double-counted with 4M transit_info!
            },
            "is_day_complete": True,
            "is_itinerary_complete": True,
        },
    )
    assert ret_res["status"] == "committed"
    # Issue 97: Real flight fare stays visible on the stop while running_cost avoids double-counting transit_info
    assert state.plan_stops[-1].estimated_cost == Decimal("4500000")
    assert state.running_cost == Decimal("4000000")


# ---------------------------------------------------------------------------
# Issue 95 — Option A Day 1 Hotel Sequencing & Auto-Confirmed Fixed Day N Check-out
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_95_option_a_hotel_anchors_and_auto_checkout_exemption():
    base_state = AgentState(
        event_id="evt-opt-a",
        origin_city="Hà Nội",
        destination="Đà Nẵng",
        scope=EventScope.VACATION,
        start_date=date(2027, 2, 14),
        end_date=date(2027, 2, 15),
        macro_locked=True,
        phase=AgentPhase.MICRO_CURATION,
        total_budget=Decimal("10000000"),
        daily_themes=[
            DailyThemeDTO(day=1, theme="Biển Mỹ Khê"),
            DailyThemeDTO(day=2, theme="Bán đảo Sơn Trà"),
        ],
    )

    # 1. Midday arrival (>= 11:30) triggers needs_hotel_checkin_now immediately
    midday_flight = _make_stop_dto(
        day_number=1,
        order_index=1,
        start_hour=11,
        end_hour=13,
        category=StopCategory.TRANSPORT,
        place_name="VN 165 · 11:00–13:00",
        place_ref_id="flight-out-1",
    )
    target_midday = _compute_next_slot_target(base_state, [midday_flight])
    assert target_midday["is_multi_day_trip"] is True
    assert target_midday["needs_hotel_checkin_now"] is True

    # 2. Early arrival (< 11:30) allows 1 light morning stop first, then triggers hotel check-in
    early_flight = _make_stop_dto(
        day_number=1,
        order_index=1,
        start_hour=7,
        end_hour=9,
        category=StopCategory.TRANSPORT,
        place_name="VN 161 · 07:00–09:00",
        place_ref_id="flight-out-early",
    )
    target_early = _compute_next_slot_target(base_state, [early_flight])
    assert target_early["needs_hotel_checkin_now"] is False

    morning_breakfast = _make_stop_dto(
        day_number=1,
        order_index=2,
        start_hour=9,
        end_hour=10,
        category=StopCategory.RESTAURANT,
        place_name="Mì Quảng Bà Mua",
        place_ref_id="ChIJMiQuang01",
    )
    target_after_breakfast = _compute_next_slot_target(base_state, [early_flight, morning_breakfast])
    assert target_after_breakfast["needs_hotel_checkin_now"] is True

    # 3. Fixed Day 2 check-out does NOT cause Day 1 curation to jump prematurely to Day 2
    day1_hotel = _make_stop_dto(
        day_number=1,
        order_index=3,
        start_hour=14,
        end_hour=15,
        category=StopCategory.HOTEL,
        place_name="Sala Danang Beach Hotel",
        place_ref_id="google_hotels:gh_danang_01",
        metadata={"check_in_time": "14:00", "check_out_time": "12:00"},
    )
    day2_checkout = _make_stop_dto(
        day_number=2,
        order_index=1,
        stop_date=date(2027, 2, 15),
        start_hour=11,
        end_hour=12,
        category=StopCategory.HOTEL,
        place_name="Sala Danang Beach Hotel",
        place_ref_id="google_hotels:gh_danang_01",
        slot_title="Trả phòng & dọn đồ",
        metadata={"fixed_anchor": True, "is_hotel_checkout": True, "slot_title": "Trả phòng & dọn đồ"},
    )
    target_day1_after_hotel = _compute_next_slot_target(
        base_state, [early_flight, morning_breakfast, day1_hotel, day2_checkout]
    )
    assert target_day1_after_hotel["target_day"] == 1
    assert target_day1_after_hotel["has_hotel_stop_in_plan"] is True
    assert target_day1_after_hotel["hotel_check_out_time"] == "12:00"

    # On Day 2, fixed_anchors_today exposes check-out and needs_return_transit is True
    target_day2 = _compute_next_slot_target(
        base_state,
        [early_flight, morning_breakfast, day1_hotel, day2_checkout],
        target_day_hint=2,
    )
    assert target_day2["target_day"] == 2
    assert len(target_day2["fixed_anchors_today"]) == 1
    assert target_day2["needs_return_transit"] is True

    # 4. Auto-anchor helper inserts fixed Day 2 checkout when Day 1 hotel is locked
    added_objs: list[PlanStop] = []
    db_mock = AsyncMock()
    db_mock.add = MagicMock(side_effect=lambda obj: added_objs.append(obj))
    ev_row = Event(
        id="evt-opt-a",
        name="Đà Nẵng",
        start_date=datetime(2027, 2, 14, 0, 0, tzinfo=timezone.utc),
        end_date=datetime(2027, 2, 15, 23, 59, tzinfo=timezone.utc),
    )
    plan_row = Plan(
        id="plan-opt-a",
        event_id="evt-opt-a",
        title="Đà Nẵng 2N1Đ",
        macro_roadmap=[{"day": 1, "theme": "Biển"}, {"day": 2, "theme": "Sơn Trà"}],
    )
    locked_hotel_orm = PlanStop(
        id="stop-hotel-1",
        plan_id="plan-opt-a",
        day_number=1,
        stop_date=date(2027, 2, 14),
        order_index=2,
        place_name="Sala Danang Beach Hotel",
        place_ref_id="google_hotels:gh_danang_01",
        address="36-38 Lâm Hoành, Đà Nẵng",
        lat=16.0608,
        lng=108.2452,
        category=StopCategory.HOTEL,
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        metadata_={"check_in_time": "14:00", "check_out_time": "11:30", "check_in_out_is_default": False},
    )
    r_ev = MagicMock()
    r_ev.scalar_one_or_none.return_value = ev_row
    r_dayn = MagicMock()
    r_dayn.scalars.return_value.all.return_value = []
    db_mock.execute = AsyncMock(side_effect=[r_ev, r_dayn])

    await _maybe_auto_anchor_hotel_checkout(
        db_mock,
        event_id="evt-opt-a",
        plan=plan_row,
        locked_hotel_stop=locked_hotel_orm,
        now=datetime.now(timezone.utc),
    )
    assert len(added_objs) == 1
    co_stop = added_objs[0]
    assert co_stop.day_number == 2
    assert co_stop.stop_status == StopStatus.SELECTED_AFTER_VOTE
    assert co_stop.estimated_cost == 0.0
    assert co_stop.candidate_options == []
    assert co_stop.backup_options == []
    assert co_stop.metadata_["fixed_anchor"] is True
    assert co_stop.metadata_["is_hotel_checkout"] is True
    assert co_stop.end_time.astimezone(VN_TIMEZONE).strftime("%H:%M") == "11:30"
    assert co_stop.start_time.astimezone(VN_TIMEZONE).strftime("%H:%M") == "10:30"

    # 5. Direct commit_next_stop for Day 2 check-out reuses Day 1 hotel place_ref_id without duplicate rejection
    commit_state = base_state.model_copy(update={"plan_stops": [day1_hotel]})
    verifier_mock = MagicMock()
    verifier_mock.verify_stop = AsyncMock(side_effect=AssertionError("MapVerifier must not run on fixed checkout"))
    commit_tool = build_commit_next_stop_tool(map_verifier=verifier_mock)
    co_res = await commit_tool(
        commit_state,
        output={
            "summary": "Trả phòng ngày cuối",
            "stop": {
                "day_number": 2,
                "stop_date": "2027-02-15",
                "time_slot": "MORNING",
                "order_index": 1,
                "start_time": "2027-02-15T11:00:00+07:00",
                "end_time": "2027-02-15T12:00:00+07:00",
                "duration_minutes": 60,
                "slot_title": "Trả phòng & dọn đồ",
                "place_name": "Sala Danang Beach Hotel",
                "place_ref_id": "google_hotels:gh_danang_01",
                "address": "36-38 Lâm Hoành, Đà Nẵng",
                "category": "HOTEL",
                "lat": 16.0608,
                "lng": 108.2452,
                "estimated_cost": 1450000,
                "metadata": {"fixed_anchor": True, "is_hotel_checkout": True},
            },
            "is_day_complete": False,
            "is_itinerary_complete": False,
        },
    )
    assert co_res["status"] == "committed"
    saved_co = commit_state.plan_stops[-1]
    assert saved_co.stop_status == StopStatus.SELECTED_AFTER_VOTE
    assert saved_co.estimated_cost == Decimal("0")
    assert saved_co.candidate_options == []
    assert saved_co.backup_options == []
