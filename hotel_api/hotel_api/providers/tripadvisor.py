"""TripAdvisor hotel search, ratings, amenities & guest reviews via CloakBrowser/headless."""
from __future__ import annotations

import re
from typing import Any, Optional

from hotel_api.browser import detect_captcha, launch_sync_browser, parse_vnd_int
from hotel_api.models import (
    HotelDetail,
    HotelListing,
    ReviewItem,
    ReviewSummary,
    SearchQuery,
)
from hotel_api.providers.base import BaseProvider


def _extract_ta_id(url: str, fallback: str) -> str:
    m = re.search(r"-d(\d+)-", url)
    if m:
        return m.group(1)
    return re.sub(r"[^a-zA-Z0-9_-]", "", fallback)[:32] or "tripadvisor"


class TripAdvisorProvider(BaseProvider):
    """Search TripAdvisor.com.vn hotels & scrape paginated reviews via headless browser."""

    name = "tripadvisor"
    is_browser_provider = True
    BASE_URL = "https://www.tripadvisor.com.vn"

    @classmethod
    def parse_search_items(cls, raw_items: list[dict[str, Any]], query: SearchQuery) -> list[HotelListing]:
        listings: list[HotelListing] = []
        seen: set[str] = set()
        nights = max(1, query.nights)
        for item in raw_items:
            url = (item.get("url") or "").strip()
            name = (item.get("name") or "").strip()
            if not name or not url or url in seen:
                continue
            seen.add(url)
            txt = item.get("cardText") or ""
            m_bub = re.search(r"(\d+[.,]\d+)\s*(?:trên|of)\s*5", txt, re.I)
            m_cnt = re.search(r"\(([\d.,]+)\)", txt)
            m_pr = re.search(r"(\d{1,3}(?:\.\d{3})+)\s*₫", txt)

            rating_5 = float(m_bub.group(1).replace(",", ".")) if m_bub else None
            p_int = parse_vnd_int(m_pr.group(1)) if m_pr else None
            price_val = float(p_int) if p_int is not None else None
            review_cnt = int(re.sub(r"[^\d]", "", m_cnt.group(1))) if m_cnt else None

            listings.append(
                HotelListing(
                    provider=cls.name,
                    hotel_id=_extract_ta_id(url, name),
                    name=name,
                    price_per_night=price_val,
                    total_price=round(price_val * nights, 2) if price_val is not None else None,
                    currency=query.currency.upper(),
                    is_available=True if price_val is not None else None,
                    booking_url=url,
                    rating=rating_5,
                    rating_scale=5.0,
                    review_count=review_cnt,
                    image_url=(item.get("img") or "").strip() or None,
                )
            )
        return listings

    @classmethod
    def parse_review_cards(cls, raw_reviews: list[dict[str, Any]]) -> list[ReviewItem]:
        out: list[ReviewItem] = []
        seen: set[str] = set()
        for r in raw_reviews:
            raw = (r.get("raw") or "").strip()
            text = (r.get("text") or raw).strip()
            if not text:
                continue
            key = (raw or text)[:80]
            if key in seen:
                continue
            seen.add(key)
            m_bub = re.search(r"(\d+[.,]\d+|\d)\s*(?:trên|of)\s*5", (r.get("bubble") or "") + " " + raw, re.I)
            rating = float(m_bub.group(1).replace(",", ".")) if m_bub else None
            author = (r.get("reviewer") or "").strip() or None
            date_str = None
            if not author and "|" in raw:
                parts = [p.strip() for p in raw.split("|")]
                if parts and len(parts[0]) <= 50 and "đánh giá" not in parts[0].lower():
                    author = parts[0]
            m_date = re.search(r"(?:đã viết một đánh giá|wrote a review)\s+([^|]+)", raw, re.I)
            if m_date:
                date_str = m_date.group(1).strip()
            out.append(
                ReviewItem(
                    source="Tripadvisor",
                    author=author,
                    rating=rating,
                    scale=5.0,
                    date=date_str,
                    title=(r.get("title") or "").strip() or None,
                    text=text,
                )
            )
        return out

    _EXTRACT_ITEMS_JS = """() => {
        const links = Array.from(document.querySelectorAll('a[href*="/Hotel_Review-"]'));
        const byHref = new Map();
        for (const a of links) {
            const clean = a.href.split('#')[0];
            if (!byHref.has(clean)) {
                let card = a.closest('article, [data-automation="hotel-card"], li');
                if (!card) {
                    let cur = a.parentElement;
                    for (let i = 0; i < 6 && cur; i++) {
                        if (cur.querySelectorAll('a[href*="/Hotel_Review-"]').length <= 2 && (cur.innerText || '').length > 40) {
                            card = cur;
                            break;
                        }
                        cur = cur.parentElement;
                    }
                }
                const txt = (card ? card.innerText : a.innerText) || '';
                const img = card ? (card.querySelector('img')?.src || card.querySelector('img')?.getAttribute('data-src') || null) : null;
                const title = a.innerText.trim();
                if (title && !title.includes('bong bóng') && !title.includes('đánh giá')) {
                    byHref.set(clean, {name: title, url: clean, img, cardText: txt.replace(/\\n+/g, ' | ').trim()});
                }
            }
        }
        return Array.from(byHref.values());
    }"""

    def _find_area_hotels_url_sync(self, page: Any, destination: str) -> str:
        page.goto(f"{self.BASE_URL}/Hotels", wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
        page.wait_for_timeout(3000)

        inp = page.locator('input[type="search"], input[placeholder*="Điểm đến"], input[name="q"]').first
        if inp.count() > 0:
            inp.click(force=True)
            inp.fill(destination)
            page.wait_for_timeout(2000)
            sug = page.locator('a[href*="/Hotels-g"], a[href*="/Tourism-g"]').first
            if sug.count() > 0:
                href = sug.get_attribute("href")
                if href:
                    url = href if href.startswith("http") else f"{self.BASE_URL}{href}"
                    return re.sub(r"/Tourism-g(\d+)-([^-]+)-", r"/Hotels-g\1-\2-Hotels.", url).split("?")[0]
            inp.press("Enter")
            page.wait_for_timeout(3500)
            if "/Hotels-g" in page.url:
                return page.url

        hotels_url = page.evaluate(
            """() => {
                const links = Array.from(document.querySelectorAll('a[href*="/Hotels-g"]'));
                return links.length ? links[0].href : null;
            }"""
        )
        if hotels_url:
            return hotels_url

        geo = page.evaluate(
            """() => {
                const a = document.querySelector('a[href*="-g"]');
                if (!a) return null;
                const m = a.href.match(/-g(\\d+)-/);
                return m ? m[1] : null;
            }"""
        )
        if geo:
            return f"{self.BASE_URL}/Hotels-g{geo}-Hotels.html"
        raise RuntimeError(f"TripAdvisor could not resolve hotel area for '{destination}'")

    def search(self, query: SearchQuery) -> list[HotelListing]:
        max_pages = query.max_pages if query.max_pages is not None else 10
        with launch_sync_browser(self.browser_config) as browser:
            ctx = browser.new_context(viewport=self.browser_config.viewport(), locale=query.locale or "vi-VN")
            page = ctx.new_page()
            try:
                base_url = self._find_area_hotels_url_sync(page, query.destination)
                all_items: list[HotelListing] = []
                seen_urls: set[str] = set()
                offset = (query.page - 1) * 30

                for _ in range(max_pages):
                    page_url = base_url if offset == 0 else re.sub(r"(Hotels-g\d+-)", rf"\1oa{offset}-", base_url)
                    page.goto(page_url, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
                    page.wait_for_timeout(4500)
                    cap = detect_captcha(page.content())
                    if cap:
                        raise RuntimeError(f"TripAdvisor blocked by {cap} CAPTCHA")

                    raw_items = page.evaluate(self._EXTRACT_ITEMS_JS)
                    if not raw_items:
                        break

                    parsed = self.parse_search_items(raw_items, query)
                    added = 0
                    for h in parsed:
                        if h.booking_url in seen_urls:
                            continue
                        seen_urls.add(h.booking_url)
                        all_items.append(h)
                        added += 1
                        if query.limit is not None and len(all_items) >= query.limit and query.filters is None:
                            break
                    if added == 0 or (query.limit is not None and len(all_items) >= query.limit and query.filters is None):
                        break
                    offset += 30

                return all_items
            finally:
                ctx.close()

    async def search_in_browser(self, browser: Any, query: SearchQuery) -> list[HotelListing]:
        """Run TripAdvisor search in an isolated tab on a shared async browser session."""
        ctx = await browser.new_context(viewport=self.browser_config.viewport(), locale=query.locale or "vi-VN")
        try:
            page = await ctx.new_page()
            await page.goto(f"{self.BASE_URL}/Hotels", wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
            await page.wait_for_timeout(2500)
            inp = page.locator('input[type="search"], input[placeholder*="Điểm đến"], input[name="q"]').first
            if await inp.count() > 0:
                await inp.click(force=True)
                await inp.fill(query.destination)
                await page.wait_for_timeout(1800)
                sug = page.locator('a[href*="/Hotels-g"], a[href*="/Tourism-g"]').first
                if await sug.count() > 0:
                    href = await sug.get_attribute("href")
                    if href:
                        u = href if href.startswith("http") else f"{self.BASE_URL}{href}"
                        u = re.sub(r"/Tourism-g(\d+)-([^-]+)-", r"/Hotels-g\1-\2-Hotels.", u).split("?")[0]
                        await page.goto(u, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
                        await page.wait_for_timeout(3500)
            cap = detect_captcha(await page.content())
            if cap:
                raise RuntimeError(f"TripAdvisor blocked by {cap} CAPTCHA")
            raw_items = await page.evaluate(self._EXTRACT_ITEMS_JS)
            parsed = self.parse_search_items(raw_items, query)
            if query.limit is not None and query.filters is None:
                return parsed[: query.limit]
            return parsed
        finally:
            await ctx.close()

    def _fetch_detail_sync(
        self,
        hotel_id: str,
        *,
        locale: str = "vi-vn",
        reviews_limit: int = 20,
    ) -> HotelDetail:
        if hotel_id.startswith("http://") or hotel_id.startswith("https://"):
            hotel_url = hotel_id
        else:
            hotel_url = f"{self.BASE_URL}/Hotel_Review-d{hotel_id}.html"

        with launch_sync_browser(self.browser_config) as browser:
            ctx = browser.new_context(viewport=self.browser_config.viewport(), locale=locale or "vi-VN")
            page = ctx.new_page()
            try:
                reviews: list[ReviewItem] = []
                seen_keys: set[str] = set()
                h1: Optional[str] = None
                amenities: list[str] = []

                offset = 0
                max_pages = 20 if reviews_limit == 0 else max(1, (reviews_limit // 10) + 2)
                for _ in range(max_pages):
                    page_url = hotel_url if offset == 0 else re.sub(r"(-Reviews-)", rf"\1or{offset}-", hotel_url)
                    page.goto(page_url, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
                    page.wait_for_timeout(4000)
                    cap = detect_captcha(page.content())
                    if cap:
                        raise RuntimeError(f"TripAdvisor detail blocked by {cap} CAPTCHA")

                    if h1 is None:
                        h1 = page.locator("h1").first.inner_text().strip() if page.locator("h1").count() > 0 else hotel_id
                        amenities = page.evaluate(
                            """() => Array.from(document.querySelectorAll('[data-test-target="amenity_text"]')).map(e => e.innerText.trim()).slice(0, 25)"""
                        )

                    batch_raw = page.evaluate(
                        """() => Array.from(document.querySelectorAll('[data-test-target="HR_CC_CARD"], [data-automation="reviewCard"]')).map(el => ({
                            raw: el.innerText.replace(/\\n+/g, ' | ').trim(),
                            title: el.querySelector('[data-test-target="review-title"], a[href*="/ShowUserReviews"]')?.innerText?.trim() || null,
                            text: el.querySelector('q, [data-test-target="review-text"]')?.innerText?.trim() || null,
                            reviewer: el.querySelector('a[href*="/Profile/"]')?.innerText?.trim() || null,
                            bubble: el.querySelector('svg title, [aria-label*="trên 5"], [aria-label*="of 5"]')?.textContent || el.querySelector('[aria-label*="trên 5"], [aria-label*="of 5"]')?.getAttribute('aria-label') || null
                        }))"""
                    )
                    if not batch_raw:
                        break
                    batch = self.parse_review_cards(batch_raw)
                    added = 0
                    for rv in batch:
                        key = f"{rv.author}:{rv.text[:60]}"
                        if key in seen_keys:
                            continue
                        seen_keys.add(key)
                        reviews.append(rv)
                        added += 1
                        if reviews_limit > 0 and len(reviews) >= reviews_limit:
                            break
                    if added == 0 or (reviews_limit > 0 and len(reviews) >= reviews_limit):
                        break
                    offset += 10

                summary = (
                    ReviewSummary(scale=5.0, count=len(reviews), items=reviews)
                    if reviews
                    else None
                )
                return HotelDetail(
                    provider=self.name,
                    hotel_id=hotel_id,
                    name=h1 or hotel_id,
                    booking_url=hotel_url,
                    amenities=amenities,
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

    def get_reviews(
        self,
        hotel_id: str,
        *,
        limit: int = 10,
        locale: str = "vi-vn",
    ) -> list[ReviewItem]:
        detail = self._fetch_detail_sync(hotel_id, locale=locale, reviews_limit=limit)
        return detail.reviews.items if detail.reviews else []
