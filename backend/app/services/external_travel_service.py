import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import importlib
import logging
from pathlib import Path
import sys
from typing import Any, Awaitable, Callable, Dict, List, Optional
from urllib.parse import quote_plus, urlsplit

import httpx
import pybreaker

from app.core.config import settings
from app.schemas.place import (
    HotelCompareResponse,
    HotelComparisonItem,
    POIItem,
    ProviderBookingLink,
    TourActivityItem,
    TourSearchResponse,
)
from app.services import cache_service
from app.services.places_service import (
    GooglePlacesService,
    PlacesUpstreamError,
    call_with_breaker,
)

logger = logging.getLogger(__name__)

_VN_TZ = timezone(timedelta(hours=7))


def _ensure_hotel_api_importable() -> tuple[Optional[Any], Optional[Any], Optional[Any]]:
    """Import HotelClient, SearchQuery, SearchFilter from hotel_api with graceful fallback."""
    try:
        from hotel_api import HotelClient, SearchFilter, SearchQuery

        return HotelClient, SearchQuery, SearchFilter
    except ImportError:
        candidates = [
            Path(__file__).resolve().parents[3] / "hotel_api",
            Path("/hotel_api"),
        ]
        for candidate in candidates:
            if candidate.is_dir() and str(candidate) not in sys.path:
                sys.path.insert(0, str(candidate))
        try:
            mod = importlib.import_module("hotel_api")
            return mod.HotelClient, mod.SearchQuery, mod.SearchFilter
        except ImportError as exc:
            logger.info("hotel_api package not importable (failing open to Places): %s", exc)
            return None, None, None


HotelClient, HotelSearchQuery, HotelSearchFilter = _ensure_hotel_api_importable()


def create_hotel_api_breaker(
    fail_max: int = settings.CIRCUIT_BREAKER_FAIL_MAX,
    reset_timeout: int = settings.CIRCUIT_BREAKER_RESET_TIMEOUT,
) -> pybreaker.CircuitBreaker:
    """Create an isolated PyBreaker instance for hotel_api requests."""
    return pybreaker.CircuitBreaker(
        fail_max=fail_max,
        reset_timeout=reset_timeout,
        name="hotel_api_breaker",
    )


hotel_api_breaker = create_hotel_api_breaker()


def _resolve_hotel_dates(
    checkin: Optional[str],
    checkout: Optional[str],
) -> tuple[Optional[str], Optional[str], bool]:
    """Return valid (check_in, check_out, dates_assumed) ISO strings for hotel_api queries."""
    ci_raw = (checkin or "").strip()
    co_raw = (checkout or "").strip()
    if ci_raw and co_raw:
        try:
            ci_d = datetime.strptime(ci_raw[:10], "%Y-%m-%d").date()
            co_d = datetime.strptime(co_raw[:10], "%Y-%m-%d").date()
            if co_d > ci_d:
                return ci_d.isoformat(), co_d.isoformat(), False
        except ValueError:
            pass
    if ci_raw and not co_raw:
        try:
            ci_d = datetime.strptime(ci_raw[:10], "%Y-%m-%d").date()
            return ci_d.isoformat(), (ci_d + timedelta(days=1)).isoformat(), True
        except ValueError:
            pass
    today_vn = datetime.now(_VN_TZ).date()
    tomorrow = today_vn + timedelta(days=1)
    return tomorrow.isoformat(), (tomorrow + timedelta(days=1)).isoformat(), True


_QUERY_DRIVEN_URL_PATH_MARKERS = (
    "/search",
    "/searchresults",
    "/travel/hotels",
    "/hotel-search",
    "/hotels/list",
    "/result",
)


def _compact_booking_url(raw_url: str) -> str:
    """Strip long OTA tracking query strings (>120 chars) on direct property pages (Issue 88).

    Preserves query strings on query-driven search endpoints (e.g., `/search?text=...`)
    so fallback search deep links never break into bare homepage links.
    """
    url = str(raw_url or "").strip()
    if len(url) > 120 and "?" in url:
        path_lower = urlsplit(url).path.lower()
        if any(marker in path_lower for marker in _QUERY_DRIVEN_URL_PATH_MARKERS):
            return url
        return url.split("?", 1)[0]
    return url


