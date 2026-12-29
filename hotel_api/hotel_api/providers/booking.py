"""Booking.com provider using shared headless browser runtime (CloakBrowser or Playwright fallback).

Supports search (with server-side `nflt` filters & pagination), detailed room offers (`get_rooms`),
full hotel details (`get_detail`), paginated guest reviews (`get_reviews`), and shared-browser
multi-tab async search (`search_in_browser`).
"""
from __future__ import annotations

import re
from typing import Any, Optional
from urllib.parse import urlencode

from hotel_api.browser import (
    DEFAULT_DESKTOP_UA,
    detect_captcha,
    launch_sync_browser,
    parse_price_number,
)
from hotel_api.models import (
    HotelDetail,
    HotelListing,
    ReviewItem,
    ReviewSummary,
    RoomOffer,
    SearchQuery,
)
from hotel_api.providers.base import BaseProvider


def _extract_hotel_slug(href: str) -> str:
    m = re.search(r"/hotel/[a-z]{2}/([^./?]+)", href)
    if m:
        return m.group(1)
    return re.sub(r"[^a-zA-Z0-9_-]", "", href)[-24:] or "booking"


class BookingProvider(BaseProvider):
    """Search Booking.com hotels, rooms, and reviews via headless CloakBrowser or Playwright."""

    name = "booking"
    is_browser_provider = True
    BASE_URL = "https://www.booking.com"

    SORT_MAP = {
        "default": "popularity",
        "price_asc": "price",
        "price_desc": "price_from_high_to_low",
        "rating_desc": "review_score_and_price",
        "reviews_desc": "review_score_and_price",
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

    @classmethod
    def build_search_url(cls, query: SearchQuery, *, offset: int = 0) -> str:
        lang = (query.locale or "vi-vn").split("-")[0]
        params: dict[str, Any] = {
            "ss": query.destination,
            "checkin": query.check_in,
            "checkout": query.check_out,
            "group_adults": query.adults,
            "group_children": query.children,
            "no_rooms": query.rooms,
            "selected_currency": query.currency.upper(),
            "order": cls.SORT_MAP.get(query.sort_by, "popularity"),
        }
        nflt = cls.build_nflt(query.filters, currency=query.currency)
        if nflt:
            params["nflt"] = nflt
        if offset > 0:
            params["offset"] = offset
        return f"{cls.BASE_URL}/searchresults.{lang}.html?{urlencode(params)}"

    _EXTRACT_CARDS_JS = """() => Array.from(document.querySelectorAll('[data-testid="property-card"]')).map(c => {
        const starEls = c.querySelectorAll('[data-testid="rating-stars"] span, [data-testid="rating-squares"] span');
        return {
            title: c.querySelector('[data-testid="title"]')?.innerText?.trim() || '',
            href: c.querySelector('a[data-testid="title-link"]')?.href || '',
            price_text: c.querySelector('[data-testid="price-and-discounted-price"]')?.innerText?.trim() || '',
            review_text: c.querySelector('[data-testid="review-score"]')?.innerText?.trim() || '',
            avail_text: c.querySelector('[data-testid="availability-single"]')?.innerText?.trim() || '',
            address: c.querySelector('[data-testid="address"], [data-testid="location"], [data-testid="distance"]')?.innerText?.trim() || '',
            image_url: c.querySelector('img[data-testid="image"]')?.src || '',
            stars: starEls.length || null
        };
    })"""

    def search(self, query: SearchQuery) -> list[HotelListing]:
        need_multi = query.fetch_all or query.limit is None or query.limit > 20 or query.filters is not None
        max_pages = query.max_pages if need_multi else 1

        raw_cards: list[dict[str, Any]] = []
        seen_hrefs: set[str] = set()
        with launch_sync_browser(self.browser_config) as browser:
            context = browser.new_context(
                locale=query.locale or "vi-VN",
                viewport=self.browser_config.viewport(),
                user_agent=DEFAULT_DESKTOP_UA,
            )
            page = context.new_page()
            try:
                page_idx = 0
                while max_pages is None or page_idx < max_pages:
                    offset = (query.page - 1 + page_idx) * 25
                    page_idx += 1
                    page_url = self.build_search_url(query, offset=offset)
                    page.goto(page_url, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
                    try:
                        page.wait_for_selector('[data-testid="property-card"]', timeout=20000)
                    except Exception:
                        cap = detect_captcha(page.content())
                        if cap:
                            raise RuntimeError(f"Booking.com blocked by {cap} CAPTCHA")
                        break

                    batch = page.evaluate(self._EXTRACT_CARDS_JS)
                    if not batch:
                        break
                    added = 0
                    for card in batch:
                        href = (card.get("href") or "").strip()
                        if not href or href.split("?")[0] in seen_hrefs:
                            continue
                        seen_hrefs.add(href.split("?")[0])
                        raw_cards.append(card)
                        added += 1
                    if added == 0:
                        break
                    if query.limit is not None and len(raw_cards) >= query.limit and query.filters is None:
                        break
            finally:
                context.close()

        parsed = self.parse_cards(raw_cards, query)
        if query.limit is not None and query.filters is None:
            return parsed[: query.limit]
        return parsed

    async def search_in_browser(self, browser: Any, query: SearchQuery) -> list[HotelListing]:
        """Run Booking.com search in an isolated tab on a shared async browser session."""
        need_multi = query.fetch_all or query.limit is None or query.limit > 20 or query.filters is not None
        max_pages = query.max_pages if need_multi else 1

        raw_cards: list[dict[str, Any]] = []
        seen_hrefs: set[str] = set()
        ctx = await browser.new_context(
            locale=query.locale or "vi-VN",
            viewport=self.browser_config.viewport(),
            user_agent=DEFAULT_DESKTOP_UA,
        )
        try:
            page = await ctx.new_page()
            page_idx = 0
            while max_pages is None or page_idx < max_pages:
                offset = (query.page - 1 + page_idx) * 25
                page_idx += 1
                page_url = self.build_search_url(query, offset=offset)
                await page.goto(page_url, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
                await page.wait_for_timeout(3500)
                batch = await page.evaluate(self._EXTRACT_CARDS_JS)
                if not batch:
                    cap = detect_captcha(await page.content())
                    if cap:
                        raise RuntimeError(f"Booking.com blocked by {cap} CAPTCHA")
                    break
                added = 0
                for card in batch:
                    href = (card.get("href") or "").strip()
                    if not href or href.split("?")[0] in seen_hrefs:
                        continue
                    seen_hrefs.add(href.split("?")[0])
                    raw_cards.append(card)
                    added += 1
                if added == 0:
                    break
                if query.limit is not None and len(raw_cards) >= query.limit and query.filters is None:
                    break
        finally:
            await ctx.close()

        parsed = self.parse_cards(raw_cards, query)
        if query.limit is not None and query.filters is None:
            return parsed[: query.limit]
        return parsed

    @classmethod
    def parse_cards(cls, cards: list[dict[str, Any]], query: SearchQuery) -> list[HotelListing]:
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
            total_price = parse_price_number(c.get("price_text"))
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

            stars_raw = c.get("stars")
            star_rating = float(stars_raw) if isinstance(stars_raw, (int, float)) and 1 <= stars_raw <= 5 else None

            listings.append(
                HotelListing(
                    provider=cls.name,
                    hotel_id=hotel_id,
                    name=name,
                    address=(c.get("address") or "").strip() or None,
                    star_rating=star_rating,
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

    @classmethod
    def parse_room_rows(
        cls,
        raw_rows: list[dict[str, Any]],
        *,
        nights: int = 1,
        currency: str = "VND",
    ) -> list[RoomOffer]:
        """Parse Booking.com `#hprt-table` rows (handling rowspan room names) into RoomOffer items."""
        offers: list[RoomOffer] = []
        current_room = "Standard Room"
        n = max(1, nights)
        for row in raw_rows:
            if row.get("room"):
                current_room = str(row["room"]).strip()
            total_price = parse_price_number(row.get("price"))
            price_per_night = round(total_price / n, 2) if total_price is not None else None
            cond = (row.get("conditions") or "").lower()
            offers.append(
                RoomOffer(
                    name=current_room,
                    is_available=True if total_price is not None else None,
                    price_per_night=price_per_night,
                    total_price=total_price,
                    currency=currency,
                    breakfast_included=("bao gồm bữa sáng" in cond or "breakfast included" in cond),
                    refundable=("hủy miễn phí" in cond or "free cancellation" in cond),
                )
            )
        return offers

    @classmethod
    def parse_review_cards(cls, raw_reviews: list[dict[str, Any]]) -> list[ReviewItem]:
        """Parse Booking.com review drawer cards into ReviewItem objects."""
        out: list[ReviewItem] = []
        seen: set[str] = set()
        for r in raw_reviews:
            pos = (r.get("pos") or "").strip()
            neg = (r.get("neg") or "").strip()
            raw = (r.get("raw") or "").strip()
            parts = []
            if pos:
                parts.append(f"+ {pos}")
            if neg:
                parts.append(f"- {neg}")
            text = "\n".join(parts) if parts else raw
            if not text:
                continue
            key = (raw or text)[:80]
            if key in seen:
                continue
            seen.add(key)
            m_sc = re.search(r"(\d+(?:[.,]\d+)?)", r.get("score") or "")
            rating = float(m_sc.group(1).replace(",", ".")) if m_sc else None
            if rating is not None and rating > 10.0:
                rating = None
            author = (r.get("reviewer") or "").strip() or None
            if author and "\n" in author:
                author = author.splitlines()[0].strip() or None
            out.append(
                ReviewItem(
                    source="Booking.com",
                    author=author,
                    rating=rating,
                    scale=10.0,
                    date=(r.get("date") or "").strip() or None,
                    title=(r.get("title") or "").strip() or None,
                    text=text,
                )
            )
        return out

    def _build_detail_url(
        self,
        hotel_id: str,
        *,
        check_in: Optional[str],
        check_out: Optional[str],
        adults: int,
        rooms: int,
        currency: str,
        locale: str,
    ) -> str:
        lang = (locale or "vi-vn").split("-")[0]
        if hotel_id.startswith("http://") or hotel_id.startswith("https://"):
            base = hotel_id
        else:
            base = f"{self.BASE_URL}/hotel/vn/{hotel_id}.{lang}.html"
        params: dict[str, Any] = {
            "group_adults": adults,
            "no_rooms": rooms,
            "selected_currency": currency.upper(),
        }
        if check_in:
            params["checkin"] = check_in
        if check_out:
            params["checkout"] = check_out
        sep = "&" if "?" in base else "?"
        return f"{base}{sep}{urlencode(params)}"

    def _fetch_detail_sync(
        self,
        hotel_id: str,
        *,
        check_in: Optional[str] = None,
        check_out: Optional[str] = None,
        adults: int = 2,
        rooms: int = 1,
        currency: str = "VND",
        locale: str = "vi-vn",
        reviews_limit: int = 20,
    ) -> HotelDetail:
        url = self._build_detail_url(
            hotel_id,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            rooms=rooms,
            currency=currency,
            locale=locale,
        )
        nights = 1
        if check_in and check_out:
            import datetime as dt

            try:
                nights = max(1, (dt.date.fromisoformat(check_out) - dt.date.fromisoformat(check_in)).days)
            except ValueError:
                nights = 1

        with launch_sync_browser(self.browser_config) as browser:
            ctx = browser.new_context(
                viewport=self.browser_config.viewport(),
                locale=locale or "vi-VN",
                user_agent=DEFAULT_DESKTOP_UA,
            )
            page = ctx.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
                page.wait_for_timeout(4000)

                cap = detect_captcha(page.content())
                if cap:
                    raise RuntimeError(f"Booking.com detail blocked by {cap} CAPTCHA")

                h1_loc = page.locator("h1, h2.pp-header__title").first
                h1 = h1_loc.inner_text().strip() if h1_loc.count() > 0 else hotel_id

                raw_rows = page.evaluate(
                    """() => Array.from(document.querySelectorAll('#hprt-table tbody tr, table.hprt-table tbody tr')).map(tr => ({
                        room: tr.querySelector('.hprt-roomtype-icon-link, .hprt-roomtype-name')?.innerText?.trim() || null,
                        bed: tr.querySelector('.hprt-roomtype-bed')?.innerText?.replace(/\\n+/g, ' ')?.trim() || null,
                        price: tr.querySelector('.bui-price-display__value, .prco-valign-middle-helper')?.innerText?.trim() || null,
                        conditions: tr.querySelector('.hprt-conditions-bui')?.innerText?.replace(/\\n+/g, ' | ')?.trim() || null,
                        maxOcc: tr.querySelector('.hprt-occupancy-occupancy-info')?.getAttribute('data-title') || null
                    }))"""
                )
                room_offers = self.parse_room_rows(raw_rows, nights=nights, currency=currency.upper())

                reviews: list[ReviewItem] = []
                if reviews_limit != 0:
                    rev_btn = page.locator(
                        '[data-testid="review-score-right-component"], a#show_reviews_tab, button:has-text("Đọc tất cả")'
                    ).first
                    if rev_btn.count() > 0:
                        try:
                            rev_btn.click(force=True, timeout=5000)
                            page.wait_for_timeout(3500)
                        except Exception:
                            pass

                    seen_keys: set[str] = set()
                    max_pages = max(1, (reviews_limit // 10) + 2) if reviews_limit > 0 else 20
                    for _ in range(max_pages):
                        batch_raw = page.evaluate(
                            """() => Array.from(document.querySelectorAll('[data-testid="review-card"], .review_list_new_item_block')).map(el => ({
                                raw: el.innerText.replace(/\\n+/g, ' | ').trim(),
                                reviewer: el.querySelector('[data-testid="review-avatar"] .a3332d346a, .bui-avatar-block__title, [data-testid="review-avatar"]')?.innerText?.split('\\n')[0]?.trim() || null,
                                score: el.querySelector('[data-testid="review-score"], [aria-label*="Đạt điểm"], [aria-label*="Scored"]')?.innerText?.trim() || null,
                                title: el.querySelector('[data-testid="review-title"]')?.innerText?.trim() || null,
                                pos: el.querySelector('[data-testid="review-positive-text"]')?.innerText?.trim() || null,
                                neg: el.querySelector('[data-testid="review-negative-text"]')?.innerText?.trim() || null,
                                date: el.querySelector('[data-testid="review-date"]')?.innerText?.trim() || null
                            }))"""
                        )
                        batch = self.parse_review_cards(batch_raw)
                        for rv in batch:
                            key = f"{rv.author}:{rv.text[:60]}"
                            if key in seen_keys:
                                continue
                            seen_keys.add(key)
                            reviews.append(rv)
                            if reviews_limit > 0 and len(reviews) >= reviews_limit:
                                break
                        if reviews_limit > 0 and len(reviews) >= reviews_limit:
                            break
                        next_btn = page.locator('button[aria-label*="Trang tiếp"], button[aria-label*="Next page"]').first
                        if next_btn.count() > 0 and next_btn.is_enabled():
                            try:
                                next_btn.click(timeout=4000)
                                page.wait_for_timeout(2500)
                            except Exception:
                                break
                        else:
                            break

                summary = (
                    ReviewSummary(scale=10.0, count=len(reviews), items=reviews)
                    if reviews
                    else None
                )
                return HotelDetail(
                    provider=self.name,
                    hotel_id=hotel_id,
                    name=h1,
                    booking_url=page.url,
                    rooms=room_offers,
                    reviews=summary,
                )
            finally:
                ctx.close()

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
        return self._fetch_detail_sync(
            hotel_id,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            rooms=rooms,
            locale=locale,
            reviews_limit=20,
        )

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
        return self._fetch_detail_sync(
            hotel_id,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            rooms=rooms,
            currency=currency,
            locale=locale,
            reviews_limit=0,
        ).rooms

    def get_reviews(
        self,
        hotel_id: str,
        *,
        limit: int = 10,
        locale: str = "vi-vn",
    ) -> list[ReviewItem]:
        detail = self._fetch_detail_sync(hotel_id, locale=locale, reviews_limit=limit)
        return detail.reviews.items if detail.reviews else []
