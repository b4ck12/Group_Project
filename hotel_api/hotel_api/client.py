"""Unified HotelClient orchestrating multiple Playwright-free providers + optional Booking.com."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import logging
import time
from typing import Callable, Optional

from hotel_api.cache import TTLCache
from hotel_api.filters import filter_listings, filter_rooms, sort_listings
from hotel_api.http_client import HttpClient
from hotel_api.models import (
    HotelDetail,
    HotelListing,
    ProviderStatus,
    ReviewItem,
    RoomFilter,
    RoomOffer,
    SearchFilter,
    SearchQuery,
    SearchResponse,
)
from hotel_api.providers import (
    AgodaProvider,
    AirbnbProvider,
    BaseProvider,
    BookingProvider,
    GoogleHotelsProvider,
    TripComProvider,
)

logger = logging.getLogger("hotel_api")


class HotelClient:
    """Thread-safe, cache-enabled entry point ready for FastAPI/Django/Flask backends."""

    def __init__(
        self,
        *,
        timeout: float = 25.0,
        proxy: Optional[str] = None,
        impersonate: str = "chrome",
        cache_ttl: float = 300.0,
        cache_max_size: int = 512,
        max_retries: int = 1,
    ):
        self.http = HttpClient(
            timeout=timeout,
            impersonate=impersonate,
            proxy=proxy,
            max_retries=max_retries,
        )
        self.cache = TTLCache(default_ttl=cache_ttl, max_size=cache_max_size)
        self.providers: dict[str, BaseProvider] = {
            "agoda": AgodaProvider(self.http),
            "airbnb": AirbnbProvider(self.http),
            "booking": BookingProvider(self.http),
            "google_hotels": GoogleHotelsProvider(self.http),
            "trip_com": TripComProvider(self.http),
        }

    def available_providers(self) -> list[str]:
        return list(self.providers.keys())

    def clear_cache(self) -> None:
        self.cache.clear()

    @staticmethod
    def _search_cache_key(provider_name: str, query: SearchQuery) -> str:
        payload = {
            "provider": provider_name,
            "destination": query.destination.strip().lower(),
            "check_in": query.check_in,
            "check_out": query.check_out,
            "adults": query.adults,
            "children": query.children,
            "rooms": query.rooms,
            "currency": query.currency.upper(),
            "locale": query.locale.lower(),
            "page": query.page,
            "limit": query.limit,
            "max_pages": query.max_pages,
            "fetch_all": query.fetch_all,
            "keyword": query.filters.keyword if query.filters else None,
        }
        return "search:" + json.dumps(payload, sort_keys=True)

    def search_with_status(
        self,
        query: SearchQuery,
        *,
        providers: Optional[list[str]] = None,
        custom_filter: Optional[Callable[[HotelListing], bool]] = None,
        parallel: bool = True,
        strict: bool = False,
        use_cache: bool = True,
    ) -> SearchResponse:
        """Search across providers and return both results and per-provider diagnostics."""
        t0 = time.perf_counter()
        names = providers or ["google_hotels", "agoda", "airbnb", "trip_com"]
        for name in names:
            if name not in self.providers:
                raise ValueError(f"Unknown provider: {name!r}. Available: {self.available_providers()}")

        active_filter = query.filters
        if custom_filter is not None:
            if active_filter is None:
                active_filter = SearchFilter(custom_filter=custom_filter)
            else:
                prev_fn = active_filter.custom_filter
                combined = (
                    (lambda h: prev_fn(h) and custom_filter(h))
                    if prev_fn is not None
                    else custom_filter
                )
                active_filter = active_filter.model_copy(update={"custom_filter": combined})

        effective_query = query
        if active_filter is not None and query.limit is not None and query.limit < 50:
            effective_query = query.model_copy(update={"limit": 50})

        def _run_one(provider_name: str) -> tuple[list[HotelListing], ProviderStatus]:
            p_t0 = time.perf_counter()
            provider = self.providers[provider_name]
            cache_key = self._search_cache_key(provider_name, effective_query)
            cached_items = self.cache.get(cache_key) if use_cache else None
            was_cached = cached_items is not None
            try:
                if was_cached:
                    raw_items = list(cached_items)
                else:
                    raw_items = provider.search(effective_query)
                    if use_cache:
                        self.cache.set(cache_key, raw_items)
                items = filter_listings(raw_items, active_filter) if active_filter is not None else raw_items
                sliced = items[: query.limit] if query.limit is not None else items
                elapsed = round((time.perf_counter() - p_t0) * 1000, 2)
                return sliced, ProviderStatus(
                    provider=provider_name,
                    ok=True,
                    count=len(sliced),
                    cached=was_cached,
                    elapsed_ms=elapsed,
                )
            except Exception as exc:
                elapsed = round((time.perf_counter() - p_t0) * 1000, 2)
                logger.warning("Provider %s search failed: %s", provider_name, exc)
                if strict:
                    raise
                return [], ProviderStatus(
                    provider=provider_name,
                    ok=False,
                    count=0,
                    cached=False,
                    elapsed_ms=elapsed,
                    error=str(exc),
                )

        all_results: list[HotelListing] = []
        statuses: list[ProviderStatus] = []
        if parallel and len(names) > 1:
            with ThreadPoolExecutor(max_workers=len(names)) as pool:
                for items, st in pool.map(_run_one, names):
                    all_results.extend(items)
                    statuses.append(st)
        else:
            for name in names:
                items, st = _run_one(name)
                all_results.extend(items)
                statuses.append(st)

        sorted_results = sort_listings(all_results, query.sort_by)
        total_ms = round((time.perf_counter() - t0) * 1000, 2)
        return SearchResponse(results=sorted_results, statuses=statuses, total_elapsed_ms=total_ms)

    def search(
        self,
        query: SearchQuery,
        *,
        providers: Optional[list[str]] = None,
        custom_filter: Optional[Callable[[HotelListing], bool]] = None,
        parallel: bool = True,
        strict: bool = False,
        use_cache: bool = True,
    ) -> list[HotelListing]:
        """Search across one or more providers and return unified HotelListing objects."""
        return self.search_with_status(
            query,
            providers=providers,
            custom_filter=custom_filter,
            parallel=parallel,
            strict=strict,
            use_cache=use_cache,
        ).results

    def get_rooms(
        self,
        hotel_id: str,
        *,
        provider_name: str = "agoda",
        check_in: Optional[str] = None,
        check_out: Optional[str] = None,
        adults: int = 2,
        rooms: int = 1,
        currency: str = "VND",
        locale: str = "vi-vn",
        room_filter: Optional[RoomFilter] = None,
        use_cache: bool = True,
    ) -> list[RoomOffer]:
        """List all room types & availability for a hotel, optionally filtered."""
        provider = self.providers.get(provider_name)
        if not isinstance(provider, AgodaProvider):
            raise ValueError(f"get_rooms currently supports 'agoda', got {provider_name!r}")
        cache_key = f"rooms:{provider_name}:{hotel_id}:{check_in}:{check_out}:{adults}:{rooms}:{currency}:{locale}"
        offers = self.cache.get(cache_key) if use_cache else None
        if offers is None:
            offers = provider.get_rooms(
                hotel_id,
                check_in=check_in,
                check_out=check_out,
                adults=adults,
                rooms=rooms,
                currency=currency,
                locale=locale,
            )
            if use_cache:
                self.cache.set(cache_key, offers)
        return filter_rooms(offers, room_filter)

    def get_detail(
        self,
        provider_name: str,
        hotel_id: str,
        *,
        check_in: Optional[str] = None,
        check_out: Optional[str] = None,
        adults: int = 2,
        rooms: int = 1,
        locale: str = "vi-vn",
    ) -> HotelDetail:
        """Fetch full hotel details (phone number, website, booking links, rooms, reviews)."""
        provider = self.providers.get(provider_name)
        if provider is None:
            raise ValueError(f"Unknown provider: {provider_name!r}. Available: {self.available_providers()}")
        return provider.get_detail(
            hotel_id,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            rooms=rooms,
            locale=locale,
        )

    def get_reviews(
        self,
        provider_name: str,
        hotel_id: str,
        *,
        limit: int = 10,
        locale: str = "vi-vn",
        use_cache: bool = True,
    ) -> list[ReviewItem]:
        """Fetch real guest review texts (author, date, rating, comment) from Google Maps/Hotels or Agoda."""
        provider = self.providers.get(provider_name)
        if provider is None:
            raise ValueError(f"Unknown provider: {provider_name!r}. Available: {self.available_providers()}")
        cache_key = f"reviews:{provider_name}:{hotel_id}:{limit}:{locale}"
        items = self.cache.get(cache_key) if use_cache else None
        if items is None:
            items = provider.get_reviews(hotel_id, limit=limit, locale=locale)
            if use_cache:
                self.cache.set(cache_key, items)
        return items

    def find_contact(
        self,
        hotel_name: str,
        destination: str = "",
        locale: str = "vi-vn",
        use_cache: bool = True,
    ) -> Optional[HotelDetail]:
        """Find phone number, official website, and OTA booking links for a hotel via Google Hotels."""
        cache_key = f"contact:{hotel_name.strip().lower()}:{destination.strip().lower()}:{locale}"
        cached = self.cache.get(cache_key) if use_cache else None
        if cached is not None:
            return cached
        gh = self.providers["google_hotels"]
        assert isinstance(gh, GoogleHotelsProvider)
        detail = gh.find_contact_by_name(hotel_name, destination=destination, locale=locale)
        if use_cache and detail is not None:
            self.cache.set(cache_key, detail)
        return detail

    def inspect_hotel(
        self,
        agoda_hotel_id: str,
        *,
        destination: str = "",
        check_in: Optional[str] = None,
        check_out: Optional[str] = None,
        adults: int = 2,
        rooms: int = 1,
        locale: str = "vi-vn",
    ) -> HotelDetail:
        """All-in-one lookup combining Agoda rooms/reviews with Google Hotels contact/OTA links/reviews."""
        detail = self.get_detail(
            "agoda",
            agoda_hotel_id,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            rooms=rooms,
            locale=locale,
        )
        contact = self.find_contact(detail.name, destination=destination, locale=locale)
        if contact:
            detail.phone = detail.phone or contact.phone
            detail.website = detail.website or contact.website
            if contact.booking_offers:
                detail.booking_offers = contact.booking_offers
            if contact.reviews and contact.reviews.items:
                if detail.reviews is None:
                    detail.reviews = contact.reviews
                else:
                    detail.reviews.items = contact.reviews.items + detail.reviews.items
                    if detail.reviews.score is None and contact.reviews.score is not None:
                        detail.reviews.score = contact.reviews.score
                        detail.reviews.scale = contact.reviews.scale
                        detail.reviews.count = contact.reviews.count
        return detail

    def close(self) -> None:
        self.http.close()

    def __enter__(self) -> "HotelClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()
