"""Optional Booking.com provider using standard headless Playwright (no stealth, no bypass).

Note: Playwright is lazy-imported inside search() so core providers (google_hotels, agoda,
airbnb, trip_com) remain 100% Playwright-free even if Playwright is not installed.
"""
from __future__ import annotations

import re
from typing import Any, Optional
from urllib.parse import urlencode

from hotel_api.models import HotelListing, SearchQuery
from hotel_api.providers.base import BaseProvider

_DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _parse_money(text: Optional[str]) -> Optional[float]:
    if not text:
        return None
    cleaned = re.sub(r"[^\d.,]", "", text)
    if not cleaned:
        return None
    if "." in cleaned and "," not in cleaned:
        parts = cleaned.split(".")
        if len(parts[-1]) == 3:
            cleaned = cleaned.replace(".", "")
    elif "," in cleaned and "." not in cleaned:
        parts = cleaned.split(",")
        if len(parts[-1]) == 3:
            cleaned = cleaned.replace(",", "")
        else:
            cleaned = cleaned.replace(",", ".")
    else:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _extract_hotel_slug(href: str) -> str:
    m = re.search(r"/hotel/[a-z]{2}/([^./?]+)", href)
    if m:
        return m.group(1)
    return re.sub(r"[^a-zA-Z0-9_-]", "", href)[-24:] or "booking"


