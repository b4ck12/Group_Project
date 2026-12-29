"""Unit tests for unified Pydantic models and no-Playwright guarantee."""
import ast
from pathlib import Path
import pytest
from pydantic import ValidationError

from hotel_api.models import (
    BookingOffer,
    HotelDetail,
    HotelListing,
    ReviewSummary,
    RoomOffer,
    SearchQuery,
)


def test_search_query_computes_nights_and_validates_dates():
    q = SearchQuery(
        destination="Da Nang",
        check_in="2027-01-15",
        check_out="2027-01-18",
        adults=2,
        rooms=1,
    )
    assert q.nights == 3
    assert q.currency == "VND"
    assert q.locale == "vi-vn"


def test_search_query_rejects_invalid_date_range():
    with pytest.raises(ValidationError):
        SearchQuery(
            destination="Da Nang",
            check_in="2027-01-18",
            check_out="2027-01-15",
        )


def test_hotel_listing_schema_complete():
    listing = HotelListing(
        provider="agoda",
        hotel_id="43387",
        name="Bamboo Green Riverside Hotel",
        address="158 Bach Dang, Da Nang",
        price_per_night=380000.0,
        total_price=760000.0,
        currency="VND",
        is_available=True,
        available_rooms=2,
        booking_url="https://www.agoda.com/bamboo-green-riverside-hotel/hotel/da-nang-vn.html",
        phone="02363822996",
        rating=6.8,
        review_count=404,
    )
    assert listing.provider == "agoda"
    assert listing.is_available is True
    assert listing.available_rooms == 2
    assert listing.phone == "02363822996"
    assert listing.rating == 6.8


def test_hotel_detail_contains_rooms_offers_and_reviews():
    detail = HotelDetail(
        provider="google_hotels",
        hotel_id="ChoI5YLtvoXGzcuLARoNL2cvMTFnZmhkazVxaxAB",
        name="Hanami Hotel Danang",
        phone="0905432992",
        website="https://hanamihotel.com/",
        booking_offers=[
            BookingOffer(
                partner="Booking.com",
                price=590472.0,
                currency="VND",
                url="https://www.booking.com/searchresults.vi.html?highlighted_hotels=3052669",
            )
        ],
        rooms=[
            RoomOffer(
                name="Deluxe Double",
                available_rooms=3,
                price_per_night=590472.0,
                currency="VND",
            )
        ],
        reviews=ReviewSummary(score=4.6, scale=5.0, count=2472, highlights=["Phòng sạch đẹp"]),
    )
    assert detail.phone == "0905432992"
    assert len(detail.booking_offers) == 1
    assert detail.rooms[0].available_rooms == 3
    assert detail.reviews.count == 2472


def test_core_library_never_imports_playwright_at_toplevel():
    """No module imports playwright/cloakbrowser at top-level; only browser.py lazy-imports them inside functions."""
    pkg_dir = Path(__file__).resolve().parent.parent / "hotel_api"
    py_files = list(pkg_dir.rglob("*.py"))
    assert py_files, "hotel_api package must contain Python files"
    for f in py_files:
        tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    low = alias.name.lower()
                    assert "playwright" not in low and "cloakbrowser" not in low, f"Top-level browser import in {f}"
            elif isinstance(node, ast.ImportFrom):
                mod = (node.module or "").lower()
                assert "playwright" not in mod and "cloakbrowser" not in mod, f"Top-level browser import in {f}"
        if f.name == "browser.py":
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    low = alias.name.lower()
                    assert "playwright" not in low and "cloakbrowser" not in low, f"Forbidden browser import in {f}"
            elif isinstance(node, ast.ImportFrom):
                mod = (node.module or "").lower()
                assert "playwright" not in mod and "cloakbrowser" not in mod, f"Forbidden browser import in {f}"
