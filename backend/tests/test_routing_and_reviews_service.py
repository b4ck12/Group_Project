from unittest.mock import MagicMock, patch

import pytest

from app.models.enums import TransportMode
from app.schemas.place import RouteMatrixRequest
from app.services.cache_service import InMemoryCache
from app.services.gmaps_adapter import GGMapsWebAdapter
from app.services.places_service import PlaceNotFoundError, estimate_transit_smart
from app.services.routing_and_reviews_service import GeoMasterService


@pytest.mark.asyncio
async def test_get_reviews_resolves_feature_id_from_place_query_and_compacts_for_llm():
    fake_client = MagicMock()
    fake_client.get_place_details.return_value = {
        "name": "Bếp Cuốn Đà Nẵng",
        "place_id": "ChIJ_bep_cuon",
        "feature_id": "0x314219:0x999",
        "address": "31-33 Trần Bạch Đằng",
        "latitude": 16.06,
        "longitude": 108.24,
        "rating": 4.8,
        "review_count": 1200,
        "categories": ["Restaurant"],
    }
    fake_client.get_reviews.return_value = {
        "mode": "guest",
        "count": 1,
        "limited_view": True,
        "next_token": None,
        "reviews": [
            {
                "review_id": "r1",
                "author": "Lan Vy",
                "author_url": "https://maps.google.com/u/1",
                "rating": 5,
                "text": "Mẹt bánh tráng cuốn thịt heo và đậu hũ chay rất ngon!",
                "relative_time": "2 tuần trước",
                "photos": ["https://lh5.googleusercontent.com/p/very-long-photo-url"],
            }
        ],
    }
    mem_cache = InMemoryCache()
    service = GeoMasterService(web_adapter=GGMapsWebAdapter(web_client=fake_client), cookies="")

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        res = await service.get_place_reviews("Bếp Cuốn Đà Nẵng", sort_by="relevant")

    assert res.feature_id == "0x314219:0x999"
    assert res.mode == "guest"
    assert res.count == 1
    snippets = res.to_llm_compact_snippets()
    assert len(snippets) == 1
    assert "đậu hũ chay" in snippets[0]
    assert "googleusercontent" not in snippets[0]


@pytest.mark.asyncio
async def test_get_reviews_direct_feature_id_and_authenticated_cookie_mode():
    fake_client = MagicMock()
    fake_client.get_reviews.return_value = {
        "mode": "authenticated",
        "count": 2,
        "limited_view": False,
        "next_token": None,
        "reviews": [
            {
                "review_id": "r1",
                "author": "Minh",
                "rating": 4,
                "text": "Không gian thoáng",
                "relative_time": "1 ngày trước",
                "photos": [],
            },
            {
                "review_id": "r2",
                "author": "An",
                "rating": 5,
                "text": "Đồ ăn ngon",
                "relative_time": "3 ngày trước",
                "photos": [],
            },
        ],
    }
    mem_cache = InMemoryCache()
    service = GeoMasterService(
        web_adapter=GGMapsWebAdapter(web_client=fake_client),
        cookies="SID=abc; HSID=def",
    )

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        res = await service.get_place_reviews(
            "0x314219c7:0x123456abcdef", sort_by="newest", max_pages=3
        )

    assert res.mode == "authenticated"
    assert res.count == 2
    assert res.feature_id == "0x314219c7:0x123456abcdef"
    fake_client.get_place_details.assert_not_called()
    assert fake_client.get_reviews.call_args.kwargs["cookies"] == "SID=abc; HSID=def"
    assert fake_client.get_reviews.call_args.kwargs["max_pages"] == 3


@pytest.mark.asyncio
async def test_get_reviews_raises_place_not_found_when_unknown():
    fake_client = MagicMock()
    fake_client.get_place_details.return_value = None
    mem_cache = InMemoryCache()
    service = GeoMasterService(web_adapter=GGMapsWebAdapter(web_client=fake_client))

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        with pytest.raises(PlaceNotFoundError):
            await service.get_place_reviews("unknown_nonexistent_id")


