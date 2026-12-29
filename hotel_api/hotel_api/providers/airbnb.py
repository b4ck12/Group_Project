"""Airbnb provider using unauthenticated SSR deferred state JSON (zero Playwright)."""
from __future__ import annotations

import base64
import json
import re
from typing import Any, Optional
from urllib.parse import quote, urlencode

from hotel_api.models import HotelDetail, HotelListing, ReviewSummary, SearchQuery
from hotel_api.providers.base import BaseProvider


def _parse_money(text: Optional[str]) -> Optional[float]:
    if not text:
        return None
    cleaned = re.sub(r"[^\d.,]", "", text)
    if not cleaned:
        return None
    # Handle VND thousands separators (e.g. "740.000") vs decimals (e.g. "1,234.56")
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


def _parse_rating(text: Optional[str]) -> tuple[Optional[float], Optional[int]]:
    if not text:
        return None, None
    m_score = re.search(r"(\d+[.,]\d+|\d+)", text)
    score = float(m_score.group(1).replace(",", ".")) if m_score else None
    m_cnt = re.search(r"\(([\d.,]+)\)", text)
    count = int(re.sub(r"[^\d]", "", m_cnt.group(1))) if m_cnt else None
    return score, count


def _decode_listing_id(encoded: str) -> str:
    if not encoded:
        return ""
    try:
        decoded = base64.b64decode(encoded).decode("utf-8")
        return decoded.split(":")[-1]
    except Exception:
        return encoded


