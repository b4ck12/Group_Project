"""Unified Pydantic v2 data models for hotel search, details, rooms, booking links, and reviews."""
from __future__ import annotations

import datetime as dt
from typing import Any, Callable, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from hotel_api.schedule import StaySchedule, build_stay_schedule

SortOption = Literal[
    "default",
    "price_asc",
    "price_desc",
    "rating_desc",
    "reviews_desc",
    "stars_desc",
    "quality_desc",
]


class SearchFilter(BaseModel):
    """Comprehensive filter criteria for hotel search results."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    min_price: Optional[float] = Field(default=None, ge=0, description="Minimum price per night")
    max_price: Optional[float] = Field(default=None, ge=0, description="Maximum price per night")
    min_total_price: Optional[float] = Field(default=None, ge=0)
    max_total_price: Optional[float] = Field(default=None, ge=0)
    min_stars: Optional[float] = Field(default=None, ge=0, le=5)
    max_stars: Optional[float] = Field(default=None, ge=0, le=5)
    min_rating: Optional[float] = Field(
        default=None,
        ge=0,
        le=10,
        description="Minimum review score normalized to 10-point scale (e.g. 8.0 = >=8/10 or >=4/5)",
    )
    min_reviews: Optional[int] = Field(default=None, ge=0, description="Minimum number of guest reviews")
    available_only: bool = Field(default=False, description="Only include hotels confirmed available")
    min_available_rooms: Optional[int] = Field(default=None, ge=1)
    keyword: Optional[str] = Field(default=None, description="Substring match on hotel name or address")
    exclude_keywords: list[str] = Field(default_factory=list, description="Exclude hotels matching these words")
    property_types: list[str] = Field(
        default_factory=list,
        description="Property types (e.g. hotel, resort, villa, apartment, homestay, guesthouse, hostel)",
    )
    facilities: list[str] = Field(
        default_factory=list,
        description="Desired facilities (e.g. BREAKFAST, FREE_CANCEL, POOL, PARKING, SPA, WIFI, AIRPORT_TRANSFER)",
    )
    center_lat: Optional[float] = Field(default=None, ge=-90, le=90, description="Reference latitude for radius filter")
    center_lon: Optional[float] = Field(default=None, ge=-180, le=180, description="Reference longitude for radius filter")
    max_distance_km: Optional[float] = Field(default=None, gt=0, description="Maximum distance in km from (center_lat, center_lon)")
    min_sources: Optional[int] = Field(
        default=None,
        ge=1,
        description="Minimum number of distinct OTA sources corroborating the hotel (useful with deduplicate=True)",
    )
    custom_filter: Optional[Callable[[Any], bool]] = Field(
        default=None,
        exclude=True,
        description="Custom Python predicate receiving a HotelListing and returning True to keep",
    )


class RoomFilter(BaseModel):
    """Filter criteria for individual room offers."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    available_only: bool = False
    breakfast_only: bool = False
    refundable_only: bool = False
    max_price: Optional[float] = Field(default=None, ge=0)
    keyword: Optional[str] = None
    custom_filter: Optional[Callable[[Any], bool]] = Field(default=None, exclude=True)


class SearchQuery(BaseModel):
    """Normalized search request accepted by all providers."""

    destination: str = Field(..., min_length=1, description="City or area name (e.g. 'Da Nang', 'Hanoi')")
    check_in: str = Field(..., description="Check-in date in YYYY-MM-DD format")
    check_out: str = Field(..., description="Check-out date in YYYY-MM-DD format")
    adults: int = Field(default=2, ge=1, le=100, description="Number of adult guests (supports groups e.g. 4, 5, 20+)")
    children: int = Field(default=0, ge=0, le=50)
    rooms: int = Field(default=1, ge=1, le=30)
    currency: str = Field(default="VND")
    locale: str = Field(default="vi-vn")
    page: int = Field(default=1, ge=1)
    limit: Optional[int] = Field(
        default=20,
        ge=1,
        description="Target max results per provider (None = fetch all available; no hard cap)",
    )
    max_pages: Optional[int] = Field(
        default=None,
        ge=1,
        description="Optional max pages/batches per provider (None = fetch until exhausted)",
    )
    fetch_all: bool = Field(
        default=False,
        description="Shortcut for limit=None, max_pages=None (fetch all available results)",
    )
    sort_by: SortOption = Field(default="default")
    filters: Optional[SearchFilter] = None

    @model_validator(mode="after")
    def _validate_dates(self) -> "SearchQuery":
        ci = dt.date.fromisoformat(self.check_in)
        co = dt.date.fromisoformat(self.check_out)
        if co <= ci:
            raise ValueError("check_out must be strictly after check_in")
        if self.fetch_all:
            self.limit = None
            self.max_pages = None
        return self

    @computed_field
    @property
    def nights(self) -> int:
        ci = dt.date.fromisoformat(self.check_in)
        co = dt.date.fromisoformat(self.check_out)
        return (co - ci).days

    def stay_schedule(
        self,
        *,
        check_in_time: Optional[str] = None,
        check_out_time: Optional[str] = None,
    ) -> StaySchedule:
        """Compute full check-in/check-out schedule (ISO datetimes, nights, total hours, countdown)."""
        return build_stay_schedule(
            self.check_in,
            self.check_out,
            check_in_time=check_in_time,
            check_out_time=check_out_time,
        )


