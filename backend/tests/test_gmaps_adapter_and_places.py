from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

from curl_cffi.requests.errors import RequestsError
import pybreaker
import pytest

from app.services.cache_service import InMemoryCache
from app.services.gmaps_adapter import (
    GGMapsWebAdapter,
    GoogleMapsBlockedError,
    GoogleMapsError,
    normalize_gmaps_place,
    parse_gmaps_price,
)
from app.services.places_service import (
    GooglePlacesService,
    PlaceNotFoundError,
    PlacesUpstreamError,
    create_places_breaker,
)


def test_parse_gmaps_price_handles_vnd_usd_symbols_and_unknown():
    assert parse_gmaps_price("₫1,250,000") == (3, Decimal("1250000"))
    assert parse_gmaps_price("₫1.250.000") == (3, Decimal("1250000"))
    assert parse_gmaps_price("450.000 ₫") == (1, Decimal("450000"))
    assert parse_gmaps_price("450,000 VND") == (1, Decimal("450000"))
    assert parse_gmaps_price("$40") == (2, Decimal("1000000"))
    assert parse_gmaps_price("$12.50") == (1, Decimal("312500"))
    assert parse_gmaps_price("$$$") == (3, None)
    assert parse_gmaps_price("Miễn phí") == (0, Decimal("0"))
    assert parse_gmaps_price("Free") == (0, Decimal("0"))
    assert parse_gmaps_price("Liên hệ quán") == (None, None)
    assert parse_gmaps_price(None, stars="Khách sạn 5 sao") == (4, None)
    assert parse_gmaps_price("", stars=None) == (None, None)


def test_normalize_gmaps_place_maps_all_fields_and_fallback_id():
    raw = {
        "name": "Cơm Gà Bà Buội",
        "place_id": None,
        "feature_id": "0x31420dd4e1353a7b:0x123456",
        "address": "22 Phan Chu Trinh, Hội An",
        "latitude": 15.878,
        "longitude": 108.327,
        "distance_km": 0.4,
        "rating": 4.5,
        "review_count": 3120,
        "categories": ["Vietnamese restaurant", "Restaurant"],
        "phone": "+84 905 111 222",
        "website": "https://comgababuoi.vn",
        "price": "₫50,000",
        "amenities": ["Chỗ ngồi ngoài trời"],
        "thumbnail": "https://img.example/1.jpg",
        "maps_url": "https://maps.google.com/?cid=1",
        "reviews_url": "https://maps.google.com/reviews/1",
        "description": "Quán cơm gà lâu đời",
        "stars": None,
    }

    poi = normalize_gmaps_place(raw, requested_category="RESTAURANT")

    assert poi.place_id == "0x31420dd4e1353a7b:0x123456"
    assert poi.name == "Cơm Gà Bà Buội"
    assert poi.price_level == 1
    assert poi.photo_url == "https://img.example/1.jpg"
    assert poi.website_uri == "https://comgababuoi.vn"
    assert poi.phone_number == "+84 905 111 222"
    assert poi.metadata is not None
    assert poi.metadata["feature_id"] == "0x31420dd4e1353a7b:0x123456"
    assert poi.metadata["stop_category"] == "RESTAURANT"
    assert poi.metadata["parsed_price_vnd"] == "50000"
    assert poi.metadata["amenities"] == ["Chỗ ngồi ngoài trời"]
    assert poi.metadata["maps_url"] == "https://maps.google.com/?cid=1"


@pytest.mark.asyncio
async def test_google_places_service_uses_gmaps_web_when_api_key_empty():
    fake_client = MagicMock()
    fake_client.search_places.return_value = [
        {
            "name": "Cơm Gà Bà Buội",
            "place_id": "ChIJ_ba_buoi",
            "feature_id": "0x31420dd4e1353a7b:0x123456",
            "address": "22 Phan Chu Trinh, Hội An",
            "latitude": 15.878,
            "longitude": 108.327,
            "distance_km": 0.4,
            "rating": 4.5,
            "review_count": 3120,
            "categories": ["Vietnamese restaurant", "Restaurant"],
            "phone": "+84 905 111 222",
            "website": "https://comgababuoi.vn",
            "price": "₫50,000",
            "amenities": [],
            "thumbnail": "https://img.example/1.jpg",
            "maps_url": "https://maps.google.com/?cid=1",
            "reviews_url": None,
            "description": "Quán cơm gà lâu đời",
            "stars": None,
        }
    ]
    mem_cache = InMemoryCache()
    adapter = GGMapsWebAdapter(web_client=fake_client)
    breaker = create_places_breaker(fail_max=3, reset_timeout=60)
    service = GooglePlacesService(
        api_key="",
        breaker=breaker,
        web_adapter=adapter,
        use_web_fallback=True,
    )

    assert service.use_web_client is True
    assert str(service) == "GooglePlacesService"
    assert repr(service) == "GooglePlacesService(provider=google_places)"

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        search_res = await service.search_places(
            keyword=None,
            category=None,
            lat=15.878,
            lng=108.327,
            radius=2500,
        )
        detail_res = await service.get_place_details("ChIJ_ba_buoi")

    call_args = fake_client.search_places.call_args
    assert call_args.args[0] == "point of interest"
    assert call_args.kwargs["radius_km"] == 2.5
    assert call_args.kwargs["filter_by_radius"] is True

    assert search_res.provider == "gmaps_web"
    assert search_res.results[0].place_id == "ChIJ_ba_buoi"
    assert search_res.results[0].metadata["feature_id"] == "0x31420dd4e1353a7b:0x123456"
    assert search_res.results[0].metadata["stop_category"] == "RESTAURANT"
    assert detail_res.provider == "gmaps_web"
    assert detail_res.place.name == "Cơm Gà Bà Buội"
    assert detail_res.place.metadata["feature_id"] == "0x31420dd4e1353a7b:0x123456"
    fake_client.get_place_details.assert_not_called()


