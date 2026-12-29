"""Async wrapper around HotelClient with shared-browser multi-tab parallelism for headless providers."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable, Optional, Union

from hotel_api.browser import BrowserConfig, BrowserEngine, launch_async_browser
from hotel_api.cache import CacheBackend
from hotel_api.client import HotelClient
from hotel_api.filters import filter_listings, merge_listings, sort_listings
from hotel_api.models import (
    HotelDetail,
    HotelListing,
    ProviderStatus,
    ReviewItem,
    RoomFilter,
    RoomOffer,
    SearchQuery,
    SearchResponse,
)

logger = logging.getLogger("hotel_api")


class AsyncHotelClient:
    """Async-friendly facade supporting both non-blocking HTTP threads and shared-browser multi-tab scraping."""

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
        self._sync = HotelClient(
            timeout=timeout,
            proxy=proxy,
            impersonate=impersonate,
            cache_ttl=cache_ttl,
            cache_max_size=cache_max_size,
            cache=cache,
            max_retries=max_retries,
            browser_config=browser_config,
            browser_engine=browser_engine,
            cloakbrowser_license_key=cloakbrowser_license_key,
            cloakbrowser_cache_dir=cloakbrowser_cache_dir,
        )
        self._browser_session_sem: Optional[asyncio.Semaphore] = None

    def _get_session_sem(self) -> asyncio.Semaphore:
        if self._browser_session_sem is None:
            self._browser_session_sem = asyncio.Semaphore(self._sync.browser_config.max_browser_sessions)
        return self._browser_session_sem

    @classmethod
    def from_env(cls) -> "AsyncHotelClient":
        """Create an AsyncHotelClient configured from environment variables."""
        inst = cls.__new__(cls)
        inst._sync = HotelClient.from_env()
        inst._browser_session_sem = None
        return inst

    def available_providers(self) -> list[str]:
        return self._sync.available_providers()

    def http_providers(self) -> list[str]:
        return self._sync.http_providers()

    def browser_providers(self) -> list[str]:
        return self._sync.browser_providers()

    async def search(
        self,
        query: SearchQuery,
        *,
        providers: Optional[Union[str, list[str]]] = None,
        custom_filter: Optional[Callable[[HotelListing], bool]] = None,
        parallel: bool = True,
        strict: bool = False,
        use_cache: bool = True,
        shared_browser: bool = True,
        deduplicate: bool = False,
        merge_similarity: float = 0.78,
        enrich: bool = False,
        enrich_limit: Optional[int] = None,
        enrich_reviews_limit: int = 5,
        enrich_sources: Optional[list[str]] = None,
    ) -> list[HotelListing]:
        resp = await self.search_with_status(
            query,
            providers=providers,
            custom_filter=custom_filter,
            parallel=parallel,
            strict=strict,
            use_cache=use_cache,
            shared_browser=shared_browser,
            deduplicate=deduplicate,
            merge_similarity=merge_similarity,
            enrich=enrich,
            enrich_limit=enrich_limit,
            enrich_reviews_limit=enrich_reviews_limit,
            enrich_sources=enrich_sources,
        )
        return resp.results

    async def search_with_status(
        self,
        query: SearchQuery,
        *,
        providers: Optional[Union[str, list[str]]] = None,
        custom_filter: Optional[Callable[[HotelListing], bool]] = None,
        parallel: bool = True,
        strict: bool = False,
        use_cache: bool = True,
        shared_browser: bool = True,
        deduplicate: bool = False,
        merge_similarity: float = 0.78,
        enrich: bool = False,
        enrich_limit: Optional[int] = None,
        enrich_reviews_limit: int = 5,
        enrich_sources: Optional[list[str]] = None,
    ) -> SearchResponse:
        """Search across HTTP and browser providers.

        When `shared_browser=True` and multiple browser providers are uncached, launches ONE shared
        headless browser session and runs those providers concurrently in isolated tabs.
        """
        names = self._sync.resolve_provider_list(providers)
        browser_names = [
            n for n in names
            if self._sync.providers[n].is_browser_provider and hasattr(self._sync.providers[n], "search_in_browser")
        ]

        if not shared_browser or len(browser_names) < 2 or not parallel:
            return await asyncio.to_thread(
                self._sync.search_with_status,
                query,
                providers=names,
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
            )

        t0 = time.perf_counter()
        active_filter, effective_query = self._sync._prepare_filter_and_query(query, custom_filter)
        http_names = [n for n in names if n not in browser_names]

        # Check cache for browser providers first so we don't even launch Chromium if all are cached
        cached_results: dict[str, tuple[list[HotelListing], ProviderStatus]] = {}
        uncached_browser_names: list[str] = []
        for name in browser_names:
            cache_key = self._sync._search_cache_key(name, effective_query)
            cached_items = self._sync.cache.get(cache_key) if use_cache else None
            if cached_items is not None:
                items = filter_listings(list(cached_items), active_filter) if active_filter is not None else list(cached_items)
                sliced = items[: query.limit] if query.limit is not None else items
                cached_results[name] = (
                    sliced,
                    ProviderStatus(provider=name, ok=True, count=len(sliced), cached=True, elapsed_ms=0.0),
                )
            else:
                uncached_browser_names.append(name)

        async def _run_http_group() -> tuple[list[HotelListing], list[ProviderStatus]]:
            if not http_names:
                return [], []
            resp = await asyncio.to_thread(
                self._sync.search_with_status,
                query,
                providers=http_names,
                custom_filter=custom_filter,
                parallel=parallel,
                strict=strict,
                use_cache=use_cache,
            )
            return resp.results, resp.statuses

        async def _run_browser_group() -> dict[str, tuple[list[HotelListing], ProviderStatus]]:
            out = dict(cached_results)
            if not uncached_browser_names:
                return out
            sem = asyncio.Semaphore(self._sync.browser_config.max_concurrent_tabs)
            async with self._get_session_sem():
                async with launch_async_browser(self._sync.browser_config) as browser:
                    async def _run_tab(provider_name: str) -> tuple[str, list[HotelListing], ProviderStatus]:
                        async with sem:
                            p_t0 = time.perf_counter()
                            provider = self._sync.providers[provider_name]
                            cache_key = self._sync._search_cache_key(provider_name, effective_query)
                            try:
                                raw_items = await provider.search_in_browser(browser, effective_query)  # type: ignore[attr-defined]
                                if use_cache:
                                    self._sync.cache.set(cache_key, raw_items)
                                items = (
                                    filter_listings(raw_items, active_filter, target_currency=query.currency)
                                    if active_filter is not None
                                    else raw_items
                                )
                                sliced = items[: query.limit] if query.limit is not None else items
                                elapsed = round((time.perf_counter() - p_t0) * 1000, 2)
                                return (
                                    provider_name,
                                    sliced,
                                    ProviderStatus(
                                        provider=provider_name,
                                        ok=True,
                                        count=len(sliced),
                                        cached=False,
                                        elapsed_ms=elapsed,
                                    ),
                                )
                            except Exception as exc:
                                elapsed = round((time.perf_counter() - p_t0) * 1000, 2)
                                logger.warning("Browser provider %s failed: %s", provider_name, exc)
                                if strict:
                                    raise
                                return (
                                    provider_name,
                                    [],
                                    ProviderStatus(
                                        provider=provider_name,
                                        ok=False,
                                        count=0,
                                        cached=False,
                                        elapsed_ms=elapsed,
                                        error=str(exc),
                                    ),
                                )

                    tab_results = await asyncio.gather(*(_run_tab(n) for n in uncached_browser_names))
                    for pname, items, st in tab_results:
                        out[pname] = (items, st)
            return out

        (http_items, http_statuses), browser_map = await asyncio.gather(_run_http_group(), _run_browser_group())

        all_results: list[HotelListing] = list(http_items)
        status_by_name: dict[str, ProviderStatus] = {s.provider: s for s in http_statuses}
        for pname in browser_names:
            b_items, b_st = browser_map[pname]
            all_results.extend(b_items)
            status_by_name[pname] = b_st

        ordered_statuses = [status_by_name[n] for n in names if n in status_by_name]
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
            sorted_results = await asyncio.to_thread(
                self._sync.enrich_listings,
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
        return SearchResponse(results=sorted_results, statuses=ordered_statuses, total_elapsed_ms=total_ms)

    async def get_rooms(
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
        return await asyncio.to_thread(
            self._sync.get_rooms,
            hotel_id,
            provider_name=provider_name,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            rooms=rooms,
            currency=currency,
            locale=locale,
            room_filter=room_filter,
            use_cache=use_cache,
        )

    async def get_detail(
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
        return await asyncio.to_thread(
            self._sync.get_detail,
            provider_name,
            hotel_id,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            rooms=rooms,
            locale=locale,
        )

    async def get_reviews(
        self,
        provider_name: str,
        hotel_id: str,
        *,
        limit: int = 10,
        locale: str = "vi-vn",
        use_cache: bool = True,
    ) -> list[ReviewItem]:
        return await asyncio.to_thread(
            self._sync.get_reviews,
            provider_name,
            hotel_id,
            limit=limit,
            locale=locale,
            use_cache=use_cache,
        )

    async def find_contact(
        self,
        hotel_name: str,
        destination: str = "",
        locale: str = "vi-vn",
        use_cache: bool = True,
    ) -> Optional[HotelDetail]:
        return await asyncio.to_thread(
            self._sync.find_contact,
            hotel_name,
            destination=destination,
            locale=locale,
            use_cache=use_cache,
        )

    async def inspect_hotel(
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
        return await asyncio.to_thread(
            self._sync.inspect_hotel,
            agoda_hotel_id,
            destination=destination,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            rooms=rooms,
            locale=locale,
        )

    async def lookup_hotel(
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
        shared_browser: bool = True,
    ) -> HotelDetail:
        """Deep multi-OTA lookup for ANY hotel by name; uses one shared browser when multiple browser OTAs are requested."""
        import datetime as dt

        selected = self._sync.resolve_provider_list(providers) if providers is not None else ["google_hotels", "agoda", "ivivu"]
        browser_provs = [
            p for p in selected
            if self._sync.providers[p].is_browser_provider and hasattr(self._sync.providers[p], "search_in_browser")
        ]
        if not shared_browser or len(browser_provs) < 2:
            return await asyncio.to_thread(
                self._sync.lookup_hotel,
                hotel_name,
                destination=destination,
                check_in=check_in,
                check_out=check_out,
                adults=adults,
                children=children,
                rooms=rooms,
                currency=currency,
                locale=locale,
                providers=selected,
                reviews_limit=reviews_limit,
                use_cache=use_cache,
            )

        # Pre-warm cache for all browser providers concurrently on ONE shared CloakBrowser session
        ci = check_in or (dt.date.today() + dt.timedelta(days=7)).isoformat()
        co = check_out or (dt.date.fromisoformat(ci) + dt.timedelta(days=1)).isoformat()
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
        await self.search_with_status(
            q_name,
            providers=browser_provs,
            parallel=True,
            strict=False,
            use_cache=True,
            shared_browser=True,
        )
        # Now sync lookup_hotel hits the warm cache for all browser providers without launching extra browsers
        return await asyncio.to_thread(
            self._sync.lookup_hotel,
            hotel_name,
            destination=destination,
            check_in=ci,
            check_out=co,
            adults=adults,
            children=children,
            rooms=rooms,
            currency=currency,
            locale=locale,
            providers=selected,
            reviews_limit=reviews_limit,
            use_cache=True,
        )

    def clear_cache(self) -> None:
        self._sync.clear_cache()

    async def close(self) -> None:
        await asyncio.to_thread(self._sync.close)

    async def __aenter__(self) -> "AsyncHotelClient":
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()
