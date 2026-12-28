from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pybreaker
import pytest

from app.schemas.place import (
    POIItem,
    PlaceDetailResponse,
    PlaceSearchResponse,
    ProviderBookingLink,
)
from app.services.cache_service import InMemoryCache
from app.services.external_travel_service import (
    ExternalTravelService,
    build_lodging_provider_links,
    build_tour_provider_links,
    estimate_lodging_nightly_vnd,
    estimate_tour_ticket_vnd,
)
from app.services.gmaps_adapter import GGMapsWebAdapter
from app.services.places_service import (
    GooglePlacesService,
    PlaceNotFoundError,
    PlacesUpstreamError,
    create_places_breaker,
)


def test_build_lodging_provider_links_generates_all_otas():
    base_price = estimate_lodging_nightly_vnd(2)
    assert base_price == Decimal("850000")

    links = build_lodging_provider_links(
        hotel_name="Sala Danang Beach Hotel",
        address="36 Lam Hoanh, Da Nang",
        base_nightly_vnd=Decimal("1000000"),
        checkin="2026-12-20",
        checkout="2026-12-22",
        guests=4,
    )
    providers = {link.provider: link for link in links}
    assert {
        "agoda",
        "booking_com",
        "airbnb",
        "trip_com",
        "expedia",
        "hotels_com",
        "trivago",
        "google_hotels",
        "tripadvisor",
    }.issubset(providers.keys())
    assert "Sala+Danang+Beach+Hotel" in providers["agoda"].booking_url
    assert "checkin=2026-12-20&checkout=2026-12-22" in providers["agoda"].booking_url
    # Without a live OTA quote, deep links must not fabricate synthetic prices
    assert providers["agoda"].estimated_price_vnd is None
    assert providers["agoda"].is_live_price is False


def test_build_tour_provider_links_generates_klook_tripadvisor_12go():
    base_ticket = estimate_tour_ticket_vnd(2)
    assert base_ticket == Decimal("450000")

    links = build_tour_provider_links(
        activity_name="Sun World Ba Na Hills",
        destination="Da Nang",
        base_ticket_vnd=Decimal("500000"),
    )
    providers = {link.provider: link for link in links}
    assert "klook" in providers
    assert "tripadvisor" in providers
    assert "12go_asia" in providers
    assert "klook.com" in providers["klook"].booking_url
    assert "Sun+World+Ba+Na+Hills" in providers["klook"].booking_url


@pytest.mark.asyncio
async def test_compare_hotels_fetches_details_and_builds_comparison():
    mock_places_service = AsyncMock()
    mock_places_service.api_key = "test-google-key"
    mock_places_service.get_place_details = AsyncMock(
        side_effect=[
            PlaceDetailResponse(
                place=POIItem(
                    place_id="hotel_1",
                    name="Hotel One",
                    address="Da Nang",
                    lat=16.06,
                    lng=108.24,
                    category="lodging",
                    rating=4.6,
                    price_level=2,
                )
            ),
            PlaceDetailResponse(
                place=POIItem(
                    place_id="hotel_2",
                    name="Resort Two",
                    address="Da Nang",
                    lat=16.05,
                    lng=108.25,
                    category="lodging",
                    rating=4.8,
                    price_level=4,
                )
            ),
        ]
    )

    service = ExternalTravelService(places_service=mock_places_service)
    resp = await service.compare_hotels(
        place_ids=["hotel_1", "hotel_2"],
        checkin="2026-12-20",
        checkout="2026-12-22",
        guests=2,
    )

    assert resp.total == 2
    assert resp.hotels[0].place.name == "Hotel One"
    assert resp.hotels[1].place.name == "Resort Two"
    # No live prices provided by mock POI metadata -> honest None (never fabricated)
    assert resp.hotels[0].estimated_nightly_vnd is None
    assert resp.hotels[1].estimated_nightly_vnd is None
    assert any(link.provider == "agoda" for link in resp.hotels[0].provider_links)
    assert any(link.provider == "booking_com" for link in resp.hotels[0].provider_links)


