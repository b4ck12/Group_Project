"""iVIVU.com hotel search & detail provider (fast HTTP SSR JSON, zero Playwright required)."""
from __future__ import annotations

import json
import re
from typing import Any, Optional
import unicodedata

from hotel_api.browser import parse_vnd_int
from hotel_api.models import (
    HotelDetail,
    HotelListing,
    ReviewItem,
    ReviewSummary,
    RoomOffer,
    SearchQuery,
)
from hotel_api.providers.base import BaseProvider
from hotel_api.schedule import extract_checkin_checkout_times

KNOWN_CITY_SLUGS: dict[str, str] = {
    "da nang": "khach-san-da-nang",
    "danang": "khach-san-da-nang",
    "hanoi": "khach-san-ha-noi",
    "ha noi": "khach-san-ha-noi",
    "ho chi minh": "khach-san-ho-chi-minh",
    "hcmc": "khach-san-ho-chi-minh",
    "saigon": "khach-san-ho-chi-minh",
    "sai gon": "khach-san-ho-chi-minh",
    "phu quoc": "khach-san-phu-quoc",
    "nha trang": "khach-san-nha-trang",
    "da lat": "khach-san-da-lat",
    "dalat": "khach-san-da-lat",
    "hoi an": "khach-san-hoi-an",
    "hue": "khach-san-hue",
    "vung tau": "khach-san-vung-tau",
    "phan thiet": "khach-san-phan-thiet",
    "mui ne": "khach-san-phan-thiet",
    "quy nhon": "khach-san-quy-nhon",
    "sapa": "khach-san-sapa",
    "sa pa": "khach-san-sapa",
    "ha long": "khach-san-ha-long",
    "halong": "khach-san-ha-long",
    "con dao": "khach-san-con-dao",
    "can tho": "khach-san-can-tho",
    "ninh binh": "khach-san-ninh-binh",
    "cat ba": "khach-san-cat-ba",
    "bangkok": "khach-san-bangkok",
    "singapore": "khach-san-singapore",
    "bali": "khach-san-bali",
    "tokyo": "khach-san-tokyo",
    "seoul": "khach-san-seoul",
}


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    cleaned = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return cleaned.replace("đ", "d").replace("Đ", "D")


def _resolve_city_slug(destination: str) -> str:
    raw = destination.strip()
    if raw.startswith("khach-san-"):
        return raw.strip("/")
    norm = re.sub(r"\s+", " ", _strip_accents(raw).lower()).strip()
    if norm in KNOWN_CITY_SLUGS:
        return KNOWN_CITY_SLUGS[norm]
    slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    return f"khach-san-{slug}"


