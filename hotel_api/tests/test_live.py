"""Live integration tests against real hotel platforms (no Playwright, no personal accounts)."""
import pytest

from hotel_api import HotelClient, SearchQuery


@pytest.mark.live
def test_agoda_live_search(future_dates):
    check_in, check_out = future_dates
    client = HotelClient()
    results = client.search(
        SearchQuery(destination="Da Nang", check_in=check_in, check_out=check_out, adults=2, limit=5),
        providers=["agoda"],
    )
    assert len(results) >= 3, "Expected at least 3 live Agoda results for Da Nang"
    first = results[0]
    assert first.provider == "agoda"
    assert first.name
    assert first.booking_url.startswith("https://")
    assert any(r.price_per_night and r.price_per_night > 0 for r in results), "Expected live prices from Agoda"
    assert any(r.is_available is True for r in results), "Expected availability info from Agoda"
    assert any(r.review_count and r.review_count > 0 for r in results), "Expected review counts from Agoda"


@pytest.mark.live
def test_airbnb_live_search(future_dates):
    check_in, check_out = future_dates
    client = HotelClient()
    results = client.search(
        SearchQuery(destination="Da Nang", check_in=check_in, check_out=check_out, adults=2, limit=5),
        providers=["airbnb"],
    )
    assert len(results) >= 3, "Expected at least 3 live Airbnb results for Da Nang"
    first = results[0]
    assert first.provider == "airbnb"
    assert first.name
    assert "airbnb.com" in first.booking_url
    assert any(r.price_per_night and r.price_per_night > 0 for r in results), "Expected live prices from Airbnb"
    assert any(r.rating is not None for r in results), "Expected ratings from Airbnb"


@pytest.mark.live
def test_google_hotels_live_search_and_detail_with_phone_and_ota_links(future_dates):
    check_in, check_out = future_dates
    client = HotelClient()
    results = client.search(
        SearchQuery(destination="Da Nang", check_in=check_in, check_out=check_out, adults=2, limit=5),
        providers=["google_hotels"],
    )
    assert len(results) >= 3, "Expected at least 3 live Google Hotels results for Da Nang"

    # Fetch detail for first few until we verify phone + OTA booking links + reviews
    details = []
    for item in results[:3]:
        d = client.get_detail("google_hotels", item.hotel_id, check_in=check_in, check_out=check_out, adults=2)
        details.append(d)
    assert any(d.phone for d in details), "Expected at least one hotel with a real contact phone number"
    assert any(len(d.booking_offers) >= 1 for d in details), "Expected direct OTA booking links (Booking/Agoda/Traveloka/...)"
    assert any(d.name for d in details)
    # Verify real hotel names (not generic placeholders) in search results
    assert any(not r.name.startswith("Hotel (") for r in results), "Expected real hotel names from Google Hotels search"
    # Verify real guest review texts from Google Maps / Tripadvisor
    all_reviews = [rv for d in details if d.reviews for rv in d.reviews.items if rv.text]
    assert len(all_reviews) >= 1, "Expected real guest review text (author, date, rating, comment) from Google Maps"


@pytest.mark.live
def test_agoda_live_reviews(future_dates):
    check_in, check_out = future_dates
    client = HotelClient()
    results = client.search(
        SearchQuery(destination="Da Nang", check_in=check_in, check_out=check_out, adults=2, limit=3),
        providers=["agoda"],
    )
    assert results
    reviews = client.get_reviews("agoda", results[0].hotel_id, limit=5)
    assert len(reviews) >= 1, "Expected at least 1 real verified guest review from Agoda"
    assert any(rv.author and (rv.text or rv.title) for rv in reviews)


@pytest.mark.live
def test_agoda_live_rooms_and_detail(future_dates):
    check_in, check_out = future_dates
    client = HotelClient()
    results = client.search(
        SearchQuery(destination="Da Nang", check_in=check_in, check_out=check_out, adults=2, limit=3),
        providers=["agoda"],
    )
    assert results
    hotel = results[0]
    detail = client.get_detail(
        "agoda",
        hotel.hotel_id,
        check_in=check_in,
        check_out=check_out,
        adults=2,
        rooms=1,
    )
    assert detail.name
    assert len(detail.rooms) >= 1, "Expected Agoda room types list for available hotel"
    assert any(rm.price_per_night and rm.price_per_night > 0 for rm in detail.rooms)
    assert any(rm.is_available is True for rm in detail.rooms)
    assert detail.booking_url.startswith("https://www.agoda.com/")