@pytest.mark.asyncio
async def test_compare_hotels_falls_back_gracefully_when_no_google_api_key():
    """Verify service returns empty list honestly when neither API key nor web client is active."""
    mock_places_service = AsyncMock()
    mock_places_service.api_key = ""
    mock_places_service.use_web_client = False
    mock_places_service.get_place_details = AsyncMock(side_effect=RuntimeError("No API key"))

    service = ExternalTravelService(places_service=mock_places_service)
    resp = await service.compare_hotels(place_ids=["danang_beach_hotel", "hoian_boutique_villa"])

    assert resp.total == 0
    assert resp.hotels == []


@pytest.mark.asyncio
async def test_compare_hotels_propagates_circuit_breaker_error():
    """Verify CircuitBreakerError is not swallowed when an API key is configured."""
    mock_places_service = AsyncMock()
    mock_places_service.api_key = "real-key"
    mock_places_service.get_place_details = AsyncMock(
        side_effect=pybreaker.CircuitBreakerError("Circuit breaker is open")
    )

    service = ExternalTravelService(places_service=mock_places_service)
    with pytest.raises(pybreaker.CircuitBreakerError):
        await service.compare_hotels(place_ids=["hotel_1"])


@pytest.mark.asyncio
async def test_custom_scraper_hook_overrides_links_and_falls_back_on_error():
    """Verify leader's custom scraper/reverse-API hook works and degrades to price-less deep links on error."""
    mock_places_service = AsyncMock()
    mock_places_service.api_key = "real-key"
    mock_places_service.get_place_details = AsyncMock(
        return_value=PlaceDetailResponse(
            place=POIItem(
                place_id="hotel_scraped",
                name="Scraped Hotel",
                address="Da Nang",
                lat=16.06,
                lng=108.24,
                category="lodging",
            )
        )
    )

    async def fake_leader_scraper(poi: POIItem, checkin, checkout, guests):
        return [
            ProviderBookingLink(
                provider="agoda",
                display_name="Agoda (Live Scraped)",
                booking_url="https://www.agoda.com/live-deal",
                estimated_price_vnd=Decimal("799000"),
                is_live_price=True,
            )
        ]

    service = ExternalTravelService(
        places_service=mock_places_service,
        custom_scraper_fn=fake_leader_scraper,
    )
    resp = await service.compare_hotels(place_ids=["hotel_scraped"])
    assert resp.hotels[0].provider_links[0].is_live_price is True
    assert resp.hotels[0].provider_links[0].estimated_price_vnd == Decimal("799000")

    # If the leader's scraper throws an error, service returns deep links with price=None (no fake prices)
    async def broken_scraper(poi: POIItem, checkin, checkout, guests):
        raise RuntimeError("Captcha blocked scraper")

    service_fallback = ExternalTravelService(
        places_service=mock_places_service,
        custom_scraper_fn=broken_scraper,
    )
    resp_fb = await service_fallback.compare_hotels(place_ids=["hotel_scraped"])
    assert len(resp_fb.hotels[0].provider_links) == 9
    assert resp_fb.hotels[0].provider_links[0].is_live_price is False
    assert resp_fb.hotels[0].provider_links[0].estimated_price_vnd is None


@pytest.mark.asyncio
async def test_search_tours_and_activities_enriches_klook_links():
    mock_places_service = AsyncMock()
    mock_places_service.api_key = "test-google-key"
    mock_places_service.search_places = AsyncMock(
        return_value=PlaceSearchResponse(
            results=[
                POIItem(
                    place_id="tour_1",
                    name="VinWonders Phu Quoc",
                    address="Phu Quoc, Kien Giang",
                    lat=10.33,
                    lng=103.85,
                    category="amusement_park",
                    rating=4.7,
                    price_level=3,
                )
            ],
            total=1,
            provider="google_places",
        )
    )

    service = ExternalTravelService(places_service=mock_places_service)
    resp = await service.search_tours_and_activities(destination="Phu Quoc", keyword="VinWonders")

    assert resp.total == 1
    assert resp.results[0].place.name == "VinWonders Phu Quoc"
    assert resp.results[0].estimated_ticket_vnd is None
    assert any(link.provider == "klook" for link in resp.results[0].provider_links)


