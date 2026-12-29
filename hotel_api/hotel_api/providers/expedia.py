"""Expedia.com & Hotels.com providers using CloakBrowser/headless browser."""
from __future__ import annotations

import re
from typing import Any, Optional
from urllib.parse import parse_qs, urlencode, urlparse

from hotel_api.browser import detect_captcha, launch_sync_browser, parse_price_number, parse_vnd_int
from hotel_api.models import (
    HotelDetail,
    HotelListing,
    ReviewItem,
    ReviewSummary,
    RoomOffer,
    SearchQuery,
)
from hotel_api.providers.base import BaseProvider


def _extract_expedia_id(href: str, fallback: str) -> str:
    m = re.search(r"/ho(\d+)", href) or re.search(r"\.h(\d+)\.", href)
    if m:
        return m.group(1)
    return re.sub(r"[^a-zA-Z0-9_-]", "", fallback)[:32] or "expedia"


class ExpediaGroupProvider(BaseProvider):
    """Shared base provider for Expedia Group sites (Expedia.com & Hotels.com)."""

    is_browser_provider = True
    HOST: str = "https://www.expedia.com"

    SORT_MAP = {
        "default": "RECOMMENDED",
        "price_asc": "PRICE_LOW_TO_HIGH",
        "price_desc": "PRICE_HIGH_TO_LOW",
        "rating_desc": "REVIEW",
        "reviews_desc": "REVIEW",
        "stars_desc": "PROPERTY_CLASS",
    }

    @classmethod
    def build_search_url(cls, query: SearchQuery) -> str:
        params: list[tuple[str, Any]] = [
            ("destination", query.destination),
            ("startDate", query.check_in),
            ("endDate", query.check_out),
            ("adults", query.adults),
            ("rooms", query.rooms),
            ("currency", query.currency.upper()),
            ("sort", cls.SORT_MAP.get(query.sort_by, "RECOMMENDED")),
        ]
        if query.children > 0:
            params.append(("children", ",".join(["5"] * query.children)))
        f = query.filters
        if f is not None:
            if f.min_stars is not None:
                lo_s = max(1, int(f.min_stars))
                hi_s = min(5, int(f.max_stars)) if f.max_stars is not None else 5
                for s in range(lo_s, hi_s + 1):
                    params.append(("star", s * 10))
            if f.min_rating is not None:
                params.append(("guestRating", int(round(f.min_rating * 10))))
            if f.min_price is not None:
                params.append(("price", int(f.min_price)))
            if f.max_price is not None:
                params.append(("price", int(f.max_price)))
        return f"{cls.HOST}/Hotel-Search?{urlencode(params)}"

    @classmethod
    def parse_cards(cls, raw_cards: list[dict[str, Any]], query: SearchQuery) -> list[HotelListing]:
        listings: list[HotelListing] = []
        seen: set[str] = set()
        nights = max(1, query.nights)
        for item in raw_cards:
            name = (item.get("name") or "").strip()
            if not name:
                continue
            href = (item.get("href") or item.get("url") or "").strip()
            key = (href or name).split("?")[0]
            if key in seen:
                continue
            seen.add(key)

            qs = parse_qs(urlparse(href).query) if href else {}
            detected_currency = query.currency.upper()
            if qs.get("top_cur"):
                detected_currency = qs["top_cur"][0].upper()
            elif "$" in (item.get("text") or "") and "₫" not in (item.get("text") or ""):
                detected_currency = "USD"
            elif "₫" in (item.get("text") or ""):
                detected_currency = "VND"

            price_val: Optional[float] = None
            if qs.get("top_dp"):
                if detected_currency == "VND":
                    p_int = parse_vnd_int(qs["top_dp"][0])
                    price_val = float(p_int) if p_int is not None else parse_price_number(qs["top_dp"][0])
                else:
                    price_val = parse_price_number(qs["top_dp"][0])
            txt = item.get("text") or ""
            if price_val is None:
                m_p = re.search(r"(\d{1,3}(?:\.\d{3})+)\s*₫", txt)
                if m_p:
                    p_int = parse_vnd_int(m_p.group(1))
                    price_val = float(p_int) if p_int is not None else None
                    detected_currency = "VND"
                else:
                    m_usd = re.search(r"\$\s*([\d,]+(?:\.\d+)?)", txt)
                    if m_usd:
                        price_val = parse_price_number(m_usd.group(1))
                        detected_currency = "USD"

            m_sc = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:/\s*10|out\s+of\s+10|trên\s+10)", txt, re.I)
            m_cnt = re.search(r"\(?([\d.,]+)\s*(?:đánh giá|nhận xét|reviews?)\)?", txt, re.I)
            m_st = re.search(r"(\d+(?:\.\d+)?)\s*(?:out\s+of\s+5|trên\s+5|sao|stars?)", txt, re.I)

            listings.append(
                HotelListing(
                    provider=cls.name,
                    hotel_id=_extract_expedia_id(href, name),
                    name=name,
                    address=(item.get("address") or "").strip() or None,
                    star_rating=float(m_st.group(1)) if m_st and 1 <= float(m_st.group(1)) <= 5 else None,
                    price_per_night=price_val,
                    total_price=round(price_val * nights, 2) if price_val is not None else None,
                    currency=detected_currency,
                    is_available=True if price_val is not None else None,
                    booking_url=href,
                    rating=float(m_sc.group(1).replace(",", ".")) if m_sc else None,
                    rating_scale=10.0,
                    review_count=int(re.sub(r"[^\d]", "", m_cnt.group(1))) if m_cnt else None,
                    image_url=(item.get("img") or "").strip() or None,
                )
            )
        return listings

    @classmethod
    def parse_room_cards(cls, raw_rooms: list[dict[str, Any]], *, currency: str = "VND") -> list[RoomOffer]:
        offers: list[RoomOffer] = []
        for r in raw_rooms:
            text = r.get("text") or ""
            detected_currency = currency
            price: Optional[float] = None
            m_pr = re.search(r"(\d{1,3}(?:\.\d{3})+)\s*₫", text)
            if m_pr:
                p_int = parse_vnd_int(m_pr.group(1))
                price = float(p_int) if p_int is not None else None
                detected_currency = "VND"
            else:
                m_usd = re.search(r"\$\s*([\d,]+(?:\.\d+)?)", text)
                if m_usd:
                    price = parse_price_number(m_usd.group(1))
                    detected_currency = "USD"
            low = text.lower()
            m_left = re.search(r"(?:chỉ còn|only|we have)\s+(\d+)\s+(?:phòng|left|rooms?)", low)
            avail_rooms = int(m_left.group(1)) if m_left else None
            name = (r.get("name") or "").strip()
            if name:
                name = re.sub(r"^(?:Xem tất cả ảnh|View all photos of)\s+", "", name, flags=re.I).strip()
            offers.append(
                RoomOffer(
                    name=name or None,
                    available_rooms=avail_rooms,
                    is_available=True if (price is not None or "đặt" in low or "reserve" in low) else None,
                    price_per_night=price,
                    currency=detected_currency,
                    breakfast_included=("bữa sáng" in low or "breakfast" in low),
                    refundable=("hủy miễn phí" in low or "free cancellation" in low or "fully refundable" in low or "hoàn tiền đầy đủ" in low),
                )
            )
        return offers

    @classmethod
    def parse_review_cards(cls, raw_reviews: list[dict[str, Any]]) -> list[ReviewItem]:
        out: list[ReviewItem] = []
        for r in raw_reviews:
            txt = (r.get("text") or "").strip()
            if not txt:
                continue
            m_sc = re.search(r"(\d+(?:[.,]\d+)?)\s*/\s*10", txt)
            out.append(
                ReviewItem(
                    source=cls.name,
                    rating=float(m_sc.group(1).replace(",", ".")) if m_sc else None,
                    scale=10.0,
                    text=txt,
                )
            )
        return out

    _EXTRACT_CARDS_JS = """() => Array.from(document.querySelectorAll('[data-stid="lodging-card-responsive"]')).map(c => {
        const candidates = Array.from(c.querySelectorAll('a[data-stid="open-hotel-information"], a[href*="/ho"], a[href*=".h"]'));
        const link = candidates.find(a => a.href && !a.href.includes('/login')) || candidates[0] || null;
        const href = link ? link.href : null;
        const h3 = c.querySelector('h3, h2');
        let name = h3 ? h3.innerText.trim() : null;
        if (name) {
            name = name.replace(/^Thư viện ảnh về\\s+/, '').replace(/^Photo gallery for\\s+/i, '').trim();
        }
        const img = c.querySelector('img')?.src || c.querySelector('img')?.getAttribute('data-src') || null;
        const addrEl = c.querySelector('[data-stid="content-hotel-neighborhood"], .uitk-text.uitk-type-300');
        const address = addrEl ? addrEl.innerText.trim() : null;
        const text = c.innerText.replace(/\\n+/g, ' | ').trim();
        return {name, href, text, img, address};
    })"""

    def search(self, query: SearchQuery) -> list[HotelListing]:
        url = self.build_search_url(query)
        max_clicks = query.max_pages if query.max_pages is not None else 20

        with launch_sync_browser(self.browser_config) as browser:
            ctx = browser.new_context(viewport=self.browser_config.viewport(), locale=query.locale or "vi-VN")
            page = ctx.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
                page.wait_for_timeout(5000)

                cap = detect_captcha(page.content())
                if cap:
                    raise RuntimeError(f"{self.name} blocked by {cap} CAPTCHA")

                for _ in range(max_clicks):
                    raw_cards = page.evaluate(self._EXTRACT_CARDS_JS)
                    if query.limit is not None and len(raw_cards) >= query.limit and query.filters is None:
                        break
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    page.wait_for_timeout(1200)
                    btn = page.locator(
                        'button[data-stid="show-more-results"], button:has-text("Xem thêm"), button:has-text("Show more")'
                    ).last
                    if btn.count() > 0 and btn.is_visible() and btn.is_enabled():
                        try:
                            prev = len(raw_cards)
                            btn.click(force=True, timeout=4000)
                            page.wait_for_timeout(3000)
                            if len(page.evaluate(self._EXTRACT_CARDS_JS)) <= prev:
                                break
                        except Exception:
                            break
                    else:
                        break

                raw_cards = page.evaluate(self._EXTRACT_CARDS_JS)
                parsed = self.parse_cards(raw_cards, query)
                if query.limit is not None and query.filters is None:
                    return parsed[: query.limit]
                return parsed
            finally:
                ctx.close()

    async def search_in_browser(self, browser: Any, query: SearchQuery) -> list[HotelListing]:
        """Run search in an isolated tab on a shared async browser session."""
        url = self.build_search_url(query)
        ctx = await browser.new_context(viewport=self.browser_config.viewport(), locale=query.locale or "vi-VN")
        try:
            page = await ctx.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
            await page.wait_for_timeout(4500)
            cap = detect_captcha(await page.content())
            if cap:
                raise RuntimeError(f"{self.name} blocked by {cap} CAPTCHA")
            raw_cards = await page.evaluate(self._EXTRACT_CARDS_JS)
            parsed = self.parse_cards(raw_cards, query)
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
            url = f"{self.HOST}/ho{hotel_id}/"

        with launch_sync_browser(self.browser_config) as browser:
            ctx = browser.new_context(viewport=self.browser_config.viewport(), locale=locale or "vi-VN")
            page = ctx.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
                page.wait_for_timeout(5000)

                cap = detect_captcha(page.content())
                if cap:
                    raise RuntimeError(f"{self.name} detail blocked by {cap} CAPTCHA")

                for y in (1200, 2600, 4200):
                    page.evaluate(f"window.scrollTo(0, {y})")
                    page.wait_for_timeout(1000)

                h1 = page.locator("h1").first.inner_text().strip() if page.locator("h1").count() > 0 else hotel_id
                raw_rooms = page.evaluate(
                    """() => Array.from(document.querySelectorAll('[data-stid^="property-offer-"], [data-stid="property-offer"], [data-stid="room-offer"], div[data-testid*="room-offer"]')).map(el => {
                        const badRe = /^(?:Xem tất cả ảnh|View all photos|Giá thấp nhất|Được đặt thường xuyên|Our lowest price|Popular|Reserve)/i;
                        const headings = Array.from(el.querySelectorAll('h3, h4')).map(h => h.innerText.trim()).filter(t => t && !badRe.test(t));
                        return {
                            name: headings[0] || el.querySelector('h3, h4')?.innerText?.trim() || null,
                            text: el.innerText.replace(/\\n+/g, ' | ').trim().slice(0, 1500)
                        };
                    })"""
                )
                room_offers = self.parse_room_cards(raw_rooms, currency=currency.upper())

                rev_btn = page.locator(
                    'button[data-stid="reviews-link"], a[data-stid="reviews-link"], button:has-text("Xem tất cả đánh giá"), button:has-text("See all reviews"), button:has-text("Xem tất cả"), button:has-text("See all")'
                ).first
                if rev_btn.count() > 0:
                    try:
                        rev_btn.click(force=True, timeout=4000)
                        page.wait_for_timeout(3000)
                    except Exception:
                        pass

                for _ in range(15):
                    cur_cnt = page.locator('[itemprop="review"], [data-stid="review-card"], section[role="dialog"] article').count()
                    if reviews_limit > 0 and cur_cnt >= reviews_limit:
                        break
                    more_rev = page.locator(
                        'section[role="dialog"] button:has-text("Xem thêm"), section[role="dialog"] button:has-text("More reviews")'
                    ).first
                    if more_rev.count() > 0 and more_rev.is_visible():
                        try:
                            more_rev.click(force=True, timeout=3000)
                            page.wait_for_timeout(2000)
                        except Exception:
                            break
                    else:
                        break

                raw_reviews = page.evaluate(
                    """(lim) => {
                        const els = Array.from(document.querySelectorAll('[itemprop="review"], [data-stid="review-card"], section[role="dialog"] article'));
                        const slice = lim > 0 ? els.slice(0, lim) : els;
                        return slice.map(el => ({text: el.innerText.replace(/\\n+/g, ' | ').trim()}));
                    }""",
                    reviews_limit,
                )
                review_items = self.parse_review_cards(raw_reviews)
                review_summary = (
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
                    reviews=review_summary,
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


class ExpediaProvider(ExpediaGroupProvider):
    """Expedia.com hotel search, rooms & reviews provider."""

    name = "expedia"
    HOST = "https://www.expedia.com"


class HotelsComProvider(ExpediaGroupProvider):
    """Hotels.com hotel search, rooms & reviews provider."""

    name = "hotels_com"
    HOST = "https://vi.hotels.com"