class AirbnbProvider(BaseProvider):
    """Search Airbnb stays with live prices, discounts, ratings, review counts, and booking links."""

    name = "airbnb"
    BASE_URL = "https://www.airbnb.com.vn"

    def search(self, query: SearchQuery) -> list[HotelListing]:
        dest_slug = quote(query.destination.strip().replace(" ", "-"))
        base_params = {
            "checkin": query.check_in,
            "checkout": query.check_out,
            "adults": query.adults,
            "children": query.children,
        }
        base_url = f"{self.BASE_URL}/s/{dest_slug}/homes?{urlencode(base_params)}"
        resp = self.http.get(base_url, headers={"Accept": "text/html,application/xhtml+xml"})
        resp.raise_for_status()

        collected: list[HotelListing] = []
        seen_ids: set[str] = set()
        for it in self.parse_search_html(resp.text, query):
            if it.hotel_id not in seen_ids:
                seen_ids.add(it.hotel_id)
                collected.append(it)

        need_more = query.fetch_all or query.limit is None or len(collected) < query.limit
        if need_more and (query.max_pages is None or query.max_pages > 1):
            cursors = self._extract_page_cursors(resp.text)
            cursor_slice = cursors[1:] if query.max_pages is None else cursors[1 : query.max_pages]
            for cursor in cursor_slice:
                if query.limit is not None and len(collected) >= query.limit:
                    break
                page_url = f"{base_url}&pagination_search=true&cursor={quote(cursor)}"
                r_page = self.http.get(page_url, headers={"Accept": "text/html,application/xhtml+xml"})
                if r_page.status_code != 200:
                    break
                batch = self.parse_search_html(r_page.text, query)
                if not batch:
                    break
                added = 0
                for it in batch:
                    if it.hotel_id not in seen_ids:
                        seen_ids.add(it.hotel_id)
                        collected.append(it)
                        added += 1
                if added == 0:
                    break

        return collected[: query.limit] if query.limit is not None else collected

    @staticmethod
    def _extract_page_cursors(html: str) -> list[str]:
        m = re.search(r'id="data-deferred-state-0"[^>]*>(.*?)</script>', html, re.S)
        if not m:
            return []
        try:
            state = json.loads(m.group(1))
        except json.JSONDecodeError:
            return []
        for entry in state.get("niobeClientData") or []:
            if isinstance(entry, list) and len(entry) >= 2 and str(entry[0]).startswith("StaysSearch:"):
                return (
                    ((((entry[1] or {}).get("data") or {}).get("presentation") or {})
                     .get("staysSearch", {})
                     .get("results", {})
                     .get("paginationInfo") or {})
                    .get("pageCursors")
                    or []
                )
        return []

    @classmethod
    def parse_search_html(cls, html: str, query: SearchQuery) -> list[HotelListing]:
        m = re.search(r'id="data-deferred-state-0"[^>]*>(.*?)</script>', html, re.S)
        if not m:
            return []
        try:
            state = json.loads(m.group(1))
        except json.JSONDecodeError:
            return []

        results_raw: list[dict[str, Any]] = []
        for entry in state.get("niobeClientData") or []:
            if not isinstance(entry, list) or len(entry) < 2:
                continue
            key, payload = entry[0], entry[1]
            if isinstance(key, str) and key.startswith("StaysSearch:"):
                results_raw = (
                    (((payload or {}).get("data") or {}).get("presentation") or {})
                    .get("staysSearch", {})
                    .get("results", {})
                    .get("searchResults")
                    or []
                )
                break

        listings: list[HotelListing] = []
        nights = max(1, query.nights)
        for item in results_raw:
            encoded_id = (item.get("demandStayListing") or {}).get("id") or ""
            listing_id = _decode_listing_id(encoded_id)
            if not listing_id:
                continue

            name = (
                (item.get("nameLocalized") or {}).get("localizedStringWithTranslationPreference")
                or item.get("title")
                or f"Airbnb #{listing_id}"
            )
            subtitle = item.get("subtitle") or item.get("title")

            price_line = (item.get("structuredDisplayPrice") or {}).get("primaryLine") or {}
            price_text = price_line.get("discountedPrice") or price_line.get("price")
            orig_text = price_line.get("originalPrice")
            qualifier = (price_line.get("qualifier") or "").lower()

            parsed_price = _parse_money(price_text)
            original_price = _parse_money(orig_text)

            total_price: Optional[float] = None
            price_per_night: Optional[float] = None
            if parsed_price is not None:
                if "đêm" in qualifier and "cho " not in qualifier:
                    price_per_night = parsed_price
                    total_price = round(parsed_price * nights, 2)
                elif "night" in qualifier and "total" not in qualifier:
                    price_per_night = parsed_price
                    total_price = round(parsed_price * nights, 2)
                else:
                    total_price = parsed_price
                    price_per_night = round(parsed_price / nights, 2)

            rating, review_count = _parse_rating(item.get("avgRatingLocalized"))

            image_url: Optional[str] = None
            pics = item.get("contextualPictures") or []
            if pics and isinstance(pics[0], dict):
                image_url = pics[0].get("picture")

            coord = ((item.get("demandStayListing") or {}).get("location") or {}).get("coordinate") or {}
            lat = coord.get("latitude")
            lon = coord.get("longitude")
            if lat is None or lon is None:
                listing_obj = item.get("listing") or {}
                c2 = listing_obj.get("coordinate") or {}
                lat = lat if lat is not None else c2.get("latitude")
                lon = lon if lon is not None else c2.get("longitude")

            booking_params = urlencode(
                {
                    "check_in": query.check_in,
                    "check_out": query.check_out,
                    "adults": query.adults,
                    "children": query.children,
                }
            )
            booking_url = f"{cls.BASE_URL}/rooms/{listing_id}?{booking_params}"

            listings.append(
                HotelListing(
                    provider=cls.name,
                    hotel_id=listing_id,
                    name=name.strip(),
                    address=subtitle,
                    latitude=float(lat) if lat is not None else None,
                    longitude=float(lon) if lon is not None else None,
                    price_per_night=price_per_night,
                    total_price=total_price,
                    original_price=original_price,
                    currency=query.currency.upper(),
                    is_available=True,
                    booking_url=booking_url,
                    rating=rating,
                    rating_scale=5.0,
                    review_count=review_count,
                    image_url=image_url,
                )
            )
        return listings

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
        params: dict[str, Any] = {"adults": adults}
        if check_in:
            params["check_in"] = check_in
        if check_out:
            params["check_out"] = check_out
        url = f"{self.BASE_URL}/rooms/{hotel_id}?{urlencode(params)}"
        resp = self.http.get(url, headers={"Accept": "text/html,application/xhtml+xml"})
        resp.raise_for_status()
        m = re.search(r'id="data-deferred-state-0"[^>]*>(.*?)</script>', resp.text, re.S)
        name = f"Airbnb #{hotel_id}"
        reviews: Optional[ReviewSummary] = None
        if m:
            try:
                state = json.loads(m.group(1))
                for entry in state.get("niobeClientData") or []:
                    if isinstance(entry, list) and len(entry) >= 2 and str(entry[0]).startswith("StaysPdpSections:"):
                        pdp = (
                            (((entry[1] or {}).get("data") or {}).get("presentation") or {})
                            .get("stayProductDetailPage", {})
                            .get("sections", {})
                        )
                        meta = pdp.get("metadata") or {}
                        seo = meta.get("seoFeatures") or {}
                        if seo.get("title"):
                            name = seo["title"]
                        sharing = meta.get("sharingConfig") or {}
                        if sharing.get("personCapacity") and not reviews:
                            rating = sharing.get("starRating")
                            cnt = sharing.get("reviewCount")
                            if rating is not None or cnt is not None:
                                reviews = ReviewSummary(score=rating, scale=5.0, count=cnt)
            except json.JSONDecodeError:
                pass
        return HotelDetail(
            provider=self.name,
            hotel_id=hotel_id,
            name=name,
            booking_url=url,
            reviews=reviews,
        )
