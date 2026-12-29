"""Unified filtering and sorting helpers across all hotel providers."""
from __future__ import annotations

import datetime as dt
import math
import re
from typing import Optional
import unicodedata
from urllib.parse import quote, urlencode

from hotel_api.currency import convert_amount
from hotel_api.models import (
    BookingOffer,
    HotelListing,
    RoomFilter,
    RoomOffer,
    SearchFilter,
    SortOption,
    SourceSnapshot,
)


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


def filter_listings(
    items: list[HotelListing],
    f: Optional[SearchFilter],
    *,
    target_currency: str = "VND",
) -> list[HotelListing]:
    """Filter hotel listings by currency-normalized price, stars, review rating, review count, availability, and keywords."""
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
        price_cmp = convert_amount(it.price_per_night, it.currency, target_currency)
        total_cmp = convert_amount(it.total_price, it.currency, target_currency)
        if f.min_price is not None:
            if price_cmp is None or price_cmp < f.min_price:
                continue
        if f.max_price is not None:
            if price_cmp is None or price_cmp > f.max_price:
                continue
        if f.min_total_price is not None:
            if total_cmp is None or total_cmp < f.min_total_price:
                continue
        if f.max_total_price is not None:
            if total_cmp is None or total_cmp > f.max_total_price:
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
        if f.min_sources is not None:
            src_count = len(it.sources) if it.sources else 1
            if src_count < f.min_sources:
                continue
        if f.custom_filter is not None and not f.custom_filter(it):
            continue
        out.append(it)
    return out


def sort_listings(
    items: list[HotelListing],
    sort_by: Optional[SortOption],
    *,
    target_currency: str = "VND",
) -> list[HotelListing]:
    """Sort hotel listings cleanly (currency-aware for price sorting), placing missing keys last."""
    if not sort_by or sort_by == "default":
        return list(items)

    if sort_by == "price_asc":
        return sorted(
            items,
            key=lambda x: (
                x.price_per_night is None,
                convert_amount(x.price_per_night, x.currency, target_currency) or 0.0,
            ),
        )
    if sort_by == "price_desc":
        return sorted(
            items,
            key=lambda x: (
                x.price_per_night is None,
                -(convert_amount(x.price_per_night, x.currency, target_currency) or 0.0),
            ),
        )
    if sort_by == "rating_desc":
        return sorted(
            items,
            key=lambda x: (_normalized_rating_10(x) is None, -(_normalized_rating_10(x) or 0.0)),
        )
    if sort_by == "reviews_desc":
        return sorted(items, key=lambda x: (x.review_count is None, -(x.review_count or 0)))
    if sort_by == "stars_desc":
        return sorted(items, key=lambda x: (x.star_rating is None, -(x.star_rating or 0.0)))
    if sort_by == "quality_desc":
        return sorted(items, key=lambda x: -compute_quality_score(x))
    return list(items)


def compute_quality_score(item: HotelListing) -> float:
    """Compute a 0-100 quality score from normalized rating, review volume, OTA corroboration, and data richness."""
    if item.quality_score is not None:
        return item.quality_score
    norm_r = _normalized_rating_10(item)
    rating_pts = (norm_r / 10.0) * 55.0 if norm_r is not None else 20.0
    rev_cnt = max(0, item.review_count or 0)
    volume_pts = min(20.0, math.log10(rev_cnt + 1) * 5.0)
    src_cnt = max(1, len(item.sources) if item.sources else len(item.offers) or 1)
    corrob_pts = min(15.0, (src_cnt - 1) * 5.0)
    richness_fields = (
        item.price_per_night is not None,
        item.address is not None,
        item.phone is not None or item.website is not None,
        bool(item.rooms),
        bool(item.reviews and item.reviews.items),
    )
    richness_pts = sum(2.0 for ok in richness_fields if ok)
    return round(min(100.0, rating_pts + volume_pts + corrob_pts + richness_pts), 2)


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


