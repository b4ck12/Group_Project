"""Google Hotels provider using unauthenticated SSR search & entity pages (zero Playwright).

Provides:
- Hotel search with entity IDs
- Real contact phone numbers (tel: links)
- Official hotel website
- Direct booking links aggregated across Booking.com, Agoda, Trip.com, Traveloka, Hotels.com, Expedia
- Review scores, counts, and sample prices
"""
from __future__ import annotations

import html as html_lib
import json
import re
from typing import Optional
from urllib.parse import unquote, urlencode

from hotel_api.models import BookingOffer, HotelDetail, HotelListing, ReviewItem, ReviewSummary, SearchQuery
from hotel_api.providers.base import BaseProvider
from hotel_api.schedule import build_stay_schedule, extract_checkin_checkout_times

_OTA_PATTERNS: list[tuple[str, str]] = [
    ("Booking.com", r"https?://(?:www\.)?booking\.com/[^\s\"'<>\\]+"),
    ("Agoda", r"https?://(?:www\.)?agoda\.com/[^\s\"'<>\\]+"),
    ("Trip.com", r"https?://(?:[a-z]{2}\.)?trip\.com/[^\s\"'<>\\]+"),
    ("Traveloka", r"https?://(?:www\.)?traveloka\.com/[^\s\"'<>\\]+"),
    ("Hotels.com", r"https?://(?:www\.)?hotels\.com/[^\s\"'<>\\]+"),
    ("Expedia", r"https?://(?:www\.)?expedia\.com/[^\s\"'<>\\]+"),
]


def _clean_url(raw: str) -> str:
    u = html_lib.unescape(raw)
    u = u.replace("\\u003d", "=").replace("\\u0026", "&").replace("\\/", "/")
    u = unquote(u)
    u = html_lib.unescape(u)
    return u


def _extract_prices_vnd(text: str) -> list[float]:
    vals: list[float] = []
    for m in re.finditer(r"(\d{1,3}(?:[.,]\d{3})+)\s*₫", text):
        num = re.sub(r"[^\d]", "", m.group(1))
        if num:
            val = float(num)
            if 50_000 <= val <= 500_000_000:
                vals.append(val)
    return vals