class IvivuProvider(BaseProvider):
    """Search iVIVU.com hotels & resorts via embedded Angular SSR JSON (fast HTTP)."""

    name = "ivivu"
    BASE_URL = "https://www.ivivu.com"

    @classmethod
    def parse_search_html(cls, html: str, query: SearchQuery) -> list[HotelListing]:
        m = re.search(r'\[\{"hotelId":', html)
        if not m:
            return []
        try:
            arr, _ = json.JSONDecoder().raw_decode(html[m.start():])
        except json.JSONDecodeError:
            return []
        if not isinstance(arr, list):
            return []

        listings: list[HotelListing] = []
        nights = max(1, query.nights)
        for item in arr:
            if not isinstance(item, dict) or not item.get("hotelId") or not item.get("hotelName"):
                continue
            p_int = parse_vnd_int(str(item.get("minPrice") or ""))
            price_val = float(p_int) if p_int is not None and p_int > 0 else None

            raw_star = item.get("rating")
            star_rating: Optional[float] = None
            if raw_star is not None:
                try:
                    sv = float(raw_star)
                    star_rating = round(sv / 10.0, 1) if sv > 5 else sv
                except (ValueError, TypeError):
                    pass

            point_raw = item.get("point")
            score: Optional[float] = None
            if point_raw is not None and point_raw != "":
                try:
                    pv = float(str(point_raw).replace(",", "."))
                    if 0 < pv <= 10:
                        score = pv
                except ValueError:
                    pass

            rev_cnt_raw = item.get("reviewCount")
            rev_cnt: Optional[int] = None
            if rev_cnt_raw is not None:
                try:
                    rev_cnt = int(rev_cnt_raw)
                except (ValueError, TypeError):
                    pass

            link = (item.get("hotelLink") or "").strip()
            if not link and item.get("url") and item.get("hotelCode"):
                link = f"{item['url'].rstrip('/')}/{item['hotelCode']}"
            if link and not link.startswith("http"):
                link = f"{cls.BASE_URL}/{link.lstrip('/')}"

            avatar = (item.get("avatar") or "").strip()
            if avatar.startswith("//"):
                avatar = f"https:{avatar}"

            def _safe_float(v: Any) -> Optional[float]:
                try:
                    return float(v) if v is not None else None
                except (ValueError, TypeError):
                    return None

            listings.append(
                HotelListing(
                    provider=cls.name,
                    hotel_id=str(item["hotelId"]),
                    name=str(item["hotelName"]).strip(),
                    address=(item.get("address") or "").strip() or None,
                    latitude=_safe_float(item.get("lat")),
                    longitude=_safe_float(item.get("lon")),
                    star_rating=star_rating,
                    price_per_night=price_val,
                    total_price=round(price_val * nights, 2) if price_val is not None else None,
                    currency="VND",
                    is_available=True if price_val is not None else None,
                    booking_url=link,
                    rating=score,
                    rating_scale=10.0,
                    review_count=rev_cnt,
                    image_url=avatar or None,
                    raw={
                        "hotelCode": item.get("hotelCode"),
                        "review": item.get("review"),
                        "facilities": item.get("facilities"),
                    },
                )
            )
        return listings

    def search(self, query: SearchQuery) -> list[HotelListing]:
        slug = _resolve_city_slug(query.destination)
        url = f"{self.BASE_URL}/{slug}"
        resp = self.http.get(url, headers={"Accept": "text/html,application/xhtml+xml"})
        resp.raise_for_status()
        items = self.parse_search_html(resp.text, query)
        if query.limit is not None and query.filters is None:
            return items[: query.limit]
        return items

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
        url = hotel_id if hotel_id.startswith("http") else f"{self.BASE_URL}/{hotel_id.lstrip('/')}"
        resp = self.http.get(url, headers={"Accept": "text/html,application/xhtml+xml"})
        resp.raise_for_status()
        html = resp.text

        m_h1 = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S | re.I)
        name = re.sub(r"<[^>]+>", "", m_h1.group(1)).strip() if m_h1 else hotel_id

        # Extract JSON-LD hotel metadata & aggregateRating if present
        score: Optional[float] = None
        rev_count: Optional[int] = None
        address: Optional[str] = None
        phone: Optional[str] = None
        for m_ld in re.finditer(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S):
            try:
                ld = json.loads(m_ld.group(1))
            except json.JSONDecodeError:
                continue
            if isinstance(ld, dict) and ld.get("@type") in ("Hotel", "Resort", "LodgingBusiness"):
                if ld.get("name"):
                    name = str(ld["name"]).strip()
                if ld.get("telephone"):
                    phone = str(ld["telephone"]).strip()
                addr_obj = ld.get("address")
                if isinstance(addr_obj, dict):
                    address = addr_obj.get("streetAddress") or address
                agg = ld.get("aggregateRating")
                if isinstance(agg, dict):
                    try:
                        score = float(agg["ratingValue"])
                    except (KeyError, ValueError, TypeError):
                        pass
                    try:
                        rev_count = int(agg["reviewCount"])
                    except (KeyError, ValueError, TypeError):
                        pass

        # Extract room offers if embedded in SSR HTML
        room_offers: list[RoomOffer] = []
        seen_rooms: set[str] = set()
        for m_rm in re.finditer(r'"RoomName"\s*:\s*"([^"]+)"[^\}]{0,400}?"Price"\s*:\s*(\d+(?:\.\d+)?)', html):
            rname = m_rm.group(1).strip()
            if rname in seen_rooms:
                continue
            seen_rooms.add(rname)
            try:
                rprice = float(m_rm.group(2))
            except ValueError:
                rprice = None
            room_offers.append(
                RoomOffer(
                    name=rname,
                    is_available=True if rprice else None,
                    price_per_night=rprice if rprice and rprice > 0 else None,
                    currency="VND",
                )
            )

        # Extract guest review items if embedded in SSR HTML
        review_items: list[ReviewItem] = []
        for m_rv in re.finditer(
            r'"CustomerName"\s*:\s*"([^"]*)"[^\}]{0,300}?"Comment"\s*:\s*"([^"]{10,500})"',
            html,
        ):
            author = m_rv.group(1).strip() or None
            text = m_rv.group(2).strip()
            if text:
                review_items.append(ReviewItem(source="iVIVU", author=author, scale=10.0, text=text))

        summary = (
            ReviewSummary(score=score, scale=10.0, count=rev_count or len(review_items) or None, items=review_items)
            if (score is not None or rev_count is not None or review_items)
            else None
        )
        ci_time, co_time = extract_checkin_checkout_times(html)
        return HotelDetail(
            provider=self.name,
            hotel_id=hotel_id,
            name=name,
            address=address,
            phone=phone,
            booking_url=url,
            rooms=room_offers,
            reviews=summary,
            check_in_time=ci_time,
            check_out_time=co_time,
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
        return self.get_detail(hotel_id, check_in=check_in, check_out=check_out, adults=adults, rooms=rooms, locale=locale).rooms

    def get_reviews(
        self,
        hotel_id: str,
        *,
        limit: int = 10,
        locale: str = "vi-vn",
    ) -> list[ReviewItem]:
        detail = self.get_detail(hotel_id, locale=locale)
        items = detail.reviews.items if detail.reviews else []
        return items[:limit]