class RoomOffer(BaseModel):
    """Individual room type & availability/pricing info."""

    name: Optional[str] = None
    available_rooms: Optional[int] = None
    is_available: Optional[bool] = None
    price_per_night: Optional[float] = None
    total_price: Optional[float] = None
    currency: str = "VND"
    refundable: Optional[bool] = None
    breakfast_included: Optional[bool] = None


class BookingOffer(BaseModel):
    """Booking link and optional price from a specific OTA partner or official site."""

    partner: str
    url: str
    price: Optional[float] = None
    currency: str = "VND"
    is_direct: bool = Field(
        default=True,
        description="True for verified property-level URL; False for pre-filled search deep-link on that OTA",
    )


class SourceSnapshot(BaseModel):
    """Per-OTA snapshot attached to a hotel listing for side-by-side comparison across providers."""

    provider: str
    hotel_id: str
    name: str
    price_per_night: Optional[float] = None
    total_price: Optional[float] = None
    currency: str = "VND"
    rating: Optional[float] = None
    rating_scale: Optional[float] = None
    review_count: Optional[int] = None
    star_rating: Optional[float] = None
    is_available: Optional[bool] = None
    available_rooms: Optional[int] = None
    booking_url: str = ""


class ReviewItem(BaseModel):
    """Single guest review from Google Maps, Agoda, Tripadvisor, Airbnb, etc."""

    source: Optional[str] = None
    author: Optional[str] = None
    author_url: Optional[str] = None
    rating: Optional[float] = None
    scale: Optional[float] = None
    date: Optional[str] = None
    title: Optional[str] = None
    room_type: Optional[str] = None
    text: str


class ReviewSummary(BaseModel):
    """Aggregated review score, count, highlights, and sample reviews."""

    score: Optional[float] = None
    scale: float = 5.0
    count: Optional[int] = None
    highlights: list[str] = Field(default_factory=list)
    items: list[ReviewItem] = Field(default_factory=list)


class HotelListing(BaseModel):
    """Unified search result item returned by every provider."""

    provider: str
    hotel_id: str
    name: str
    address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    star_rating: Optional[float] = None
    price_per_night: Optional[float] = None
    total_price: Optional[float] = None
    original_price: Optional[float] = None
    currency: str = "VND"
    is_available: Optional[bool] = None
    available_rooms: Optional[int] = None
    booking_url: str = ""
    phone: Optional[str] = None
    website: Optional[str] = None
    rating: Optional[float] = None
    rating_scale: Optional[float] = None
    review_count: Optional[int] = None
    image_url: Optional[str] = None
    offers: list[BookingOffer] = Field(
        default_factory=list,
        description="Optional cross-OTA price comparison offers populated when deduplicate=True or enrich=True",
    )
    sources: dict[str, SourceSnapshot] = Field(
        default_factory=dict,
        description="Per-provider breakdown (price, rating, review_count, availability, URL) for cross-OTA comparison",
    )
    quality_score: Optional[float] = Field(
        default=None,
        description="Composite quality score (0-100) combining rating, review volume, OTA corroboration, and completeness",
    )
    rooms: list[RoomOffer] = Field(
        default_factory=list,
        description="Detailed room offers & availability (populated when enrich=True)",
    )
    reviews: Optional[ReviewSummary] = Field(
        default=None,
        description="Detailed review summary & real guest review texts (populated when enrich=True)",
    )
    amenities: list[str] = Field(
        default_factory=list,
        description="Hotel amenities (populated when enrich=True)",
    )
    check_in_time: Optional[str] = Field(default=None, description="Hotel check-in time in HH:MM when known")
    check_out_time: Optional[str] = Field(default=None, description="Hotel check-out time in HH:MM when known")
    schedule: Optional[StaySchedule] = Field(
        default=None,
        description="Computed check-in/check-out schedule (dates, times, total_stay_hours, countdown)",
    )
    raw: Optional[dict[str, Any]] = Field(default=None, exclude=True)


class HotelDetail(BaseModel):
    """Rich hotel detail including contact phone, official website, rooms, OTA booking links, and reviews."""

    provider: str
    hotel_id: str
    name: str
    address: Optional[str] = None
    phone: Optional[str] = None
    website: Optional[str] = None
    booking_url: str = ""
    booking_offers: list[BookingOffer] = Field(default_factory=list)
    sources: dict[str, SourceSnapshot] = Field(
        default_factory=dict,
        description="Per-OTA breakdown (price, rating, review_count, availability, URL) when aggregated across providers",
    )
    rooms: list[RoomOffer] = Field(default_factory=list)
    reviews: Optional[ReviewSummary] = None
    amenities: list[str] = Field(default_factory=list)
    check_in_time: Optional[str] = Field(default=None, description="Hotel check-in time in HH:MM when known")
    check_out_time: Optional[str] = Field(default=None, description="Hotel check-out time in HH:MM when known")
    schedule: Optional[StaySchedule] = Field(
        default=None,
        description="Computed check-in/check-out schedule (dates, times, total_stay_hours, countdown)",
    )
    raw: Optional[dict[str, Any]] = Field(default=None, exclude=True)


class ProviderStatus(BaseModel):
    """Per-provider execution diagnostics for observability in web backends."""

    provider: str
    ok: bool = True
    count: int = 0
    cached: bool = False
    elapsed_ms: float = 0.0
    error: Optional[str] = None


class SearchResponse(BaseModel):
    """Structured search response containing unified results and per-provider diagnostics."""

    results: list[HotelListing] = Field(default_factory=list)
    statuses: list[ProviderStatus] = Field(default_factory=list)
    total_elapsed_ms: float = 0.0
