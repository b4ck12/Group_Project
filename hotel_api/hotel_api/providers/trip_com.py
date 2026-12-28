"""Trip.com provider using unauthenticated SSR Next.js flight JSON (zero Playwright)."""
from __future__ import annotations

import json
import re
from typing import Any, Optional
from urllib.parse import urlencode

from hotel_api.models import HotelListing, SearchQuery
from hotel_api.providers.base import BaseProvider

# Common city IDs on Trip.com (add more as needed or pass numeric ID directly)
KNOWN_CITY_IDS: dict[str, int] = {
    "da nang": 1356,
    "danang": 1356,
    "đà nẵng": 1356,
    "ho chi minh": 301,
    "hcmc": 301,
    "saigon": 301,
    "hồ chí minh": 301,
    "sài gòn": 301,
    "hanoi": 286,
    "ha noi": 286,
    "hà nội": 286,
    "hoi an": 1344,
    "hội an": 1344,
    "nha trang": 1357,
    "phu quoc": 1618,
    "phú quốc": 1618,
    "da lat": 1358,
    "đà lạt": 1358,
    "hue": 1355,
    "huế": 1355,
    "bangkok": 359,
    "singapore": 73,
    "tokyo": 228,
}


class TripComProvider(BaseProvider):
    """Search Trip.com hotels via SSR HTML hotelList JSON."""

    name = "trip_com"
    BASE_URL = "https://vn.trip.com"

    def resolve_city_id(self, destination: str) -> int:
        d = destination.strip()
        if d.isdigit():
            return int(d)
        key = d.lower()
        if key in KNOWN_CITY_IDS:
            return KNOWN_CITY_IDS[key]
        raise ValueError(
            f"Unknown Trip.com city ID for destination {destination!r}. "
            f"Supported names: {', '.join(sorted(KNOWN_CITY_IDS.keys()))} or pass numeric cityId."
        )

    def search(self, query: SearchQuery) -> list[HotelListing]:
        city_id = self.resolve_city_id(query.destination)
        params = {
            "city": city_id,
            "checkin": query.check_in,
            "checkout": query.check_out,
            "adult": query.adults,
            "children": query.children,
            "crn": query.rooms,
            "curr": query.currency.upper(),
        }
        url = f"{self.BASE_URL}/hotels/list?{urlencode(params)}"
        resp = self.http.get(url, headers={"Accept": "text/html,application/xhtml+xml"})
        resp.raise_for_status()
        return self.parse_search_html(resp.text, query)[: query.limit]

    @classmethod
    def parse_search_html(cls, html: str, query: SearchQuery) -> list[HotelListing]:
        chunks = re.findall(r'self\.__next_f\.push\(\[1,"((?:\\.|[^"\\])*)"\]\)', html)
        raw_hotels: list[dict[str, Any]] = []
        for c in chunks:
            if "hotelList" not in c or "hotelId" not in c:
                continue
            try:
                decoded = json.loads(f'"{c}"')
            except json.JSONDecodeError:
                continue
            # Direct JSON chunk or embedded JSON object containing "hotelList"
            if decoded.lstrip().startswith("{"):
                try:
                    obj = json.loads(decoded)
                    if isinstance(obj.get("hotelList"), list):
                        raw_hotels = obj["hotelList"]
                        break
                except json.JSONDecodeError:
                    pass
            idx = decoded.find('"hotelList":[')
            if idx != -1:
                arr_start = decoded.find("[", idx)
                try:
                    arr, _ = json.JSONDecoder().raw_decode(decoded[arr_start:])
                    if isinstance(arr, list):
                        raw_hotels = arr
                        break
                except json.JSONDecodeError:
                    continue

        listings: list[HotelListing] = []
        for item in raw_hotels:
            hi = item.get("hotelInfo") or {}
            summary = hi.get("summary") or {}
            hotel_id = str(summary.get("hotelId") or "")
            if not hotel_id:
                continue
            name_info = hi.get("nameInfo") or {}
            name = name_info.get("name") or name_info.get("enName") or f"Trip.com #{hotel_id}"
            status_info = hi.get("statusInfo") or {}
            is_available = status_info.get("status") == 1 if "status" in status_info else None
            comment = hi.get("commentInfo") or {}
            rating: Optional[float] = None
            review_count: Optional[int] = None
            if comment.get("commentScore"):
                try:
                    rating = float(str(comment["commentScore"]).replace(",", "."))
                except ValueError:
                    pass
            if comment.get("commenterNumber"):
                nums = re.sub(r"[^\d]", "", str(comment["commenterNumber"]))
                if nums:
                    review_count = int(nums)

            price_per_night: Optional[float] = None
            room_infos = item.get("roomInfo") or []
            if room_infos and isinstance(room_infos[0], dict):
                p = (room_infos[0].get("priceInfo") or {}).get("price")
                if p is not None:
                    try:
                        price_per_night = float(p)
                    except (ValueError, TypeError):
                        pass

            total_price = (
                round(price_per_night * query.nights, 2)
                if price_per_night is not None
                else None
            )
            img = (hi.get("hotelImages") or {}).get("url")
            addr = (hi.get("positionInfo") or {}).get("address")
            booking_url = (
                f"{cls.BASE_URL}/hotels/detail?hotelId={hotel_id}"
                f"&checkIn={query.check_in}&checkOut={query.check_out}&adult={query.adults}"
            )
            listings.append(
                HotelListing(
                    provider=cls.name,
                    hotel_id=hotel_id,
                    name=name,
                    address=addr,
                    price_per_night=price_per_night,
                    total_price=total_price,
                    currency=query.currency.upper(),
                    is_available=is_available,
                    booking_url=booking_url,
                    rating=rating,
                    rating_scale=10.0,
                    review_count=review_count,
                    image_url=img,
                )
            )
        return listings