@pytest.mark.asyncio
async def test_gmaps_adapter_search_places_and_find_hotels_radius_conversion():
    fake_client = MagicMock()
    fake_client.search_places.return_value = []
    fake_client.find_hotels.return_value = [
        {
            "name": "Melia Vinpearl",
            "place_id": "ChIJ_melia",
            "feature_id": "0x3142:0x999",
            "address": "Da Nang",
            "latitude": 16.069,
            "longitude": 108.229,
            "rating": 4.7,
            "review_count": 900,
            "categories": ["Hotel"],
            "price": "₫1.450.000",
            "stars": "5 sao",
            "amenities": ["Hồ bơi", "Wi-Fi"],
        }
    ]
    mem_cache = InMemoryCache()
    adapter = GGMapsWebAdapter(web_client=fake_client)

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        await adapter.search_places(keyword="Bánh mì", category="RESTAURANT", radius=50)
        hotels = await adapter.find_hotels(
            query="Đà Nẵng",
            lat=16.0544,
            lng=108.2022,
            radius=10000,
            min_rating=4.5,
        )

    assert fake_client.search_places.call_args.args[0] == "Bánh mì restaurant"
    assert fake_client.search_places.call_args.kwargs["radius_km"] == 0.1
    assert len(hotels) == 1
    assert hotels[0].place_id == "ChIJ_melia"
    assert hotels[0].price_level == 3
    assert hotels[0].metadata["parsed_price_vnd"] == "1450000"


@pytest.mark.asyncio
async def test_gmaps_adapter_get_place_details_raises_not_found_when_missing():
    fake_client = MagicMock()
    fake_client.get_place_details.return_value = None
    mem_cache = InMemoryCache()
    adapter = GGMapsWebAdapter(web_client=fake_client)

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        with pytest.raises(PlaceNotFoundError):
            await adapter.get_place_details("nonexistent_place_id")


@pytest.mark.asyncio
async def test_gmaps_adapter_translates_transport_error_to_places_upstream_error():
    fake_client = MagicMock()
    fake_client.search_places.side_effect = RuntimeError("TLS curl_cffi blocked")
    adapter = GGMapsWebAdapter(web_client=fake_client)
    mem_cache = InMemoryCache()

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        with pytest.raises(PlacesUpstreamError):
            await adapter.search_places(keyword="cafe")


@pytest.mark.asyncio
async def test_google_places_service_trips_breaker_on_web_errors():
    fake_client = MagicMock()
    fake_client.search_places.side_effect = RuntimeError("Blocked by upstream")
    adapter = GGMapsWebAdapter(web_client=fake_client)
    breaker = create_places_breaker(fail_max=3, reset_timeout=60)
    service = GooglePlacesService(
        api_key="",
        breaker=breaker,
        web_adapter=adapter,
        use_web_fallback=True,
    )
    mem_cache = InMemoryCache()

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        for _ in range(2):
            with pytest.raises(PlacesUpstreamError):
                await service.search_places(keyword="cafe")
            assert breaker.current_state == "closed"

        with pytest.raises((PlacesUpstreamError, pybreaker.CircuitBreakerError)):
            await service.search_places(keyword="cafe")

        assert breaker.current_state == "open"
        with pytest.raises(pybreaker.CircuitBreakerError):
            await service.search_places(keyword="cafe")


@pytest.mark.asyncio
async def test_google_places_service_mode_selection_with_api_key_or_disabled_fallback():
    mock_adapter = AsyncMock()
    service_with_key = GooglePlacesService(
        api_key="real-google-key",
        web_adapter=mock_adapter,
        use_web_fallback=True,
    )
    service_disabled = GooglePlacesService(
        api_key="",
        web_adapter=mock_adapter,
        use_web_fallback=False,
    )

    assert service_with_key.use_web_client is False
    assert service_disabled.use_web_client is False


def test_parse_gmaps_price_handles_ranges():
    assert parse_gmaps_price("₫100.000–200.000") == (1, Decimal("100000"))
    assert parse_gmaps_price("100,000 - 200,000 VND") == (1, Decimal("100000"))


@pytest.mark.asyncio
async def test_google_places_service_not_found_does_not_trip_breaker():
    fake_client = MagicMock()
    fake_client.get_place_details.return_value = None
    adapter = GGMapsWebAdapter(web_client=fake_client)
    breaker = create_places_breaker(fail_max=3, reset_timeout=60)
    service = GooglePlacesService(
        api_key="",
        breaker=breaker,
        web_adapter=adapter,
        use_web_fallback=True,
    )
    mem_cache = InMemoryCache()

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        for idx in range(4):
            with pytest.raises(PlaceNotFoundError):
                await service.get_place_details(f"missing_id_{idx}")

    assert breaker.current_state == "closed"


@pytest.mark.asyncio
async def test_gmaps_adapter_translates_gmaps_blocked_and_requests_errors():
    mem_cache = InMemoryCache()
    for err in (
        GoogleMapsBlockedError("429 captcha"),
        GoogleMapsError("RPC parse error"),
        RequestsError("TLS timeout"),
    ):
        fake_client = MagicMock()
        fake_client.search_places.side_effect = err
        adapter = GGMapsWebAdapter(web_client=fake_client)

        with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
            with pytest.raises(PlacesUpstreamError):
                await adapter.search_places(keyword="cafe")


def test_gmaps_adapter_instantiates_real_google_maps_web_client():
    adapter = GGMapsWebAdapter()
    assert adapter.hl == "vi"
    assert adapter.gl == "vn"
    assert adapter.web_client.http.hl == "vi"
    assert adapter.web_client.http.gl == "vn"