@pytest.mark.asyncio
async def test_enrich_hotel_uses_live_gmaps_price_amenities_and_stars():
    poi = POIItem(
        place_id="ChIJ_melia",
        name="Melia Vinpearl Danang Riverfront",
        address="341 Tran Hung Dao, Da Nang",
        lat=16.069,
        lng=108.229,
        category="hotel",
        rating=4.7,
        price_level=3,
        metadata={
            "parsed_price_vnd": "1450000",
            "amenities": ["Hồ bơi vô cực", "Wi-Fi miễn phí", "Spa"],
            "stars": "Khách sạn 5 sao",
        },
    )
    service = ExternalTravelService()

    async_item = await service.enrich_hotel_item_async(
        poi, checkin="2026-12-20", checkout="2026-12-22", guests=2
    )
    sync_item = service.enrich_hotel_item(
        poi, checkin="2026-12-20", checkout="2026-12-22", guests=2
    )

    for item in (async_item, sync_item):
        assert item.estimated_nightly_vnd == Decimal("1450000")
        assert item.amenities == ["Hồ bơi vô cực", "Wi-Fi miễn phí", "Spa"]
        assert item.stars == "Khách sạn 5 sao"
        google_link = next(link for link in item.provider_links if link.provider == "google_hotels")
        assert google_link.is_live_price is True
        assert google_link.estimated_price_vnd == Decimal("1450000")
        agoda_link = next(link for link in item.provider_links if link.provider == "agoda")
        assert agoda_link.is_live_price is False


@pytest.mark.asyncio
async def test_enrich_hotel_handles_invalid_live_metadata_gracefully():
    poi = POIItem(
        place_id="ChIJ_fallback_meta",
        name="Simple Inn",
        price_level=2,
        metadata={
            "parsed_price_vnd": "not_a_number",
            "amenities": [],
            "stars": "   ",
        },
    )
    service = ExternalTravelService()
    item = await service.enrich_hotel_item_async(poi)

    assert item.estimated_nightly_vnd is None
    assert item.stars is None
    assert item.amenities == []
    google_link = next(link for link in item.provider_links if link.provider == "google_hotels")
    assert google_link.is_live_price is False
    assert google_link.estimated_price_vnd is None


@pytest.mark.asyncio
async def test_external_travel_uses_web_client_when_no_api_key_but_use_web_client_true():
    mock_places_service = AsyncMock()
    mock_places_service.api_key = ""
    mock_places_service.use_web_client = True
    mock_places_service.search_places = AsyncMock(
        return_value=PlaceSearchResponse(
            results=[
                POIItem(
                    place_id="ChIJ_hoi_an",
                    name="Hoi An Memories Show",
                    price_level=2,
                    metadata={"parsed_price_vnd": "600000"},
                )
            ],
            total=1,
            provider="gmaps_web",
        )
    )
    service = ExternalTravelService(places_service=mock_places_service)
    tours = await service.search_tours_and_activities(destination="Hoi An")

    assert tours.total == 1
    assert tours.results[0].place.name == "Hoi An Memories Show"
    assert tours.results[0].estimated_ticket_vnd == Decimal("600000")
    mock_places_service.search_places.assert_awaited_once()


