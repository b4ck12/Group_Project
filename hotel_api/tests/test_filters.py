"""Unit tests for SearchFilter, RoomFilter, sorting, and normalized rating comparison."""
from hotel_api.filters import filter_listings, filter_rooms, sort_listings
from hotel_api.models import HotelListing, RoomFilter, RoomOffer, SearchFilter, SearchQuery


def _sample_listings() -> list[HotelListing]:
    return [
        HotelListing(
            provider="agoda",
            hotel_id="1",
            name="Budget Hostel My Khe",
            address="My Khe Beach, Da Nang",
            star_rating=2.0,
            price_per_night=250_000.0,
            total_price=500_000.0,
            is_available=True,
            available_rooms=5,
            rating=7.2,
            rating_scale=10.0,
            review_count=40,
        ),
        HotelListing(
            provider="agoda",
            hotel_id="2",
            name="Golden Lotus Grand Da Nang",
            address="An Thuong, My Khe, Da Nang",
            star_rating=4.0,
            price_per_night=1_600_000.0,
            total_price=3_200_000.0,
            is_available=True,
            available_rooms=1,
            rating=9.3,
            rating_scale=10.0,
            review_count=8262,
        ),
        HotelListing(
            provider="airbnb",
            hotel_id="3",
            name="Luxury Ocean Villa",
            address="Son Tra, Da Nang",
            star_rating=None,
            price_per_night=3_500_000.0,
            total_price=7_000_000.0,
            is_available=True,
            available_rooms=None,
            rating=4.9,
            rating_scale=5.0,  # 9.8 / 10 normalized
            review_count=120,
        ),
        HotelListing(
            provider="trip_com",
            hotel_id="4",
            name="Sold Out Hotel",
            address="Hai Chau, Da Nang",
            star_rating=3.0,
            price_per_night=900_000.0,
            total_price=1_800_000.0,
            is_available=False,
            available_rooms=0,
            rating=8.5,
            rating_scale=10.0,
            review_count=300,
        ),
    ]


def test_filter_by_price_range_and_availability():
    items = _sample_listings()
    f = SearchFilter(min_price=500_000, max_price=2_000_000, available_only=True)
    res = filter_listings(items, f)
    assert [x.hotel_id for x in res] == ["2"]


def test_filter_by_normalized_rating_and_min_reviews():
    items = _sample_listings()
    # min_rating=9.0 on 10-point scale should keep Agoda 9.3/10 AND Airbnb 4.9/5 (9.8/10)
    f = SearchFilter(min_rating=9.0, min_reviews=100)
    res = filter_listings(items, f)
    assert {x.hotel_id for x in res} == {"2", "3"}


def test_filter_by_stars_and_keywords():
    items = _sample_listings()
    f = SearchFilter(keyword="My Khe", exclude_keywords=["Hostel"], min_stars=4.0)
    res = filter_listings(items, f)
    assert [x.hotel_id for x in res] == ["2"]


def test_filter_by_min_available_rooms():
    items = _sample_listings()
    f = SearchFilter(min_available_rooms=3)
    res = filter_listings(items, f)
    assert [x.hotel_id for x in res] == ["1"]


def test_sort_listings_price_and_rating():
    items = _sample_listings()
    by_price = sort_listings(items, "price_asc")
    assert [x.hotel_id for x in by_price] == ["1", "4", "2", "3"]

    by_rating = sort_listings(items, "rating_desc")
    assert [x.hotel_id for x in by_rating] == ["3", "2", "4", "1"]

    by_reviews = sort_listings(items, "reviews_desc")
    assert [x.hotel_id for x in by_reviews] == ["2", "4", "3", "1"]


def test_room_filter_breakfast_refundable_and_price():
    rooms = [
        RoomOffer(name="Standard", available_rooms=3, is_available=True, price_per_night=50.0, breakfast_included=False, refundable=False),
        RoomOffer(name="Deluxe", available_rooms=2, is_available=True, price_per_night=80.0, breakfast_included=True, refundable=True),
        RoomOffer(name="Suite", available_rooms=1, is_available=True, price_per_night=150.0, breakfast_included=True, refundable=True),
    ]
    rf = RoomFilter(breakfast_only=True, refundable_only=True, max_price=100.0)
    res = filter_rooms(rooms, rf)
    assert len(res) == 1
    assert res[0].name == "Deluxe"


