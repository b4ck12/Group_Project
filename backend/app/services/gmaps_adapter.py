"""Adapter bridging GG_Place (GoogleMapsWebClient) into TripMate Places schemas."""

from __future__ import annotations

import asyncio
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import importlib
import json
import logging
from pathlib import Path
import re
import sys
from typing import Any, Optional

from curl_cffi.requests.errors import RequestsError

from app.core.config import settings
from app.schemas.place import POIItem, PlaceDetailResponse, PlaceSearchResponse
from app.services import cache_service
from app.services.places_service import (
    PlaceNotFoundError,
    PlacesUpstreamError,
    _map_to_google_included_type,
    _map_to_stop_category,
)

logger = logging.getLogger(__name__)

_USD_TO_VND_RATE = Decimal("25000")
_POI_CACHE_PREFIX = "gmaps_poi"


def _ensure_gmaps_importable() -> tuple[Any, type[Exception], type[Exception]]:
    """Import GoogleMapsWebClient and its exception classes from GG_Place."""
    try:
        from gmaps import GoogleMapsBlockedError, GoogleMapsError, GoogleMapsWebClient

        return GoogleMapsWebClient, GoogleMapsError, GoogleMapsBlockedError
    except ImportError:
        gg_place_dir = Path(__file__).resolve().parents[3] / "GG_Place"
        if gg_place_dir.is_dir() and str(gg_place_dir) not in sys.path:
            sys.path.insert(0, str(gg_place_dir))
        gmaps_mod = importlib.import_module("gmaps")
        return (
            gmaps_mod.GoogleMapsWebClient,
            gmaps_mod.GoogleMapsError,
            gmaps_mod.GoogleMapsBlockedError,
        )


GoogleMapsWebClient, GoogleMapsError, GoogleMapsBlockedError = _ensure_gmaps_importable()


def _extract_numeric_token(token: str, has_usd: bool, has_vnd: bool) -> Optional[Decimal]:
    """Parse localized number strings such as '1,250,000', '1.250.000', or '12.50'."""
    match = re.search(r"\d[\d.,]*", token)
    if not match:
        return None
    raw_num = match.group(0).strip(".,")
    if not raw_num:
        return None

    if "," in raw_num and "." in raw_num:
        if re.search(r"\.\d{1,2}$", raw_num):
            normalized = raw_num.replace(",", "")
        else:
            normalized = raw_num.replace(".", "").replace(",", "")
    elif re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", raw_num):
        normalized = raw_num.replace(".", "").replace(",", "")
    elif "." in raw_num and has_vnd and not has_usd:
        normalized = raw_num.replace(".", "")
    elif "," in raw_num and has_usd and not re.search(r",\d{3}$", raw_num):
        normalized = raw_num.replace(",", ".")
    else:
        normalized = raw_num.replace(",", "")

    try:
        return Decimal(normalized)
    except InvalidOperation:
        return None


def _map_vnd_to_price_level(vnd_amount: Decimal) -> int:
    """Map an integer VND price to Google Places 0..4 price_level."""
    if vnd_amount <= Decimal("0"):
        return 0
    if vnd_amount <= Decimal("500000"):
        return 1
    if vnd_amount <= Decimal("1200000"):
        return 2
    if vnd_amount <= Decimal("2500000"):
        return 3
    return 4


def _infer_level_from_stars(stars: Optional[str]) -> Optional[int]:
    """Infer a rough 1..4 price_level from hotel star text when no price is listed."""
    if not stars:
        return None
    match = re.search(r"([1-5])", stars)
    if not match:
        return None
    star_val = int(match.group(1))
    return max(1, min(4, star_val - 1)) if star_val >= 2 else 1


def parse_gmaps_price(
    raw_price: Optional[str],
    stars: Optional[str] = None,
) -> tuple[Optional[int], Optional[Decimal]]:
    """Parse Google Maps price strings into (price_level 0..4, price_vnd)."""
    if raw_price and raw_price.strip():
        cleaned = raw_price.strip()
        lower = cleaned.lower()
        if any(token in lower for token in ("miễn phí", "free")):
            return (0, Decimal("0"))

        has_usd = "$" in cleaned or "usd" in lower
        has_vnd = "₫" in cleaned or "vnd" in lower or "đ" in lower
        first_segment = re.split(r"[–—\-~]", cleaned)[0]
        amount = _extract_numeric_token(first_segment, has_usd=has_usd, has_vnd=has_vnd)

        if amount is not None:
            if has_usd and not has_vnd:
                vnd = (amount * _USD_TO_VND_RATE).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            else:
                vnd = amount.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            return (_map_vnd_to_price_level(vnd), vnd)

        if "$" in cleaned:
            dollar_count = min(max(cleaned.count("$"), 1), 4)
            return (dollar_count, None)

    return (_infer_level_from_stars(stars), None)


