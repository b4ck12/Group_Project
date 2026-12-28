from decimal import Decimal
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import TransportMode


class POIItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    place_id: str = Field(..., min_length=1, max_length=255)
    name: str = Field(..., min_length=1, max_length=255)
    address: Optional[str] = None
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    category: Optional[str] = None
    rating: Optional[float] = Field(default=None, ge=0.0, le=5.0)
    user_ratings_total: Optional[int] = Field(default=None, ge=0)
    price_level: Optional[int] = Field(default=None, ge=0, le=4)
    open_now: Optional[bool] = None
    photo_url: Optional[str] = None
    website_uri: Optional[str] = None
    phone_number: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None

    def to_llm_compact_dict(self) -> Dict[str, Any]:
        """
        Export a token-optimized dictionary for LLM context injection (Supervisor Item 3.2).
        Strips heavy media URLs (photo_url, website_uri), phone numbers, and raw metadata
        to reduce token consumption by ~85% while preserving all core decision parameters.
        """
        compact: Dict[str, Any] = {
            "place_id": self.place_id,
            "name": self.name,
        }
        if self.address is not None:
            compact["address"] = self.address
        if self.lat is not None:
            compact["lat"] = self.lat
        if self.lng is not None:
            compact["lng"] = self.lng
        if self.category is not None:
            compact["category"] = self.category
        if self.rating is not None:
            compact["rating"] = self.rating
        if self.user_ratings_total is not None:
            compact["user_ratings_total"] = self.user_ratings_total
        if self.price_level is not None:
            compact["price_level"] = self.price_level
        if self.open_now is not None:
            compact["open_now"] = self.open_now
        return compact


class PlaceSearchResponse(BaseModel):
    results: List[POIItem] = Field(default_factory=list)
    total: int = Field(default=0, ge=0)
    provider: str = "google_places"


class PlaceDetailResponse(BaseModel):
    place: POIItem
    provider: str = "google_places"


class TransitEstimate(BaseModel):
    """Estimated transit metrics between two coordinates for PlanStop (Supervisor Item 2.4)."""

    transport_mode: TransportMode
    transit_distance_km: float = Field(..., ge=0.0)
    transit_duration_minutes: int = Field(..., ge=0)
    transit_cost: Decimal = Field(default=Decimal("0"), ge=0)


class ProviderBookingLink(BaseModel):
    """Deep-link and estimated/live price for an external OTA or tour provider (TASK-206)."""

    provider: str = Field(..., min_length=1, max_length=64)
    display_name: str = Field(..., min_length=1, max_length=100)
    booking_url: str = Field(..., min_length=1)
    estimated_price_vnd: Optional[Decimal] = Field(default=None, ge=0)
    currency: str = "VND"
    is_live_price: bool = Field(
        default=False,
        description="True if fetched via custom scraper/reverse-API, False if estimated from price_level",
    )


class HotelComparisonItem(BaseModel):
    """Side-by-side hotel comparison card with multi-provider booking links (TASK-206)."""

    place: POIItem
    estimated_nightly_vnd: Optional[Decimal] = Field(default=None, ge=0)
    currency: str = "VND"
    stars: Optional[str] = None
    amenities: List[str] = Field(default_factory=list)
    provider_links: List[ProviderBookingLink] = Field(default_factory=list)


class HotelCompareResponse(BaseModel):
    """Response payload for GET /api/v1/places/hotels/compare."""

    hotels: List[HotelComparisonItem] = Field(default_factory=list)
    total: int = Field(default=0, ge=0)


class TourActivityItem(BaseModel):
    """Enriched tour/experience item with Klook, TripAdvisor, and 12Go Asia links (TASK-206)."""

    place: POIItem
    estimated_ticket_vnd: Optional[Decimal] = Field(default=None, ge=0)
    currency: str = "VND"
    duration_hours: float = Field(default=2.0, gt=0)
    provider_links: List[ProviderBookingLink] = Field(default_factory=list)


class TourSearchResponse(BaseModel):
    """Response payload for GET /api/v1/places/tours/search."""

    results: List[TourActivityItem] = Field(default_factory=list)
    total: int = Field(default=0, ge=0)


