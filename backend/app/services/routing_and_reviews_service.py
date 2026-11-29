"""GeoMasterService for live reviews, autocomplete, geocoding, and real-time routing."""

from __future__ import annotations

from decimal import Decimal
import logging
import re
from typing import Any, Optional

import pybreaker

from app.core.config import settings
from app.models.enums import TransportMode
from app.schemas.place import (
    AutocompleteResponse,
    AutocompleteSuggestion,
    GeocodeResponse,
    PlaceReviewItem,
    PlaceReviewsResponse,
    RouteComputeResponse,
    RouteMatrixCell,
    RouteMatrixRequest,
    RouteMatrixResponse,
    RouteStepItem,
    TransitEstimate,
)
from app.services.cache_service import cache_response
from app.services.gmaps_adapter import GGMapsWebAdapter
from app.services.places_service import PlaceNotFoundError, call_with_breaker

logger = logging.getLogger(__name__)

_FEATURE_ID_PATTERN = re.compile(r"^0x[0-9a-fA-F]+:0x[0-9a-fA-F]+$")
_COORD_PAIR_PATTERN = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


def create_geo_routes_breaker(
    fail_max: int = settings.CIRCUIT_BREAKER_FAIL_MAX,
    reset_timeout: int = settings.CIRCUIT_BREAKER_RESET_TIMEOUT,
) -> pybreaker.CircuitBreaker:
    """Create an isolated PyBreaker instance for Geo/Reviews/Routes endpoints."""
    return pybreaker.CircuitBreaker(
        fail_max=fail_max,
        reset_timeout=reset_timeout,
        name="geo_routes_breaker",
    )


geo_routes_breaker = create_geo_routes_breaker()


def _parse_coord_or_text(target: str) -> str | tuple[float, float]:
    """Convert 'lat,lng' strings into float coordinate tuples to skip redundant geocoding."""
    cleaned = target.strip()
    match = _COORD_PAIR_PATTERN.match(cleaned)
    if match:
        lat, lng = float(match.group(1)), float(match.group(2))
        if -90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0:
            return (lat, lng)
    return cleaned


def _build_transit_estimate_from_route(
    distance_km: Optional[float],
    duration_minutes: Optional[float],
    mode: str,
) -> TransitEstimate:
    """Map live GG_Place route metrics to TripMate PlanStop TransitEstimate."""
    dist = round(float(distance_km or 0.0), 2)
    duration = (
        max(1, round(float(duration_minutes or 0.0)))
        if duration_minutes
        else max(2, round(dist * 12))
    )
    normalized_mode = mode.strip().lower()

    if normalized_mode in {"walking", "walk"} or (normalized_mode == "driving" and dist <= 0.8):
        return TransitEstimate(
            transport_mode=TransportMode.WALKING,
            transit_distance_km=dist,
            transit_duration_minutes=duration,
            transit_cost=Decimal("0"),
        )
    if normalized_mode in {"bicycling", "bicycle"}:
        return TransitEstimate(
            transport_mode=TransportMode.OTHER,
            transit_distance_km=dist,
            transit_duration_minutes=duration,
            transit_cost=Decimal("0"),
        )
    if normalized_mode == "transit":
        return TransitEstimate(
            transport_mode=TransportMode.BUS,
            transit_distance_km=dist,
            transit_duration_minutes=duration,
            transit_cost=Decimal("10000"),
        )
    if normalized_mode == "two_wheeler" or dist <= 5.0:
        raw_cost = max(15000, int(round(dist * 12000, -3)))
        return TransitEstimate(
            transport_mode=TransportMode.MOTORBIKE,
            transit_distance_km=dist,
            transit_duration_minutes=duration,
            transit_cost=Decimal(str(raw_cost)),
        )

    raw_cost = max(30000, int(round(dist * 15000, -3)))
    return TransitEstimate(
        transport_mode=TransportMode.TAXI_GRAB,
        transit_distance_km=dist,
        transit_duration_minutes=duration,
        transit_cost=Decimal(str(raw_cost)),
    )