def test_search_query_supports_page_and_filter():
    q = SearchQuery(
        destination="Da Nang",
        check_in="2027-01-15",
        check_out="2027-01-17",
        page=2,
        limit=120,
        max_pages=4,
        sort_by="price_asc",
        filters=SearchFilter(min_rating=8.0, available_only=True),
    )
    assert q.page == 2
    assert q.limit == 120
    assert q.max_pages == 4
    assert q.sort_by == "price_asc"
    assert q.filters is not None
    assert q.filters.min_rating == 8.0


def test_custom_filter_and_geo_radius_filter():
    items = [
        HotelListing(
            provider="agoda",
            hotel_id="10",
            name="Near Beach Hotel",
            latitude=16.0544,
            longitude=108.2470,
            price_per_night=800_000.0,
        ),
        HotelListing(
            provider="agoda",
            hotel_id="11",
            name="Far Mountain Resort",
            latitude=15.9970,
            longitude=107.9880,  # ~28 km away
            price_per_night=900_000.0,
        ),
    ]
    # Geo-radius filter: within 5 km of My Khe Beach (16.0544, 108.2470)
    f_geo = SearchFilter(center_lat=16.0544, center_lon=108.2470, max_distance_km=5.0)
    assert [x.hotel_id for x in filter_listings(items, f_geo)] == ["10"]

    # Custom callable filter
    f_custom = SearchFilter(custom_filter=lambda h: "resort" in h.name.lower())
    assert [x.hotel_id for x in filter_listings(items, f_custom)] == ["11"]


def test_custom_room_filter():
    rooms = [
        RoomOffer(name="Twin Room", available_rooms=4, price_per_night=60.0),
        RoomOffer(name="King Ocean Suite", available_rooms=1, price_per_night=120.0),
    ]
    rf = RoomFilter(custom_filter=lambda rm: "ocean" in (rm.name or "").lower())
    res = filter_rooms(rooms, rf)
    assert [r.name for r in res] == ["King Ocean Suite"]


def test_search_query_supports_limit_none_for_fetch_all():
    q = SearchQuery(
        destination="Da Nang",
        check_in="2027-01-15",
        check_out="2027-01-17",
        limit=None,
        max_pages=10,
    )
    assert q.limit is None
    assert q.max_pages == 10


def test_search_query_fetch_all_and_uncapped_limit():
    q_all = SearchQuery(
        destination="Da Nang",
        check_in="2027-01-15",
        check_out="2027-01-17",
        fetch_all=True,
    )
    assert q_all.limit is None
    assert q_all.max_pages is None

    q_big = SearchQuery(
        destination="Da Nang",
        check_in="2027-01-15",
        check_out="2027-01-17",
        limit=5000,
        max_pages=100,
    )
    assert q_big.limit == 5000
    assert q_big.max_pages == 100


def test_search_filter_property_types_and_facilities():
    f = SearchFilter(
        property_types=["hotel", "resort"],
        facilities=["BREAKFAST", "FREE_CANCEL", "POOL"],
        min_stars=4.0,
        min_rating=8.0,
        min_price=500_000,
        max_price=2_000_000,
    )
    assert f.property_types == ["hotel", "resort"]
    assert f.facilities == ["BREAKFAST", "FREE_CANCEL", "POOL"]

    items = [
        HotelListing(provider="agoda", hotel_id="1", name="Ocean Resort & Spa", star_rating=4.0, rating=8.5, rating_scale=10.0, price_per_night=1_200_000),
        HotelListing(provider="agoda", hotel_id="2", name="City Hostel", star_rating=2.0, rating=8.5, rating_scale=10.0, price_per_night=300_000),
    ]
    res = filter_listings(items, f)
    assert [x.hotel_id for x in res] == ["1"]


def test_parallel_search_in_hotel_client(monkeypatch):
    from hotel_api import HotelClient

    client = HotelClient()
    monkeypatch.setattr(
        client.providers["agoda"],
        "search",
        lambda q: [HotelListing(provider="agoda", hotel_id="a1", name="Agoda Hotel", price_per_night=500_000)],
    )
    monkeypatch.setattr(
        client.providers["airbnb"],
        "search",
        lambda q: [HotelListing(provider="airbnb", hotel_id="b1", name="Airbnb Stay", price_per_night=400_000)],
    )
    q = SearchQuery(destination="Da Nang", check_in="2027-01-15", check_out="2027-01-17", sort_by="price_asc")
    res = client.search(q, providers=["agoda", "airbnb"], parallel=True)
    assert [x.hotel_id for x in res] == ["b1", "a1"]