class PlaceReviewItem(BaseModel):
    """Single user review normalized from GG_Place ReviewsService."""

    review_id: Optional[str] = None
    author: Optional[str] = None
    rating: Optional[float] = Field(default=None, ge=0.0, le=5.0)
    text: Optional[str] = None
    relative_time: Optional[str] = None
    photos: List[str] = Field(default_factory=list)


class PlaceReviewsResponse(BaseModel):
    """Response payload for GET /api/v1/places/{place_id}/reviews."""

    place_id: str
    feature_id: str
    mode: str = "guest"
    count: int = Field(default=0, ge=0)
    reviews: List[PlaceReviewItem] = Field(default_factory=list)

    def to_llm_compact_snippets(self, max_items: int = 5) -> List[str]:
        """Return compact text-only review snippets stripped of image URLs for LLM prompts."""
        snippets: List[str] = []
        for rev in self.reviews:
            if len(snippets) >= max_items:
                break
            text = (rev.text or "").strip()
            if not text:
                continue
            rating_part = f"[{rev.rating:g}★] " if rev.rating is not None else ""
            author_part = rev.author or "Khách"
            time_part = f" ({rev.relative_time})" if rev.relative_time else ""
            snippets.append(f"{rating_part}{author_part}{time_part}: {text[:280]}")
        return snippets


class AutocompleteSuggestion(BaseModel):
    """Single autocomplete suggestion item."""

    name: str
    place_id: Optional[str] = None
    address: Optional[str] = None
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)


class AutocompleteResponse(BaseModel):
    """Response payload for GET /api/v1/places/autocomplete."""

    suggestions: List[AutocompleteSuggestion] = Field(default_factory=list)
    total: int = Field(default=0, ge=0)


class GeocodeResponse(BaseModel):
    """Response payload for GET /api/v1/places/geocode and /reverse-geocode."""

    name: Optional[str] = None
    place_id: Optional[str] = None
    formatted_address: Optional[str] = None
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)


class RouteStepItem(BaseModel):
    """Single turn-by-turn maneuver step along a route."""

    instruction: Optional[str] = None
    distance_meters: Optional[int] = Field(default=None, ge=0)
    distance_text: Optional[str] = None
    duration_seconds: Optional[int] = Field(default=None, ge=0)
    duration_text: Optional[str] = None
    notes: List[str] = Field(default_factory=list)


class RouteComputeResponse(BaseModel):
    """Real-time traffic route and PlanStop transit estimate."""

    origin_coords: tuple[float, float]
    destination_coords: tuple[float, float]
    summary: Optional[str] = None
    distance_km: Optional[float] = Field(default=None, ge=0.0)
    distance_text: Optional[str] = None
    duration_minutes: Optional[float] = Field(default=None, ge=0.0)
    duration_text: Optional[str] = None
    static_duration_text: Optional[str] = None
    transit_estimate: TransitEstimate
    steps: List[RouteStepItem] = Field(default_factory=list)
    alternatives: List[Dict[str, Any]] = Field(default_factory=list)
    provider: str = "gmaps_web"


class RouteMatrixRequest(BaseModel):
    """Request payload for POST /api/v1/places/routes/matrix."""

    origins: List[str] = Field(..., min_length=1, max_length=10)
    destinations: List[str] = Field(..., min_length=1, max_length=10)
    mode: str = "driving"
    near_lat: float = Field(default=16.0544, ge=-90.0, le=90.0)
    near_lng: float = Field(default=108.2022, ge=-180.0, le=180.0)


class RouteMatrixCell(BaseModel):
    """Single origin -> destination cell in a route matrix."""

    origin_index: int = Field(..., ge=0)
    destination_index: int = Field(..., ge=0)
    distance_km: Optional[float] = Field(default=None, ge=0.0)
    duration_minutes: Optional[float] = Field(default=None, ge=0.0)


class RouteMatrixResponse(BaseModel):
    """Response payload for POST /api/v1/places/routes/matrix."""

    cells: List[RouteMatrixCell] = Field(default_factory=list)
    total: int = Field(default=0, ge=0)
    mode: str = "driving"
    provider: str = "osrm"