def _slugify_fallback_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return slug[:255] or "gmaps_place"


def _coerce_float_in_range(value: Any, min_val: float, max_val: float) -> Optional[float]:
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if min_val <= num <= max_val else None


def normalize_gmaps_place(
    raw: dict[str, Any],
    requested_category: Optional[str] = None,
) -> POIItem:
    """Normalize a raw dict from GG_Place GoogleMapsWebClient into a POIItem."""
    raw_name = str(raw.get("name") or "").strip() or "Unknown Place"
    name = raw_name[:255]
    raw_place_id = str(raw.get("place_id") or raw.get("feature_id") or "").strip()
    place_id = (raw_place_id or _slugify_fallback_id(name))[:255]

    categories = [str(c) for c in (raw.get("categories") or []) if c]
    primary_type = categories[0] if categories else requested_category
    stop_category = _map_to_stop_category(primary_type, categories)
    if stop_category == "OTHER" and requested_category:
        stop_category = _map_to_stop_category(requested_category, categories)

    raw_price = raw.get("price")
    stars = raw.get("stars")
    price_level, price_vnd = parse_gmaps_price(raw_price, stars=stars)

    review_count_raw = raw.get("review_count")
    review_count = (
        int(review_count_raw)
        if isinstance(review_count_raw, (int, float)) and review_count_raw >= 0
        else None
    )

    return POIItem(
        place_id=place_id,
        name=name,
        address=raw.get("address"),
        lat=_coerce_float_in_range(raw.get("latitude"), -90.0, 90.0),
        lng=_coerce_float_in_range(raw.get("longitude"), -180.0, 180.0),
        category=primary_type,
        rating=_coerce_float_in_range(raw.get("rating"), 0.0, 5.0),
        user_ratings_total=review_count,
        price_level=price_level,
        open_now=None,
        photo_url=raw.get("thumbnail"),
        website_uri=raw.get("website"),
        phone_number=raw.get("phone"),
        metadata={
            "raw_primary_type": primary_type,
            "stop_category": stop_category,
            "types": categories,
            "feature_id": raw.get("feature_id"),
            "distance_km": raw.get("distance_km"),
            "raw_price": raw_price,
            "parsed_price_vnd": str(price_vnd) if price_vnd is not None else None,
            "stars": stars,
            "amenities": list(raw.get("amenities") or []),
            "maps_url": raw.get("maps_url"),
            "reviews_url": raw.get("reviews_url"),
            "description": raw.get("description"),
            "weekday_hours": [],
        },
    )


def _build_search_query(keyword: Optional[str], category: Optional[str]) -> str:
    """Build a non-empty search query string compatible with GG_Place."""
    included_type = _map_to_google_included_type(category)
    kw = keyword.strip() if keyword and keyword.strip() else ""
    cat = (included_type or (category.strip() if category else "")).strip()
    if kw and cat:
        kw_lower = kw.lower()
        if cat.lower() in kw_lower or (category and category.strip().lower() in kw_lower):
            return kw
        return f"{kw} {cat}"
    if kw:
        return kw
    if cat:
        return cat
    return "point of interest"