def _serialize_hotel_listing(
    item: Any,
    *,
    include_booking_url: bool = True,
) -> Dict[str, Any]:
    """Convert a hotel_api.HotelListing into a compact token-efficient dict (Issues 88, 91)."""
    entry: Dict[str, Any] = {}
    prov = getattr(item, "provider", None)
    hid = getattr(item, "hotel_id", None)
    if prov:
        entry["provider"] = prov
    if hid:
        entry["hotel_id"] = str(hid)
    if prov and hid:
        entry["place_ref_id"] = f"{str(prov).strip().lower()}:{str(hid).strip()}"
    if getattr(item, "name", None):
        entry["name"] = item.name
    if getattr(item, "address", None):
        entry["address"] = item.address
    if getattr(item, "latitude", None) is not None and getattr(item, "longitude", None) is not None:
        entry["lat"] = item.latitude
        entry["lng"] = item.longitude
    if getattr(item, "star_rating", None) is not None:
        entry["star_rating"] = item.star_rating
    if getattr(item, "rating", None) is not None:
        entry["rating"] = item.rating
        if getattr(item, "rating_scale", None) is not None:
            entry["rating_scale"] = item.rating_scale
    if getattr(item, "review_count", None) is not None:
        entry["review_count"] = item.review_count
    if getattr(item, "price_per_night", None) is not None:
        entry["price_per_night"] = item.price_per_night
    if getattr(item, "total_price", None) is not None:
        entry["total_price"] = item.total_price
    if "price_per_night" in entry or "total_price" in entry:
        entry["currency"] = getattr(item, "currency", "VND") or "VND"
    if getattr(item, "is_available", None) is not None:
        entry["is_available"] = item.is_available
    if getattr(item, "available_rooms", None) is not None:
        entry["available_rooms"] = item.available_rooms
    if include_booking_url and getattr(item, "booking_url", None):
        entry["booking_url"] = _compact_booking_url(item.booking_url)
    if getattr(item, "phone", None):
        entry["phone"] = item.phone
    if getattr(item, "website", None):
        entry["website"] = item.website
    raw_ci_time = getattr(item, "check_in_time", None)
    raw_co_time = getattr(item, "check_out_time", None)
    schedule = getattr(item, "schedule", None)
    if isinstance(raw_ci_time, str) and raw_ci_time.strip():
        entry["check_in_time"] = raw_ci_time.strip()
    elif schedule is not None and isinstance(getattr(schedule, "check_in_time", None), str):
        entry["check_in_time"] = schedule.check_in_time.strip()
    if isinstance(raw_co_time, str) and raw_co_time.strip():
        entry["check_out_time"] = raw_co_time.strip()
    elif schedule is not None and isinstance(getattr(schedule, "check_out_time", None), str):
        entry["check_out_time"] = schedule.check_out_time.strip()
    if schedule is not None and isinstance(getattr(schedule, "is_default_time", None), bool):
        entry["check_in_out_is_default"] = schedule.is_default_time
    elif "check_in_time" in entry or "check_out_time" in entry:
        entry["check_in_out_is_default"] = False
    raw_amenities = getattr(item, "amenities", None)
    if isinstance(raw_amenities, list) and raw_amenities:
        clean_amenities = [str(a).strip() for a in raw_amenities if isinstance(a, str) and a.strip()][:8]
        if clean_amenities:
            entry["amenities"] = clean_amenities
    q_score = getattr(item, "quality_score", None)
    if isinstance(q_score, (int, float)):
        entry["quality_score"] = round(float(q_score), 1)
    return entry


def _serialize_hotel_detail(detail: Any, *, max_reviews: int = 5) -> Dict[str, Any]:
    """Convert a hotel_api.HotelDetail into a compact dict for LLM responses (Issues 83, 91)."""
    rooms_out: List[Dict[str, Any]] = []
    for rm in (getattr(detail, "rooms", None) or [])[:8]:
        rooms_out.append(
            {
                "name": getattr(rm, "name", None),
                "available_rooms": getattr(rm, "available_rooms", None),
                "is_available": getattr(rm, "is_available", None),
                "price_per_night": getattr(rm, "price_per_night", None),
                "total_price": getattr(rm, "total_price", None),
                "currency": getattr(rm, "currency", "VND") or "VND",
                "breakfast_included": getattr(rm, "breakfast_included", None),
                "refundable": getattr(rm, "refundable", None),
            }
        )

    offers_out: List[Dict[str, Any]] = []
    for offer in (getattr(detail, "booking_offers", None) or [])[:6]:
        offers_out.append(
            {
                "partner": getattr(offer, "partner", None),
                "url": getattr(offer, "url", None),
                "price": getattr(offer, "price", None),
                "currency": getattr(offer, "currency", "VND") or "VND",
            }
        )

    reviews_out: Optional[Dict[str, Any]] = None
    raw_reviews = getattr(detail, "reviews", None)
    if raw_reviews is not None:
        rev_items: List[Dict[str, Any]] = []
        for rev in (getattr(raw_reviews, "items", None) or [])[: max(1, min(5, max_reviews))]:
            text = str(getattr(rev, "text", "") or "").strip()
            if not text:
                continue
            rev_items.append(
                {
                    "source": getattr(rev, "source", None),
                    "author": getattr(rev, "author", None),
                    "rating": getattr(rev, "rating", None),
                    "scale": getattr(rev, "scale", None),
                    "date": getattr(rev, "date", None),
                    "text": text[:220],
                }
            )
        reviews_out = {
            "score": getattr(raw_reviews, "score", None),
            "scale": getattr(raw_reviews, "scale", None),
            "count": getattr(raw_reviews, "count", None),
            "highlights": list(getattr(raw_reviews, "highlights", None) or [])[:3],
            "items": rev_items,
        }

    schedule = getattr(detail, "schedule", None)
    ci_time = getattr(detail, "check_in_time", None)
    if not (isinstance(ci_time, str) and ci_time.strip()):
        ci_time = getattr(schedule, "check_in_time", None) if schedule is not None else None
    ci_time_clean = ci_time.strip() if isinstance(ci_time, str) and ci_time.strip() else None

    co_time = getattr(detail, "check_out_time", None)
    if not (isinstance(co_time, str) and co_time.strip()):
        co_time = getattr(schedule, "check_out_time", None) if schedule is not None else None
    co_time_clean = co_time.strip() if isinstance(co_time, str) and co_time.strip() else None

    is_default_time: Optional[bool] = None
    if schedule is not None and isinstance(getattr(schedule, "is_default_time", None), bool):
        is_default_time = schedule.is_default_time
    elif ci_time_clean or co_time_clean:
        is_default_time = False

    raw_amenities = getattr(detail, "amenities", None)
    clean_amenities = (
        [str(a).strip() for a in raw_amenities if isinstance(a, str) and a.strip()][:8]
        if isinstance(raw_amenities, list)
        else []
    )

    out: Dict[str, Any] = {
        "found": True,
        "source": "hotel_api",
        "provider": getattr(detail, "provider", None),
        "hotel_id": getattr(detail, "hotel_id", None),
        "name": getattr(detail, "name", None),
        "address": getattr(detail, "address", None),
        "phone": getattr(detail, "phone", None),
        "website": getattr(detail, "website", None),
        "booking_url": getattr(detail, "booking_url", "") or "",
        "rooms": rooms_out,
        "booking_offers": offers_out,
        "reviews": reviews_out,
        "note": (
            "Giá phòng và số phòng trống là ảnh chụp thời điểm hiện tại từ OTA; "
            "giờ nhận/trả phòng và tiện nghi cần xác nhận lại qua link đặt phòng hoặc SĐT trước khi thanh toán."
        ),
    }
    if ci_time_clean:
        out["check_in_time"] = ci_time_clean
    if co_time_clean:
        out["check_out_time"] = co_time_clean
    if is_default_time is not None:
        out["check_in_out_is_default"] = is_default_time
    if clean_amenities:
        out["amenities"] = clean_amenities
    return out

