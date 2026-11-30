import asyncio
from typing import Awaitable, Optional, TypeVar

from fastapi import APIRouter, HTTPException, Query, status
import httpx
import pybreaker

from app.schemas.place import (
    AutocompleteResponse,
    GeocodeResponse,
    HotelCompareResponse,
    PlaceDetailResponse,
    PlaceReviewsResponse,
    PlaceSearchResponse,
    RouteComputeResponse,
    RouteMatrixRequest,
    RouteMatrixResponse,
    TourSearchResponse,
)
from app.services.external_travel_service import ExternalTravelService
from app.services.places_service import (
    GooglePlacesService,
    PlaceNotFoundError,
    PlacesUpstreamError,
)
from app.services.routing_and_reviews_service import GeoMasterService

router = APIRouter(prefix="/places", tags=["places"])
places_service = GooglePlacesService()
external_travel_service = ExternalTravelService(places_service=places_service)
geo_service = GeoMasterService(web_adapter=places_service.web_adapter)

T = TypeVar("T")
_UPSTREAM_ERRORS = (
    pybreaker.CircuitBreakerError,
    httpx.TimeoutException,
    asyncio.TimeoutError,
    httpx.HTTPError,
    PlacesUpstreamError,
)


async def _execute_provider_call(coro: Awaitable[T]) -> T:
    """Run provider call and map domain/upstream failures to standard HTTP responses."""
    try:
        return await coro
    except PlaceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except _UPSTREAM_ERRORS as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"External Places provider temporarily unavailable: {exc}",
        ) from exc


@router.get("/search", response_model=PlaceSearchResponse)
async def search_places(
    keyword: Optional[str] = Query(default=None, description="Search keyword"),
    category: Optional[str] = Query(
        default=None, description="Place category (e.g. restaurant, cafe, hotel)"
    ),
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lng: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    radius: int = Query(default=5000, ge=100, le=50000),
    open_now: Optional[bool] = Query(default=None, description="Filter places currently open"),
) -> PlaceSearchResponse:
    """Search places via Google Places API or keyless GG_Place web client."""
    return await _execute_provider_call(
        places_service.search_places(
            keyword=keyword,
            category=category,
            lat=lat,
            lng=lng,
            radius=radius,
            open_now=open_now,
        )
    )


@router.get("/autocomplete", response_model=AutocompleteResponse)
async def autocomplete_places(
    q: str = Query(..., min_length=1, description="Partial search text"),
    lat: float = Query(default=16.0544, ge=-90.0, le=90.0),
    lng: float = Query(default=108.2022, ge=-180.0, le=180.0),
    limit: int = Query(default=5, ge=1, le=20),
) -> AutocompleteResponse:
    """Return autocomplete POI suggestions near coordinates."""
    return await _execute_provider_call(
        geo_service.autocomplete(query=q, lat=lat, lng=lng, limit=limit)
    )


@router.get("/geocode", response_model=GeocodeResponse)
async def geocode_address(
    address: str = Query(..., min_length=1, description="Place name or address to geocode"),
    lat: float = Query(default=16.0544, ge=-90.0, le=90.0),
    lng: float = Query(default=108.2022, ge=-180.0, le=180.0),
) -> GeocodeResponse:
    """Resolve an address or destination name to coordinates."""
    return await _execute_provider_call(geo_service.geocode(address=address, lat=lat, lng=lng))


@router.get("/reverse-geocode", response_model=GeocodeResponse)
async def reverse_geocode_coords(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lng: float = Query(..., ge=-180.0, le=180.0),
) -> GeocodeResponse:
    """Resolve coordinates into the nearest formatted address."""
    return await _execute_provider_call(geo_service.reverse_geocode(lat=lat, lng=lng))


@router.get("/hotels/search", response_model=HotelCompareResponse)
async def search_hotels(
    query: str = Query(default="hotel", min_length=1, description="Hotel search query"),
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lng: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    radius: int = Query(default=10000, ge=100, le=50000),
    min_rating: Optional[float] = Query(default=None, ge=0.0, le=5.0),
    checkin: Optional[str] = Query(default=None, description="Check-in date YYYY-MM-DD"),
    checkout: Optional[str] = Query(default=None, description="Check-out date YYYY-MM-DD"),
    guests: int = Query(default=2, ge=1, le=20),
) -> HotelCompareResponse:
    """Search hotels via GG_Place/Google Places and enrich with live prices and OTA links."""
    return await _execute_provider_call(
        external_travel_service.search_hotels(
            query=query,
            lat=lat,
            lng=lng,
            radius=radius,
            min_rating=min_rating,
            checkin=checkin,
            checkout=checkout,
            guests=guests,
        )
    )