class GoogleHotelsProvider(BaseProvider):
    """Search Google Hotels & enrich any hotel with phone number, official site, and multi-OTA booking links."""

    name = "google_hotels"
    BASE_URL = "https://www.google.com"

    _QUERY_SUFFIXES = [
        "hotels",
        "villa",
        "hostel",
        "homestay",
        "resort",
        "boutique hotel",
        "5 star hotel",
        "4 star hotel",
        "3 star hotel",
        "apartment hotel",
    ]

    def search(self, query: SearchQuery) -> list[HotelListing]:
        import time

        lang = query.locale.split("-")[0] if query.locale else "vi"
        country = query.locale.split("-")[1] if "-" in query.locale else "vn"

        need_expand = query.fetch_all or query.limit is None or query.limit > 20 or query.filters is not None
        if not need_expand:
            max_batches = 1
        elif query.max_pages is None:
            max_batches = len(self._QUERY_SUFFIXES)
        else:
            max_batches = min(len(self._QUERY_SUFFIXES), query.max_pages)

        collected: list[HotelListing] = []
        seen_ids: set[str] = set()
        for idx, suffix in enumerate(self._QUERY_SUFFIXES[:max_batches]):
            if query.limit is not None and len(collected) >= query.limit and query.filters is None:
                break
            if idx > 0:
                time.sleep(0.3)
            params = {
                "q": f"{query.destination} {suffix}",
                "hl": lang,
                "gl": country,
            }
            url = f"{self.BASE_URL}/travel/search?{urlencode(params)}"
            resp = self.http.get(url, headers={"Accept": "text/html,application/xhtml+xml"})
            if resp.status_code in (429, 503):
                time.sleep(1.0)
                resp = self.http.get(url, headers={"Accept": "text/html,application/xhtml+xml"})
            resp.raise_for_status()
            for item in self.parse_search_html(resp.text, query):
                if item.hotel_id not in seen_ids:
                    seen_ids.add(item.hotel_id)
                    collected.append(item)

        if query.limit is not None and query.filters is None:
            return collected[: query.limit]
        return collected

    @staticmethod
    def _parse_compact_count(raw: str) -> Optional[int]:
        """Parse Google compact review counts like '2,5 N' (2500), '1.2K' (1200), '450' (450)."""
        s = raw.replace("\u00a0", " ").strip()
        m = re.match(r"([\d.,]+)\s*([NKMTr])?", s, re.I)
        if not m:
            return None
        num_str = m.group(1)
        unit = (m.group(2) or "").upper()
        if unit in ("N", "K"):
            try:
                return int(round(float(num_str.replace(",", ".")) * 1000))
            except ValueError:
                return None
        if unit in ("M", "T"):
            try:
                return int(round(float(num_str.replace(",", ".")) * 1_000_000))
            except ValueError:
                return None
        digits = re.sub(r"[^\d]", "", num_str)
        return int(digits) if digits else None

    @staticmethod
    def _extract_script_geo_and_times(html: str) -> dict[str, tuple[Optional[float], Optional[float], Optional[str], Optional[str]]]:
        """Extract {normalized_name: (lat, lon, check_in_time, check_out_time)} from embedded Google script arrays."""
        out: dict[str, tuple[Optional[float], Optional[float], Optional[str], Optional[str]]] = {}
        # Pattern observed in Google Travel SSR script:
        # [null,"Hotel Name",[[lat,lon], ... ["14:00","12:00"]
        pat = re.compile(
            r'\[null,"([^"\\]{3,120})",\[\[(-?\d{1,2}\.\d{3,8}),(-?\d{1,3}\.\d{3,8})\](.{0,600})',
            re.S,
        )
        for m in pat.finditer(html):
            name_raw = html_lib.unescape(m.group(1)).strip().lower()
            try:
                lat = float(m.group(2))
                lon = float(m.group(3))
            except ValueError:
                continue
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            tail = m.group(4)
            ci_t: Optional[str] = None
            co_t: Optional[str] = None
            m_t = re.search(r'\["([012]?\d:\d{2})","([012]?\d:\d{2})"\]', tail)
            if m_t:
                ci_t, co_t = m_t.group(1), m_t.group(2)
            out.setdefault(name_raw, (lat, lon, ci_t, co_t))
        return out

    @classmethod
    def parse_search_html(cls, html: str, query: SearchQuery) -> list[HotelListing]:
        # Locate unique entity IDs and their first occurrence in the DOM to slice each hotel card cleanly
        entity_positions: list[tuple[str, int]] = []
        seen_eids: set[str] = set()
        for m in re.finditer(r"/travel/(?:hotels/)?entity/([A-Za-z0-9_-]{20,})", html):
            eid = m.group(1)
            if eid not in seen_eids:
                seen_eids.add(eid)
                entity_positions.append((eid, m.start()))

        script_meta = cls._extract_script_geo_and_times(html)
        lang = query.locale.split("-")[0] if query.locale else "vi"
        country = query.locale.split("-")[1] if "-" in query.locale else "vn"
        nights = max(1, query.nights)

        listings: list[HotelListing] = []
        for idx, (eid, start_pos) in enumerate(entity_positions):
            next_pos = entity_positions[idx + 1][1] if idx + 1 < len(entity_positions) else min(len(html), start_pos + 18000)
            card_html = html[max(0, start_pos - 400): min(next_pos, start_pos + 18000)]

            name = ""
            m_before = re.search(
                rf'aria-label="([^"{{}}<>]{{3,120}})"[^>]*href="[^"]*/travel/(?:hotels/)?entity/{re.escape(eid)}',
                card_html,
            )
            if m_before:
                name = html_lib.unescape(m_before.group(1)).strip()
            if not name:
                m_after = re.search(
                    rf'href="[^"]*/travel/(?:hotels/)?entity/{re.escape(eid)}[^"]*"[^>]*aria-label="([^"]+)"',
                    card_html,
                )
                if m_after:
                    name = html_lib.unescape(m_after.group(1)).strip()
            if not name:
                m_h2 = re.search(r"<h2[^>]*>([^<]{3,120})</h2>", card_html)
                if m_h2:
                    name = html_lib.unescape(m_h2.group(1)).strip()
            if not name:
                m_near = re.search(
                    rf"/travel/(?:hotels/)?entity/{re.escape(eid)}[^>]*>([^<]{{3,80}})<",
                    card_html,
                )
                if m_near:
                    name = html_lib.unescape(m_near.group(1)).strip()
            if not name:
                name = f"Hotel ({eid[:10]})"

            plain = re.sub(r"<[^>]+>", " | ", card_html)
            plain = html_lib.unescape(re.sub(r"(?:\s*\|\s*)+", " | ", plain))

            # Price extraction (VND or USD)
            price_per_night: Optional[float] = None
            detected_currency = query.currency.upper()
            vnd_prices = _extract_prices_vnd(plain)
            if vnd_prices:
                price_per_night = vnd_prices[0]
                detected_currency = "VND"
            else:
                m_usd = re.search(r"\$\s*([\d,]+(?:\.\d+)?)", plain)
                if m_usd:
                    try:
                        price_per_night = float(m_usd.group(1).replace(",", ""))
                        detected_currency = "USD"
                    except ValueError:
                        pass

            # Rating (/5) & compact review count (e.g. "4,6 | (2,5 N)" or "4.6 | (1.2K)")
            rating: Optional[float] = None
            review_count: Optional[int] = None
            m_rat = re.search(
                r"(?<![\d.,])([0-5][.,]\d)(?![\d.,])\s*\|\s*\(([\d.,]+(?:\s*[NKMTr])?)\)",
                plain,
                re.I,
            )
            if m_rat:
                try:
                    rv = float(m_rat.group(1).replace(",", "."))
                    if 0 < rv <= 5.0:
                        rating = rv
                except ValueError:
                    pass
                review_count = cls._parse_compact_count(m_rat.group(2))

            # Star rating (e.g. "Khách sạn 3 sao" / "4-star hotel")
            star_rating: Optional[float] = None
            m_star = re.search(r"(?:Khách sạn|Khu nghỉ dưỡng)\s+(\d(?:\.\d)?)\s*sao|(\d(?:\.\d)?)-star\s+(?:hotel|resort)", plain, re.I)
            if m_star:
                s_val = m_star.group(1) or m_star.group(2)
                try:
                    star_rating = float(s_val)
                except ValueError:
                    pass

            # Amenities summary line
            amenities: list[str] = []
            m_am = re.search(r"Tiện nghi của [^:]+:\s*([^|]+)", plain)
            if m_am:
                amenities = [a.strip() for a in m_am.group(1).split(",") if a.strip()][:12]

            # Image URL (handle both eager src= and lazy data-src=)
            image_url: Optional[str] = None
            m_img = re.search(r'(?:data-src|src)="(https://[^"]+(?:googleusercontent|gstatic|lh\d)[^"]+)"', card_html)
            if m_img:
                image_url = html_lib.unescape(m_img.group(1))

            # GPS coordinates & check-in/check-out times from embedded script metadata
            lat, lon, ci_t, co_t = script_meta.get(name.lower(), (None, None, None, None))
            sched = (
                build_stay_schedule(query.check_in, query.check_out, check_in_time=ci_t, check_out_time=co_t)
                if (ci_t or co_t)
                else None
            )

            booking_url = f"{cls.BASE_URL}/travel/hotels/entity/{eid}?hl={lang}&gl={country}"
            listings.append(
                HotelListing(
                    provider=cls.name,
                    hotel_id=eid,
                    name=name,
                    latitude=lat,
                    longitude=lon,
                    star_rating=star_rating,
                    price_per_night=price_per_night,
                    total_price=round(price_per_night * nights, 2) if price_per_night is not None else None,
                    currency=detected_currency,
                    is_available=True if price_per_night is not None else None,
                    booking_url=booking_url,
                    rating=rating,
                    rating_scale=5.0 if rating is not None else None,
                    review_count=review_count,
                    image_url=image_url,
                    amenities=amenities,
                    check_in_time=ci_t,
                    check_out_time=co_t,
                    schedule=sched,
                )
            )
        return listings

    def get_reviews(
        self,
        hotel_id: str,
        *,
        limit: int = 10,
        locale: str = "vi-vn",
    ) -> list[ReviewItem]:
        """Fetch real guest review texts from Google Maps & partner sources (ocp93e batchexecute RPC)."""
        lang = locale.split("-")[0] if locale else "vi"
        country = locale.split("-")[1] if "-" in locale else "vn"
        inner = json.dumps([None, None, None, None, None, None, None, None, hotel_id, None, None, [[]]])
        f_req = json.dumps([[["ocp93e", inner, None, "1"]]])
        resp = self.http.post(
            f"{self.BASE_URL}/_/TravelFrontendUi/data/batchexecute",
            params={
                "rpcids": "ocp93e",
                "source-path": f"/travel/hotels/entity/{hotel_id}",
                "hl": lang,
                "gl": country,
                "rt": "c",
            },
            data={"f.req": f_req},
            headers={
                "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                "X-Same-Domain": "1",
            },
        )
        resp.raise_for_status()
        return self.parse_reviews_response(resp.text)[:limit]

    @staticmethod
    def parse_reviews_response(raw_text: str) -> list[ReviewItem]:
        """Parse Google Travel batchexecute ocp93e response into clean ReviewItem objects."""
        payload = None
        for line in raw_text.splitlines():
            s = line.strip()
            if s.startswith('[["wrb.fr"') and '"ocp93e"' in s[:40]:
                outer = json.loads(s)
                if outer and len(outer[0]) >= 3 and outer[0][2]:
                    payload = json.loads(outer[0][2])
                break
        if not payload or not isinstance(payload, list):
            return []
        try:
            raw_list = payload[0][0]
        except (IndexError, TypeError):
            return []
        if not isinstance(raw_list, list):
            return []

        items: list[ReviewItem] = []
        for entry in raw_list:
            if not isinstance(entry, list) or len(entry) < 2:
                continue
            source = entry[0][0] if isinstance(entry[0], list) and entry[0] else None
            body = entry[1]
            if not isinstance(body, list):
                continue
            author = None
            author_url = None
            if len(body) > 0 and isinstance(body[0], list) and body[0]:
                author = body[0][0] if isinstance(body[0][0], str) else None
                author_url = body[0][1] if len(body[0]) > 1 and isinstance(body[0][1], str) else None
            date_str = body[1] if len(body) > 1 and isinstance(body[1], str) else None
            rating: Optional[float] = None
            scale: Optional[float] = 5.0
            if len(body) > 2 and isinstance(body[2], list) and body[2]:
                try:
                    rating = float(body[2][0])
                    if len(body[2]) > 1 and body[2][1]:
                        scale = float(body[2][1])
                except (ValueError, TypeError):
                    pass
            text = ""
            if len(body) > 3 and isinstance(body[3], list):
                try:
                    part = body[3][0][0][1]
                    if isinstance(part, str):
                        text = re.sub(r"<br\s*/?>", "\n", part, flags=re.I)
                        text = html_lib.unescape(text).strip()
                except (IndexError, TypeError):
                    pass
            if not text:
                continue
            items.append(
                ReviewItem(
                    source=source,
                    author=author,
                    author_url=author_url,
                    rating=rating,
                    scale=scale,
                    date=date_str,
                    text=text,
                )
            )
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
        include_reviews: bool = True,
    ) -> HotelDetail:
        lang = locale.split("-")[0] if locale else "vi"
        country = locale.split("-")[1] if "-" in locale else "vn"
        url = f"{self.BASE_URL}/travel/hotels/entity/{hotel_id}?hl={lang}&gl={country}"
        resp = self.http.get(url, headers={"Accept": "text/html,application/xhtml+xml"})
        resp.raise_for_status()
        detail = self.parse_entity_html(hotel_id, resp.text, booking_url=url)
        if include_reviews:
            try:
                rev_items = self.get_reviews(hotel_id, limit=10, locale=locale)
                if detail.reviews is None:
                    detail.reviews = ReviewSummary(items=rev_items)
                else:
                    detail.reviews.items = rev_items
            except Exception:
                pass
        return detail

    @classmethod
    def parse_entity_html(
        cls,
        hotel_id: str,
        html: str,
        *,
        booking_url: str = "",
    ) -> HotelDetail:
        title_m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
        name = f"Hotel ({hotel_id[:10]})"
        if title_m:
            raw_title = html_lib.unescape(title_m.group(1)).strip()
            name = re.sub(r"\s*[–\-|]\s*(?:khách sạn trên Google|Google Hotels).*$", "", raw_title, flags=re.I).strip()

        # Contact phone number via tel: link (most reliable source)
        tels = list(dict.fromkeys(re.findall(r'tel:([+\d][\d\s\-\.\(\)]{6,20})', html)))
        phone: Optional[str] = None
        if tels:
            phone = re.sub(r"[\s\-\.\(\)]", "", tels[0])

        # Rating & review count (must be standalone score <= 5.0 followed by review count)
        reviews: Optional[ReviewSummary] = None
        for m_rev in re.finditer(
            r"(?<![\d.,])([0-5][.,]\d)(?![\d.,])\s*(?:/\s*5|sao)?(?:<[^>]+>|\s|·|\||\(|\)){0,60}?([\d.,]+)\s*(?:bài đánh giá|lượt đánh giá|reviews?)",
            html,
            re.I,
        ):
            score = float(m_rev.group(1).replace(",", "."))
            count_digits = re.sub(r"[^\d]", "", m_rev.group(2))
            if 0 < score <= 5.0 and count_digits:
                reviews = ReviewSummary(score=score, scale=5.0, count=int(count_digits))
                break

        # Direct booking offers across OTAs (Booking.com, Agoda, Trip.com, Traveloka, Hotels.com, Expedia)
        booking_offers: list[BookingOffer] = []
        seen_partners: set[str] = set()
        for partner, pat in _OTA_PATTERNS:
            for m in re.finditer(pat, html, re.I):
                cleaned = _clean_url(m.group(0))
                if partner not in seen_partners:
                    seen_partners.add(partner)
                    booking_offers.append(BookingOffer(partner=partner, url=cleaned))
                    break

        # Official website (first non-Google, non-OTA https link matching the hotel name keywords)
        website: Optional[str] = None
        tokens = [
            t.lower()
            for t in re.findall(r"[a-zA-Z0-9]{4,}", name)
            if t.lower() not in {"hotel", "resort", "danang", "hanoi", "saigon", "beach", "suite", "villa", "hostel", "apartment"}
        ]
        for m in re.finditer(r'href="(https?://(?:www\.)?([a-z0-9\-]+\.[a-z]{2,})[^"]*)"', html, re.I):
            full_u, domain = m.group(1), m.group(2).lower()
            if any(skip in domain for skip in ["google.", "gstatic.", "googleapis.", "booking.", "agoda.", "trip.com", "traveloka.", "hotels.com", "expedia.", "tripadvisor.", "facebook.", "instagram.", "youtube.", "tiktok.", "w3.org"]):
                continue
            if not tokens or any(tok in domain for tok in tokens):
                website = _clean_url(full_u)
                break

        ci_time, co_time = extract_checkin_checkout_times(html)

        return HotelDetail(
            provider=cls.name,
            hotel_id=hotel_id,
            name=name,
            phone=phone,
            website=website,
            booking_url=booking_url or f"{cls.BASE_URL}/travel/hotels/entity/{hotel_id}",
            booking_offers=booking_offers,
            reviews=reviews,
            check_in_time=ci_time,
            check_out_time=co_time,
        )

    def find_contact_by_name(self, hotel_name: str, destination: str = "", locale: str = "vi-vn") -> Optional[HotelDetail]:
        """Lookup a specific hotel name on Google Hotels to retrieve phone number & OTA booking links."""
        lang = locale.split("-")[0] if locale else "vi"
        country = locale.split("-")[1] if "-" in locale else "vn"
        query_str = f"{hotel_name} {destination}".strip()
        url = f"{self.BASE_URL}/travel/search?{urlencode({'q': query_str, 'hl': lang, 'gl': country})}"
        resp = self.http.get(url, headers={"Accept": "text/html,application/xhtml+xml"})
        resp.raise_for_status()
        # Check if redirected/resolved directly to an entity page
        if "/entity/" in str(resp.url):
            eid = str(resp.url).split("/entity/")[1].split("?")[0]
            return self.parse_entity_html(eid, resp.text, booking_url=str(resp.url))
        # Otherwise take the top entity match
        eids = re.findall(r"/travel/(?:hotels/)?entity/([A-Za-z0-9_-]{20,})", resp.text)
        if not eids:
            return None
        return self.get_detail(eids[0], locale=locale)
