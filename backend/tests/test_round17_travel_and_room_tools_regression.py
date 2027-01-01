"""Round 17 regression tests covering Issues 83 (hotel_api), 84 (plane_ticket), and 85 (Checklist & search_nearby)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.ai_agents.model_abstraction import LlmResponse, Message, ToolCall
from app.ai_agents.state import AgentState, TransitInfoDTO
from app.ai_agents.state_machine import REALTIME_CAPABILITY_BOUNDARIES
from app.ai_agents.toolkits import (
    build_chat_qa_toolkit,
    build_check_travel_feasibility_tool,
    build_list_checklist_items_tool,
    build_macro_toolkit,
    build_next_stop_toolkit,
    build_read_only_travel_tools,
    build_upsert_checklist_items_tool,
)
from app.models.base import Base
from app.models.checklist import ChecklistItem
from app.models.enums import EventScope
from app.models.event import Event
from app.schemas.place import POIItem, PlaceSearchResponse
from app.services.cache_service import InMemoryCache
from app.services.external_travel_service import (
    ExternalTravelService,
    create_hotel_api_breaker,
)
from app.services.flight_service import (
    FlightService,
    create_flight_api_breaker,
    resolve_airport_iata,
)
from app.services.gmaps_adapter import GGMapsWebAdapter
from app.services.places_service import GooglePlacesService, create_places_breaker
from app.worker import (
    READ_ONLY_QA_TOOL_NAMES,
    SHARED_QA_ROOM_WRITE_TOOL_NAMES,
    AgentWorkerRuntime,
    _precompute_intercity_departure_route,
)


def _make_fake_hotel_listing(**overrides):
    defaults = {
        "provider": "agoda",
        "hotel_id": "123456",
        "name": "Tam Dao Mountain Retreat",
        "address": "Khu 1, Thị trấn Tam Đảo, Vĩnh Phúc",
        "latitude": 21.4572,
        "longitude": 105.6438,
        "star_rating": 4.0,
        "rating": 8.9,
        "rating_scale": 10.0,
        "review_count": 320,
        "price_per_night": 1150000.0,
        "total_price": 1150000.0,
        "currency": "VND",
        "is_available": True,
        "available_rooms": 3,
        "booking_url": "https://www.agoda.com/tam-dao-mountain-retreat",
        "phone": "0211 3824 999",
        "website": "https://tamdaoretreat.example.com",
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _make_fake_hotel_detail():
    return SimpleNamespace(
        provider="agoda",
        hotel_id="123456",
        name="Tam Dao Mountain Retreat",
        address="Khu 1, Thị trấn Tam Đảo, Vĩnh Phúc",
        phone="0211 3824 999",
        website="https://tamdaoretreat.example.com",
        booking_url="https://www.agoda.com/tam-dao-mountain-retreat",
        rooms=[
            SimpleNamespace(
                name="Deluxe Mountain View",
                available_rooms=2,
                is_available=True,
                price_per_night=1150000.0,
                total_price=1150000.0,
                currency="VND",
                breakfast_included=True,
                refundable=True,
            ),
            SimpleNamespace(
                name="Standard Double",
                available_rooms=0,
                is_available=False,
                price_per_night=850000.0,
                total_price=850000.0,
                currency="VND",
                breakfast_included=False,
                refundable=False,
            ),
        ],
        booking_offers=[
            SimpleNamespace(
                partner="Agoda",
                url="https://www.agoda.com/tam-dao-mountain-retreat",
                price=1150000.0,
                currency="VND",
            ),
            SimpleNamespace(
                partner="Booking.com",
                url="https://www.booking.com/tam-dao-mountain-retreat",
                price=None,
                currency="VND",
            ),
        ],
        reviews=SimpleNamespace(
            score=4.6,
            scale=5.0,
            count=320,
            highlights=["View núi đẹp", "Phòng sạch sẽ", "Gần quảng trường", "Extra highlight"],
            items=[
                SimpleNamespace(
                    source="google_maps",
                    author=f"Guest {i}",
                    rating=5.0,
                    scale=5.0,
                    date="2026-11-01",
                    text=("Phòng rất sạch, view săn mây cực đẹp " * 15).strip(),
                )
                for i in range(8)
            ],
        ),
    )


def _make_fake_flight_result():
    seg1 = SimpleNamespace(
        flight_number="VN 165",
        airline="Vietnam Airlines",
        origin="HAN",
        destination="DAD",
        departure_date="2027-01-15",
        departure_time="08:00",
        arrival_date="2027-01-15",
        arrival_time="09:20",
        duration_minutes=80,
        aircraft="Airbus A321",
    )
    seg2 = SimpleNamespace(
        flight_number="VJ 503",
        airline="VietJet Air",
        origin="HAN",
        destination="DAD",
        departure_date="2027-01-15",
        departure_time="10:15",
        arrival_date="2027-01-15",
        arrival_time="11:35",
        duration_minutes=80,
        aircraft="Airbus A321",
    )
    opt1 = SimpleNamespace(
        airlines=["Vietnam Airlines"],
        origin="HAN",
        destination="DAD",
        departure_date="2027-01-15",
        departure_time="08:00",
        arrival_date="2027-01-15",
        arrival_time="09:20",
        duration_minutes=80,
        duration_text="1h 20m",
        stops=0,
        price=1450000,
        currency="VND",
        booking_link="https://www.google.com/travel/flights?q=HAN+DAD",
        is_best=True,
        segments=[seg1],
    )
    opt2 = SimpleNamespace(
        airlines=["VietJet Air"],
        origin="HAN",
        destination="DAD",
        departure_date="2027-01-15",
        departure_time="10:15",
        arrival_date="2027-01-15",
        arrival_time="11:35",
        duration_minutes=80,
        duration_text="1h 20m",
        stops=0,
        price=1050000,
        currency="VND",
        booking_link="https://www.google.com/travel/flights?q=HAN+DAD+VJ",
        is_best=False,
        segments=[seg2],
    )
    return SimpleNamespace(
        origin="HAN",
        destination="DAD",
        departure_date="2027-01-15",
        return_date="2027-01-18",
        currency="VND",
        search_url="https://www.google.com/travel/flights?q=HAN+DAD",
        flights=[opt1, opt2],
    )


# ---------------------------------------------------------------------------
# Issue 83 — hotel_api Integration (search_hotels_live, inspect_hotel, fallback)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_83_search_hotels_live_filters_homestay_and_redis_cache():
    fake_client = MagicMock()
    fake_client.search.return_value = [
        _make_fake_hotel_listing(provider="airbnb", hotel_id="ab_99", name="Mây Homestay Tam Đảo"),
        _make_fake_hotel_listing(provider="agoda", hotel_id="123456", name="Tam Dao Mountain Retreat"),
    ]
    mem_cache = InMemoryCache()
    service = ExternalTravelService(
        places_service=MagicMock(api_key="", use_web_client=False),
        hotel_client=fake_client,
        hotel_breaker=create_hotel_api_breaker(),
        use_hotel_api=True,
    )

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        res1 = await service.search_hotels_live(
            "Tam Đảo",
            checkin="2027-01-15",
            checkout="2027-01-16",
            guests=2,
            rooms=1,
            max_price_vnd=1500000,
            min_rating=4.3,
            available_only=True,
            homestay_only=True,
            center_lat=21.457,
            center_lng=105.644,
            max_distance_km=2.5,
        )
        # Second identical call hits L2 cache
        res2 = await service.search_hotels_live(
            "Tam Đảo",
            checkin="2027-01-15",
            checkout="2027-01-16",
            guests=2,
            rooms=1,
            max_price_vnd=1500000,
            min_rating=4.3,
            available_only=True,
            homestay_only=True,
            center_lat=21.457,
            center_lng=105.644,
            max_distance_km=2.5,
        )

    assert res1["source"] == "hotel_api"
    assert res1["dates_assumed"] is False
    assert res1["total"] == 2
    assert res1["providers_queried"] == ["airbnb", "google_hotels", "agoda", "ivivu"]
    assert res1["hotels"][0]["price_per_night"] == 1150000.0
    assert res1["hotels"][0]["is_available"] is True
    assert res1["hotels"][0]["available_rooms"] == 3
    assert res2.get("cached") is True
    assert fake_client.search.call_count == 1

    # Verify structured SearchFilter mapped 4.3/5 -> 8.6/10 and spatial bounds cleanly
    passed_query = fake_client.search.call_args.args[0]
    assert passed_query.limit == 10
    assert passed_query.max_pages == 1
    assert passed_query.filters.max_price == 1500000.0
    assert passed_query.filters.min_rating == 8.6
    assert passed_query.filters.available_only is True
    assert passed_query.filters.center_lat == 21.457
    assert passed_query.filters.center_lon == 105.644
    assert passed_query.filters.max_distance_km == 2.5


@pytest.mark.asyncio
async def test_issue_83_search_hotels_live_fails_open_to_places_on_timeout_or_error():
    fake_client = MagicMock()
    fake_client.search.side_effect = RuntimeError("Agoda HTTP 429")

    mock_places = AsyncMock()
    mock_places.api_key = "test-key"
    mock_places.use_web_client = False
    mock_places.search_places = AsyncMock(
        return_value=PlaceSearchResponse(
            results=[
                POIItem(
                    place_id="ChIJ_tamdao_hotel",
                    name="Venus Hotel Tam Dao",
                    address="Khu 1, Tam Đảo",
                    lat=21.456,
                    lng=105.643,
                    rating=4.5,
                )
            ],
            total=1,
            provider="google_places",
        )
    )

    mem_cache = InMemoryCache()
    service = ExternalTravelService(
        places_service=mock_places,
        hotel_client=fake_client,
        hotel_breaker=create_hotel_api_breaker(),
        use_hotel_api=True,
    )

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        res = await service.search_hotels_live(
            "Tam Đảo",
            checkin="2027-01-15",
            checkout="2027-01-16",
            guests=2,
        )

    assert res["source"] == "places_fallback"
    assert res["total"] == 1
    assert res["hotels"][0]["name"] == "Venus Hotel Tam Dao"
    assert res["hotels"][0]["price_per_night"] is None
    assert "RuntimeError" in (res.get("fallback_reason") or "")


@pytest.mark.asyncio
async def test_issue_83_inspect_hotel_rooms_contact_reviews_cache_and_fail_open():
    fake_client = MagicMock()
    fake_client.inspect_hotel.return_value = _make_fake_hotel_detail()
    mem_cache = InMemoryCache()

    service = ExternalTravelService(
        places_service=MagicMock(api_key="", use_web_client=False),
        hotel_client=fake_client,
        hotel_breaker=create_hotel_api_breaker(),
        use_hotel_api=True,
    )

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        detail1 = await service.inspect_hotel(
            agoda_hotel_id="123456",
            destination="Tam Đảo",
            check_in="2027-01-15",
            check_out="2027-01-16",
            adults=2,
            rooms=1,
        )
        detail2 = await service.inspect_hotel(
            agoda_hotel_id="123456",
            destination="Tam Đảo",
            check_in="2027-01-15",
            check_out="2027-01-16",
            adults=2,
            rooms=1,
        )

    assert detail1["found"] is True
    assert detail1["phone"] == "0211 3824 999"
    assert detail1["website"] == "https://tamdaoretreat.example.com"
    assert len(detail1["rooms"]) == 2
    assert detail1["rooms"][0]["breakfast_included"] is True
    assert detail1["rooms"][0]["refundable"] is True
    assert detail1["rooms"][0]["available_rooms"] == 2
    assert len(detail1["booking_offers"]) == 2
    # Compact cap: max 5 reviews, max 220 chars each, max 3 highlights
    assert len(detail1["reviews"]["items"]) == 5
    assert all(len(it["text"]) <= 220 for it in detail1["reviews"]["items"])
    assert len(detail1["reviews"]["highlights"]) == 3
    assert detail2.get("cached") is True
    assert fake_client.inspect_hotel.call_count == 1

    # Fail-open on upstream failure
    failing_client = MagicMock()
    failing_client.inspect_hotel.side_effect = TimeoutError("upstream timeout")
    failing_service = ExternalTravelService(
        places_service=MagicMock(api_key="", use_web_client=False),
        hotel_client=failing_client,
        hotel_breaker=create_hotel_api_breaker(),
        use_hotel_api=True,
    )
    with patch("app.services.cache_service._get_active_cache", return_value=InMemoryCache()):
        err_res = await failing_service.inspect_hotel(agoda_hotel_id="999999", destination="Đà Nẵng")
    assert err_res["found"] is False
    assert err_res["source"] == "unavailable"


def test_issue_83_and_84_toolkits_exposure_and_realtime_boundaries():
    qa_names = {t.name for t in build_chat_qa_toolkit()}
    macro_names = {t.name for t in build_macro_toolkit()}
    next_stop_names = {t.name for t in build_next_stop_toolkit()}

    assert {"search_hotels", "inspect_hotel", "search_flights", "list_checklist_items"} <= qa_names
    assert {"search_hotels", "inspect_hotel", "search_flights", "list_checklist_items"} <= READ_ONLY_QA_TOOL_NAMES
    assert "upsert_checklist_items" in SHARED_QA_ROOM_WRITE_TOOL_NAMES
    assert "search_flights" in macro_names
    assert {"search_hotels", "inspect_hotel", "search_flights"} <= next_stop_names
    # T7 stage scoping assertions
    assert len(next_stop_names) == 9
    assert "verify_place_on_map" not in next_stop_names
    assert "evaluate_distance_guard" not in next_stop_names
    assert "get_room_context" not in next_stop_names
    assert "get_exchange_rate" not in next_stop_names

    from app.worker import STAGE_READ_ONLY_QA_TOOL_NAMES

    assert "inspect_hotel" not in STAGE_READ_ONLY_QA_TOOL_NAMES["stage1_prep"]
    assert "get_place_details" not in STAGE_READ_ONLY_QA_TOOL_NAMES["stage1_prep"]
    assert "search_flights" not in STAGE_READ_ONLY_QA_TOOL_NAMES["stage4_finalized"]
    assert "search_hotels" not in STAGE_READ_ONLY_QA_TOOL_NAMES["stage4_finalized"]
    assert "inspect_hotel" not in STAGE_READ_ONLY_QA_TOOL_NAMES["stage4_finalized"]

    # Verify transparency boundaries reflect live OTA/flight snapshots vs unverifiable clock hours/amenities
    assert "OTA hotel/homestay price" in REALTIME_CAPABILITY_BOUNDARIES
    assert "live flight schedules/fare snapshots" in REALTIME_CAPABILITY_BOUNDARIES
    assert "check-in/check-out clock policies" in REALTIME_CAPABILITY_BOUNDARIES


# ---------------------------------------------------------------------------
# Issue 84 — plane_ticket Integration (IATA resolver, FlightService, Phase 1/Stage 3)
# ---------------------------------------------------------------------------


def test_issue_84_resolve_airport_iata_vietnam_and_asean_cities():
    assert resolve_airport_iata("Hà Nội") == "HAN"
    assert resolve_airport_iata("TP.HCM") == "SGN"
    assert resolve_airport_iata("Sài Gòn") == "SGN"
    assert resolve_airport_iata("Đà Nẵng") == "DAD"
    assert resolve_airport_iata("Hội An") == "DAD"
    assert resolve_airport_iata("Đà Lạt") == "DLI"
    assert resolve_airport_iata("Phú Quốc") == "PQC"
    assert resolve_airport_iata("Nha Trang") == "CXR"
    assert resolve_airport_iata("Huế") == "HUI"
    assert resolve_airport_iata("Hue") == "HUI"
    assert resolve_airport_iata("Hải Phòng") == "HPH"
    assert resolve_airport_iata("Quy Nhơn") == "UIH"
    assert resolve_airport_iata("Vinh") == "VII"
    assert resolve_airport_iata("Cần Thơ") == "VCA"
    assert resolve_airport_iata("PQC") == "PQC"
    assert resolve_airport_iata("Sân bay Nội Bài (HAN)") == "HAN"
    assert resolve_airport_iata("Bangkok") == "BKK"
    # Mountain/non-airport destinations must NOT guess a random IATA code
    assert resolve_airport_iata("Tam Đảo") is None
    assert resolve_airport_iata("Sa Pa") is None


@pytest.mark.asyncio
async def test_issue_84_flight_service_search_airline_filter_vna_matrix_and_cache():
    fake_search = MagicMock(return_value=_make_fake_flight_result())
    fake_vna = MagicMock(
        return_value=SimpleNamespace(
            exact_match=SimpleNamespace(
                price=2980000.0,
                currency="VND",
                is_lowest=True,
                booking_link="https://www.vietnamairlines.com/vn/vi/home",
            )
        )
    )
    mem_cache = InMemoryCache()
    svc = FlightService(
        search_fn=fake_search,
        vna_matrix_fn=fake_vna,
        breaker=create_flight_api_breaker(),
        enabled=True,
    )

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        res1 = await svc.search_flights(
            "Hà Nội",
            "Đà Nẵng",
            "2027-01-15",
            return_date="2027-01-18",
            airline_filter="Vietnam Airlines",
            include_vna_matrix=True,
        )
        res2 = await svc.search_flights(
            "Hà Nội",
            "Đà Nẵng",
            "2027-01-15",
            return_date="2027-01-18",
            airline_filter="Vietnam Airlines",
            include_vna_matrix=True,
        )

    assert res1["available"] is True
    assert res1["origin_iata"] == "HAN"
    assert res1["destination_iata"] == "DAD"
    assert res1["total"] == 1
    assert res1["flights"][0]["flight_numbers"] == ["VN 165"]
    assert res1["lowest_price"] == 1450000
    assert res1["vna_exact_fare"]["price"] == 2980000.0
    assert res2.get("cached") is True
    assert fake_search.call_count == 1


@pytest.mark.asyncio
async def test_issue_84_flight_service_fails_open_on_timeout_and_unresolved_airport():
    def _boom(*_args, **_kwargs):
        raise RuntimeError("Google Flights challenge 429")

    svc = FlightService(
        search_fn=_boom,
        breaker=create_flight_api_breaker(),
        enabled=True,
    )
    with patch("app.services.cache_service._get_active_cache", return_value=InMemoryCache()):
        res_err = await svc.search_flights("Hà Nội", "Phú Quốc", "2027-02-10")
        res_unmapped = await svc.search_flights("Hà Nội", "Tam Đảo", "2027-02-10")

    assert res_err["available"] is False
    assert res_err["source"] == "unavailable"
    assert res_err["flights"] == []
    assert res_unmapped["available"] is False
    assert res_unmapped["source"] == "unresolved_airport"


@pytest.mark.asyncio
async def test_issue_84_phase1_feasibility_and_stage3_intercity_flight_enrichment():
    fake_flight_svc = FlightService(
        search_fn=MagicMock(return_value=_make_fake_flight_result()),
        breaker=create_flight_api_breaker(),
        enabled=True,
    )
    fake_geo = MagicMock()
    fake_geo.compute_route = AsyncMock(side_effect=RuntimeError("offline"))

    state = AgentState(
        event_id="evt_r17_flight",
        origin_city="Hà Nội",
        destination="Đà Nẵng",
        scope=EventScope.VACATION,
        start_date=date(2027, 1, 15),
        end_date=date(2027, 1, 18),
        transit_info=TransitInfoDTO(transit_mode="FLIGHT", is_prebooked=False),
    )

    with patch("app.services.cache_service._get_active_cache", return_value=InMemoryCache()):
        # 1. Phase 1 check_travel_feasibility enriches FLIGHT with live_flight_snapshot
        feas_tool = build_check_travel_feasibility_tool(
            geo_service=fake_geo,
            flight_service=fake_flight_svc,
        )
        feas_out = await feas_tool.execute(
            state,
            origin_city="Hà Nội",
            destination="Đà Nẵng",
            duration_days=4,
            total_budget_vnd=15000000,
            group_size=2,
        )
        assert "live_flight_snapshot" in feas_out
        assert feas_out["live_flight_snapshot"]["origin_iata"] == "HAN"
        assert feas_out["live_flight_snapshot"]["destination_iata"] == "DAD"
        assert feas_out["live_flight_snapshot"]["lowest_price_per_person"] == 1050000

        # 2. Stage 3 _precompute_intercity_departure_route enriches FLIGHT Mốc #1
        route_out = await _precompute_intercity_departure_route(
            state,
            flight_service=fake_flight_svc,
        )
        assert route_out is not None
        assert route_out["source"] == "live_flight_schedule"
        assert route_out["duration_minutes"] == 80 + 90  # live flight + 90m airport buffer
        assert route_out["sample_flight"]["flight_numbers"] == ["VN 165"]

        # 3. Fail-open when flight lookup fails (fresh uncached store)
        failing_flight_svc = FlightService(
            search_fn=MagicMock(side_effect=RuntimeError("blocked")),
            breaker=create_flight_api_breaker(),
            enabled=True,
        )
        with patch("app.services.cache_service._get_active_cache", return_value=InMemoryCache()):
            fallback_route = await _precompute_intercity_departure_route(
                state,
                flight_service=failing_flight_svc,
            )
        assert fallback_route is not None
        assert fallback_route["source"] == "flight_estimate"


# ---------------------------------------------------------------------------
# Issue 85 — Checklist Agent Tools & Coordinate-Radius `search_nearby` Mode
# ---------------------------------------------------------------------------


async def _build_sqlite_session_factory():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        execution_options={"schema_translate_map": {"core": None, "checkpoints": None}},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return engine, factory


@pytest.mark.asyncio
async def test_issue_85_checklist_tools_deduplicate_persist_and_broadcast_ws():
    engine, session_factory = await _build_sqlite_session_factory()
    try:
        event_id = "evt_r17_checklist"
        async with session_factory() as db:
            db.add(
                Event(
                    id=event_id,
                    name="Tam Đảo Chill",
                    destination="Tam Đảo",
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )
            )
            await db.commit()

        state = AgentState(event_id=event_id, destination="Tam Đảo")
        upsert_tool = build_upsert_checklist_items_tool(session_factory)
        list_tool = build_list_checklist_items_tool(session_factory)

        # 1. Create items with normalized-title duplicate detection
        res1 = await upsert_tool(
            state,
            items=[
                {"title": "Áo khoác giữ ấm", "category": "Trang phục"},
                {"title": "  áo   khoác giữ ấm ", "category": "Trang phục"},
                {"title": "Giấy tờ xe & GPLX", "category": "Di chuyển"},
            ],
        )
        assert len(res1["created"]) == 2
        assert res1["skipped_duplicates"] == ["Áo khoác giữ ấm"]
        assert res1["total_items"] == 2
        queued = (state.user_desires or {}).get("room_ui_broadcasts") or []
        assert any(q["event_type"] == "checklist:updated" for q in queued)

        # 2. Update checked status on existing normalized title without creating duplicates
        res2 = await upsert_tool(
            state,
            items=[{"title": "áo khoác giữ ấm", "is_checked": True}],
        )
        assert len(res2["created"]) == 0
        assert len(res2["updated"]) == 1
        assert res2["updated"][0]["is_checked"] is True
        assert res2["total_items"] == 2

        # 3. list_checklist_items reads exact persisted rows
        listed = await list_tool(state)
        assert listed["total"] == 2
        by_title = {it["title"]: it for it in listed["items"]}
        assert by_title["Áo khoác giữ ấm"]["is_checked"] is True
        assert by_title["Giấy tờ xe & GPLX"]["category"] == "Di chuyển"

        # Verify directly in SQLite
        async with session_factory() as db:
            rows = list(
                (
                    await db.execute(
                        select(ChecklistItem).where(ChecklistItem.event_id == event_id)
                    )
                )
                .scalars()
                .all()
            )
            assert len(rows) == 2

        # 4. Verify AGENT_QA worker executes upsert_checklist_items and broadcasts checklist:updated with user_id='ai_agent'
        class _TwoTurnModel:
            def __init__(self) -> None:
                self.calls = 0

            async def generate(self, req):
                self.calls += 1
                if self.calls == 1:
                    sent_names = {t["function"]["name"] for t in (req.tools or [])}
                    assert "list_checklist_items" in sent_names
                    assert "upsert_checklist_items" in sent_names
                    return LlmResponse(
                        content=[
                            ToolCall(
                                tool_call_id="tc_chk_1",
                                name="upsert_checklist_items",
                                arguments={
                                    "items": [
                                        {"title": "Găng tay chạy xe máy", "category": "Di chuyển"}
                                    ]
                                },
                            )
                        ],
                        provider="deepseek",
                        model="deepseek-chat",
                    )
                return LlmResponse(
                    content=[
                        Message(
                            role="assistant",
                            content="Mình đã thêm 'Găng tay chạy xe máy' vào tab Checklist cho bạn rồi nhé!",
                        )
                    ],
                    provider="deepseek",
                    model="deepseek-chat",
                )

        mock_dal = MagicMock()
        mock_dal.load_latest_checkpoint = AsyncMock(return_value=None)
        mock_dal.load_latest_state = AsyncMock(return_value=None)
        runtime = AgentWorkerRuntime(
            model=_TwoTurnModel(),  # type: ignore[arg-type]
            checkpoint_dal=mock_dal,
            session_factory=session_factory,
        )
        broadcast_calls = []

        async def _capture_publish(**kwargs):
            broadcast_calls.append(kwargs)

        with patch("app.worker.publish_room_event", side_effect=_capture_publish):
            qa_res = await runtime.execute_task(
                event_id=event_id,
                task_type="AGENT_QA",
                payload={"content": "@TripMate thêm găng tay chạy xe máy vào checklist giúp mình"},
            )

        assert qa_res["event_type"] == "chat:message"
        assert "upsert_checklist_items -> ok" in json.dumps(qa_res.get("agentTrace") or [])
        assert any(
            c.get("event_type") == "checklist:updated" and c.get("user_id") == "ai_agent"
            for c in broadcast_calls
        )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_85_search_places_coordinate_radius_routes_to_search_nearby():
    fake_web_client = MagicMock()
    fake_web_client.search_nearby.return_value = [
        {
            "name": "Quán Gió Tam Đảo",
            "place_id": "ChIJ_quan_gio",
            "address": "Thôn 1, Tam Đảo",
            "latitude": 21.4581,
            "longitude": 105.6442,
            "rating": 4.4,
            "review_count": 620,
            "categories": ["Cafe"],
        }
    ]
    mem_cache = InMemoryCache()
    adapter = GGMapsWebAdapter(web_client=fake_web_client)
    places = GooglePlacesService(
        api_key="",
        breaker=create_places_breaker(),
        web_adapter=adapter,
        use_web_fallback=True,
    )

    read_tools = {t.name: t for t in build_read_only_travel_tools(places_service=places)}
    search_places_tool = read_tools["search_places"]
    state = AgentState(event_id="evt_r17_nearby", destination="Tam Đảo")

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        out = await search_places_tool(
            state,
            query="",
            category="CAFE",
            center_lat=21.4572,
            center_lng=105.6438,
            radius_meters=1500,
        )

    assert out["total"] == 1
    assert out["results"][0]["place_id"] == "ChIJ_quan_gio"
    assert out["results"][0]["name"] == "Quán Gió Tam Đảo"
    assert fake_web_client.search_nearby.call_count == 1
    call_args, call_kwargs = fake_web_client.search_nearby.call_args
    assert call_args == (21.4572, 105.6438)
    assert call_kwargs["radius_km"] == 1.5
    assert call_kwargs["place_type"] == "cafe"


@pytest.mark.asyncio
async def test_issue_83_and_84_tool_wrappers_execute_end_to_end():
    fake_hotel_client = MagicMock()
    fake_hotel_client.search.return_value = [_make_fake_hotel_listing()]
    fake_hotel_client.find_contact.return_value = _make_fake_hotel_detail()
    fake_hotel_client.get_rooms.return_value = _make_fake_hotel_detail().rooms

    travel_svc = ExternalTravelService(
        places_service=MagicMock(api_key="", use_web_client=False),
        hotel_client=fake_hotel_client,
        hotel_breaker=create_hotel_api_breaker(),
        use_hotel_api=True,
    )
    flight_svc = FlightService(
        search_fn=MagicMock(return_value=_make_fake_flight_result()),
        breaker=create_flight_api_breaker(),
        enabled=True,
    )
    tools = {
        t.name: t
        for t in build_read_only_travel_tools(
            travel_service=travel_svc,
            flight_service=flight_svc,
        )
    }
    state = AgentState(event_id="evt_r17_tools", destination="Đà Nẵng")

    with patch("app.services.cache_service._get_active_cache", return_value=InMemoryCache()):
        h_out = await tools["search_hotels"](
            state,
            destination="Tam Đảo",
            checkin="2027-01-15",
            checkout="2027-01-16",
            max_price_vnd=1500000,
        )
        i_out = await tools["inspect_hotel"](
            state,
            hotel_name="Tam Dao Mountain Retreat",
            destination="Tam Đảo",
            check_in="2027-01-15",
            check_out="2027-01-16",
        )
        f_out = await tools["search_flights"](
            state,
            origin="Hà Nội",
            destination="Đà Nẵng",
            departure_date="2027-01-15",
            limit=3,
        )

    assert h_out["source"] == "hotel_api"
    assert h_out["total"] == 1
    assert i_out["found"] is True
    assert i_out["phone"] == "0211 3824 999"
    assert len(i_out["rooms"]) == 2
    assert f_out["available"] is True
    assert f_out["total"] == 2
    assert f_out["lowest_price"] == 1050000


@pytest.mark.asyncio
async def test_t4_get_place_details_include_reviews_and_fail_open():
    """get_place_details(include_reviews=True) returns compact snippets and fails open on review error."""
    from app.schemas.place import PlaceDetailResponse

    mock_places = AsyncMock(spec=GooglePlacesService)
    mock_places.get_place_details = AsyncMock(
        return_value=PlaceDetailResponse(
            provider="gmaps_web",
            place=POIItem(
                place_id="ChIJ_bep_cuon",
                name="Bếp Cuốn Đà Nẵng",
                address="31 Trần Bạch Đằng, Đà Nẵng",
                lat=16.0544,
                lng=108.2465,
                category="RESTAURANT",
                rating=4.7,
            ),
        )
    )
    mock_geo = MagicMock()
    mock_rev = MagicMock()
    mock_rev.count = 2
    mock_rev.to_llm_compact_snippets = MagicMock(
        return_value=["Bánh xèo giòn rụm", "Phục vụ nhanh"]
    )
    mock_geo.get_place_reviews = AsyncMock(return_value=mock_rev)

    tools = {
        t.name: t
        for t in build_read_only_travel_tools(places_service=mock_places, geo_service=mock_geo)
    }
    assert "get_place_reviews" not in tools
    state = AgentState(event_id="evt_t4_reviews", destination="Đà Nẵng")

    # 1. Default include_reviews=False does not call geo.get_place_reviews
    base_out = await tools["get_place_details"](state, place_id="ChIJ_bep_cuon")
    assert base_out["place"]["name"] == "Bếp Cuốn Đà Nẵng"
    assert "reviews" not in base_out
    mock_geo.get_place_reviews.assert_not_awaited()

    # 2. include_reviews=True attaches compact review snippets
    with_rev = await tools["get_place_details"](
        state, place_id="ChIJ_bep_cuon", include_reviews=True, reviews_limit=3
    )
    assert with_rev["reviews"]["count"] == 2
    assert with_rev["reviews"]["snippets"] == ["Bánh xèo giòn rụm", "Phục vụ nhanh"]

    # 3. Fail-open when geo.get_place_reviews raises
    mock_geo.get_place_reviews = AsyncMock(side_effect=RuntimeError("reviews backend down"))
    fail_open = await tools["get_place_details"](
        state, place_id="ChIJ_bep_cuon", include_reviews=True
    )
    assert fail_open["place"]["name"] == "Bếp Cuốn Đà Nẵng"
    assert fail_open["reviews"]["unavailable"] is True
    assert fail_open["reviews"]["snippets"] == []