class GeoMasterService:
    """Service providing GG_Place reviews, autocomplete, geocoding, and traffic routing."""

    def __init__(
        self,
        web_adapter: Optional[GGMapsWebAdapter] = None,
        breaker: Optional[pybreaker.CircuitBreaker] = None,
        cookies: Optional[str] = None,
    ) -> None:
        self.web_adapter = web_adapter or GGMapsWebAdapter()
        self.breaker = breaker or geo_routes_breaker
        self.cookies = cookies if cookies is not None else settings.GMAPS_GOOGLE_COOKIES

    def __repr__(self) -> str:
        # Constant string because @cache_response includes str(self) in Redis cache keys.
        return "GeoMasterService(provider=gmaps_web)"

    def __str__(self) -> str:
        return "GeoMasterService"

    async def _resolve_feature_id(self, place_or_feature_id: str) -> tuple[str, str]:
        cleaned = place_or_feature_id.strip()
        if not cleaned:
            raise PlaceNotFoundError("Place identifier must not be empty.")
        if _FEATURE_ID_PATTERN.match(cleaned):
            return cleaned, cleaned

        detail = await self.web_adapter.get_place_details(cleaned)
        feature_id = (detail.place.metadata or {}).get("feature_id")
        if not feature_id:
            raise PlaceNotFoundError(
                f"Place '{place_or_feature_id}' has no feature_id for reviews lookup."
            )
        return detail.place.place_id, str(feature_id)

    @cache_response(ttl=settings.REVIEWS_CACHE_TTL, prefix="place_reviews")
    async def _get_place_reviews_cached(
        self,
        place_id: str,
        feature_id: str,
        sort_by: str = "relevant",
        max_pages: int = 2,
    ) -> dict[str, Any]:
        raw = await call_with_breaker(
            self.breaker,
            self.web_adapter._run_sync,
            self.web_adapter.web_client.get_reviews,
            feature_id,
            cookies=self.cookies or None,
            sort_by=sort_by,
            max_pages=max_pages,
            timeout=settings.GMAPS_WEB_TIMEOUT,
        )
        items = [
            PlaceReviewItem(
                review_id=r.get("review_id"),
                author=r.get("author"),
                rating=float(r["rating"]) if r.get("rating") is not None else None,
                text=r.get("text"),
                relative_time=r.get("relative_time"),
                photos=list(r.get("photos") or []),
            )
            for r in (raw.get("reviews") or [])
        ]
        response = PlaceReviewsResponse(
            place_id=place_id,
            feature_id=feature_id,
            mode=str(raw.get("mode") or "guest"),
            count=len(items),
            reviews=items,
        )
        return response.model_dump(mode="json")

    async def get_place_reviews(
        self,
        place_or_feature_id: str,
        sort_by: str = "relevant",
        max_pages: int = 2,
    ) -> PlaceReviewsResponse:
        """Fetch guest or cookie-authenticated reviews for a place_id, feature_id, or query."""
        place_id, feature_id = await self._resolve_feature_id(place_or_feature_id)
        data = await self._get_place_reviews_cached(
            place_id=place_id,
            feature_id=feature_id,
            sort_by=sort_by,
            max_pages=max_pages,
        )
        return PlaceReviewsResponse.model_validate(data)

    @cache_response(ttl=settings.CACHE_DEFAULT_TTL, prefix="place_autocomplete")
    async def _autocomplete_cached(
        self,
        query: str,
        lat: float = 16.0544,
        lng: float = 108.2022,
        limit: int = 5,
    ) -> dict[str, Any]:
        raw_list = await call_with_breaker(
            self.breaker,
            self.web_adapter._run_sync,
            self.web_adapter.web_client.autocomplete,
            query,
            latitude=lat,
            longitude=lng,
            max_results=limit,
            timeout=settings.GMAPS_WEB_TIMEOUT,
        )
        suggestions = [
            AutocompleteSuggestion(
                name=str(item.get("name") or ""),
                place_id=item.get("place_id"),
                address=item.get("address"),
                lat=item.get("latitude"),
                lng=item.get("longitude"),
            )
            for item in (raw_list or [])
            if item.get("name")
        ]
        return AutocompleteResponse(
            suggestions=suggestions,
            total=len(suggestions),
        ).model_dump(mode="json")

    async def autocomplete(
        self,
        query: str,
        lat: float = 16.0544,
        lng: float = 108.2022,
        limit: int = 5,
    ) -> AutocompleteResponse:
        """Return place autocomplete suggestions near (lat, lng)."""
        data = await self._autocomplete_cached(
            query=query.strip(),
            lat=lat,
            lng=lng,
            limit=limit,
        )
        return AutocompleteResponse.model_validate(data)

    @cache_response(ttl=settings.CACHE_DEFAULT_TTL, prefix="place_geocode")
    async def _geocode_cached(
        self,
        address: str,
        lat: float = 16.0544,
        lng: float = 108.2022,
    ) -> dict[str, Any]:
        raw = await call_with_breaker(
            self.breaker,
            self.web_adapter._run_sync,
            self.web_adapter.web_client.geocode,
            address,
            latitude=lat,
            longitude=lng,
            timeout=settings.GMAPS_WEB_TIMEOUT,
        )
        if not raw or raw.get("latitude") is None or raw.get("longitude") is None:
            raise PlaceNotFoundError(f"Address '{address}' could not be geocoded.")
        return GeocodeResponse(
            name=raw.get("name"),
            place_id=raw.get("place_id"),
            formatted_address=raw.get("formatted_address"),
            lat=float(raw["latitude"]),
            lng=float(raw["longitude"]),
        ).model_dump(mode="json")

    async def geocode(
        self,
        address: str,
        lat: float = 16.0544,
        lng: float = 108.2022,
    ) -> GeocodeResponse:
        """Resolve an address or destination name to coordinates."""
        data = await self._geocode_cached(address=address.strip(), lat=lat, lng=lng)
        return GeocodeResponse.model_validate(data)

    @cache_response(ttl=settings.CACHE_DEFAULT_TTL, prefix="place_reverse_geocode")
    async def _reverse_geocode_cached(self, lat: float, lng: float) -> dict[str, Any]:
        raw = await call_with_breaker(
            self.breaker,
            self.web_adapter._run_sync,
            self.web_adapter.web_client.reverse_geocode,
            lat,
            lng,
            timeout=settings.GMAPS_WEB_TIMEOUT,
        )
        if not raw:
            raise PlaceNotFoundError(f"No address found near ({lat}, {lng}).")
        return GeocodeResponse(
            name=raw.get("name"),
            place_id=raw.get("place_id"),
            formatted_address=raw.get("formatted_address"),
            lat=float(raw["latitude"]) if raw.get("latitude") is not None else lat,
            lng=float(raw["longitude"]) if raw.get("longitude") is not None else lng,
        ).model_dump(mode="json")

    async def reverse_geocode(self, lat: float, lng: float) -> GeocodeResponse:
        """Resolve coordinates (lat, lng) into the nearest formatted address."""
        data = await self._reverse_geocode_cached(lat=lat, lng=lng)
        return GeocodeResponse.model_validate(data)

    @cache_response(ttl=settings.ROUTES_CACHE_TTL, prefix="route_compute")
    async def _compute_route_cached(
        self,
        origin: str,
        destination: str,
        mode: str = "driving",
        near_lat: float = 16.0544,
        near_lng: float = 108.2022,
    ) -> dict[str, Any]:
        parsed_origin = _parse_coord_or_text(origin)
        parsed_dest = _parse_coord_or_text(destination)
        raw = await call_with_breaker(
            self.breaker,
            self.web_adapter._run_sync,
            self.web_adapter.web_client.compute_route,
            parsed_origin,
            parsed_dest,
            profile=mode,
            near=(near_lat, near_lng),
            timeout=settings.GMAPS_WEB_TIMEOUT,
        )
        dist_km = raw.get("distance_km")
        dur_min = raw.get("duration_minutes")
        transit = _build_transit_estimate_from_route(dist_km, dur_min, mode)
        steps = [
            RouteStepItem(
                instruction=s.get("instruction"),
                distance_meters=s.get("distance_meters"),
                distance_text=s.get("distance_text"),
                duration_seconds=s.get("duration_seconds"),
                duration_text=s.get("duration_text"),
                notes=list(s.get("notes") or []),
            )
            for s in (raw.get("steps") or [])
        ]
        orig_coords = raw.get("origin") or (
            parsed_origin if isinstance(parsed_origin, tuple) else (near_lat, near_lng)
        )
        dest_coords = raw.get("destination") or (
            parsed_dest if isinstance(parsed_dest, tuple) else (near_lat, near_lng)
        )
        return RouteComputeResponse(
            origin_coords=(float(orig_coords[0]), float(orig_coords[1])),
            destination_coords=(float(dest_coords[0]), float(dest_coords[1])),
            summary=raw.get("summary"),
            distance_km=float(dist_km) if dist_km is not None else None,
            distance_text=raw.get("distance_text"),
            duration_minutes=float(dur_min) if dur_min is not None else None,
            duration_text=raw.get("duration_text"),
            static_duration_text=raw.get("static_duration_text"),
            transit_estimate=transit,
            steps=steps,
            alternatives=list(raw.get("alternatives") or []),
            provider="gmaps_web",
        ).model_dump(mode="json")

    async def compute_route(
        self,
        origin: str,
        destination: str,
        mode: str = "driving",
        near_lat: float = 16.0544,
        near_lng: float = 108.2022,
    ) -> RouteComputeResponse:
        """Compute real-time traffic directions and PlanStop transit estimate."""
        data = await self._compute_route_cached(
            origin=origin.strip(),
            destination=destination.strip(),
            mode=mode,
            near_lat=near_lat,
            near_lng=near_lng,
        )
        return RouteComputeResponse.model_validate(data)

    @cache_response(ttl=settings.ROUTES_CACHE_TTL, prefix="route_matrix")
    async def _compute_route_matrix_cached(
        self,
        origins_key: str,
        destinations_key: str,
        mode: str = "driving",
        near_lat: float = 16.0544,
        near_lng: float = 108.2022,
    ) -> dict[str, Any]:
        origins = [_parse_coord_or_text(o) for o in origins_key.split("||")]
        destinations = [_parse_coord_or_text(d) for d in destinations_key.split("||")]
        raw_cells = await call_with_breaker(
            self.breaker,
            self.web_adapter._run_sync,
            self.web_adapter.web_client.compute_route_matrix,
            origins,
            destinations,
            profile=mode,
            near=(near_lat, near_lng),
            timeout=settings.GMAPS_WEB_TIMEOUT,
        )
        cells = [
            RouteMatrixCell(
                origin_index=int(c["origin_index"]),
                destination_index=int(c["destination_index"]),
                distance_km=c.get("distance_km"),
                duration_minutes=c.get("duration_minutes"),
            )
            for c in (raw_cells or [])
        ]
        return RouteMatrixResponse(
            cells=cells,
            total=len(cells),
            mode=mode,
            provider="osrm",
        ).model_dump(mode="json")

    async def compute_route_matrix(self, request: RouteMatrixRequest) -> RouteMatrixResponse:
        """Compute OSRM distance and duration matrix across origins x destinations."""
        origins_key = "||".join(o.strip() for o in request.origins)
        destinations_key = "||".join(d.strip() for d in request.destinations)
        data = await self._compute_route_matrix_cached(
            origins_key=origins_key,
            destinations_key=destinations_key,
            mode=request.mode,
            near_lat=request.near_lat,
            near_lng=request.near_lng,
        )
        return RouteMatrixResponse.model_validate(data)
