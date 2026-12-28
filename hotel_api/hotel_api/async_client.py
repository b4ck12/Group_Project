"""Async wrapper around HotelClient for FastAPI / Starlette / async web backends."""
from __future__ import annotations

import asyncio
from typing import Callable, Optional

from hotel_api.client import HotelClient
from hotel_api.models import (
    HotelDetail,
    HotelListing,
    ReviewItem,
    RoomFilter,
    RoomOffer,
    SearchQuery,
    SearchResponse,
)


class AsyncHotelClient:
    """Async-friendly facade that offloads blocking I/O to worker threads without blocking the event loop."""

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
        self._sync = HotelClient(
            timeout=timeout,
            proxy=proxy,
            impersonate=impersonate,
            cache_ttl=cache_ttl,
            cache_max_size=cache_max_size,
            max_retries=max_retries,
        )

    async def search(
        self,
        query: SearchQuery,
        *,
        providers: Optional[list[str]] = None,
        custom_filter: Optional[Callable[[HotelListing], bool]] = None,
        parallel: bool = True,
        strict: bool = False,
        use_cache: bool = True,
    ) -> list[HotelListing]:
        return await asyncio.to_thread(
            self._sync.search,
            query,
            providers=providers,
            custom_filter=custom_filter,
            parallel=parallel,
            strict=strict,
            use_cache=use_cache,
        )

    async def search_with_status(
        self,
        query: SearchQuery,
        *,
        providers: Optional[list[str]] = None,
        custom_filter: Optional[Callable[[HotelListing], bool]] = None,
        parallel: bool = True,
        strict: bool = False,
        use_cache: bool = True,
    ) -> SearchResponse:
        return await asyncio.to_thread(
            self._sync.search_with_status,
            query,
            providers=providers,
            custom_filter=custom_filter,
            parallel=parallel,
            strict=strict,
            use_cache=use_cache,
        )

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

    def clear_cache(self) -> None:
        self._sync.clear_cache()

    async def close(self) -> None:
        await asyncio.to_thread(self._sync.close)

    async def __aenter__(self) -> "AsyncHotelClient":
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()