@pytest.mark.asyncio
async def test_autocomplete_geocode_and_reverse_geocode():
    fake_client = MagicMock()
    fake_client.autocomplete.return_value = [
        {
            "name": "Cơm Gà Bà Buội",
            "place_id": "ChIJ_1",
            "address": "22 Phan Chu Trinh, Hội An",
            "latitude": 15.878,
            "longitude": 108.327,
        }
    ]
    fake_client.geocode.return_value = {
        "name": "Phố Cổ Hội An",
        "place_id": "ChIJ_hoian",
        "formatted_address": "Minh An, Hội An, Quảng Nam",
        "latitude": 15.879,
        "longitude": 108.328,
    }
    fake_client.reverse_geocode.return_value = {
        "name": "Chợ Hội An",
        "place_id": "ChIJ_market",
        "formatted_address": "Trần Phú, Hội An",
        "latitude": 15.877,
        "longitude": 108.330,
    }
    mem_cache = InMemoryCache()
    service = GeoMasterService(web_adapter=GGMapsWebAdapter(web_client=fake_client))

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        ac = await service.autocomplete("Cơm Gà", lat=15.878, lng=108.327, limit=3)
        geo = await service.geocode("Phố Cổ Hội An")
        rev = await service.reverse_geocode(15.878, 108.327)

    assert ac.total == 1
    assert ac.suggestions[0].name == "Cơm Gà Bà Buội"
    assert geo.lat == 15.879
    assert rev.formatted_address == "Trần Phú, Hội An"


@pytest.mark.asyncio
async def test_geocode_raises_place_not_found_when_missing():
    fake_client = MagicMock()
    fake_client.geocode.return_value = None
    fake_client.reverse_geocode.return_value = None
    mem_cache = InMemoryCache()
    service = GeoMasterService(web_adapter=GGMapsWebAdapter(web_client=fake_client))

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        with pytest.raises(PlaceNotFoundError):
            await service.geocode("Nowhere Land 999999")
        with pytest.raises(PlaceNotFoundError):
            await service.reverse_geocode(0.0, 0.0)


@pytest.mark.asyncio
async def test_compute_route_matrix_parses_cells_and_coords():
    fake_client = MagicMock()
    fake_client.compute_route_matrix.return_value = [
        {"origin_index": 0, "destination_index": 0, "distance_km": 5.2, "duration_minutes": 11.4},
        {"origin_index": 0, "destination_index": 1, "distance_km": 28.1, "duration_minutes": 40.0},
    ]
    mem_cache = InMemoryCache()
    service = GeoMasterService(web_adapter=GGMapsWebAdapter(web_client=fake_client))

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        matrix = await service.compute_route_matrix(
            RouteMatrixRequest(
                origins=["16.0544,108.2022"],
                destinations=["Biển Mỹ Khê", "Phố Cổ Hội An"],
                mode="driving",
            )
        )

    assert matrix.total == 2
    assert matrix.cells[0].distance_km == 5.2
    assert matrix.cells[1].duration_minutes == 40.0
    sent_origins = fake_client.compute_route_matrix.call_args.args[0]
    assert sent_origins == [(16.0544, 108.2022)]


@pytest.mark.asyncio
async def test_compute_route_and_smart_transit_fallback():
    fake_client = MagicMock()
    fake_client.compute_route.return_value = {
        "origin": (16.0544, 108.2022),
        "destination": (16.0598, 108.2465),
        "summary": "Đ. Nguyễn Văn Linh",
        "distance_meters": 5800,
        "distance_km": 5.8,
        "distance_text": "5,8 km",
        "duration_seconds": 780,
        "duration_minutes": 13.0,
        "duration_text": "13 phút",
        "static_duration_seconds": 660,
        "static_duration_text": "11 phút",
        "duration_range": None,
        "alternatives": [],
        "steps": [
            {
                "instruction": "Đi về hướng Đông trên Nguyễn Văn Linh",
                "distance_meters": 2000,
                "distance_text": "2,0 km",
                "duration_seconds": 300,
                "duration_text": "5 phút",
                "notes": [],
            }
        ],
    }
    mem_cache = InMemoryCache()
    geo_service = GeoMasterService(web_adapter=GGMapsWebAdapter(web_client=fake_client))

    with patch("app.services.cache_service._get_active_cache", return_value=mem_cache):
        route = await geo_service.compute_route("Sân bay Đà Nẵng", "Biển Mỹ Khê", mode="driving")
        est_live = await estimate_transit_smart(
            16.0544, 108.2022, 16.0598, 108.2465, geo_service=geo_service
        )

    assert route.distance_km == 5.8
    assert route.transit_estimate.transit_duration_minutes == 13
    assert route.transit_estimate.transport_mode == TransportMode.TAXI_GRAB
    assert est_live.transit_distance_km == 5.8

    # Khi upstream lỗi -> estimate_transit_smart tự động fallback êm ái về công thức Haversine
    fake_client.compute_route.side_effect = RuntimeError("Network down")
    with patch("app.services.cache_service._get_active_cache", return_value=InMemoryCache()):
        est_fb = await estimate_transit_smart(
            21.0285, 105.8542, 21.0315, 105.8530, geo_service=geo_service
        )
    assert est_fb.transit_distance_km > 0
    assert est_fb.transport_mode == TransportMode.WALKING
