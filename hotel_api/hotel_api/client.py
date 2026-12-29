"""Unified HotelClient orchestrating HTTP providers + CloakBrowser/Playwright headless providers."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import json
import logging
import os
import time
from typing import Callable, Optional, Union

from hotel_api.browser import BrowserConfig, BrowserEngine
from hotel_api.cache import CacheBackend, RedisCache, TTLCache
from hotel_api.filters import (
    build_all_ota_offers,
    compute_quality_score,
    filter_listings,
    filter_rooms,
    hotel_name_similarity,
    merge_listings,
    sort_listings,
)
from hotel_api.http_client import HttpClient
from hotel_api.models import (
    BookingOffer,
    HotelDetail,
    HotelListing,
    ProviderStatus,
    ReviewItem,
    ReviewSummary,
    RoomFilter,
    RoomOffer,
    SearchFilter,
    SearchQuery,
    SearchResponse,
    SourceSnapshot,
)
from hotel_api.schedule import build_stay_schedule
from hotel_api.providers import (
    AgodaBrowserProvider,
    AgodaProvider,
    AirbnbProvider,
    BaseProvider,
    BookingProvider,
    ExpediaProvider,
    GoogleHotelsProvider,
    HotelsComProvider,
    IvivuProvider,
    TravelokaProvider,
    TripAdvisorProvider,
    TripComProvider,
)

logger = logging.getLogger("hotel_api")

DEFAULT_HTTP_PROVIDERS = ["google_hotels", "agoda", "airbnb", "trip_com", "ivivu"]
DEFAULT_BROWSER_PROVIDERS = ["traveloka", "booking", "expedia", "hotels_com", "tripadvisor"]

PROVIDER_ALIASES: dict[str, str] = {
    "hotels": "hotels_com",
    "hotels.com": "hotels_com",
    "trip": "trip_com",
    "trip.com": "trip_com",
    "google": "google_hotels",
    "booking.com": "booking",
}


class HotelClient:
    """Thread-safe, cache-enabled entry point ready for FastAPI/Django/Flask/script backends."""

    def __init__(
        self,
        *,
        timeout: float = 25.0,
        proxy: Optional[str] = None,
        impersonate: str = "chrome",
        cache_ttl: float = 300.0,
        cache_max_size: int = 512,
        cache: Optional[CacheBackend] = None,
        max_retries: int = 1,
        browser_config: Optional[BrowserConfig] = None,
        browser_engine: Optional[BrowserEngine] = None,
        cloakbrowser_license_key: Optional[str] = None,
        cloakbrowser_cache_dir: Optional[str] = None,
    ):
        self.http = HttpClient(
            timeout=timeout,
            impersonate=impersonate,
            proxy=proxy,
            max_retries=max_retries,
        )
        cfg = browser_config.model_copy() if browser_config is not None else BrowserConfig()
        updates: dict[str, object] = {}
        if browser_engine is not None:
            updates["engine"] = browser_engine
        if cloakbrowser_license_key is not None:
            updates["license_key"] = cloakbrowser_license_key
        if cloakbrowser_cache_dir is not None:
            updates["cache_dir"] = cloakbrowser_cache_dir
        if proxy is not None and cfg.proxy is None:
            updates["proxy"] = proxy
        if updates:
            cfg = cfg.model_copy(update=updates)
        self.browser_config = cfg

        self.cache: CacheBackend = cache if cache is not None else TTLCache(default_ttl=cache_ttl, max_size=cache_max_size)
        self.providers: dict[str, BaseProvider] = {
            # Fast HTTP providers (curl_cffi, no browser required)
            "google_hotels": GoogleHotelsProvider(self.http, self.browser_config),
            "agoda": AgodaProvider(self.http, self.browser_config),
            "airbnb": AirbnbProvider(self.http, self.browser_config),
            "trip_com": TripComProvider(self.http, self.browser_config),
            "ivivu": IvivuProvider(self.http, self.browser_config),
            # Headless browser providers (CloakBrowser / Playwright)
            "traveloka": TravelokaProvider(self.http, self.browser_config),
            "booking": BookingProvider(self.http, self.browser_config),
            "expedia": ExpediaProvider(self.http, self.browser_config),
            "hotels_com": HotelsComProvider(self.http, self.browser_config),
            "tripadvisor": TripAdvisorProvider(self.http, self.browser_config),
            "agoda_browser": AgodaBrowserProvider(self.http, self.browser_config),
        }

    @classmethod
    def from_env(cls) -> "HotelClient":
        """Create a HotelClient configured from standard environment variables (ready for FastAPI/Django)."""
        engine_raw = os.environ.get("HOTEL_API_BROWSER_ENGINE", "auto").strip().lower()
        engine: BrowserEngine = engine_raw if engine_raw in ("auto", "cloakbrowser", "playwright") else "auto"  # type: ignore[assignment]
        cfg = BrowserConfig(
            engine=engine,
            headless=os.environ.get("HOTEL_API_HEADLESS", "1").strip() not in ("0", "false", "False"),
            license_key=os.environ.get("CLOAKBROWSER_LICENSE_KEY") or None,
            cache_dir=os.environ.get("CLOAKBROWSER_CACHE_DIR") or None,
            env_file=os.environ.get("CLOAKBROWSER_ENV_FILE") or None,
            proxy=os.environ.get("HOTEL_API_PROXY") or None,
            max_concurrent_tabs=int(os.environ.get("HOTEL_API_MAX_TABS", "4")),
            max_browser_sessions=int(os.environ.get("HOTEL_API_MAX_BROWSER_SESSIONS", "1")),
        )
        cache_ttl = float(os.environ.get("HOTEL_API_CACHE_TTL", "300.0"))
        redis_url = os.environ.get("HOTEL_API_REDIS_URL", "").strip()
        cache_backend: Optional[CacheBackend] = (
            RedisCache(redis_url, default_ttl=cache_ttl) if redis_url else None
        )
        return cls(
            timeout=float(os.environ.get("HOTEL_API_TIMEOUT", "25.0")),
            proxy=os.environ.get("HOTEL_API_PROXY") or None,
            cache_ttl=cache_ttl,
            cache=cache_backend,
            browser_config=cfg,
        )

    def available_providers(self) -> list[str]:
        return list(self.providers.keys())

    def http_providers(self) -> list[str]:
        return [name for name, p in self.providers.items() if not p.is_browser_provider]

    def browser_providers(self) -> list[str]:
        return [name for name, p in self.providers.items() if p.is_browser_provider]

    def resolve_provider_name(self, name: str) -> str:
        key = name.strip().lower()
        resolved = PROVIDER_ALIASES.get(key, key)
        if resolved not in self.providers:
            raise ValueError(f"Unknown provider: {name!r}. Available: {self.available_providers()}")
        return resolved

    def resolve_provider_list(self, providers: Optional[Union[str, list[str]]]) -> list[str]:
        if providers is None:
            return list(DEFAULT_HTTP_PROVIDERS)
        if isinstance(providers, str):
            preset = providers.strip().lower()
            if preset == "all":
                return list(DEFAULT_HTTP_PROVIDERS) + list(DEFAULT_BROWSER_PROVIDERS)
            if preset == "http":
                return list(DEFAULT_HTTP_PROVIDERS)
            if preset == "browser":
                return list(DEFAULT_BROWSER_PROVIDERS)
            return [self.resolve_provider_name(preset)]
        resolved: list[str] = []
        for item in providers:
            canon = self.resolve_provider_name(item)
            if canon not in resolved:
                resolved.append(canon)
        return resolved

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

    @staticmethod
    def _prepare_filter_and_query(
        query: SearchQuery,
        custom_filter: Optional[Callable[[HotelListing], bool]],
    ) -> tuple[Optional[SearchFilter], SearchQuery]:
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
        return active_filter, effective_query

    def search_with_status(
        self,
        query: SearchQuery,
        *,
        providers: Optional[Union[str, list[str]]] = None,
        custom_filter: Optional[Callable[[HotelListing], bool]] = None,
        parallel: bool = True,
        strict: bool = False,
        use_cache: bool = True,
        deduplicate: bool = False,
        merge_similarity: float = 0.78,
        enrich: bool = False,
        enrich_limit: Optional[int] = None,
        enrich_reviews_limit: int = 5,
        enrich_sources: Optional[list[str]] = None,
    ) -> SearchResponse:
        """Search across providers and return both results and per-provider diagnostics.

        Set `deduplicate=True` to merge the same hotel across OTAs and populate per-source `sources`
        and `offers`. Set `enrich=True` to also fetch rooms, contact info, and real guest reviews.
        """
        t0 = time.perf_counter()
        names = self.resolve_provider_list(providers)
        active_filter, effective_query = self._prepare_filter_and_query(query, custom_filter)
        per_provider_filter = (
            active_filter.model_copy(update={"min_sources": None})
            if (active_filter is not None and active_filter.min_sources is not None)
            else active_filter
        )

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
                items = (
                    filter_listings(raw_items, per_provider_filter, target_currency=query.currency)
                    if per_provider_filter is not None
                    else raw_items
                )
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

        if deduplicate:
            all_results = merge_listings(
                all_results,
                similarity_threshold=merge_similarity,
                target_currency=query.currency,
            )
        if active_filter is not None and active_filter.min_sources is not None:
            all_results = [
                h for h in all_results if (len(h.sources) if h.sources else 1) >= active_filter.min_sources
            ]
        sorted_results = sort_listings(all_results, query.sort_by, target_currency=query.currency)
        if enrich and sorted_results:
            sorted_results = self.enrich_listings(
                sorted_results,
                query,
                limit=enrich_limit,
                reviews_limit=enrich_reviews_limit,
                enrich_sources=enrich_sources,
                use_cache=use_cache,
            )
            if query.sort_by == "quality_desc":
                sorted_results = sort_listings(sorted_results, "quality_desc")
        total_ms = round((time.perf_counter() - t0) * 1000, 2)
        return SearchResponse(results=sorted_results, statuses=statuses, total_elapsed_ms=total_ms)

    def enrich_listings(
        self,
        listings: list[HotelListing],
        query: SearchQuery,
        *,
        limit: Optional[int] = None,
        reviews_limit: int = 5,
        enrich_sources: Optional[list[str]] = None,
        use_cache: bool = True,
    ) -> list[HotelListing]:
        """Enrich search listings with rooms, real guest reviews, phone, website, and per-source snapshots."""
        target_count = len(listings) if limit is None else min(limit, len(listings))
        head = list(listings[:target_count])
        tail = list(listings[target_count:])
        allowed_enrich = {self.resolve_provider_name(s) for s in enrich_sources} if enrich_sources else None

        def _enrich_one(item: HotelListing) -> HotelListing:
            rooms_list = list(item.rooms)
            offers_map: dict[str, BookingOffer] = {o.partner.lower(): o for o in item.offers}
            sources_map: dict[str, SourceSnapshot] = dict(item.sources)
            if item.provider not in sources_map:
                sources_map[item.provider] = SourceSnapshot(
                    provider=item.provider,
                    hotel_id=item.hotel_id,
                    name=item.name,
                    price_per_night=item.price_per_night,
                    total_price=item.total_price,
                    currency=item.currency,
                    rating=item.rating,
                    rating_scale=item.rating_scale,
                    review_count=item.review_count,
                    star_rating=item.star_rating,
                    is_available=item.is_available,
                    available_rooms=item.available_rooms,
                    booking_url=item.booking_url,
                )
            if item.booking_url and item.provider.lower() not in offers_map:
                offers_map[item.provider.lower()] = BookingOffer(
                    partner=item.provider,
                    url=item.booking_url,
                    price=item.price_per_night,
                    currency=item.currency,
                )
            review_items: list[ReviewItem] = list(item.reviews.items) if item.reviews else []
            amenities_list = list(item.amenities)
            phone = item.phone
            website = item.website
            address = item.address
            check_in_time = item.check_in_time
            check_out_time = item.check_out_time
            rating = item.rating
            rating_scale = item.rating_scale
            review_count = item.review_count

            # 1. Provider detail for fast HTTP providers (agoda, ivivu, google_hotels, airbnb)
            prov = self.providers.get(item.provider)
            if (
                prov is not None
                and not prov.is_browser_provider
                and (allowed_enrich is None or item.provider in allowed_enrich)
            ):
                try:
                    ref = item.hotel_id if item.provider in ("agoda", "google_hotels", "airbnb") else (item.booking_url or item.hotel_id)
                    det = prov.get_detail(
                        ref,
                        check_in=query.check_in,
                        check_out=query.check_out,
                        adults=query.adults,
                        rooms=query.rooms,
                        locale=query.locale,
                    )
                    phone = phone or det.phone
                    website = website or det.website
                    address = address or det.address
                    check_in_time = check_in_time or det.check_in_time
                    check_out_time = check_out_time or det.check_out_time
                    if det.rooms:
                        rooms_list.extend(det.rooms)
                    if det.amenities:
                        amenities_list.extend(det.amenities)
                    for off in det.booking_offers:
                        offers_map.setdefault(off.partner.lower(), off)
                    if det.reviews:
                        if rating is None and det.reviews.score is not None:
                            rating = det.reviews.score
                            rating_scale = det.reviews.scale
                            review_count = det.reviews.count
                        review_items.extend(det.reviews.items)
                except Exception as exc:
                    logger.debug("enrich provider detail %s/%s failed: %s", item.provider, item.hotel_id, exc)

            # 2. Enrich contact + OTA offers + Google Maps/Tripadvisor reviews via Google Hotels
            if item.provider != "google_hotels" and (allowed_enrich is None or "google_hotels" in allowed_enrich):
                try:
                    contact = self.find_contact(
                        item.name,
                        destination=query.destination,
                        locale=query.locale,
                        use_cache=use_cache,
                    )
                    if contact:
                        phone = phone or contact.phone
                        website = website or contact.website
                        address = address or contact.address
                        check_in_time = check_in_time or contact.check_in_time
                        check_out_time = check_out_time or contact.check_out_time
                        for off in contact.booking_offers:
                            offers_map.setdefault(off.partner.lower(), off)
                        sources_map["google_hotels"] = SourceSnapshot(
                            provider="google_hotels",
                            hotel_id=contact.hotel_id,
                            name=contact.name,
                            currency=item.currency,
                            rating=contact.reviews.score if contact.reviews else None,
                            rating_scale=contact.reviews.scale if contact.reviews else 5.0,
                            review_count=contact.reviews.count if contact.reviews else None,
                            booking_url=contact.booking_url,
                        )
                        if contact.reviews:
                            if rating is None and contact.reviews.score is not None:
                                rating = contact.reviews.score
                                rating_scale = contact.reviews.scale
                                review_count = contact.reviews.count
                            review_items.extend(contact.reviews.items)
                except Exception as exc:
                    logger.debug("enrich find_contact for %s failed: %s", item.name, exc)

            # Deduplicate reviews & amenities
            seen_rev: set[str] = set()
            dedup_revs: list[ReviewItem] = []
            for rv in review_items:
                key = f"{(rv.author or '').lower()}:{rv.text[:60].lower()}"
                if key in seen_rev:
                    continue
                seen_rev.add(key)
                dedup_revs.append(rv)
                if reviews_limit > 0 and len(dedup_revs) >= reviews_limit:
                    break

            dedup_amenities = list(dict.fromkeys(a.strip() for a in amenities_list if a and a.strip()))
            sorted_offers = build_all_ota_offers(
                item.name,
                destination=query.destination,
                check_in=query.check_in,
                check_out=query.check_out,
                adults=query.adults,
                children=query.children,
                rooms=query.rooms,
                currency=query.currency,
                locale=query.locale,
                existing_offers=list(offers_map.values()),
            )
            rev_summary = (
                ReviewSummary(
                    score=rating,
                    scale=rating_scale or 10.0,
                    count=review_count or len(dedup_revs) or None,
                    items=dedup_revs,
                )
                if (rating is not None or dedup_revs)
                else None
            )
            stay_sched = build_stay_schedule(
                query.check_in,
                query.check_out,
                check_in_time=check_in_time,
                check_out_time=check_out_time,
            )
            updated = item.model_copy(
                update={
                    "phone": phone,
                    "website": website,
                    "address": address,
                    "rating": rating,
                    "rating_scale": rating_scale,
                    "review_count": review_count,
                    "offers": sorted_offers,
                    "sources": sources_map,
                    "rooms": rooms_list,
                    "reviews": rev_summary,
                    "amenities": dedup_amenities,
                    "check_in_time": check_in_time or stay_sched.check_in_time,
                    "check_out_time": check_out_time or stay_sched.check_out_time,
                    "schedule": stay_sched,
                    "quality_score": None,
                }
            )
            return updated.model_copy(update={"quality_score": compute_quality_score(updated)})

        with ThreadPoolExecutor(max_workers=min(6, max(1, len(head)))) as pool:
            enriched_head = list(pool.map(_enrich_one, head))
        return enriched_head + tail

    def search(
        self,
        query: SearchQuery,
        *,
        providers: Optional[Union[str, list[str]]] = None,
        custom_filter: Optional[Callable[[HotelListing], bool]] = None,
        parallel: bool = True,
        strict: bool = False,
        use_cache: bool = True,
        deduplicate: bool = False,
        merge_similarity: float = 0.78,
        enrich: bool = False,
        enrich_limit: Optional[int] = None,
        enrich_reviews_limit: int = 5,
        enrich_sources: Optional[list[str]] = None,
    ) -> list[HotelListing]:
        """Search across one or more providers and return unified HotelListing objects."""
        return self.search_with_status(
            query,
            providers=providers,
            custom_filter=custom_filter,
            parallel=parallel,
            strict=strict,
            use_cache=use_cache,
            deduplicate=deduplicate,
            merge_similarity=merge_similarity,
            enrich=enrich,
            enrich_limit=enrich_limit,
            enrich_reviews_limit=enrich_reviews_limit,
            enrich_sources=enrich_sources,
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
        canon = self.resolve_provider_name(provider_name)
        provider = self.providers[canon]
        cache_key = f"rooms:{canon}:{hotel_id}:{check_in}:{check_out}:{adults}:{rooms}:{currency}:{locale}"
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
        canon = self.resolve_provider_name(provider_name)
        provider = self.providers[canon]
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
        """Fetch real guest review texts (author, date, rating, comment)."""
        canon = self.resolve_provider_name(provider_name)
        provider = self.providers[canon]
        cache_key = f"reviews:{canon}:{hotel_id}:{limit}:{locale}"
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

    def lookup_hotel(
        self,
        hotel_name: str,
        *,
        destination: str = "",
        check_in: Optional[str] = None,
        check_out: Optional[str] = None,
        adults: int = 2,
        children: int = 0,
        rooms: int = 1,
        currency: str = "VND",
        locale: str = "vi-vn",
        providers: Optional[Union[str, list[str]]] = None,
        reviews_limit: int = 20,
        use_cache: bool = True,
    ) -> HotelDetail:
        """Deep multi-OTA lookup for ANY specific hotel by name (contact, OTA prices, rooms, reviews)."""
        ci = check_in or (dt.date.today() + dt.timedelta(days=7)).isoformat()
        co = check_out or (dt.date.fromisoformat(ci) + dt.timedelta(days=1)).isoformat()
        selected = self.resolve_provider_list(providers) if providers is not None else ["google_hotels", "agoda", "ivivu"]

        cache_key = f"lookup:{hotel_name.strip().lower()}:{destination.strip().lower()}:{ci}:{co}:{adults}:{rooms}:{currency}:{','.join(selected)}"
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached

        merged_name = hotel_name.strip()
        merged_id = merged_name
        merged_address: Optional[str] = None
        merged_phone: Optional[str] = None
        merged_website: Optional[str] = None
        merged_ci_time: Optional[str] = None
        merged_co_time: Optional[str] = None
        merged_url = ""
        offers_by_partner: dict[str, BookingOffer] = {}
        sources_map: dict[str, SourceSnapshot] = {}
        all_rooms: list[RoomOffer] = []
        all_amenities: list[str] = []
        all_reviews: list[ReviewItem] = []
        best_score: Optional[float] = None
        best_scale = 10.0
        best_count: Optional[int] = None

        # 1. Google Hotels contact + OTA links + Google Maps/Tripadvisor reviews
        if "google_hotels" in selected:
            try:
                contact = self.find_contact(hotel_name, destination=destination, locale=locale, use_cache=use_cache)
                if contact:
                    merged_name = contact.name or merged_name
                    merged_id = contact.hotel_id or merged_id
                    merged_address = contact.address or merged_address
                    merged_phone = contact.phone or merged_phone
                    merged_website = contact.website or merged_website
                    merged_ci_time = contact.check_in_time or merged_ci_time
                    merged_co_time = contact.check_out_time or merged_co_time
                    merged_url = contact.booking_url or merged_url
                    for off in contact.booking_offers:
                        offers_by_partner.setdefault(off.partner.lower(), off)
                    sources_map["google_hotels"] = SourceSnapshot(
                        provider="google_hotels",
                        hotel_id=contact.hotel_id,
                        name=contact.name,
                        currency=currency.upper(),
                        rating=contact.reviews.score if contact.reviews else None,
                        rating_scale=contact.reviews.scale if contact.reviews else 5.0,
                        review_count=contact.reviews.count if contact.reviews else None,
                        booking_url=contact.booking_url,
                    )
                    if contact.reviews:
                        if contact.reviews.score is not None:
                            best_score = contact.reviews.score
                            best_scale = contact.reviews.scale
                            best_count = contact.reviews.count
                        all_reviews.extend(contact.reviews.items)
                    all_amenities.extend(contact.amenities)
            except Exception as exc:
                logger.warning("lookup_hotel google_hotels failed: %s", exc)

        # 2. Search other selected providers (use hotel_name for name-searchable OTAs, destination for city-only OTAs)
        search_providers = [p for p in selected if p != "google_hotels"]
        if search_providers:
            city_only = {"ivivu", "trip_com", "agoda"}
            city_provs = [p for p in search_providers if p in city_only]
            name_provs = [p for p in search_providers if p not in city_only]

            by_prov: dict[str, list[HotelListing]] = {}
            if city_provs:
                q_city = SearchQuery(
                    destination=destination.strip() or hotel_name.strip(),
                    check_in=ci,
                    check_out=co,
                    adults=adults,
                    children=children,
                    rooms=rooms,
                    currency=currency,
                    locale=locale,
                    limit=25,
                )
                r_city = self.search_with_status(q_city, providers=city_provs, parallel=True, strict=False, use_cache=use_cache)
                for item in r_city.results:
                    by_prov.setdefault(item.provider, []).append(item)

            if name_provs:
                target_query = f"{hotel_name.strip()} {destination.strip()}".strip() if destination.strip() else hotel_name.strip()
                q_name = SearchQuery(
                    destination=target_query,
                    check_in=ci,
                    check_out=co,
                    adults=adults,
                    children=children,
                    rooms=rooms,
                    currency=currency,
                    locale=locale,
                    limit=5,
                )
                r_name = self.search_with_status(q_name, providers=name_provs, parallel=True, strict=False, use_cache=use_cache)
                for item in r_name.results:
                    by_prov.setdefault(item.provider, []).append(item)

            from hotel_api.filters import normalize_hotel_name

            dest_tokens = set(normalize_hotel_name(destination).split()) if destination.strip() else set()

            def _core_name(text: str) -> str:
                toks = [t for t in normalize_hotel_name(text).split() if t not in dest_tokens]
                return " ".join(toks) or normalize_hotel_name(text)

            target_core = _core_name(hotel_name)
            for pname, candidates in by_prov.items():
                best_item: Optional[HotelListing] = None
                best_sim = 0.0
                for c in candidates:
                    sim = hotel_name_similarity(target_core, _core_name(c.name))
                    if sim > best_sim:
                        best_sim = sim
                        best_item = c
                if best_item is None or best_sim < 0.65:
                    continue

                sources_map[pname] = SourceSnapshot(
                    provider=pname,
                    hotel_id=best_item.hotel_id,
                    name=best_item.name,
                    price_per_night=best_item.price_per_night,
                    total_price=best_item.total_price,
                    currency=best_item.currency,
                    rating=best_item.rating,
                    rating_scale=best_item.rating_scale,
                    review_count=best_item.review_count,
                    star_rating=best_item.star_rating,
                    is_available=best_item.is_available,
                    available_rooms=best_item.available_rooms,
                    booking_url=best_item.booking_url,
                )
                if best_item.booking_url:
                    offers_by_partner[pname] = BookingOffer(
                        partner=pname,
                        url=best_item.booking_url,
                        price=best_item.price_per_night,
                        currency=best_item.currency,
                        is_direct=True,
                    )
                if not merged_address and best_item.address:
                    merged_address = best_item.address
                if not merged_url and best_item.booking_url:
                    merged_url = best_item.booking_url
                if best_score is None and best_item.rating is not None:
                    best_score = best_item.rating
                    best_scale = best_item.rating_scale or 10.0
                    best_count = best_item.review_count

                # Fetch deep detail (rooms & reviews) for fast HTTP providers (and avoid launching extra browsers if not needed)
                prov_obj = self.providers.get(pname)
                if prov_obj is not None and not prov_obj.is_browser_provider:
                    target_ref = best_item.hotel_id if pname == "agoda" else (best_item.booking_url or best_item.hotel_id)
                    try:
                        det = self.get_detail(
                            pname,
                            target_ref,
                            check_in=ci,
                            check_out=co,
                            adults=adults,
                            rooms=rooms,
                            locale=locale,
                        )
                        if det.phone and not merged_phone:
                            merged_phone = det.phone
                        if det.website and not merged_website:
                            merged_website = det.website
                        if det.address and not merged_address:
                            merged_address = det.address
                        if det.check_in_time and not merged_ci_time:
                            merged_ci_time = det.check_in_time
                        if det.check_out_time and not merged_co_time:
                            merged_co_time = det.check_out_time
                        all_rooms.extend(det.rooms)
                        all_amenities.extend(det.amenities)
                        if det.reviews:
                            if best_score is None and det.reviews.score is not None:
                                best_score = det.reviews.score
                                best_scale = det.reviews.scale
                                best_count = det.reviews.count
                            all_reviews.extend(det.reviews.items)
                    except Exception as exc:
                        logger.warning("lookup_hotel detail for %s failed: %s", pname, exc)

        # Deduplicate reviews & amenities
        seen_rev: set[str] = set()
        dedup_reviews: list[ReviewItem] = []
        for rv in all_reviews:
            key = f"{(rv.author or '').lower()}:{rv.text[:60].lower()}"
            if key in seen_rev:
                continue
            seen_rev.add(key)
            dedup_reviews.append(rv)
            if reviews_limit > 0 and len(dedup_reviews) >= reviews_limit:
                break

        dedup_amenities = list(dict.fromkeys(a.strip() for a in all_amenities if a and a.strip()))
        sorted_offers = build_all_ota_offers(
            merged_name,
            destination=destination,
            check_in=ci,
            check_out=co,
            adults=adults,
            children=children,
            rooms=rooms,
            currency=currency,
            locale=locale,
            existing_offers=list(offers_by_partner.values()),
        )
        review_summary = (
            ReviewSummary(
                score=best_score,
                scale=best_scale,
                count=best_count or len(dedup_reviews) or None,
                items=dedup_reviews,
            )
            if (best_score is not None or dedup_reviews)
            else None
        )

        stay_sched = build_stay_schedule(
            ci,
            co,
            check_in_time=merged_ci_time,
            check_out_time=merged_co_time,
        )
        result = HotelDetail(
            provider="multi",
            hotel_id=merged_id,
            name=merged_name,
            address=merged_address,
            phone=merged_phone,
            website=merged_website,
            booking_url=merged_url,
            booking_offers=sorted_offers,
            sources=sources_map,
            rooms=all_rooms,
            reviews=review_summary,
            amenities=dedup_amenities,
            check_in_time=merged_ci_time or stay_sched.check_in_time,
            check_out_time=merged_co_time or stay_sched.check_out_time,
            schedule=stay_sched,
        )
        if use_cache:
            self.cache.set(cache_key, result)
        return result

    def close(self) -> None:
        self.http.close()

    def __enter__(self) -> "HotelClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()