@router.get("/hotels/compare", response_model=HotelCompareResponse)
async def compare_hotels(
    ids: str = Query(..., description="Comma-separated place IDs (1 to 5 hotels)"),
    checkin: Optional[str] = Query(default=None, description="Check-in date YYYY-MM-DD"),
    checkout: Optional[str] = Query(default=None, description="Check-out date YYYY-MM-DD"),
    guests: int = Query(default=2, ge=1, le=20, description="Number of adult guests"),
) -> HotelCompareResponse:
    """Compare 1-5 hotels side-by-side with multi-OTA booking links (Agoda, Booking.com, Airbnb, etc.)."""
    place_ids = [pid.strip() for pid in ids.split(",") if pid.strip()]
    if not place_ids or len(place_ids) > 5:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Parameter 'ids' must contain between 1 and 5 comma-separated hotel place IDs.",
        )
    return await _execute_provider_call(
        external_travel_service.compare_hotels(
            place_ids=place_ids,
            checkin=checkin,
            checkout=checkout,
            guests=guests,
        )
    )


@router.get("/tours/search", response_model=TourSearchResponse)
async def search_tours(
    destination: Optional[str] = Query(default=None, description="Destination city or region"),
    keyword: Optional[str] = Query(default=None, description="Tour or attraction keyword"),
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lng: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
) -> TourSearchResponse:
    """Search tours and experiences with Klook, TripAdvisor, and 12Go Asia booking links (TASK-206)."""
    return await _execute_provider_call(
        external_travel_service.search_tours_and_activities(
            destination=destination,
            keyword=keyword,
            lat=lat,
            lng=lng,
        )
    )


@router.get("/routes/compute", response_model=RouteComputeResponse)
async def compute_route(
    origin: str = Query(..., min_length=1, description="Origin address or 'lat,lng'"),
    destination: str = Query(..., min_length=1, description="Destination address or 'lat,lng'"),
    mode: str = Query(
        default="driving",
        pattern="^(driving|drive|two_wheeler|walking|walk|bicycling|bicycle|transit)$",
    ),
    near_lat: float = Query(default=16.0544, ge=-90.0, le=90.0),
    near_lng: float = Query(default=108.2022, ge=-180.0, le=180.0),
) -> RouteComputeResponse:
    """Compute real-time traffic route and PlanStop transit estimate."""
    return await _execute_provider_call(
        geo_service.compute_route(
            origin=origin,
            destination=destination,
            mode=mode,
            near_lat=near_lat,
            near_lng=near_lng,
        )
    )


@router.post("/routes/matrix", response_model=RouteMatrixResponse)
async def compute_route_matrix(request: RouteMatrixRequest) -> RouteMatrixResponse:
    """Compute OSRM distance and duration matrix for origins x destinations."""
    return await _execute_provider_call(geo_service.compute_route_matrix(request))


@router.get("/{place_id}/details", response_model=PlaceDetailResponse)
async def get_place_details(place_id: str) -> PlaceDetailResponse:
    """Get detailed POI metadata for a specific place ID."""
    return await _execute_provider_call(places_service.get_place_details(place_id=place_id))


@router.get("/{place_id}/reviews", response_model=PlaceReviewsResponse)
async def get_place_reviews(
    place_id: str,
    sort_by: str = Query(default="relevant", pattern="^(relevant|newest|highest|lowest)$"),
    max_pages: int = Query(default=2, ge=1, le=20),
) -> PlaceReviewsResponse:
    """Get guest or authenticated reviews for a place_id, feature_id, or place query."""
    return await _execute_provider_call(
        geo_service.get_place_reviews(
            place_or_feature_id=place_id,
            sort_by=sort_by,
            max_pages=max_pages,
        )
    )
