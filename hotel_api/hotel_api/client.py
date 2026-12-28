"""Unified HotelClient orchestrating multiple Playwright-free providers."""
from __future__ import annotations

from typing import Callable, Optional

from hotel_api.filters import filter_listings, filter_rooms, sort_listings
from hotel_api.http_client import HttpClient
from hotel_api.models import (
    HotelDetail,
    HotelListing,
    ReviewItem,
    RoomFilter,
    RoomOffer,
    SearchFilter,
    SearchQuery,
)
from hotel_api.providers import (
    AgodaProvider,
    AirbnbProvider,
    BaseProvider,
    GoogleHotelsProvider,
    TripComProvider,
)


class HotelClient:
    """High-level entry point ready to import into any Python project.

    Usage:
        client = HotelClient()
        results = client.search(
            SearchQuery(destination="Da Nang", check_in="2027-01-15", check_out="2027-01-17")
        )
        contact = client.find_contact("Hanami Hotel Danang", destination="Da Nang")
    """

    def __init__(
        self,
        *,
        timeout: float = 25.0,
        proxy: Optional[str] = None,
        impersonate: str = "chrome",
    ):
        self.http = HttpClient(timeout=timeout, impersonate=impersonate, proxy=proxy)
        self.providers: dict[str, BaseProvider] = {
            "agoda": AgodaProvider(self.http),
            "airbnb": AirbnbProvider(self.http),
            "google_hotels": GoogleHotelsProvider(self.http),
            "trip_com": TripComProvider(self.http),
        }

    def available_providers(self) -> list[str]:
        return list(self.providers.keys())

    def search(
        self,
        query: SearchQuery,
        *,
        providers: Optional[list[str]] = None,
        custom_filter: Optional[Callable[[HotelListing], bool]] = None,
        strict: bool = False,
    ) -> list[HotelListing]:
        """Search across one or more providers and return unified HotelListing objects.

        Supports exact requested count (`query.limit` up to 500 via auto-pagination on Agoda),
        structured `query.filters`, an optional `custom_filter` predicate, and `query.sort_by`.
        If strict=False (default), a failing provider is skipped so other providers still return results.
        """
        names = providers or ["google_hotels", "agoda", "airbnb", "trip_com"]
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

        # When filtering is active, fetch a broader candidate pool per provider before post-filtering
        effective_query = query
        if active_filter is not None and query.limit < 50:
            effective_query = query.model_copy(update={"limit": 50})

        all_results: list[HotelListing] = []
        for name in names:
            provider = self.providers.get(name)
            if provider is None:
                raise ValueError(f"Unknown provider: {name!r}. Available: {self.available_providers()}")
            try:
                items = provider.search(effective_query)
                if active_filter is not None:
                    items = filter_listings(items, active_filter)
                all_results.extend(items[: query.limit])
            except Exception:
                if strict:
                    raise
        return sort_listings(all_results, query.sort_by)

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
    ) -> list[RoomOffer]:
        """List all room types & availability for a hotel, optionally filtered by breakfast/refundable/price."""
        provider = self.providers.get(provider_name)
        if not isinstance(provider, AgodaProvider):
            raise ValueError(f"get_rooms currently supports 'agoda', got {provider_name!r}")
        offers = provider.get_rooms(
            hotel_id,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            rooms=rooms,
            currency=currency,
            locale=locale,
        )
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
    ) -> list[ReviewItem]:
        """Fetch real guest review texts (author, date, rating, comment) from Google Maps/Hotels or Agoda."""
        provider = self.providers.get(provider_name)
        if provider is None:
            raise ValueError(f"Unknown provider: {provider_name!r}. Available: {self.available_providers()}")
        return provider.get_reviews(hotel_id, limit=limit, locale=locale)

    def find_contact(
        self,
        hotel_name: str,
        destination: str = "",
        locale: str = "vi-vn",
    ) -> Optional[HotelDetail]:
        """Find phone number, official website, and OTA booking links for a hotel via Google Hotels."""
        gh = self.providers["google_hotels"]
        assert isinstance(gh, GoogleHotelsProvider)
        return gh.find_contact_by_name(hotel_name, destination=destination, locale=locale)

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
        """All-in-one lookup combining:
        - ALL available room types, remaining counts, prices, breakfast/cancellation (Agoda)
        - Real guest reviews from BOTH Agoda and Google Maps/Tripadvisor
        - Real contact phone number, official website, and Booking/Agoda/Trip/Traveloka/Hotels.com links (Google Hotels)
        """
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
                    # Prepend Google Maps/Tripadvisor reviews alongside Agoda reviews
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
