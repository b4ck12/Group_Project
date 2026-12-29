"""hotel_api - Modular multi-OTA hotel search library (HTTP + optional CloakBrowser/Playwright headless)."""
from hotel_api.async_client import AsyncHotelClient
from hotel_api.browser import BrowserConfig, BrowserEngine
from hotel_api.cache import CacheBackend, RedisCache, TTLCache
from hotel_api.client import HotelClient
from hotel_api.currency import DEFAULT_USD_RATES, convert_amount
from hotel_api.filters import (
    build_all_ota_offers,
    compute_quality_score,
    filter_listings,
    filter_rooms,
    hotel_name_similarity,
    merge_listings,
    normalize_hotel_name,
    sort_listings,
)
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
    SortOption,
    SourceSnapshot,
    StaySchedule,
)
from hotel_api.schedule import build_stay_schedule, extract_checkin_checkout_times, parse_time_hhmm

__all__ = [
    "HotelClient",
    "AsyncHotelClient",
    "BrowserConfig",
    "BrowserEngine",
    "CacheBackend",
    "RedisCache",
    "TTLCache",
    "DEFAULT_USD_RATES",
    "convert_amount",
    "SearchQuery",
    "SearchFilter",
    "RoomFilter",
    "SortOption",
    "SourceSnapshot",
    "StaySchedule",
    "HotelListing",
    "HotelDetail",
    "RoomOffer",
    "BookingOffer",
    "ReviewItem",
    "ReviewSummary",
    "ProviderStatus",
    "SearchResponse",
    "filter_listings",
    "filter_rooms",
    "sort_listings",
    "build_all_ota_offers",
    "compute_quality_score",
    "merge_listings",
    "normalize_hotel_name",
    "hotel_name_similarity",
    "build_stay_schedule",
    "extract_checkin_checkout_times",
    "parse_time_hhmm",
]