class GGMapsWebAdapter:
    """Async wrapper around synchronous GG_Place GoogleMapsWebClient."""

    provider_name: str = "gmaps_web"

    def __init__(
        self,
        web_client: Optional[Any] = None,
        hl: Optional[str] = None,
        gl: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> None:
        self.hl = hl or settings.GMAPS_WEB_HL
        self.gl = gl or settings.GMAPS_WEB_GL
        self.timeout = timeout if timeout is not None else settings.GMAPS_WEB_TIMEOUT
        self.web_client = web_client or GoogleMapsWebClient(
            hl=self.hl,
            gl=self.gl,
            timeout=self.timeout,
        )

    async def _run_sync(self, fn: Any, *args: Any, **kwargs: Any) -> Any:
        """Execute blocking curl_cffi calls off the event loop and normalize failures."""
        try:
            return await asyncio.to_thread(fn, *args, **kwargs)
        except (
            GoogleMapsBlockedError,
            GoogleMapsError,
            RequestsError,
            json.JSONDecodeError,
            OSError,
            RuntimeError,
            ValueError,
        ) as exc:
            raise PlacesUpstreamError(f"GG_Place request failed: {exc}") from exc

    async def _index_places_in_cache(self, items: list[POIItem]) -> None:
        """Store normalized POIs by place_id so get_place_details can resolve ChIJ IDs."""
        if not items:
            return
        cache = cache_service._get_active_cache()
        for item in items:
            payload = item.model_dump(mode="json")
            try:
                await cache.set(
                    f"{_POI_CACHE_PREFIX}:{item.place_id}",
                    payload,
                    ttl=settings.CACHE_DEFAULT_TTL,
                )
                feature_id = (item.metadata or {}).get("feature_id")
                if feature_id and feature_id != item.place_id:
                    await cache.set(
                        f"{_POI_CACHE_PREFIX}:{feature_id}",
                        payload,
                        ttl=settings.CACHE_DEFAULT_TTL,
                    )
            except Exception as exc:
                logger.warning("Failed to index POI '%s' in cache: %s", item.place_id, exc)

    async def _read_indexed_place(self, place_id: str) -> Optional[POIItem]:
        """Lookup a previously indexed POIItem by place_id or feature_id."""
        cache = cache_service._get_active_cache()
        try:
            cached = await cache.get(f"{_POI_CACHE_PREFIX}:{place_id}")
            if cached is not None:
                return POIItem.model_validate(cached)
        except Exception as exc:
            logger.warning("Failed to read indexed POI '%s' from cache: %s", place_id, exc)
        return None

    async def search_places(
        self,
        keyword: Optional[str] = None,
        category: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        radius: int = 5000,
        open_now: Optional[bool] = None,
        max_results: int = 20,
    ) -> PlaceSearchResponse:
        """Search POIs via GG_Place, converting meters to km and indexing results."""
        query = _build_search_query(keyword, category)
        radius_km = max(0.1, round(radius / 1000.0, 3))

        kwargs: dict[str, Any] = {
            "radius_km": radius_km,
            "max_results": max_results,
            "filter_by_radius": lat is not None and lng is not None,
        }
        if lat is not None and lng is not None:
            kwargs["latitude"] = lat
            kwargs["longitude"] = lng

        raw_places = await self._run_sync(self.web_client.search_places, query, **kwargs)
        items = [
            normalize_gmaps_place(raw, requested_category=category) for raw in (raw_places or [])
        ]
        if open_now is not None:
            items = [i for i in items if i.open_now is None or i.open_now is open_now]

        await self._index_places_in_cache(items)
        return PlaceSearchResponse(
            results=items,
            total=len(items),
            provider=self.provider_name,
        )

    async def search_nearby(
        self,
        *,
        lat: float,
        lng: float,
        radius: int = 2000,
        category: Optional[str] = None,
        open_now: Optional[bool] = None,
        max_results: int = 20,
    ) -> PlaceSearchResponse:
        """Search POIs strictly near (lat, lng) within radius meters via GG_Place search_nearby."""
        radius_km = max(0.1, round(radius / 1000.0, 3))
        place_type = _map_to_google_included_type(category) or (
            category.strip().lower() if isinstance(category, str) and category.strip() else "restaurant"
        )
        nearby_fn = getattr(self.web_client, "search_nearby", None)
        if not callable(nearby_fn):
            return await self.search_places(
                keyword=place_type,
                category=category,
                lat=lat,
                lng=lng,
                radius=radius,
                open_now=open_now,
                max_results=max_results,
            )

        raw_places = await self._run_sync(
            nearby_fn,
            float(lat),
            float(lng),
            radius_km=radius_km,
            place_type=place_type,
            max_results=max_results,
        )
        items = [
            normalize_gmaps_place(raw, requested_category=category or place_type)
            for raw in (raw_places or [])
        ]
        if open_now is not None:
            items = [i for i in items if i.open_now is None or i.open_now is open_now]

        await self._index_places_in_cache(items)
        return PlaceSearchResponse(
            results=items,
            total=len(items),
            provider=self.provider_name,
        )

    async def find_hotels(
        self,
        query: str = "hotel",
        *,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        radius: int = 10000,
        min_rating: Optional[float] = None,
        max_results: int = 20,
    ) -> list[POIItem]:
        """Search hotels via GG_Place find_hotels and normalize into POIItem records."""
        radius_km = max(0.1, round(radius / 1000.0, 3))
        kwargs: dict[str, Any] = {
            "radius_km": radius_km,
            "min_rating": min_rating,
            "max_results": max_results,
        }
        if lat is not None and lng is not None:
            kwargs["latitude"] = lat
            kwargs["longitude"] = lng

        raw_hotels = await self._run_sync(
            self.web_client.find_hotels,
            query or "hotel",
            **kwargs,
        )
        items = [
            normalize_gmaps_place(raw, requested_category="HOTEL") for raw in (raw_hotels or [])
        ]
        await self._index_places_in_cache(items)
        return items

    async def get_place_details(self, place_id: str) -> PlaceDetailResponse:
        """Resolve POI details from cache index first, then fallback to live GG_Place lookup."""
        indexed = await self._read_indexed_place(place_id)
        if indexed is not None:
            return PlaceDetailResponse(place=indexed, provider=self.provider_name)

        raw = await self._run_sync(self.web_client.get_place_details, place_id)
        if not raw:
            raise PlaceNotFoundError(f"Place '{place_id}' not found.")

        item = normalize_gmaps_place(raw)
        await self._index_places_in_cache([item])
        return PlaceDetailResponse(place=item, provider=self.provider_name)
