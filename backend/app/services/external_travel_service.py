import asyncio
from decimal import Decimal, InvalidOperation
import logging
from typing import Any, Awaitable, Callable, Dict, List, Optional
from urllib.parse import quote_plus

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
from app.services.places_service import (
    GooglePlacesService,
    PlacesUpstreamError,
    call_with_breaker,
)

logger = logging.getLogger(__name__)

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
    ):
        self.places_service = places_service or GooglePlacesService()
        self.custom_scraper_fn = custom_scraper_fn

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