CustomScraperCallable = Callable[
    [POIItem, Optional[str], Optional[str], int],
    Awaitable[List[ProviderBookingLink]],
]

_LODGING_PRICE_BY_LEVEL: Dict[int, Decimal] = {
    0: Decimal("300000"),
    1: Decimal("450000"),
    2: Decimal("850000"),
    3: Decimal("1600000"),
    4: Decimal("3200000"),
}

_TOUR_PRICE_BY_LEVEL: Dict[int, Decimal] = {
    0: Decimal("0"),
    1: Decimal("150000"),
    2: Decimal("450000"),
    3: Decimal("850000"),
    4: Decimal("1500000"),
}


def estimate_lodging_nightly_vnd(price_level: Optional[int]) -> Decimal:
    """Map 0-4 price_level to realistic Vietnam/ASEAN nightly hotel price in VND."""
    level = price_level if price_level in _LODGING_PRICE_BY_LEVEL else 2
    return _LODGING_PRICE_BY_LEVEL[level]


def estimate_tour_ticket_vnd(price_level: Optional[int]) -> Decimal:
    """Map 0-4 price_level to realistic Klook / attraction ticket price in VND."""
    level = price_level if price_level in _TOUR_PRICE_BY_LEVEL else 2
    return _TOUR_PRICE_BY_LEVEL[level]


def build_lodging_provider_links(
    hotel_name: str,
    address: Optional[str] = None,
    base_nightly_vnd: Optional[Decimal] = None,
    checkin: Optional[str] = None,
    checkout: Optional[str] = None,
    guests: int = 2,
    live_google_price_vnd: Optional[Decimal] = None,
) -> List[ProviderBookingLink]:
    """
    Generate keyless booking deep-links across 9 major OTAs without fabricating fake OTA prices.

    Only populates `estimated_price_vnd` when an actual live quote exists (`live_google_price_vnd`);
    all other OTA deep links return `estimated_price_vnd=None` and `is_live_price=False`.
    """
    del base_nightly_vnd
    search_term = f"{hotel_name} {address}".strip() if address else hotel_name
    q = quote_plus(search_term)
    name_q = quote_plus(hotel_name)
    date_params = f"&checkin={checkin}&checkout={checkout}" if checkin and checkout else ""

    providers = [
        (
            "agoda",
            "Agoda",
            f"https://www.agoda.com/search?text={name_q}&adults={guests}{date_params}",
        ),
        (
            "booking_com",
            "Booking.com",
            f"https://www.booking.com/searchresults.html?ss={q}&group_adults={guests}{date_params}",
        ),
        (
            "airbnb",
            "Airbnb",
            f"https://www.airbnb.com/s/{name_q}/homes?adults={guests}{date_params}",
        ),
        (
            "trip_com",
            "Trip.com",
            f"https://www.trip.com/hotels/list?keyword={name_q}",
        ),
        (
            "hotels_com",
            "Hotels.com",
            f"https://www.hotels.com/Hotel-Search?destination={q}&adults={guests}",
        ),
        (
            "expedia",
            "Expedia",
            f"https://www.expedia.com/Hotel-Search?destination={q}&adults={guests}",
        ),
        (
            "trivago",
            "Trivago",
            f"https://www.trivago.com/en-US/srl?searchQuery={name_q}",
        ),
        (
            "google_hotels",
            "Google Hotels",
            f"https://www.google.com/travel/hotels?q={q}",
        ),
        (
            "tripadvisor",
            "TripAdvisor",
            f"https://www.tripadvisor.com/Search?q={name_q}",
        ),
    ]

    links: List[ProviderBookingLink] = []
    for code, display_name, url in providers:
        if code == "google_hotels" and live_google_price_vnd is not None:
            price: Optional[Decimal] = live_google_price_vnd
            is_live = True
        else:
            price = None
            is_live = False
        links.append(
            ProviderBookingLink(
                provider=code,
                display_name=display_name,
                booking_url=url,
                estimated_price_vnd=price,
                is_live_price=is_live,
            )
        )
    return links


def build_tour_provider_links(
    activity_name: str,
    destination: Optional[str] = None,
    base_ticket_vnd: Optional[Decimal] = None,
) -> List[ProviderBookingLink]:
    """Generate keyless booking deep-links for Klook, TripAdvisor, and 12Go Asia (no fake prices)."""
    del base_ticket_vnd
    search_term = f"{activity_name} {destination}".strip() if destination else activity_name
    q = quote_plus(search_term)
    dest_q = quote_plus(destination or activity_name)

    return [
        ProviderBookingLink(
            provider="klook",
            display_name="Klook",
            booking_url=f"https://www.klook.com/en-US/search/result/?query={q}",
            estimated_price_vnd=None,
            is_live_price=False,
        ),
        ProviderBookingLink(
            provider="tripadvisor",
            display_name="TripAdvisor Attractions",
            booking_url=f"https://www.tripadvisor.com/Search?q={q}",
            estimated_price_vnd=None,
            is_live_price=False,
        ),
        ProviderBookingLink(
            provider="12go_asia",
            display_name="12Go Asia (Transit & Transfers)",
            booking_url=f"https://12go.asia/en/travel/{dest_q}",
            estimated_price_vnd=None,
            is_live_price=False,
        ),
    ]