_NOISE_WORDS = frozenset({
    "khach", "san", "hotel", "hotels", "resort", "resorts", "spa", "and", "&",
    "boutique", "luxury", "grand", "the", "by", "at", "in", "of",
})


def normalize_hotel_name(name: str) -> str:
    """Normalize a hotel name for cross-OTA fuzzy matching (strips accents, punctuation, generic words)."""
    nfkd = unicodedata.normalize("NFKD", name or "")
    ascii_str = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    ascii_str = ascii_str.replace("đ", "d").replace("Đ", "d").lower()
    ascii_str = re.sub(r"[^a-z0-9\s]", " ", ascii_str)
    tokens = [t for t in ascii_str.split() if t and t not in _NOISE_WORDS]
    return " ".join(tokens)


def hotel_name_similarity(a: str, b: str) -> float:
    """Compute Jaccard + containment similarity in [0.0, 1.0] between two hotel names."""
    na = normalize_hotel_name(a)
    nb = normalize_hotel_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta = set(na.split())
    tb = set(nb.split())
    inter = len(ta & tb)
    if inter == 0:
        return 0.0
    jaccard = inter / len(ta | tb)
    contain = inter / min(len(ta), len(tb))
    return round(max(jaccard, contain * 0.85 if min(len(ta), len(tb)) >= 2 else jaccard), 4)


def merge_listings(
    items: list[HotelListing],
    *,
    similarity_threshold: float = 0.78,
    target_currency: str = "VND",
) -> list[HotelListing]:
    """Deduplicate identical hotels across multiple OTAs and attach cross-OTA price offers."""
    groups: list[list[HotelListing]] = []
    for item in items:
        placed = False
        for grp in groups:
            rep = grp[0]
            # Never merge two different properties from the same provider
            if any(x.provider == item.provider for x in grp):
                continue
            sim = hotel_name_similarity(rep.name, item.name)
            if sim >= similarity_threshold:
                # If both have coordinates and are > 1.5 km apart, treat as distinct properties
                if (
                    rep.latitude is not None
                    and rep.longitude is not None
                    and item.latitude is not None
                    and item.longitude is not None
                    and _haversine_km(rep.latitude, rep.longitude, item.latitude, item.longitude) > 1.5
                ):
                    continue
                grp.append(item)
                placed = True
                break
        if not placed:
            groups.append([item])

    merged: list[HotelListing] = []
    for grp in groups:
        # Build cross-OTA offers sorted by price (priced first)
        offers: list[BookingOffer] = []
        seen_partners: set[str] = set()
        for it in grp:
            if not it.booking_url or it.provider in seen_partners:
                continue
            seen_partners.add(it.provider)
            offers.append(
                BookingOffer(
                    partner=it.provider,
                    url=it.booking_url,
                    price=it.price_per_night,
                    currency=it.currency,
                )
            )
        offers.sort(
            key=lambda o: (
                o.price is None,
                convert_amount(o.price, o.currency, target_currency) or 0.0,
            )
        )

        # Pick primary record: prefer one with price, then highest metadata completeness
        def _rank(x: HotelListing) -> tuple[int, int, int]:
            has_price = 1 if x.price_per_night is not None else 0
            completeness = sum(
                1
                for v in (x.address, x.star_rating, x.rating, x.review_count, x.image_url, x.latitude)
                if v is not None
            )
            return (has_price, completeness, x.review_count or 0)

        primary = max(grp, key=_rank)
        # Merge best missing fields from sibling records
        best_addr = primary.address or next((x.address for x in grp if x.address), None)
        best_lat = primary.latitude if primary.latitude is not None else next((x.latitude for x in grp if x.latitude is not None), None)
        best_lon = primary.longitude if primary.longitude is not None else next((x.longitude for x in grp if x.longitude is not None), None)
        best_stars = primary.star_rating if primary.star_rating is not None else next((x.star_rating for x in grp if x.star_rating is not None), None)
        best_img = primary.image_url or next((x.image_url for x in grp if x.image_url), None)
        best_phone = primary.phone or next((x.phone for x in grp if x.phone), None)
        best_web = primary.website or next((x.website for x in grp if x.website), None)
        best_avail = primary.is_available if primary.is_available is not None else next((x.is_available for x in grp if x.is_available is not None), None)
        best_avail_rooms = primary.available_rooms if primary.available_rooms is not None else next((x.available_rooms for x in grp if x.available_rooms is not None), None)

        # Pick best rating (highest review_count among rated entries)
        rated = [x for x in grp if x.rating is not None]
        if rated:
            best_rated = max(rated, key=lambda x: x.review_count or 0)
            best_rating, best_scale, best_rc = best_rated.rating, best_rated.rating_scale, best_rated.review_count
        else:
            best_rating, best_scale, best_rc = primary.rating, primary.rating_scale, primary.review_count

        # Pick lowest price across ALL currencies using currency conversion
        priced = [x for x in grp if x.price_per_night is not None]
        cheapest = (
            min(
                priced,
                key=lambda x: convert_amount(x.price_per_night, x.currency, target_currency) or float("inf"),
            )
            if priced
            else primary
        )

        sources_map: dict[str, SourceSnapshot] = {}
        for it in grp:
            sources_map[it.provider] = SourceSnapshot(
                provider=it.provider,
                hotel_id=it.hotel_id,
                name=it.name,
                price_per_night=it.price_per_night,
                total_price=it.total_price,
                currency=it.currency,
                rating=it.rating,
                rating_scale=it.rating_scale,
                review_count=it.review_count,
                star_rating=it.star_rating,
                is_available=it.is_available,
                available_rooms=it.available_rooms,
                booking_url=it.booking_url,
            )

        candidate = primary.model_copy(
            update={
                "address": best_addr,
                "latitude": best_lat,
                "longitude": best_lon,
                "star_rating": best_stars,
                "price_per_night": cheapest.price_per_night,
                "total_price": cheapest.total_price,
                "currency": cheapest.currency,
                "is_available": best_avail,
                "available_rooms": best_avail_rooms,
                "phone": best_phone,
                "website": best_web,
                "rating": best_rating,
                "rating_scale": best_scale,
                "review_count": best_rc,
                "image_url": best_img,
                "offers": offers,
                "sources": sources_map,
                "quality_score": None,
            }
        )
        merged.append(candidate.model_copy(update={"quality_score": compute_quality_score(candidate)}))
    return merged