@pytest.mark.asyncio
async def test_compare_hotels_with_web_client_propagates_upstream_error_and_handles_not_found():
    mock_places_service = AsyncMock()
    mock_places_service.api_key = ""
    mock_places_service.use_web_client = True
    mock_places_service.get_place_details = AsyncMock(
        side_effect=PlacesUpstreamError("GG_Place blocked")
    )
    service = ExternalTravelService(places_service=mock_places_service)

    with pytest.raises(PlacesUpstreamError):
        await service.compare_hotels(place_ids=["ChIJ_hotel_1"])

    mock_places_service.get_place_details = AsyncMock(
        side_effect=PlaceNotFoundError("Not in cache")
    )
    resp = await service.compare_hotels(place_ids=["ChIJ_missing"])
    assert resp.total == 0
    assert resp.hotels == []


@pytest.mark.asyncio
async def test_search_hotels_uses_gmaps_web_adapter_and_enriches_with_ota_links():
    fake_client = MagicMock()
    fake_client.find_hotels.return_value = [
        {
            "name": "Melia Vinpearl Danang Riverfront",
            "place_id": "ChIJ_melia",
            "feature_id": "0x3142:0x111",
            "address": "341 Tran Hung Dao, Da Nang",
            "latitude": 16.069,
            "longitude": 108.229,
            "rating": 4.7,
            "review_count": 1500,
            "categories": ["Hotel"],
            "price": "₫1.450.000",
            "stars": "Khách sạn 5 sao",
            "amenities": ["Hồ bơi", "Wi-Fi miễn phí"],
        }
    ]
    mem_cache = InMemoryCache()
    adapter = GGMapsWebAdapter(web_client=fake_client)
    breaker = create_places_breaker(fail_max=3, reset_timeout=60)
    places_service = GooglePlacesService(
        api_key="",
        breaker=breaker,
        web_adapter=adapter,
        use_web_fallback=True,
    )
    service = ExternalTravelService(places_service=places_service)

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        resp = await service.search_hotels(
            query="Đà Nẵng",
            lat=16.0544,
            lng=108.2022,
            radius=10000,
            min_rating=4.5,
            checkin="2026-12-20",
            checkout="2026-12-22",
            guests=3,
        )

    assert resp.total == 1
    hotel = resp.hotels[0]
    assert hotel.place.place_id == "ChIJ_melia"
    assert hotel.estimated_nightly_vnd == Decimal("1450000")
    assert hotel.stars == "Khách sạn 5 sao"
    assert hotel.amenities == ["Hồ bơi", "Wi-Fi miễn phí"]
    assert len(hotel.provider_links) == 9
    google_link = next(link for link in hotel.provider_links if link.provider == "google_hotels")
    assert google_link.is_live_price is True
    assert google_link.estimated_price_vnd == Decimal("1450000")
    agoda_link = next(link for link in hotel.provider_links if link.provider == "agoda")
    assert "adults=3" in agoda_link.booking_url


@pytest.mark.asyncio
async def test_search_hotels_official_api_and_offline_fallback():
    mock_official = AsyncMock()
    mock_official.api_key = "real-key"
    mock_official.use_web_client = False
    mock_official.search_places = AsyncMock(
        return_value=PlaceSearchResponse(
            results=[
                POIItem(place_id="h_low", name="Low Rated Inn", rating=3.8, price_level=1),
                POIItem(place_id="h_high", name="High Rated Resort", rating=4.8, price_level=3),
            ],
            total=2,
            provider="google_places",
        )
    )
    official_service = ExternalTravelService(places_service=mock_official)
    official_resp = await official_service.search_hotels(query="Nha Trang", min_rating=4.5)
    assert official_resp.total == 1
    assert official_resp.hotels[0].place.place_id == "h_high"

    mock_offline = AsyncMock()
    mock_offline.api_key = ""
    mock_offline.use_web_client = False
    offline_service = ExternalTravelService(places_service=mock_offline)
    offline_resp = await offline_service.search_hotels(query="Da Nang")
    assert offline_resp.total == 0
    assert offline_resp.hotels == []