def _can_query_live_places(places_service: Any) -> bool:
    """Return True when official Google Places key is set or GG_Place web client is active."""
    api_key = getattr(places_service, "api_key", None)
    has_api_key = api_key is not None and bool(str(api_key).strip())
    use_web = getattr(places_service, "use_web_client", False) is True
    return has_api_key or use_web


def _extract_live_price_vnd(place: POIItem) -> Optional[Decimal]:
    """Parse positive live VND price from POI metadata if available."""
    raw_val = (place.metadata or {}).get("parsed_price_vnd")
    if raw_val is None or not str(raw_val).strip():
        return None
    try:
        parsed = Decimal(str(raw_val).strip())
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed > Decimal("0") else None


def _resolve_hotel_enrichment(
    place: POIItem,
) -> tuple[Optional[Decimal], bool, List[str], Optional[str]]:
    """Extract strictly real live nightly price, amenities, and star label (zero fabricated tables)."""
    live_price = _extract_live_price_vnd(place)
    is_live_price = live_price is not None

    raw_amenities = (place.metadata or {}).get("amenities")
    amenities = (
        [str(item).strip() for item in raw_amenities if str(item).strip()]
        if isinstance(raw_amenities, list)
        else []
    )

    raw_stars = (place.metadata or {}).get("stars")
    stars = str(raw_stars).strip() if raw_stars is not None and str(raw_stars).strip() else None
    return live_price, is_live_price, amenities, stars


