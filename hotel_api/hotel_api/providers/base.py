"""Base interface for all hotel search providers."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from hotel_api.browser import BrowserConfig
from hotel_api.http_client import HttpClient
from hotel_api.models import HotelDetail, HotelListing, ReviewItem, RoomOffer, SearchQuery


class BaseProvider(ABC):
    """Abstract provider implemented by HTTP and headless-browser OTA providers."""

    name: str
    is_browser_provider: bool = False

    def __init__(
        self,
        http: Optional[HttpClient] = None,
        browser_config: Optional[BrowserConfig] = None,
    ):
        self.http = http or HttpClient()
        self.browser_config = browser_config or BrowserConfig()

    @abstractmethod
    def search(self, query: SearchQuery) -> list[HotelListing]:
        """Search hotels/stays for the given query."""

    def get_rooms(
        self,
        hotel_id: str,
        *,
        check_in: Optional[str] = None,
        check_out: Optional[str] = None,
        adults: int = 2,
        rooms: int = 1,
        currency: str = "VND",
        locale: str = "vi-vn",
    ) -> list[RoomOffer]:
        """Fetch available room offers for a hotel."""
        raise NotImplementedError(f"Provider '{self.name}' does not implement get_rooms()")

    def get_detail(
        self,
        hotel_id: str,
        *,
        check_in: Optional[str] = None,
        check_out: Optional[str] = None,
        adults: int = 2,
        rooms: int = 1,
        locale: str = "vi-vn",
    ) -> HotelDetail:
        """Fetch detailed hotel info (rooms, phone, booking links, reviews)."""
        raise NotImplementedError(f"Provider '{self.name}' does not implement get_detail()")

    def get_reviews(
        self,
        hotel_id: str,
        *,
        limit: int = 10,
        locale: str = "vi-vn",
    ) -> list[ReviewItem]:
        """Fetch real guest review texts (author, date, rating, comment)."""
        raise NotImplementedError(f"Provider '{self.name}' does not implement get_reviews()")
