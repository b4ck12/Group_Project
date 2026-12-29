"""Offline unit tests for CloakBrowser/headless providers, BrowserConfig, and shared-browser async runner."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest

from hotel_api import (
    AsyncHotelClient,
    BrowserConfig,
    HotelClient,
    HotelListing,
    RoomFilter,
    RoomOffer,
    SearchFilter,
    SearchQuery,
)
from hotel_api.browser import (
    detect_captcha,
    parse_price_number,
    parse_vnd_int,
    resolve_cloakbrowser_license_key,
)
from hotel_api.providers import (
    AgodaBrowserProvider,
    BookingProvider,
    ExpediaProvider,
    HotelsComProvider,
    IvivuProvider,
    TravelokaProvider,
    TripAdvisorProvider,
)


def test_browser_helpers_captcha_and_money_parsing(tmp_path, monkeypatch):
    assert detect_captcha('<script src="https://geo.captcha-delivery.com/c.js"></script>') == "DataDome"
    assert detect_captcha('<div class="cf-turnstile"></div>') == "Cloudflare"
    assert detect_captcha('<div id="px-captcha"></div>') == "PerimeterX"
    assert detect_captcha("<html><body>OK</body></html>") is None

    assert parse_vnd_int("1.250.000 ₫") == 1250000
    assert parse_price_number("VND 421.200") == 421200.0
    assert parse_price_number("$125.50") == 125.5

    env_file = tmp_path / ".env"
    env_file.write_text('CLOAKBROWSER_LICENSE_KEY="test-key-from-dotenv"\n', encoding="utf-8")
    monkeypatch.delenv("CLOAKBROWSER_LICENSE_KEY", raising=False)

    cfg = BrowserConfig(env_file=str(env_file))
    assert resolve_cloakbrowser_license_key(cfg) == "test-key-from-dotenv"

    cfg_direct = BrowserConfig(license_key="direct-key", env_file=str(env_file))
    assert resolve_cloakbrowser_license_key(cfg_direct) == "direct-key"


def test_traveloka_filter_spec_and_parsers():
    q = SearchQuery(
        destination="Da Nang",
        check_in="2027-01-15",
        check_out="2027-01-17",
        sort_by="price_asc",
        filters=SearchFilter(
            min_stars=4.0,
            max_stars=5.0,
            min_rating=8.5,
            property_types=["hotel", "resort"],
            facilities=["BREAKFAST", "POOL", "BAR"],
            min_price=500_000,
            max_price=2_000_000,
        ),
    )
    spec = TravelokaProvider.build_filter_sort_spec(q, skip=20, top=25)
    assert spec["basicSortType"] == "PRICE"
    assert spec["ascending"] is True
    assert spec["skip"] == 20
    assert spec["top"] == 25
    assert spec["basicFilterIds"]["STAR_RATING"] == ["STAR4", "STAR5"]
    assert spec["basicFilterIds"]["GUEST_RATING"] == ["GUEST_RATING_8"]
    assert spec["basicFilterIds"]["ACCOMMODATION_TYPE"] == ["HOTEL", "RESORT"]
    assert "BREAKFAST" in spec["basicFilterIds"]["BASIC_FACILITIES"]
    assert "BAR" in spec["basicFilterIds"]["UNIQUE_FACILITIES"]
    assert spec["rangeFilters"]["PRICE_RANGE"] == {"minValue": "500000", "maxValue": "2000000"}

    entry = {
        "data": {
            "id": "3000020006993",
            "displayName": "Hanami Hotel Danang",
            "name": "Hanami Hotel",
            "region": "Ngu Hanh Son",
            "address": "61 Hoang Ke Viem",
            "starRating": "3.5",
            "latitude": 16.048,
            "longitude": 108.245,
            "hotelSeoUrl": "hotel/vietnam/hanami-hotel-3000020006993",
            "imageUrl": "https://ik.imagekit.io/tvlk/img.jpg",
            "reviewSummary": {"ugcReviewSummary": {"userRating": "8.9", "numReviews": "320"}},
            "hotelInventorySummary": {
                "cheapestRateDisplay": {
                    "baseFare": {"amount": "550000"},
                    "totalFare": {"amount": "1100000"},
                },
                "originalRateDisplay": {"baseFare": {"amount": "700000"}},
            },
        }
    }
    listing = TravelokaProvider.parse_hotel_entry(entry, q)
    assert listing is not None
    assert listing.provider == "traveloka"
    assert listing.hotel_id == "3000020006993"
    assert listing.name == "Hanami Hotel Danang"
    assert listing.star_rating == 3.5
    assert listing.rating == 8.9
    assert listing.rating_scale == 10.0
    assert listing.review_count == 320
    assert listing.price_per_night == 550000.0
    assert listing.total_price == 1100000.0
    assert listing.original_price == 700000.0
    assert listing.booking_url.startswith("https://www.traveloka.com/vi-vn/")

    rooms_json = {
        "data": {
            "recommendedEntries": [
                {
                    "name": "Deluxe Ocean View",
                    "hotelRoomInventoryList": [
                        {
                            "inventoryName": "Breakfast Included",
                            "isBreakfastIncluded": True,
                            "isRefundable": True,
                            "numRemainingRooms": 3,
                            "rateDisplay": {
                                "baseFare": {"amount": "900000"},
                                "totalFare": {"amount": "1800000"},
                            },
                        }
                    ],
                }
            ]
        }
    }
    rooms = TravelokaProvider.parse_rooms_response(rooms_json)
    assert len(rooms) == 1
    assert rooms[0].name == "Deluxe Ocean View - Breakfast Included"
    assert rooms[0].available_rooms == 3
    assert rooms[0].breakfast_included is True
    assert rooms[0].refundable is True
    assert rooms[0].price_per_night == 900000.0

    rev_json = {
        "data": {
            "reviewList": [
                {
                    "reviewId": "r1",
                    "reviewer": {"reviewerName": "Nguyen Van A"},
                    "reviewScore": 9.4,
                    "reviewContentText": "Phong sach se, gan bien.",
                    "reviewTimestamp": 1735689600000,
                    "reviewProvider": "Traveloka",
                }
            ]
        }
    }
    reviews = TravelokaProvider.parse_reviews_response(rev_json)
    assert len(reviews) == 1
    assert reviews[0].author == "Nguyen Van A"
    assert reviews[0].rating == 9.4
    assert reviews[0].scale == 10.0
    assert "gan bien" in reviews[0].text


def test_expedia_and_hotels_com_url_and_parsers():
    q = SearchQuery(
        destination="Da Nang",
        check_in="2027-01-15",
        check_out="2027-01-17",
        sort_by="price_asc",
        filters=SearchFilter(min_stars=4.0, min_rating=8.0, min_price=500_000, max_price=2_000_000),
    )
    url = HotelsComProvider.build_search_url(q)
    assert url.startswith("https://vi.hotels.com/Hotel-Search?")
    assert "sort=PRICE_LOW_TO_HIGH" in url
    assert "star=40" in url and "star=50" in url

    raw_cards = [
        {
            "name": "Sala Danang Beach Hotel",
            "href": "https://vi.hotels.com/ho123456/sala-danang/?top_dp=1200000",
            "text": "Sala Danang Beach Hotel | 9,2/10 Tuyet voi (450 đánh giá) | 1.200.000 ₫",
        }
    ]
    items = HotelsComProvider.parse_cards(raw_cards, q)
    assert len(items) == 1
    assert items[0].provider == "hotels_com"
    assert items[0].hotel_id == "123456"
    assert items[0].price_per_night == 1200000.0
    assert items[0].total_price == 2400000.0
    assert items[0].rating == 9.2
    assert items[0].review_count == 450

    rooms = ExpediaProvider.parse_room_cards(
        [{"name": "Suite King", "text": "Suite King | Bữa sáng miễn phí | Hủy miễn phí | 1.500.000 ₫"}]
    )
    assert len(rooms) == 1
    assert rooms[0].price_per_night == 1500000.0
    assert rooms[0].breakfast_included is True
    assert rooms[0].refundable is True

    revs = ExpediaProvider.parse_review_cards([{"text": "10/10 Excellent | Great beachfront stay"}])
    assert len(revs) == 1
    assert revs[0].rating == 10.0


def test_tripadvisor_parsers():
    q = SearchQuery(destination="Da Nang", check_in="2027-01-15", check_out="2027-01-17")
    raw_items = [
        {
            "name": "Furama Resort Danang",
            "url": "https://www.tripadvisor.com.vn/Hotel_Review-g298085-d302750-Reviews-Furama.html",
            "cardText": "Furama Resort Danang | 4,5 trên 5 (3.210) | 4.500.000 ₫",
        }
    ]
    items = TripAdvisorProvider.parse_search_items(raw_items, q)
    assert len(items) == 1
    assert items[0].provider == "tripadvisor"
    assert items[0].hotel_id == "302750"
    assert items[0].rating == 4.5
    assert items[0].rating_scale == 5.0
    assert items[0].review_count == 3210
    assert items[0].price_per_night == 4500000.0

    revs = TripAdvisorProvider.parse_review_cards(
        [{"reviewer": "Minh", "title": "Tuyệt vời", "text": "Biển đẹp, đồ ăn ngon", "raw": "5 trên 5 | Biển đẹp"}]
    )
    assert len(revs) == 1
    assert revs[0].rating == 5.0
    assert revs[0].scale == 5.0
    assert revs[0].author == "Minh"


def test_agoda_browser_and_booking_detail_parsers():
    q = SearchQuery(destination="Da Nang", check_in="2027-01-15", check_out="2027-01-17")
    raw_agoda = [
        {
            "id": "33985059",
            "name": "Golden Lotus Grand",
            "price": "850.000 ₫",
            "orig": "1.100.000 ₫",
            "area": "My Khe",
            "score": "9,1 | 520 đánh giá",
            "url": "https://www.agoda.com/vi-vn/golden-lotus/hotel/da-nang-vn.html",
            "starAttr": "4 sao",
            "cardText": "",
        }
    ]
    items = AgodaBrowserProvider.parse_search_cards(raw_agoda, q)
    assert len(items) == 1
    assert items[0].provider == "agoda_browser"
    assert items[0].star_rating == 4.0
    assert items[0].price_per_night == 850000.0
    assert items[0].original_price == 1100000.0

    booking_rows = [
        {"room": "Deluxe Twin", "price": "VND 1.200.000", "conditions": "Bao gồm bữa sáng | Hủy miễn phí"},
        {"room": None, "price": "VND 1.000.000", "conditions": "Không hoàn tiền"},
    ]
    booking_rooms = BookingProvider.parse_room_rows(booking_rows, nights=2, currency="VND")
    assert len(booking_rooms) == 2
    assert booking_rooms[0].name == "Deluxe Twin"
    assert booking_rooms[0].price_per_night == 600000.0
    assert booking_rooms[0].breakfast_included is True
    assert booking_rooms[0].refundable is True
    assert booking_rooms[1].name == "Deluxe Twin"
    assert booking_rooms[1].refundable is False

    booking_revs = BookingProvider.parse_review_cards(
        [{"reviewer": "Lan", "score": "9,0", "title": "Good", "pos": "Clean", "neg": "Small lift", "date": "2026-12-01"}]
    )
    assert len(booking_revs) == 1
    assert booking_revs[0].rating == 9.0
    assert "+ Clean" in booking_revs[0].text
    assert "- Small lift" in booking_revs[0].text


def test_hotel_client_provider_registry_aliases_and_multi_provider_rooms(monkeypatch):
    with HotelClient(cloakbrowser_license_key="demo-key") as client:
        assert client.browser_config.license_key == "demo-key"
        assert set(client.http_providers()) == {"google_hotels", "agoda", "airbnb", "trip_com", "ivivu"}
        assert set(client.browser_providers()) == {
            "traveloka",
            "booking",
            "expedia",
            "hotels_com",
            "tripadvisor",
            "agoda_browser",
        }
        assert client.resolve_provider_name("hotels") == "hotels_com"
        assert client.resolve_provider_name("trip") == "trip_com"
        assert client.resolve_provider_name("google") == "google_hotels"
        assert client.resolve_provider_list("browser") == [
            "traveloka",
            "booking",
            "expedia",
            "hotels_com",
            "tripadvisor",
        ]
        assert "traveloka" in client.resolve_provider_list("all")

        monkeypatch.setattr(
            client.providers["traveloka"],
            "get_rooms",
            lambda *a, **kw: [
                RoomOffer(name="Std", price_per_night=500_000, breakfast_included=False, refundable=False),
                RoomOffer(name="Deluxe", price_per_night=900_000, breakfast_included=True, refundable=True),
            ],
        )
        filtered = client.get_rooms(
            "3000020006993",
            provider_name="traveloka",
            room_filter=RoomFilter(breakfast_only=True, refundable_only=True),
        )
        assert len(filtered) == 1
        assert filtered[0].name == "Deluxe"


def test_async_hotel_client_shared_browser_parallel_execution(monkeypatch):
    import hotel_api.async_client as async_mod

    launch_calls = {"count": 0}

    @asynccontextmanager
    async def fake_launch_async_browser(cfg):
        launch_calls["count"] += 1
        yield object()

    monkeypatch.setattr(async_mod, "launch_async_browser", fake_launch_async_browser)

    async def _run():
        async with AsyncHotelClient(cache_ttl=60.0) as client:
            async def fake_tvl(browser, q):
                return [HotelListing(provider="traveloka", hotel_id="t1", name="TVL Hotel", price_per_night=600_000)]

            async def fake_bk(browser, q):
                return [HotelListing(provider="booking", hotel_id="b1", name="BK Hotel", price_per_night=500_000)]

            monkeypatch.setattr(client._sync.providers["traveloka"], "search_in_browser", fake_tvl)
            monkeypatch.setattr(client._sync.providers["booking"], "search_in_browser", fake_bk)
            monkeypatch.setattr(
                client._sync.providers["agoda"],
                "search",
                lambda q: [HotelListing(provider="agoda", hotel_id="a1", name="Agoda Hotel", price_per_night=400_000)],
            )

            q = SearchQuery(destination="Da Nang", check_in="2027-01-15", check_out="2027-01-17", sort_by="price_asc")
            resp1 = await client.search_with_status(
                q,
                providers=["agoda", "traveloka", "booking"],
                shared_browser=True,
            )
            assert launch_calls["count"] == 1, "Multiple browser providers must share ONE browser session"
            assert [h.provider for h in resp1.results] == ["agoda", "booking", "traveloka"]
            assert all(s.ok for s in resp1.statuses)

            # Second call should be 100% cached and NOT launch the browser again
            resp2 = await client.search_with_status(
                q,
                providers=["agoda", "traveloka", "booking"],
                shared_browser=True,
            )
            assert launch_calls["count"] == 1
            assert all(s.cached for s in resp2.statuses)

    asyncio.run(_run())


def test_ivivu_parser_extracts_hotels_stars_scores_and_prices():
    fake_json = [
        {
            "hotelId": 561823,
            "hotelCode": "melia-vinpearl-da-nang-riverfront",
            "hotelName": "Khách sạn Melia Vinpearl Đà Nẵng Riverfront",
            "lat": 16.0709,
            "lon": 108.229,
            "rating": 50,
            "minPrice": "1.878.784 VND",
            "avatar": "//cdn1.ivivu.com/sample.webp",
            "address": "341 Trần Hưng Đạo, Đà Nẵng",
            "point": "9.8",
            "reviewCount": 342,
            "hotelLink": "/khach-san-da-nang/melia-vinpearl-da-nang-riverfront",
        }
    ]
    import json as _json

    html = f"<html><script>{_json.dumps(fake_json, ensure_ascii=False)}</script></html>"
    q = SearchQuery(destination="Da Nang", check_in="2027-01-15", check_out="2027-01-17")
    items = IvivuProvider.parse_search_html(html, q)
    assert len(items) == 1
    it = items[0]
    assert it.provider == "ivivu"
    assert it.hotel_id == "561823"
    assert it.star_rating == 5.0
    assert it.price_per_night == 1878784.0
    assert it.total_price == 3757568.0
    assert it.rating == 9.8
    assert it.review_count == 342
    assert it.booking_url == "https://www.ivivu.com/khach-san-da-nang/melia-vinpearl-da-nang-riverfront"


def test_merge_listings_deduplicates_across_otas_and_builds_offers():
    from hotel_api import hotel_name_similarity, merge_listings

    assert hotel_name_similarity("Khách sạn Moonlight Đà Nẵng", "Moonlight Hotel Da Nang") >= 0.85

    items = [
        HotelListing(
            provider="agoda",
            hotel_id="a1",
            name="Khách sạn Moonlight Đà Nẵng",
            price_per_night=350_000,
            total_price=700_000,
            currency="VND",
            rating=8.3,
            rating_scale=10.0,
            review_count=419,
            booking_url="https://agoda.com/moonlight",
        ),
        HotelListing(
            provider="booking",
            hotel_id="b1",
            name="Moonlight Hotel Da Nang",
            address="Hai Chau, Da Nang",
            star_rating=3.0,
            price_per_night=210_600,
            total_price=421_200,
            currency="VND",
            rating=8.2,
            rating_scale=10.0,
            review_count=59,
            booking_url="https://booking.com/moonlight",
        ),
        HotelListing(
            provider="traveloka",
            hotel_id="t1",
            name="Other Resort Danang",
            price_per_night=1_200_000,
            currency="VND",
            booking_url="https://traveloka.com/other",
        ),
    ]
    merged = merge_listings(items)
    assert len(merged) == 2
    moon = next(h for h in merged if "moonlight" in h.name.lower())
    assert moon.price_per_night == 210_600  # picks cheapest across OTAs
    assert moon.address == "Hai Chau, Da Nang"
    assert moon.star_rating == 3.0
    assert moon.rating == 8.3  # keeps rating from highest review_count
    assert [o.partner for o in moon.offers] == ["booking", "agoda"]


def test_hotel_client_from_env_and_lookup_hotel(monkeypatch):
    from hotel_api.models import HotelDetail, ReviewItem, ReviewSummary

    monkeypatch.setenv("HOTEL_API_CACHE_TTL", "120")
    monkeypatch.setenv("CLOAKBROWSER_LICENSE_KEY", "env-license-123")
    monkeypatch.setenv("HOTEL_API_MAX_TABS", "6")

    client = HotelClient.from_env()
    assert client.browser_config.license_key == "env-license-123"
    assert client.browser_config.max_concurrent_tabs == 6

    monkeypatch.setattr(
        client,
        "find_contact",
        lambda name, destination="", locale="vi-vn", use_cache=True: HotelDetail(
            provider="google_hotels",
            hotel_id="g1",
            name="Melia Vinpearl Danang",
            phone="02363642888",
            website="https://melia.com",
            reviews=ReviewSummary(
                score=4.9,
                scale=5.0,
                count=1000,
                items=[ReviewItem(source="Google", author="A", rating=5.0, scale=5.0, text="Great stay")],
            ),
        ),
    )
    monkeypatch.setattr(
        client.providers["agoda"],
        "search",
        lambda q: [
            HotelListing(
                provider="agoda",
                hotel_id="561823",
                name="Khách sạn Melia Vinpearl Đà Nẵng",
                price_per_night=2_000_000,
                currency="VND",
                booking_url="https://agoda.com/melia",
            )
        ],
    )
    monkeypatch.setattr(
        client.providers["agoda"],
        "get_detail",
        lambda *a, **kw: HotelDetail(
            provider="agoda",
            hotel_id="561823",
            name="Melia Vinpearl",
            rooms=[RoomOffer(name="Suite", price_per_night=2_000_000, available_rooms=5, is_available=True)],
        ),
    )

    detail = client.lookup_hotel(
        "Melia Vinpearl Danang",
        destination="Da Nang",
        providers=["google_hotels", "agoda"],
    )
    assert detail.phone == "02363642888"
    assert detail.website == "https://melia.com"
    assert len(detail.rooms) == 1
    assert detail.rooms[0].available_rooms == 5
    assert detail.reviews is not None and len(detail.reviews.items) == 1
    assert any(o.partner == "Agoda" and o.price == 2_000_000 and o.is_direct for o in detail.booking_offers)
    partners = {o.partner for o in detail.booking_offers}
    assert {"Agoda", "Booking.com", "Traveloka", "Expedia", "Hotels.com", "Trip.com", "TripAdvisor", "Google Hotels", "Airbnb", "iVIVU"} <= partners
    client.close()


def test_per_source_snapshots_quality_score_and_min_sources_filter():
    from hotel_api import compute_quality_score, merge_listings, sort_listings

    q = SearchQuery(
        destination="Da Nang",
        check_in="2027-01-15",
        check_out="2027-01-17",
        adults=20,
        children=4,
        rooms=5,
        sort_by="quality_desc",
        filters=SearchFilter(min_sources=2),
    )
    assert q.adults == 20 and q.rooms == 5

    raw = [
        HotelListing(
            provider="agoda",
            hotel_id="a1",
            name="Melia Vinpearl Riverfront",
            price_per_night=2_500_000,
            currency="VND",
            rating=9.1,
            rating_scale=10.0,
            review_count=3200,
            booking_url="https://agoda.com/melia",
        ),
        HotelListing(
            provider="ivivu",
            hotel_id="i1",
            name="Khách sạn Melia Vinpearl Riverfront",
            price_per_night=1_878_000,
            currency="VND",
            rating=9.8,
            rating_scale=10.0,
            review_count=342,
            booking_url="https://ivivu.com/melia",
        ),
        HotelListing(
            provider="booking",
            hotel_id="b2",
            name="Single Source Inn",
            price_per_night=400_000,
            currency="VND",
            rating=7.0,
            rating_scale=10.0,
            review_count=15,
            booking_url="https://booking.com/single",
        ),
    ]
    merged = merge_listings(raw)
    ranked = sort_listings(merged, "quality_desc")
    top = ranked[0]
    assert "melia" in top.name.lower()
    assert set(top.sources.keys()) == {"agoda", "ivivu"}
    assert top.sources["agoda"].rating == 9.1 and top.sources["agoda"].price_per_night == 2_500_000
    assert top.sources["ivivu"].rating == 9.8 and top.sources["ivivu"].price_per_night == 1_878_000
    assert top.quality_score is not None and top.quality_score > compute_quality_score(ranked[1])


def test_currency_aware_sorting_filtering_merging_and_custom_cache():
    from hotel_api import CacheBackend, convert_amount, filter_listings, merge_listings, sort_listings

    assert convert_amount(100.0, "USD", "VND") == 2_540_000.0
    assert convert_amount(254_000.0, "VND", "USD") == 10.0

    # 122 USD (~3.1M VND) must sort AFTER 210,600 VND and 1,500,000 VND!
    items = [
        HotelListing(provider="expedia", hotel_id="e1", name="Hotel A", price_per_night=122.0, currency="USD", booking_url="https://expedia.com/a"),
        HotelListing(provider="booking", hotel_id="b1", name="Hotel B", price_per_night=210_600.0, currency="VND", booking_url="https://booking.com/b"),
        HotelListing(provider="agoda", hotel_id="a1", name="Hotel C", price_per_night=1_500_000.0, currency="VND", booking_url="https://agoda.com/c"),
    ]
    asc = sort_listings(items, "price_asc", target_currency="VND")
    assert [h.provider for h in asc] == ["booking", "agoda", "expedia"]

    # Filter max_price=2_000_000 VND must exclude 122 USD (~3.1M VND)
    filtered = filter_listings(items, SearchFilter(max_price=2_000_000), target_currency="VND")
    assert [h.provider for h in filtered] == ["booking", "agoda"]

    # Merging same hotel with 122 USD (~3.1M VND) vs 1,800,000 VND picks 1,800,000 VND as cheapest!
    dup = [
        HotelListing(provider="expedia", hotel_id="e2", name="Moonlight Hotel", price_per_night=122.0, currency="USD", booking_url="https://expedia.com/m"),
        HotelListing(provider="agoda", hotel_id="a2", name="Moonlight Hotel", price_per_night=1_800_000.0, currency="VND", booking_url="https://agoda.com/m"),
    ]
    merged = merge_listings(dup, target_currency="VND")
    assert len(merged) == 1
    assert merged[0].price_per_night == 1_800_000.0
    assert merged[0].currency == "VND"
    assert [o.partner for o in merged[0].offers] == ["agoda", "expedia"]

    # Custom CacheBackend works seamlessly in HotelClient
    class DictCache:
        def __init__(self):
            self.d = {}
        def get(self, k):
            return self.d.get(k)
        def set(self, k, v, ttl=None):
            self.d[k] = v
        def clear(self):
            self.d.clear()

    dc = DictCache()
    assert isinstance(dc, CacheBackend)
    with HotelClient(cache=dc) as c:
        c.cache.set("ping", "pong")
        assert dc.get("ping") == "pong"


def test_stay_schedule_and_checkin_checkout_time_extraction():
    from hotel_api import build_stay_schedule, extract_checkin_checkout_times, parse_time_hhmm

    assert parse_time_hhmm("2:00 PM") == "14:00"
    assert parse_time_hhmm("12:00 PM") == "12:00"
    assert parse_time_hhmm("14h30") == "14:30"

    html_vi = "<div>Giờ nhận phòng: 15:00</div><div>Giờ trả phòng: 11:30</div>"
    ci_t, co_t = extract_checkin_checkout_times(html_vi)
    assert ci_t == "15:00"
    assert co_t == "11:30"

    html_en = "<span>Check-in time: 2:00 PM</span><span>Check-out time: 12:00 PM</span>"
    ci_e, co_e = extract_checkin_checkout_times(html_en)
    assert ci_e == "14:00"
    assert co_e == "12:00"

    sched = build_stay_schedule("2027-01-15", "2027-01-17", check_in_time=ci_t, check_out_time=co_t)
    assert sched.nights == 2
    assert sched.check_in_datetime == "2027-01-15T15:00:00"
    assert sched.check_out_datetime == "2027-01-17T11:30:00"
    assert sched.total_stay_hours == 44.5
    assert sched.is_default_time is False

    q = SearchQuery(destination="Da Nang", check_in="2027-01-15", check_out="2027-01-17")
    default_sched = q.stay_schedule()
    assert default_sched.check_in_time == "14:00"
    assert default_sched.check_out_time == "12:00"
    assert default_sched.total_stay_hours == 46.0
    assert default_sched.is_default_time is True