class ExternalTravelService:
    """
    3-Layer Zero-Cost Adapter integrating Lodging (Agoda, Booking.com, Airbnb, Trip.com,
    Expedia, Hotels.com, Trivago, Google Hotels, TripAdvisor) and Tours/Transit (Klook,
    TripAdvisor, 12Go Asia) on top of GooglePlacesService with:
      - Live keyless GG_Place web data when GOOGLE_PLACES_API_KEY is empty and GMAPS_WEB_ENABLED=True
      - Deterministic fallback when web client is disabled/offline
      - Optional `custom_scraper_fn` hook so the Team Leader can plug in a scraper or
        reverse-API provider without changing API contracts (TASK-206).
    """

    def __init__(
        self,
        places_service: Optional[GooglePlacesService] = None,
        custom_scraper_fn: Optional[CustomScraperCallable] = None,
        hotel_client: Optional[Any] = None,
        hotel_breaker: Optional[pybreaker.CircuitBreaker] = None,
        use_hotel_api: Optional[bool] = None,
    ):
        self.places_service = places_service or GooglePlacesService()
        self.custom_scraper_fn = custom_scraper_fn
        self._hotel_client = hotel_client
        self.hotel_breaker = hotel_breaker or hotel_api_breaker
        self.use_hotel_api = bool(
            settings.HOTEL_API_ENABLED if use_hotel_api is None else use_hotel_api
        )

    def _get_hotel_client(self) -> Optional[Any]:
        """Lazily initialize HotelClient when hotel_api is enabled and importable."""
        if self._hotel_client is not None:
            return self._hotel_client
        if not self.use_hotel_api or HotelClient is None:
            return None
        self._hotel_client = HotelClient(timeout=settings.HOTEL_API_TIMEOUT)
        return self._hotel_client

    async def _fallback_places_hotels_dict(
        self,
        *,
        destination: str,
        checkin: Optional[str],
        checkout: Optional[str],
        guests: int,
        min_rating: Optional[float],
        center_lat: Optional[float],
        center_lng: Optional[float],
        max_distance_km: Optional[float],
        limit: int,
        fallback_reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Fail-open fallback to Google Places / GG_Place lodging search (never fabricates rates)."""
        radius_m = (
            max(500, min(50000, int(round(max_distance_km * 1000))))
            if max_distance_km is not None and max_distance_km > 0
            else 10000
        )
        places_min_rating = (
            round(min_rating / 2.0, 2)
            if min_rating is not None and min_rating > 5.0
            else min_rating
        )
        try:
            resp = await self.search_hotels(
                query=destination,
                lat=center_lat,
                lng=center_lng,
                radius=radius_m,
                min_rating=places_min_rating,
                checkin=checkin,
                checkout=checkout,
                guests=max(1, guests),
            )
        except Exception as exc:
            logger.warning("Places fallback hotel search failed for %s: %s", destination, exc)
            return {
                "source": "unavailable",
                "total": 0,
                "hotels": [],
                "fallback_reason": fallback_reason or str(exc),
                "note": "Không thể tra cứu danh sách khách sạn lúc này.",
            }

        hotels_out: List[Dict[str, Any]] = []
        for idx, item in enumerate(resp.hotels[: max(1, min(10, limit))]):
            nightly = float(item.estimated_nightly_vnd) if item.estimated_nightly_vnd is not None else None
            entry: Dict[str, Any] = {
                "provider": "google_places",
                "hotel_id": item.place.place_id,
                "place_id": item.place.place_id,
                "name": item.place.name,
                "price_per_night": nightly,
                "currency": item.currency,
            }
            if item.place.address:
                entry["address"] = item.place.address
            if item.place.lat is not None and item.place.lng is not None:
                entry["lat"] = item.place.lat
                entry["lng"] = item.place.lng
            if item.place.rating is not None:
                entry["rating"] = item.place.rating
                entry["rating_scale"] = 5.0
            if item.place.user_ratings_total is not None:
                entry["review_count"] = item.place.user_ratings_total
            if item.stars:
                entry["stars"] = item.stars
            if idx < 3 and item.provider_links:
                entry["booking_url"] = _compact_booking_url(item.provider_links[0].booking_url)
            hotels_out.append(entry)
        return {
            "source": "places_fallback",
            "total": len(hotels_out),
            "hotels": hotels_out,
            "fallback_reason": fallback_reason,
            "note": (
                "Đang dùng dữ liệu địa điểm dự phòng (chưa có báo giá phòng/trạng thái trống trực tiếp "
                "từ OTA); vui lòng kiểm tra giá và phòng trống qua link đặt phòng."
            ),
        }

    async def search_hotels_live(
        self,
        destination: str,
        *,
        checkin: Optional[str] = None,
        checkout: Optional[str] = None,
        guests: int = 2,
        children: int = 0,
        rooms: int = 1,
        max_price_vnd: Optional[float] = None,
        min_rating: Optional[float] = None,
        min_stars: Optional[float] = None,
        available_only: bool = False,
        keyword: Optional[str] = None,
        homestay_only: bool = False,
        property_type: Optional[str] = None,
        center_lat: Optional[float] = None,
        center_lng: Optional[float] = None,
        max_distance_km: Optional[float] = None,
        limit: int = 8,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Search live hotels/homestays via fast HTTP hotel_api v2 (Google Hotels/Agoda/iVIVU/Airbnb) with fail-open Places fallback."""
        clean_dest = (destination or "").strip()
        if not clean_dest:
            raise ValueError("destination must be a non-empty string.")

        eff_guests = max(1, min(100, int(guests)))
        eff_children = max(0, min(50, int(children)))
        eff_rooms = max(1, min(30, int(rooms)))
        eff_limit = max(1, min(10, int(limit)))
        eff_timeout = float(timeout if timeout is not None else settings.HOTEL_API_TIMEOUT)
        eff_ci, eff_co, dates_assumed = _resolve_hotel_dates(checkin, checkout)

        prop_lower = (property_type or "").strip().lower()
        want_airbnb = bool(homestay_only) or any(
            tok in prop_lower
            for tok in ("homestay", "villa", "apartment", "bungalow", "căn hộ", "biệt thự", "airbnb")
        )
        providers = (
            ["airbnb", "google_hotels", "agoda", "ivivu"]
            if want_airbnb
            else ["google_hotels", "agoda", "ivivu"]
        )

        # Normalize rating to hotel_api's 10-point scale (e.g. 4.2/5 -> 8.4/10).
        norm_min_rating: Optional[float] = None
        if min_rating is not None:
            r_val = float(min_rating)
            if r_val > 0:
                norm_min_rating = round(r_val * 2.0, 2) if r_val <= 5.0 else min(10.0, r_val)

        eff_min_stars: Optional[float] = None
        if min_stars is not None:
            s_val = float(min_stars)
            if 0.0 < s_val <= 5.0:
                eff_min_stars = round(s_val, 1)

        clean_kw = (keyword or "").strip() or None
        if clean_kw is None and prop_lower and not homestay_only and prop_lower not in ("hotel", "khách sạn"):
            clean_kw = prop_lower

        cache = cache_service._get_active_cache()
        cache_key = cache_service.build_cache_key(
            "hotel_api_search",
            dest=clean_dest.lower(),
            ci=eff_ci,
            co=eff_co,
            adults=eff_guests,
            children=eff_children,
            rooms=eff_rooms,
            providers=",".join(providers),
            max_price=int(max_price_vnd) if max_price_vnd is not None else None,
            min_rating=norm_min_rating,
            min_stars=eff_min_stars,
            avail=available_only,
            kw=clean_kw.lower() if clean_kw else None,
            clat=round(center_lat, 3) if center_lat is not None else None,
            clng=round(center_lng, 3) if center_lng is not None else None,
            dist=round(max_distance_km, 2) if max_distance_km is not None else None,
            limit=eff_limit,
            dedup=True,
        )
        try:
            cached = await cache.get(cache_key)
            if isinstance(cached, dict) and cached.get("hotels"):
                return {**cached, "cached": True}
        except Exception as exc:
            logger.debug("Hotel cache read skipped: %s", exc)

        client = self._get_hotel_client()
        if client is None or HotelSearchQuery is None or HotelSearchFilter is None:
            return await self._fallback_places_hotels_dict(
                destination=clean_dest,
                checkin=checkin,
                checkout=checkout,
                guests=eff_guests,
                min_rating=min_rating,
                center_lat=center_lat,
                center_lng=center_lng,
                max_distance_km=max_distance_km,
                limit=eff_limit,
                fallback_reason="hotel_api_unavailable",
            )

        filter_kwargs: Dict[str, Any] = {}
        if max_price_vnd is not None and max_price_vnd > 0:
            filter_kwargs["max_price"] = float(max_price_vnd)
        if norm_min_rating is not None:
            filter_kwargs["min_rating"] = norm_min_rating
        if eff_min_stars is not None:
            filter_kwargs["min_stars"] = eff_min_stars
        if available_only:
            filter_kwargs["available_only"] = True
        if clean_kw:
            filter_kwargs["keyword"] = clean_kw
        if center_lat is not None and center_lng is not None and max_distance_km is not None and max_distance_km > 0:
            filter_kwargs["center_lat"] = float(center_lat)
            filter_kwargs["center_lon"] = float(center_lng)
            filter_kwargs["max_distance_km"] = float(max_distance_km)

        search_filter = HotelSearchFilter(**filter_kwargs) if filter_kwargs else None
        query_obj = HotelSearchQuery(
            destination=clean_dest,
            check_in=eff_ci,
            check_out=eff_co,
            adults=eff_guests,
            children=eff_children,
            rooms=eff_rooms,
            currency="VND",
            locale="vi-vn",
            limit=10,
            max_pages=1,
            sort_by="price_asc" if max_price_vnd is not None else "quality_desc",
            filters=search_filter,
        )

        async def _run_hotel_search() -> List[Any]:
            return await asyncio.to_thread(
                client.search,
                query_obj,
                providers=providers,
                deduplicate=True,
            )

        try:
            listings = await call_with_breaker(
                self.hotel_breaker,
                _run_hotel_search,
                timeout=eff_timeout,
            )
        except Exception as exc:
            logger.warning(
                "hotel_api search failed for '%s' (%s); failing open to Places search.",
                clean_dest,
                exc,
            )
            return await self._fallback_places_hotels_dict(
                destination=clean_dest,
                checkin=checkin,
                checkout=checkout,
                guests=eff_guests,
                min_rating=min_rating,
                center_lat=center_lat,
                center_lng=center_lng,
                max_distance_km=max_distance_km,
                limit=eff_limit,
                fallback_reason=f"hotel_api_error: {type(exc).__name__}",
            )

        serialized = [
            _serialize_hotel_listing(it, include_booking_url=(idx < 3))
            for idx, it in enumerate((listings or [])[:eff_limit])
        ]
        if not serialized:
            return await self._fallback_places_hotels_dict(
                destination=clean_dest,
                checkin=checkin,
                checkout=checkout,
                guests=eff_guests,
                min_rating=min_rating,
                center_lat=center_lat,
                center_lng=center_lng,
                max_distance_km=max_distance_km,
                limit=eff_limit,
                fallback_reason="hotel_api_empty",
            )

        payload: Dict[str, Any] = {
            "source": "hotel_api",
            "providers_queried": providers,
            "destination": clean_dest,
            "check_in": eff_ci,
            "check_out": eff_co,
            "dates_assumed": dates_assumed,
            "guests": eff_guests,
            "children": eff_children,
            "rooms": eff_rooms,
            "total": len(serialized),
            "hotels": serialized,
            "note": (
                "Giá và phòng trống là ảnh chụp thời điểm hiện tại từ OTA; "
                "cần xác nhận lại qua link đặt phòng trước khi chốt. "
                "Với kết quả từ Agoda hoặc theo tên khách sạn, có thể gọi `inspect_hotel` để xem chi tiết loại phòng, giờ nhận/trả phòng và SĐT."
            ),
        }
        try:
            await cache.set(cache_key, payload, ttl=settings.HOTEL_API_CACHE_TTL)
        except Exception as exc:
            logger.debug("Hotel cache write skipped: %s", exc)
        return payload

    async def inspect_hotel(
        self,
        *,
        agoda_hotel_id: Optional[str] = None,
        hotel_name: Optional[str] = None,
        destination: str = "",
        check_in: Optional[str] = None,
        check_out: Optional[str] = None,
        adults: int = 2,
        children: int = 0,
        rooms: int = 1,
        max_reviews: int = 5,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Fetch live room-type offers, check-in/out times, contact phone/website, OTA links, and reviews."""
        clean_id = (agoda_hotel_id or "").strip() or None
        clean_name = (hotel_name or "").strip() or None
        clean_dest = (destination or "").strip()
        if not clean_id and not clean_name:
            raise ValueError("Provide either `agoda_hotel_id` or `hotel_name`.")

        eff_adults = max(1, min(100, int(adults)))
        eff_children = max(0, min(50, int(children)))
        eff_rooms = max(1, min(30, int(rooms)))
        eff_timeout = float(timeout if timeout is not None else settings.HOTEL_API_TIMEOUT)
        eff_ci, eff_co, dates_assumed = _resolve_hotel_dates(check_in, check_out)

        cache = cache_service._get_active_cache()
        cache_key = cache_service.build_cache_key(
            "hotel_api_inspect",
            aid=clean_id,
            name=clean_name.lower() if clean_name else None,
            dest=clean_dest.lower() if clean_dest else None,
            ci=eff_ci,
            co=eff_co,
            adults=eff_adults,
            children=eff_children,
            rooms=eff_rooms,
        )
        try:
            cached = await cache.get(cache_key)
            if isinstance(cached, dict) and cached.get("found"):
                return {**cached, "cached": True}
        except Exception as exc:
            logger.debug("Hotel inspect cache read skipped: %s", exc)

        client = self._get_hotel_client()
        if client is None:
            return {
                "found": False,
                "source": "unavailable",
                "note": "Dịch vụ tra cứu chi tiết phòng khách sạn hiện không khả dụng.",
            }

        def _sync_inspect() -> Optional[Any]:
            if clean_id:
                detail_obj = client.inspect_hotel(
                    clean_id,
                    destination=clean_dest,
                    check_in=eff_ci,
                    check_out=eff_co,
                    adults=eff_adults,
                    rooms=eff_rooms,
                    locale="vi-vn",
                )
                # HotelClient.inspect_hotel drops contact.check_in_time/check_out_time/amenities;
                # enrich from cached find_contact() when missing (Issue 91).
                if detail_obj is not None and (
                    not isinstance(getattr(detail_obj, "check_in_time", None), str)
                    or not isinstance(getattr(detail_obj, "check_out_time", None), str)
                ):
                    d_name = getattr(detail_obj, "name", None)
                    if isinstance(d_name, str) and d_name.strip() and callable(getattr(client, "find_contact", None)):
                        try:
                            contact = client.find_contact(d_name, destination=clean_dest, locale="vi-vn")
                            if contact is not None:
                                c_ci = getattr(contact, "check_in_time", None)
                                c_co = getattr(contact, "check_out_time", None)
                                if isinstance(c_ci, str) and c_ci.strip() and not getattr(detail_obj, "check_in_time", None):
                                    detail_obj.check_in_time = c_ci.strip()
                                if isinstance(c_co, str) and c_co.strip() and not getattr(detail_obj, "check_out_time", None):
                                    detail_obj.check_out_time = c_co.strip()
                                c_sched = getattr(contact, "schedule", None)
                                if c_sched is not None and getattr(detail_obj, "schedule", None) is None:
                                    detail_obj.schedule = c_sched
                                c_am = getattr(contact, "amenities", None)
                                if isinstance(c_am, list) and c_am and not getattr(detail_obj, "amenities", None):
                                    detail_obj.amenities = c_am
                        except Exception:
                            pass
                return detail_obj

            # Lookup by hotel_name: prefer HotelClient.lookup_hotel() which preserves check-in/out & multi-OTA rooms
            lookup_fn = getattr(client, "lookup_hotel", None)
            if callable(lookup_fn) and clean_name:
                try:
                    looked_up = lookup_fn(
                        clean_name,
                        destination=clean_dest,
                        check_in=eff_ci,
                        check_out=eff_co,
                        adults=eff_adults,
                        children=eff_children,
                        rooms=eff_rooms,
                        currency="VND",
                        locale="vi-vn",
                        providers=["google_hotels", "agoda", "ivivu"],
                        reviews_limit=max_reviews,
                    )
                    if looked_up is not None and isinstance(getattr(looked_up, "name", None), str):
                        return looked_up
                except Exception:
                    pass

            # Fallback lookup: Google Hotels contact + optional Agoda room offers
            contact = client.find_contact(clean_name or "", destination=clean_dest, locale="vi-vn")
            if HotelSearchQuery is not None and HotelSearchFilter is not None and clean_name:
                try:
                    agoda_matches = client.search(
                        HotelSearchQuery(
                            destination=clean_dest or clean_name,
                            check_in=eff_ci,
                            check_out=eff_co,
                            adults=eff_adults,
                            children=eff_children,
                            rooms=eff_rooms,
                            currency="VND",
                            locale="vi-vn",
                            limit=5,
                            max_pages=1,
                            filters=HotelSearchFilter(keyword=clean_name),
                        ),
                        providers=["agoda"],
                    )
                    if agoda_matches:
                        top_id = str(agoda_matches[0].hotel_id)
                        rooms_list = client.get_rooms(
                            top_id,
                            check_in=eff_ci,
                            check_out=eff_co,
                            adults=eff_adults,
                            rooms=eff_rooms,
                            currency="VND",
                            locale="vi-vn",
                        )
                        if contact is not None:
                            contact.rooms = rooms_list or contact.rooms
                            if not contact.hotel_id:
                                contact.hotel_id = top_id
                        elif rooms_list:
                            return client.inspect_hotel(
                                top_id,
                                destination=clean_dest,
                                check_in=eff_ci,
                                check_out=eff_co,
                                adults=eff_adults,
                                rooms=eff_rooms,
                                locale="vi-vn",
                            )
                except Exception:
                    pass
            return contact

        async def _run_inspect() -> Optional[Any]:
            return await asyncio.to_thread(_sync_inspect)

        try:
            detail = await call_with_breaker(
                self.hotel_breaker,
                _run_inspect,
                timeout=eff_timeout,
            )
        except Exception as exc:
            logger.warning(
                "hotel_api inspect failed (id=%s, name=%s): %s",
                clean_id,
                clean_name,
                exc,
            )
            return {
                "found": False,
                "source": "unavailable",
                "error": type(exc).__name__,
                "note": (
                    "Không thể lấy chi tiết loại phòng/liên hệ trực tiếp lúc này; "
                    "bạn có thể kiểm tra trực tiếp qua link đặt phòng."
                ),
            }

        if detail is None:
            return {
                "found": False,
                "source": "hotel_api",
                "note": "Không tìm thấy thông tin chi tiết khách sạn khớp với tên/mã đã cung cấp.",
            }

        result = _serialize_hotel_detail(detail, max_reviews=max_reviews)
        result["check_in"] = eff_ci
        result["check_out"] = eff_co
        result["dates_assumed"] = dates_assumed
        try:
            await cache.set(cache_key, result, ttl=settings.HOTEL_API_CACHE_TTL)
        except Exception as exc:
            logger.debug("Hotel inspect cache write skipped: %s", exc)
        return result

    async def enrich_hotel_item_async(
        self,
        place: POIItem,
        checkin: Optional[str] = None,
        checkout: Optional[str] = None,
        guests: int = 2,
    ) -> HotelComparisonItem:
        """Convert a POIItem into a HotelComparisonItem using custom_scraper_fn or GG_Place/OTA links."""
        nightly_vnd, is_live_price, amenities, stars = _resolve_hotel_enrichment(place)

        links: Optional[List[ProviderBookingLink]] = None
        if self.custom_scraper_fn is not None:
            try:
                links = await self.custom_scraper_fn(place, checkin, checkout, guests)
            except Exception as exc:
                logger.warning(
                    "Custom scraper hook failed for %s (%s); falling back to deterministic OTA links.",
                    place.place_id,
                    exc,
                )

        if not links:
            links = build_lodging_provider_links(
                hotel_name=place.name,
                address=place.address,
                base_nightly_vnd=nightly_vnd,
                checkin=checkin,
                checkout=checkout,
                guests=guests,
                live_google_price_vnd=nightly_vnd if is_live_price else None,
            )

        return HotelComparisonItem(
            place=place,
            estimated_nightly_vnd=nightly_vnd,
            stars=stars,
            amenities=amenities,
            provider_links=links,
        )

    def enrich_hotel_item(
        self,
        place: POIItem,
        checkin: Optional[str] = None,
        checkout: Optional[str] = None,
        guests: int = 2,
    ) -> HotelComparisonItem:
        """Synchronous helper converting a POIItem into a HotelComparisonItem."""
        nightly_vnd, is_live_price, amenities, stars = _resolve_hotel_enrichment(place)
        links = build_lodging_provider_links(
            hotel_name=place.name,
            address=place.address,
            base_nightly_vnd=nightly_vnd,
            checkin=checkin,
            checkout=checkout,
            guests=guests,
            live_google_price_vnd=nightly_vnd if is_live_price else None,
        )
        return HotelComparisonItem(
            place=place,
            estimated_nightly_vnd=nightly_vnd,
            stars=stars,
            amenities=amenities,
            provider_links=links,
        )

    async def _fetch_single_hotel_poi(self, place_id: str, index: int) -> Optional[POIItem]:
        """Fetch real place details via GooglePlacesService (official or GG_Place); never fabricate."""
        del index
        if not _can_query_live_places(self.places_service):
            return None

        try:
            detail = await self.places_service.get_place_details(place_id=place_id)
            return detail.place
        except (
            pybreaker.CircuitBreakerError,
            httpx.TimeoutException,
            asyncio.TimeoutError,
            httpx.HTTPError,
            PlacesUpstreamError,
        ):
            raise
        except Exception as exc:
            logger.warning("Hotel details unavailable for %s: %s", place_id, exc)
            return None

    async def search_hotels(
        self,
        query: str = "hotel",
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        radius: int = 10000,
        min_rating: Optional[float] = None,
        checkin: Optional[str] = None,
        checkout: Optional[str] = None,
        guests: int = 2,
    ) -> HotelCompareResponse:
        """Search real hotels via GG_Place/Google Places and enrich with live data & OTA links."""
        clean_query = (query or "").strip() or "hotel"
        if not _can_query_live_places(self.places_service):
            return HotelCompareResponse(hotels=[], total=0)
        if (
            getattr(self.places_service, "use_web_client", False) is True
            and getattr(self.places_service, "web_adapter", None) is not None
        ):
            web_adapter = self.places_service.web_adapter
            breaker = getattr(self.places_service, "breaker", None)
            if isinstance(breaker, pybreaker.CircuitBreaker):
                pois = await call_with_breaker(
                    breaker,
                    web_adapter.find_hotels,
                    query=clean_query,
                    lat=lat,
                    lng=lng,
                    radius=radius,
                    min_rating=min_rating,
                    timeout=settings.GMAPS_WEB_TIMEOUT,
                )
            else:
                pois = await web_adapter.find_hotels(
                    query=clean_query,
                    lat=lat,
                    lng=lng,
                    radius=radius,
                    min_rating=min_rating,
                )
        else:
            search_resp = await self.places_service.search_places(
                keyword=clean_query,
                category="HOTEL",
                lat=lat,
                lng=lng,
                radius=radius,
            )
            pois = search_resp.results

        if min_rating is not None:
            pois = [p for p in pois if (p.rating or 0.0) >= min_rating]

        hotels = await asyncio.gather(
            *(
                self.enrich_hotel_item_async(poi, checkin=checkin, checkout=checkout, guests=guests)
                for poi in pois
            )
        )
        return HotelCompareResponse(hotels=list(hotels), total=len(hotels))

    async def compare_hotels(
        self,
        place_ids: List[str],
        checkin: Optional[str] = None,
        checkout: Optional[str] = None,
        guests: int = 2,
    ) -> HotelCompareResponse:
        """Compare 1 to 5 real hotels side-by-side with multi-OTA booking links."""
        cleaned_ids = [pid.strip() for pid in place_ids if pid and pid.strip()]
        fetched = await asyncio.gather(
            *(self._fetch_single_hotel_poi(pid, idx) for idx, pid in enumerate(cleaned_ids))
        )
        pois = [poi for poi in fetched if poi is not None]
        hotels = await asyncio.gather(
            *(
                self.enrich_hotel_item_async(poi, checkin=checkin, checkout=checkout, guests=guests)
                for poi in pois
            )
        )
        return HotelCompareResponse(hotels=list(hotels), total=len(hotels))

    async def search_tours_and_activities(
        self,
        destination: Optional[str] = None,
        keyword: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
    ) -> TourSearchResponse:
        """Search real attractions/experiences and enrich with Klook, TripAdvisor, and 12Go links."""
        search_kw = " ".join(filter(None, [keyword, destination])) or "tourist attraction"

        if not _can_query_live_places(self.places_service):
            return TourSearchResponse(results=[], total=0)

        search_resp = await self.places_service.search_places(
            keyword=search_kw,
            category="ATTRACTION",
            lat=lat,
            lng=lng,
        )
        pois = search_resp.results

        items: List[TourActivityItem] = []
        for poi in pois:
            live_ticket_vnd = _extract_live_price_vnd(poi)
            links = build_tour_provider_links(
                activity_name=poi.name,
                destination=destination or poi.address,
            )
            items.append(
                TourActivityItem(
                    place=poi,
                    estimated_ticket_vnd=live_ticket_vnd,
                    duration_hours=3.0 if (poi.price_level or 2) >= 3 else 2.0,
                    provider_links=links,
                )
            )
        return TourSearchResponse(results=items, total=len(items))
