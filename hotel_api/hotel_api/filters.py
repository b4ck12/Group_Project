"""Unified filtering and sorting helpers across all hotel providers."""
from __future__ import annotations

import math
from typing import Optional

from hotel_api.models import HotelListing, RoomFilter, RoomOffer, SearchFilter, SortOption


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _normalized_rating_10(item: HotelListing) -> Optional[float]:
    if item.rating is None:
        return None
    scale = item.rating_scale or (5.0 if item.rating <= 5.0 else 10.0)
    if scale <= 0:
        return None
    return (item.rating / scale) * 10.0


def filter_listings(items: list[HotelListing], f: Optional[SearchFilter]) -> list[HotelListing]:
    """Filter hotel listings by price, stars, normalized review rating, review count, availability, and keywords."""
    if f is None:
        return items

    kw = f.keyword.strip().lower() if f.keyword else None
    excl = [k.strip().lower() for k in f.exclude_keywords if k.strip()]

    out: list[HotelListing] = []
    for it in items:
        if f.available_only and it.is_available is not True:
            continue
        if f.min_available_rooms is not None:
            if it.available_rooms is None or it.available_rooms < f.min_available_rooms:
                continue
        if f.min_price is not None:
            if it.price_per_night is None or it.price_per_night < f.min_price:
                continue
        if f.max_price is not None:
            if it.price_per_night is None or it.price_per_night > f.max_price:
                continue
        if f.min_total_price is not None:
            if it.total_price is None or it.total_price < f.min_total_price:
                continue
        if f.max_total_price is not None:
            if it.total_price is None or it.total_price > f.max_total_price:
                continue
        if f.min_stars is not None:
            if it.star_rating is None or it.star_rating < f.min_stars:
                continue
        if f.max_stars is not None:
            if it.star_rating is None or it.star_rating > f.max_stars:
                continue
        if f.min_rating is not None:
            norm = _normalized_rating_10(it)
            if norm is None or norm < f.min_rating:
                continue
        if f.min_reviews is not None:
            if it.review_count is None or it.review_count < f.min_reviews:
                continue
        if kw or excl:
            haystack = f"{it.name} {it.address or ''}".lower()
            if kw and kw not in haystack:
                continue
            if excl and any(ek in haystack for ek in excl):
                continue
        if f.max_distance_km is not None and f.center_lat is not None and f.center_lon is not None:
            if it.latitude is None or it.longitude is None:
                continue
            if _haversine_km(f.center_lat, f.center_lon, it.latitude, it.longitude) > f.max_distance_km:
                continue
        if f.custom_filter is not None and not f.custom_filter(it):
            continue
        out.append(it)
    return out


def sort_listings(items: list[HotelListing], sort_by: Optional[SortOption]) -> list[HotelListing]:
    """Sort hotel listings cleanly, placing items missing the sort key at the end."""
    if not sort_by or sort_by == "default":
        return list(items)

    if sort_by == "price_asc":
        return sorted(items, key=lambda x: (x.price_per_night is None, x.price_per_night or 0.0))
    if sort_by == "price_desc":
        return sorted(items, key=lambda x: (x.price_per_night is None, -(x.price_per_night or 0.0)))
    if sort_by == "rating_desc":
        return sorted(
            items,
            key=lambda x: (_normalized_rating_10(x) is None, -(_normalized_rating_10(x) or 0.0)),
        )
    if sort_by == "reviews_desc":
        return sorted(items, key=lambda x: (x.review_count is None, -(x.review_count or 0)))
    if sort_by == "stars_desc":
        return sorted(items, key=lambda x: (x.star_rating is None, -(x.star_rating or 0.0)))
    return list(items)


def filter_rooms(rooms: list[RoomOffer], rf: Optional[RoomFilter]) -> list[RoomOffer]:
    """Filter room offers by availability, breakfast, free cancellation, and price."""
    if rf is None:
        return rooms
    out: list[RoomOffer] = []
    kw = rf.keyword.strip().lower() if rf.keyword else None
    for rm in rooms:
        if rf.available_only and rm.is_available is not True:
            continue
        if rf.breakfast_only and rm.breakfast_included is not True:
            continue
        if rf.refundable_only and rm.refundable is not True:
            continue
        if rf.max_price is not None:
            if rm.price_per_night is None or rm.price_per_night > rf.max_price:
                continue
        if kw and kw not in (rm.name or "").lower():
            continue
        if rf.custom_filter is not None and not rf.custom_filter(rm):
            continue
        out.append(rm)
    return out
