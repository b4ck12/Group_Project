"""Trip.com provider using unauthenticated SSR Next.js flight JSON (zero Playwright)."""
from __future__ import annotations

import json
import re
from typing import Any, Optional
from urllib.parse import urlencode

from hotel_api.browser import detect_captcha, launch_sync_browser, parse_vnd_int
from hotel_api.models import (
    HotelDetail,
    HotelListing,
    ReviewItem,
    ReviewSummary,
    RoomOffer,
    SearchQuery,
)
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
        parsed = self.parse_search_html(resp.text, query)
        if parsed:
            return parsed[: query.limit] if query.limit is not None else parsed

        # Fallback to headless browser when Trip.com serves a bot/CAPTCHA wall to plain HTTP
        return self._search_with_browser(url, query)

    def _search_with_browser(self, url: str, query: SearchQuery) -> list[HotelListing]:
        with launch_sync_browser(self.browser_config) as browser:
            ctx = browser.new_context(viewport=self.browser_config.viewport(), locale=query.locale or "vi-VN")
            page = ctx.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
                page.wait_for_timeout(5000)
                html = page.content()
                parsed = self.parse_search_html(html, query)
                if parsed:
                    return parsed[: query.limit] if query.limit is not None else parsed

                raw_cards = page.evaluate(
                    """() => Array.from(document.querySelectorAll('.list-card-tagAndTitle, [class*="hotel-card"], [data-hotel-id], .compressmeta-hotel-wrap-v8')).map(el => {
                        const a = el.querySelector('a[href*="hotelId="], a[href*="/hotels/detail"]');
                        const title = el.querySelector('.name, h3, h2, [class*="hotelName"]')?.innerText?.trim() || a?.innerText?.trim() || '';
                        const txt = el.innerText.replace(/\\n+/g, ' | ').trim();
                        return {name: title, href: a?.href || '', text: txt, id: el.getAttribute('data-hotel-id') || ''};
                    }).filter(x => x.name)"""
                )
                return self.parse_browser_cards(raw_cards, query)[: query.limit] if query.limit is not None else self.parse_browser_cards(raw_cards, query)
            finally:
                ctx.close()

    @classmethod
    def parse_browser_cards(cls, raw_cards: list[dict[str, Any]], query: SearchQuery) -> list[HotelListing]:
        listings: list[HotelListing] = []
        seen: set[str] = set()
        nights = max(1, query.nights)
        for c in raw_cards:
            name = (c.get("name") or "").strip()
            href = (c.get("href") or "").strip()
            m_id = re.search(r"hotelId=(\d+)", href)
            hid = str(c.get("id") or (m_id.group(1) if m_id else name))
            if not name or hid in seen:
                continue
            seen.add(hid)
            txt = c.get("text") or ""
            m_p = re.search(r"(\d{1,3}(?:[.,]\d{3})+)\s*(?:₫|VND)", txt)
            p_int = parse_vnd_int(m_p.group(1)) if m_p else None
            price_val = float(p_int) if p_int is not None else None
            m_sc = re.search(r"(\d+[.,]\d+)\s*/\s*(?:5|10)", txt)
            rating = float(m_sc.group(1).replace(",", ".")) if m_sc else None
            m_cnt = re.search(r"([\d.,]+)\s*(?:đánh giá|reviews?)", txt, re.I)
            rev_cnt = int(re.sub(r"[^\d]", "", m_cnt.group(1))) if m_cnt else None
            listings.append(
                HotelListing(
                    provider=cls.name,
                    hotel_id=hid,
                    name=name,
                    price_per_night=price_val,
                    total_price=round(price_val * nights, 2) if price_val is not None else None,
                    currency=query.currency.upper(),
                    is_available=True if price_val is not None else None,
                    booking_url=href or f"{cls.BASE_URL}/hotels/detail?hotelId={hid}",
                    rating=rating,
                    rating_scale=5.0 if (rating is not None and rating <= 5.0) else 10.0,
                    review_count=rev_cnt,
                )
            )
        return listings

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