class BookingProvider(BaseProvider):
    """Search Booking.com using standard headless Playwright."""

    name = "booking"
    BASE_URL = "https://www.booking.com"

    SORT_MAP = {
        "default": "popularity",
        "price_asc": "price",
        "price_desc": "price_from_high_to_low",
        "rating_desc": "review_score_and_price",
        "stars_desc": "class",
    }

    PROPERTY_TYPE_MAP = {
        "hotel": "ht_id=204",
        "apartment": "ht_id=201",
        "resort": "ht_id=206",
        "villa": "ht_id=213",
        "homestay": "ht_id=222",
        "guesthouse": "ht_id=216",
        "hostel": "ht_id=203",
    }

    FACILITY_MAP = {
        "BREAKFAST": "mealplan=1",
        "FREE_CANCEL": "fc=2",
        "POOL": "hotelfacility=433",
        "PARKING": "hotelfacility=2",
        "AIRPORT_TRANSFER": "hotelfacility=17",
        "RESTAURANT": "hotelfacility=3",
        "SPA": "hotelfacility=54",
        "WIFI": "hotelfacility=107",
    }

    @classmethod
    def build_nflt(cls, f: Any, currency: str = "VND") -> str:
        """Build Booking.com server-side `nflt` URL filter parameter from SearchFilter."""
        if f is None:
            return ""
        parts: list[str] = []
        if f.min_stars is not None:
            lo_star = max(1, int(f.min_stars))
            hi_star = min(5, int(f.max_stars)) if f.max_stars is not None else 5
            for s in range(lo_star, hi_star + 1):
                parts.append(f"class={s}")
        if f.min_rating is not None:
            for bucket in (9, 8, 7, 6):
                if f.min_rating >= bucket:
                    parts.append(f"review_score={bucket * 10}")
                    break
        for pt in getattr(f, "property_types", []) or []:
            code = cls.PROPERTY_TYPE_MAP.get(pt.strip().lower())
            if code:
                parts.append(code)
        for fac in getattr(f, "facilities", []) or []:
            code = cls.FACILITY_MAP.get(fac.strip().upper())
            if code:
                parts.append(code)
        if f.min_price is not None or f.max_price is not None:
            lo = int(f.min_price) if f.min_price is not None else 0
            hi = int(f.max_price) if f.max_price is not None else 50_000_000
            parts.append(f"price={currency.upper()}-{lo}-{hi}-1")
        return ";".join(parts)

    def search(self, query: SearchQuery) -> list[HotelListing]:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "BookingProvider requires optional dependency 'playwright'. "
                "Install with: pip install 'hotel-api[booking]' && playwright install chromium"
            ) from exc

        lang = (query.locale or "vi-vn").split("-")[0]
        params: dict[str, Any] = {
            "ss": query.destination,
            "checkin": query.check_in,
            "checkout": query.check_out,
            "group_adults": query.adults,
            "group_children": query.children,
            "no_rooms": query.rooms,
            "selected_currency": query.currency.upper(),
            "order": self.SORT_MAP.get(query.sort_by, "popularity"),
        }
        nflt = self.build_nflt(query.filters, currency=query.currency)
        if nflt:
            params["nflt"] = nflt
        url = f"{self.BASE_URL}/searchresults.{lang}.html?{urlencode(params)}"

        need_multi = query.fetch_all or query.limit is None or query.limit > 20 or query.filters is not None
        max_pages = query.max_pages if need_multi else 1

        raw_cards: list[dict[str, str]] = []
        seen_hrefs: set[str] = set()
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                locale=query.locale or "vi-VN",
                viewport={"width": 1280, "height": 800},
                user_agent=_DESKTOP_UA,
            )
            page = context.new_page()
            try:
                page_idx = 0
                while max_pages is None or page_idx < max_pages:
                    offset = (query.page - 1 + page_idx) * 25
                    page_idx += 1
                    page_url = f"{url}&offset={offset}" if offset > 0 else url
                    page.goto(page_url, wait_until="domcontentloaded", timeout=30000)
                    try:
                        page.wait_for_selector('[data-testid="property-card"]', timeout=20000)
                    except Exception:
                        break

                    cards = page.locator('[data-testid="property-card"]')
                    count = cards.count()
                    if count == 0:
                        break
                    added = 0
                    for idx in range(count):
                        card = cards.nth(idx)
                        title_loc = card.locator('[data-testid="title"]')
                        link_loc = card.locator('a[data-testid="title-link"]')
                        href = (link_loc.first.get_attribute("href") or "") if link_loc.count() else ""
                        if not href or href.split("?")[0] in seen_hrefs:
                            continue
                        seen_hrefs.add(href.split("?")[0])
                        price_loc = card.locator('[data-testid="price-and-discounted-price"]')
                        rev_loc = card.locator('[data-testid="review-score"]')
                        avail_loc = card.locator('[data-testid="availability-single"]')
                        addr_loc = card.locator('[data-testid="address"]')
                        img_loc = card.locator('img[data-testid="image"]')

                        raw_cards.append(
                            {
                                "title": title_loc.first.inner_text() if title_loc.count() else "",
                                "href": href,
                                "price_text": price_loc.first.inner_text() if price_loc.count() else "",
                                "review_text": rev_loc.first.inner_text() if rev_loc.count() else "",
                                "avail_text": avail_loc.first.inner_text() if avail_loc.count() else "",
                                "address": addr_loc.first.inner_text() if addr_loc.count() else "",
                                "image_url": (img_loc.first.get_attribute("src") or "") if img_loc.count() else "",
                            }
                        )
                        added += 1
                    if added == 0:
                        break
                    if query.limit is not None and len(raw_cards) >= query.limit and query.filters is None:
                        break
            finally:
                context.close()
                browser.close()

        parsed = self.parse_cards(raw_cards, query)
        if query.limit is not None and query.filters is None:
            return parsed[: query.limit]
        return parsed

    @classmethod
    def parse_cards(cls, cards: list[dict[str, str]], query: SearchQuery) -> list[HotelListing]:
        listings: list[HotelListing] = []
        nights = max(1, query.nights)
        for c in cards:
            name = (c.get("title") or "").strip()
            href = (c.get("href") or "").strip()
            if not name or not href:
                continue
            if href.startswith("/"):
                href = f"{cls.BASE_URL}{href}"

            hotel_id = _extract_hotel_slug(href)
            total_price = _parse_money(c.get("price_text"))
            price_per_night = round(total_price / nights, 2) if total_price is not None else None

            rating: Optional[float] = None
            review_count: Optional[int] = None
            rev_text = c.get("review_text") or ""
            m_score = re.search(r"(\d+[.,]\d+)", rev_text)
            if m_score:
                rating = float(m_score.group(1).replace(",", "."))
            m_cnt = re.search(r"([\d.,]+)\s*(?:đánh giá|reviews?)", rev_text, re.I)
            if m_cnt:
                digits = re.sub(r"[^\d]", "", m_cnt.group(1))
                if digits:
                    review_count = int(digits)

            avail_text = c.get("avail_text") or ""
            available_rooms: Optional[int] = None
            m_left = re.search(r"(?:còn|only)\s+(\d+)\s+(?:với giá|room|left|phòng)", avail_text, re.I)
            if m_left:
                available_rooms = int(m_left.group(1))
            is_available = True if (total_price is not None or avail_text) else None

            listings.append(
                HotelListing(
                    provider=cls.name,
                    hotel_id=hotel_id,
                    name=name,
                    address=(c.get("address") or "").strip() or None,
                    price_per_night=price_per_night,
                    total_price=total_price,
                    currency=query.currency.upper(),
                    is_available=is_available,
                    available_rooms=available_rooms,
                    booking_url=href,
                    rating=rating,
                    rating_scale=10.0,
                    review_count=review_count,
                    image_url=(c.get("image_url") or "").strip() or None,
                )
            )
        return listings