@pytest.mark.live
def test_trip_com_live_search(future_dates):
    check_in, check_out = future_dates
    client = HotelClient()
    results = client.search(
        SearchQuery(destination="Da Nang", check_in=check_in, check_out=check_out, adults=2, limit=5),
        providers=["trip_com"],
    )
    assert len(results) >= 3, "Expected at least 3 live Trip.com results for Da Nang"
    assert any(r.price_per_night and r.price_per_night > 0 for r in results)
    assert any(r.is_available is True for r in results)
    assert all(r.rating_scale == 10.0 for r in results)


@pytest.mark.live
def test_unified_multi_provider_search(future_dates):
    check_in, check_out = future_dates
    client = HotelClient()
    results = client.search(
        SearchQuery(destination="Da Nang", check_in=check_in, check_out=check_out, adults=2, limit=5),
        providers=["agoda", "airbnb", "google_hotels", "trip_com"],
    )
    providers_seen = {r.provider for r in results}
    assert "agoda" in providers_seen
    assert "airbnb" in providers_seen
    assert "google_hotels" in providers_seen
    assert "trip_com" in providers_seen
    assert len(results) >= 12


@pytest.mark.live
def test_agoda_live_pagination_and_filters(future_dates):
    from hotel_api import SearchFilter

    check_in, check_out = future_dates
    client = HotelClient()
    q_p1 = SearchQuery(destination="Da Nang", check_in=check_in, check_out=check_out, page=1, limit=10)
    q_p2 = SearchQuery(destination="Da Nang", check_in=check_in, check_out=check_out, page=2, limit=10)
    r1 = client.search(q_p1, providers=["agoda"])
    r2 = client.search(q_p2, providers=["agoda"])
    assert len(r1) >= 5
    assert len(r2) >= 5
    assert {x.hotel_id for x in r1} != {x.hotel_id for x in r2}, "Page 2 should return different hotels"

    q_filtered = SearchQuery(
        destination="Da Nang",
        check_in=check_in,
        check_out=check_out,
        limit=30,
        sort_by="price_asc",
        filters=SearchFilter(min_rating=8.0, min_reviews=50, available_only=True),
    )
    rf = client.search(q_filtered, providers=["agoda"])
    assert len(rf) >= 1
    assert all((x.rating or 0) >= 8.0 for x in rf)
    assert all((x.review_count or 0) >= 50 for x in rf)
    assert all(x.is_available is True for x in rf)
    prices = [x.price_per_night for x in rf if x.price_per_night is not None]
    assert prices == sorted(prices)


@pytest.mark.live
def test_agoda_live_full_count_auto_pagination(future_dates):
    from hotel_api import SearchFilter

    check_in, check_out = future_dates
    client = HotelClient()
    q = SearchQuery(
        destination="Da Nang",
        check_in=check_in,
        check_out=check_out,
        limit=75,
        max_pages=3,
        filters=SearchFilter(custom_filter=lambda h: (h.price_per_night or 0) > 0),
    )
    results = client.search(q, providers=["agoda"])
    assert len(results) == 75, f"Expected exact requested count 75 via auto-pagination, got {len(results)}"
    assert len({h.hotel_id for h in results}) == 75, "Expected 75 unique hotels without duplicates"


@pytest.mark.live
def test_booking_live_search(future_dates):
    check_in, check_out = future_dates
    client = HotelClient()
    results = client.search(
        SearchQuery(destination="Da Nang", check_in=check_in, check_out=check_out, adults=2, limit=5),
        providers=["booking"],
        strict=True,
    )
    assert len(results) >= 3, "Expected live Booking.com results via headless Playwright"
    first = results[0]
    assert first.provider == "booking"
    assert first.name
    assert "booking.com/hotel/" in first.booking_url
    assert any(r.price_per_night and r.price_per_night > 0 for r in results)
    assert any(r.rating is not None for r in results)


@pytest.mark.live
def test_google_hotels_and_airbnb_multi_page_expansion(future_dates):
    check_in, check_out = future_dates
    client = HotelClient()

    gh = client.search(
        SearchQuery(destination="Da Nang", check_in=check_in, check_out=check_out, limit=40, max_pages=6),
        providers=["google_hotels"],
    )
    assert len(gh) == 40, f"Expected 40 Google Hotels via query expansion, got {len(gh)}"
    assert len({x.hotel_id for x in gh}) == 40

    ab = client.search(
        SearchQuery(destination="Da Nang", check_in=check_in, check_out=check_out, limit=30, max_pages=3),
        providers=["airbnb"],
    )
    assert len(ab) == 30, f"Expected 30 Airbnb listings via cursor pagination, got {len(ab)}"
    assert len({x.hotel_id for x in ab}) == 30