_CANONICAL_PARTNER_NAMES: dict[str, str] = {
    "google_hotels": "Google Hotels",
    "google": "Google Hotels",
    "google hotels": "Google Hotels",
    "agoda": "Agoda",
    "agoda_browser": "Agoda",
    "booking": "Booking.com",
    "booking.com": "Booking.com",
    "traveloka": "Traveloka",
    "expedia": "Expedia",
    "expedia.com": "Expedia",
    "hotels_com": "Hotels.com",
    "hotels": "Hotels.com",
    "hotels.com": "Hotels.com",
    "trip_com": "Trip.com",
    "trip": "Trip.com",
    "trip.com": "Trip.com",
    "tripadvisor": "TripAdvisor",
    "airbnb": "Airbnb",
    "ivivu": "iVIVU",
}


def canonical_partner_name(partner: str) -> str:
    key = (partner or "").strip().lower()
    return _CANONICAL_PARTNER_NAMES.get(key, partner.strip())


def build_all_ota_offers(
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
    existing_offers: Optional[list[BookingOffer]] = None,
) -> list[BookingOffer]:
    """Return a deduplicated list of BookingOffer covering all 10 major OTAs.

    Direct verified property offers (with real prices/URLs) come first (`is_direct=True`),
    followed by pre-filled date/guest deep-links (`is_direct=False`) for any remaining OTAs.
    """
    ci = check_in or (dt.date.today() + dt.timedelta(days=7)).isoformat()
    co = check_out or (dt.date.fromisoformat(ci) + dt.timedelta(days=1)).isoformat()
    try:
        nights = max(1, (dt.date.fromisoformat(co) - dt.date.fromisoformat(ci)).days)
    except ValueError:
        nights = 1

    query_text = f"{hotel_name.strip()} {destination.strip()}".strip() if destination.strip() else hotel_name.strip()
    cur = (currency or "VND").upper()
    lang = (locale or "vi-vn").split("-")[0].lower()
    loc = (locale or "vi-vn").lower()

    by_partner: dict[str, BookingOffer] = {}
    for off in existing_offers or []:
        canon = canonical_partner_name(off.partner)
        prev = by_partner.get(canon)
        # Prefer direct offer with price > direct offer without price > fallback link
        if prev is None:
            by_partner[canon] = off.model_copy(update={"partner": canon})
        elif (off.is_direct and not prev.is_direct) or (off.price is not None and prev.price is None):
            by_partner[canon] = off.model_copy(update={"partner": canon})

    fallback_urls: list[tuple[str, str]] = [
        (
            "Booking.com",
            "https://www.booking.com/searchresults."
            + lang
            + ".html?"
            + urlencode(
                {
                    "ss": query_text,
                    "checkin": ci,
                    "checkout": co,
                    "group_adults": adults,
                    "group_children": children,
                    "no_rooms": rooms,
                    "selected_currency": cur,
                }
            ),
        ),
        (
            "Agoda",
            f"https://www.agoda.com/{loc}/search?"
            + urlencode(
                {
                    "textToSearch": query_text,
                    "checkIn": ci,
                    "los": nights,
                    "rooms": rooms,
                    "adults": adults,
                    "children": children,
                    "currencyCode": cur,
                }
            ),
        ),
        (
            "Traveloka",
            f"https://www.traveloka.com/{loc}/hotel/search?"
            + urlencode(
                {
                    "spec": f"{dt.date.fromisoformat(ci).strftime('%d-%m-%Y')}.{dt.date.fromisoformat(co).strftime('%d-%m-%Y')}.{nights}.{rooms}.HOTEL_GEO.0.{quote(query_text)}.{adults}",
                }
            ),
        ),
        (
            "Expedia",
            "https://www.expedia.com/Hotel-Search?"
            + urlencode(
                {
                    "destination": query_text,
                    "startDate": ci,
                    "endDate": co,
                    "adults": adults,
                    "rooms": rooms,
                    "currency": cur,
                }
            ),
        ),
        (
            "Hotels.com",
            "https://vi.hotels.com/Hotel-Search?"
            + urlencode(
                {
                    "destination": query_text,
                    "startDate": ci,
                    "endDate": co,
                    "adults": adults,
                    "rooms": rooms,
                    "currency": cur,
                }
            ),
        ),
        (
            "Trip.com",
            "https://vn.trip.com/hotels/list?"
            + urlencode(
                {
                    "keyword": query_text,
                    "checkin": ci,
                    "checkout": co,
                    "adult": adults,
                    "children": children,
                    "crn": rooms,
                    "curr": cur,
                }
            ),
        ),
        (
            "TripAdvisor",
            "https://www.tripadvisor.com.vn/Search?" + urlencode({"q": query_text}),
        ),
        (
            "Google Hotels",
            "https://www.google.com/travel/search?" + urlencode({"q": query_text, "hl": lang}),
        ),
        (
            "Airbnb",
            f"https://www.airbnb.com.vn/s/{quote(query_text)}/homes?"
            + urlencode({"checkin": ci, "checkout": co, "adults": adults, "children": children}),
        ),
        (
            "iVIVU",
            "https://www.ivivu.com/tim-kiem?" + urlencode({"q": query_text}),
        ),
    ]

    for partner_name, url in fallback_urls:
        if partner_name not in by_partner:
            by_partner[partner_name] = BookingOffer(
                partner=partner_name,
                url=url,
                price=None,
                currency=cur,
                is_direct=False,
            )

    return sorted(
        by_partner.values(),
        key=lambda o: (
            not o.is_direct,
            o.price is None,
            convert_amount(o.price, o.currency, cur) or 0.0,
            o.partner,
        ),
    )
