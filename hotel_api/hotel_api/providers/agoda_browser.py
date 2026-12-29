"""Agoda headless browser provider (CloakBrowser/Playwright) complementing the fast HTTP AgodaProvider."""
from __future__ import annotations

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


class AgodaBrowserProvider(BaseProvider):
    """Agoda.com search, rooms & reviews using headless CloakBrowser/Playwright (useful as anti-bot fallback)."""

    name = "agoda_browser"
    is_browser_provider = True
    BASE_URL = "https://www.agoda.com"

    SORT_MAP = {
        "default": "Recommended",
        "price_asc": "PriceLowToHigh",
        "price_desc": "PriceHighToLow",
        "rating_desc": "ReviewScore",
        "reviews_desc": "ReviewScore",
        "stars_desc": "StarRatingHighToLow",
    }

    @classmethod
    def parse_search_cards(cls, raw_cards: list[dict[str, Any]], query: SearchQuery) -> list[HotelListing]:
        listings: list[HotelListing] = []
        seen_ids: set[str] = set()
        nights = max(1, query.nights)
        for item in raw_cards:
            name = (item.get("name") or "").strip()
            if not name:
                continue
            hid = str(item.get("id") or name)
            if hid in seen_ids:
                continue
            seen_ids.add(hid)

            p_int = parse_vnd_int(item.get("price"))
            if p_int is None:
                m_p = re.search(r"(\d{1,3}(?:\.\d{3})+)\s*(?:₫|VND)", item.get("cardText") or "")
                if m_p:
                    p_int = parse_vnd_int(m_p.group(1))
            price_val = float(p_int) if p_int is not None else None
            orig_int = parse_vnd_int(item.get("orig"))
            orig_val = float(orig_int) if orig_int is not None else None

            card_txt = item.get("cardText") or ""
            sc_txt = item.get("score") or card_txt
            m_sc = re.search(r"(\d+[.,]\d+)", sc_txt) if item.get("score") else None
            if not m_sc:
                m_sc = re.search(
                    r"(\d+[.,]\d+)[\s|]+(?:Tuyệt vời|Xuất sắc|Rất tốt|Tốt|Hài lòng|Trên cả tuyệt vời|Exceptional|Excellent|Very good|Good)",
                    card_txt,
                    re.I,
                )
            if not m_sc:
                m_sc = re.search(r"(?:^|\|\s*)([6-9][.,]\d|10[.,]0)(?:\s*\||\s*$)", card_txt)
            m_cnt = re.search(r"([\d.,]+)\s*(?:đánh giá|nhận xét|reviews?)", sc_txt, re.I)
            if not m_cnt:
                m_cnt = re.search(r"([\d.,]+)\s*(?:đánh giá|nhận xét|reviews?)", card_txt, re.I)
            m_st = re.search(r"(\d+(?:[.,]\d+)?)", item.get("starAttr") or "")
            if not m_st:
                m_st = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:sao\s*trên\s*5|stars?\s*out\s*of\s*5)", card_txt, re.I)

            rating_val = float(m_sc.group(1).replace(",", ".")) if m_sc else None
            star_val = float(m_st.group(1).replace(",", ".")) if m_st else None
            rev_cnt = int(re.sub(r"[^\d]", "", m_cnt.group(1))) if m_cnt else None

            listings.append(
                HotelListing(
                    provider=cls.name,
                    hotel_id=hid,
                    name=name,
                    address=(item.get("area") or "").strip() or None,
                    star_rating=star_val,
                    price_per_night=price_val,
                    total_price=round(price_val * nights, 2) if price_val is not None else None,
                    original_price=orig_val,
                    currency=query.currency.upper(),
                    is_available=True if price_val is not None else None,
                    booking_url=(item.get("url") or "").strip(),
                    rating=rating_val,
                    rating_scale=10.0,
                    review_count=rev_cnt,
                    image_url=(item.get("img") or "").strip() or None,
                )
            )
        return listings

    @classmethod
    def parse_room_groups(cls, raw_groups: list[dict[str, Any]], *, currency: str = "VND") -> list[RoomOffer]:
        offers: list[RoomOffer] = []
        for g in raw_groups:
            room_name = (g.get("name") or "").strip()
            plans = g.get("rate_plans") or []
            if not plans and room_name:
                offers.append(RoomOffer(name=room_name, currency=currency))
                continue
            for pl in plans:
                p_int = parse_vnd_int(pl.get("price_text"))
                price_val = float(p_int) if p_int is not None else None
                summary = (pl.get("summary") or "").lower()
                offers.append(
                    RoomOffer(
                        name=room_name or None,
                        is_available=True if price_val is not None else None,
                        price_per_night=price_val,
                        currency=currency,
                        breakfast_included=("bữa sáng" in summary or "breakfast" in summary),
                        refundable=("hủy miễn phí" in summary or "free cancellation" in summary),
                    )
                )
        return offers

    @classmethod
    def parse_review_cards(cls, raw_reviews: list[dict[str, Any]]) -> list[ReviewItem]:
        out: list[ReviewItem] = []
        for rv in raw_reviews:
            text = (rv.get("text") or rv.get("raw") or "").strip()
            if not text:
                continue
            m = re.search(r"(\d+[.,]\d+)", rv.get("score") or "")
            rating = float(m.group(1).replace(",", ".")) if m else None
            out.append(
                ReviewItem(
                    source="Agoda",
                    author=(rv.get("reviewer") or "").strip() or None,
                    rating=rating,
                    scale=10.0,
                    date=(rv.get("date") or "").strip() or None,
                    title=(rv.get("title") or "").strip() or None,
                    text=text,
                )
            )
        return out

    _EXTRACT_CARDS_JS = """() => Array.from(document.querySelectorAll('[data-selenium="hotel-item"], li[data-hotelid]')).map(el => {
        const id = el.getAttribute('data-hotelid') || null;
        const name = el.querySelector('[data-selenium="hotel-name"]')?.innerText?.trim() || null;
        const price = el.querySelector('[data-selenium="display-price"], [data-element-name="final-price"], [data-testid="price"]')?.innerText?.trim() || null;
        const orig = el.querySelector('[data-selenium="crossed-out-price"]')?.innerText?.trim() || null;
        const area = el.querySelector('[data-selenium="area-city-text"]')?.innerText?.trim() || null;
        const score = el.querySelector('[data-testid="review-score"], [data-selenium="number-review"], [class*="ReviewScore"]')?.innerText?.replace(/\\n+/g, ' | ')?.trim() || null;
        const url = el.querySelector('a')?.href || null;
        const img = el.querySelector('img')?.src || el.querySelector('img')?.getAttribute('data-src') || null;
        const starAttr = el.querySelector('[data-selenium="hotel-star-rating"]')?.getAttribute('aria-label') || '';
        return {id, name, price, orig, area, score, url, img, starAttr, cardText: el.innerText.replace(/\\n+/g, ' | ').trim()};
    })"""

    def _build_search_url(self, city_id: Any, query: SearchQuery) -> str:
        loc = (query.locale or "vi-vn").lower()
        params: dict[str, Any] = {
            "city": city_id,
            "checkIn": query.check_in,
            "los": max(1, query.nights),
            "rooms": query.rooms,
            "adults": query.adults,
            "children": query.children,
            "currencyCode": query.currency.upper(),
            "sort": self.SORT_MAP.get(query.sort_by, "Recommended"),
        }
        f = query.filters
        if f is not None:
            if f.min_stars is not None:
                lo_s = max(1, int(f.min_stars))
                hi_s = min(5, int(f.max_stars)) if f.max_stars is not None else 5
                params["starRating"] = ",".join(str(s) for s in range(lo_s, hi_s + 1))
            if f.min_rating is not None:
                params["reviewScore"] = int(f.min_rating)
            if f.min_price is not None:
                params["priceFrom"] = int(f.min_price)
            if f.max_price is not None:
                params["priceTo"] = int(f.max_price)
        return f"{self.BASE_URL}/{loc}/search?{urlencode(params)}"

    def search(self, query: SearchQuery) -> list[HotelListing]:
        loc = (query.locale or "vi-vn").lower()
        with launch_sync_browser(self.browser_config) as browser:
            ctx = browser.new_context(viewport=self.browser_config.viewport(), locale=query.locale or "vi-VN")
            page = ctx.new_page()
            try:
                page.goto(f"{self.BASE_URL}/{loc}", wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
                page.wait_for_timeout(2000)
                sug = page.evaluate(
                    """async ({q, loc}) => {
                        const r = await fetch(`/api/cronos/search/GetUnifiedSuggestResult/3/24/24/0/${loc}/?searchText=` + encodeURIComponent(q));
                        return await r.json();
                    }""",
                    {"q": query.destination, "loc": loc},
                )
                items = sug.get("ViewModelList") or []
                if not items:
                    raise RuntimeError(f"Agoda could not resolve destination '{query.destination}'")
                city_id = items[0].get("CityId") or items[0].get("ObjectId")

                search_url = self._build_search_url(city_id, query)
                page.goto(search_url, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
                page.wait_for_timeout(5500)

                cap = detect_captcha(page.content())
                if cap:
                    raise RuntimeError(f"Agoda blocked by {cap} CAPTCHA")

                listings: list[HotelListing] = []
                seen_ids: set[str] = set()
                stagnant = 0
                max_steps = 80 if query.limit is None else max(20, query.limit)

                for _ in range(max_steps):
                    raw_cards = page.evaluate(self._EXTRACT_CARDS_JS)
                    parsed = self.parse_search_cards(raw_cards, query)
                    added = 0
                    for h in parsed:
                        if h.hotel_id in seen_ids:
                            continue
                        seen_ids.add(h.hotel_id)
                        listings.append(h)
                        added += 1
                        if query.limit is not None and len(listings) >= query.limit and query.filters is None:
                            break
                    if query.limit is not None and len(listings) >= query.limit and query.filters is None:
                        break
                    stagnant = 0 if added > 0 else stagnant + 1
                    if stagnant >= 3:
                        next_btn = page.locator('button[data-selenium="pagination-next-btn"], button#paginationNext').first
                        if next_btn.count() > 0 and next_btn.is_enabled():
                            next_btn.click(force=True)
                            page.wait_for_timeout(4000)
                            stagnant = 0
                        else:
                            break
                    else:
                        page.evaluate("window.scrollBy(0, 1600)")
                        page.wait_for_timeout(1400)
                return listings
            finally:
                ctx.close()

    async def search_in_browser(self, browser: Any, query: SearchQuery) -> list[HotelListing]:
        """Run Agoda browser search in an isolated tab on a shared async browser session."""
        loc = (query.locale or "vi-vn").lower()
        ctx = await browser.new_context(viewport=self.browser_config.viewport(), locale=query.locale or "vi-VN")
        try:
            page = await ctx.new_page()
            await page.goto(f"{self.BASE_URL}/{loc}", wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
            await page.wait_for_timeout(2000)
            sug = await page.evaluate(
                """async ({q, loc}) => {
                    const r = await fetch(`/api/cronos/search/GetUnifiedSuggestResult/3/24/24/0/${loc}/?searchText=` + encodeURIComponent(q));
                    return await r.json();
                }""",
                {"q": query.destination, "loc": loc},
            )
            items = sug.get("ViewModelList") or []
            if not items:
                raise RuntimeError(f"Agoda could not resolve destination '{query.destination}'")
            cid = items[0].get("CityId") or items[0].get("ObjectId")
            url = self._build_search_url(cid, query)
            await page.goto(url, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
            await page.wait_for_timeout(4500)
            await page.evaluate("window.scrollBy(0, 1800)")
            await page.wait_for_timeout(1500)
            cap = detect_captcha(await page.content())
            if cap:
                raise RuntimeError(f"Agoda blocked by {cap} CAPTCHA")
            raw_cards = await page.evaluate(self._EXTRACT_CARDS_JS)
            parsed = self.parse_search_cards(raw_cards, query)
            if query.limit is not None and query.filters is None:
                return parsed[: query.limit]
            return parsed
        finally:
            await ctx.close()

    def _fetch_detail_sync(
        self,
        hotel_id: str,
        *,
        currency: str = "VND",
        locale: str = "vi-vn",
        reviews_limit: int = 20,
    ) -> HotelDetail:
        if hotel_id.startswith("http://") or hotel_id.startswith("https://"):
            url = hotel_id
        else:
            loc = (locale or "vi-vn").lower()
            url = f"{self.BASE_URL}/{loc}/search?selectedproperty={hotel_id}"

        with launch_sync_browser(self.browser_config) as browser:
            ctx = browser.new_context(viewport=self.browser_config.viewport(), locale=locale or "vi-VN")
            page = ctx.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
                page.wait_for_timeout(5000)
                for y in (900, 2000, 3500, 5000):
                    page.evaluate(f"window.scrollTo(0, {y})")
                    page.wait_for_timeout(1200)

                h1_loc = page.locator("h1, [data-selenium='hotel-header-name']").first
                h1 = h1_loc.inner_text().strip() if h1_loc.count() > 0 else hotel_id

                raw_groups = page.evaluate(
                    """() => {
                        const groups = Array.from(document.querySelectorAll('[data-selenium="MasterRoom"], .MasterRoom'));
                        return groups.map(g => {
                            const name = g.querySelector('[data-selenium="masterroom-title-name"], span[data-testid="room-name"], h3, h4')?.innerText?.trim() || null;
                            const rows = Array.from(g.querySelectorAll('[data-selenium="ChildRoomsList"] > div, .ChildRoomsList-room'));
                            const plans = rows.map(r => {
                                const txt = r.innerText.replace(/\\n+/g, ' | ').trim();
                                const pEl = r.querySelector('[data-selenium="price-display"], [class*="PriceDisplay"]');
                                return {price_text: pEl?.innerText?.trim() || null, summary: txt.slice(0, 220)};
                            });
                            return {name, rate_plans: plans};
                        }).filter(x => x.name);
                    }"""
                )
                room_offers = self.parse_room_groups(raw_groups, currency=currency.upper())

                raw_reviews = page.evaluate(
                    """(lim) => {
                        const els = Array.from(document.querySelectorAll('[data-selenium="review-card"], .Review-comment'));
                        const slice = lim > 0 ? els.slice(0, lim) : els;
                        return slice.map(el => ({
                            reviewer: el.querySelector('[data-selenium="reviewer-name"], .Review-comment-reviewer')?.innerText?.trim() || null,
                            score: el.querySelector('[data-selenium="review-score"], .Review-comment-leftScore')?.innerText?.trim() || null,
                            title: el.querySelector('[data-selenium="review-title"], .Review-comment-bodyTitle')?.innerText?.trim() || null,
                            text: el.querySelector('[data-selenium="review-text"], .Review-comment-bodyText')?.innerText?.trim() || null,
                            date: el.querySelector('[data-selenium="review-date"], .Review-statusBar-date')?.innerText?.trim() || null,
                            raw: el.innerText.replace(/\\n+/g, ' | ').trim().slice(0, 350)
                        }));
                    }""",
                    reviews_limit,
                )
                review_items = self.parse_review_cards(raw_reviews)
                summary = (
                    ReviewSummary(scale=10.0, count=len(review_items), items=review_items)
                    if review_items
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
        return self._fetch_detail_sync(hotel_id, locale=locale, reviews_limit=20)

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
        return self._fetch_detail_sync(hotel_id, currency=currency, locale=locale, reviews_limit=0).rooms

    def get_reviews(
        self,
        hotel_id: str,
        *,
        limit: int = 10,
        locale: str = "vi-vn",
    ) -> list[ReviewItem]:
        detail = self._fetch_detail_sync(hotel_id, locale=locale, reviews_limit=limit)
        return detail.reviews.items if detail.reviews else []
