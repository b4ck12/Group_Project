"""Agoda provider using unauthenticated autocomplete + GraphQL citySearch (zero Playwright)."""
from __future__ import annotations

import copy
import datetime as dt
import json
import uuid
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlencode

from hotel_api.models import HotelDetail, HotelListing, ReviewItem, ReviewSummary, RoomOffer, SearchQuery
from hotel_api.providers.base import BaseProvider

_TEMPLATE_PATH = Path(__file__).with_name("agoda_query_template.json")
_QUERY_TEMPLATE: Optional[dict[str, Any]] = None


def _load_template() -> dict[str, Any]:
    global _QUERY_TEMPLATE
    if _QUERY_TEMPLATE is None:
        _QUERY_TEMPLATE = json.loads(_TEMPLATE_PATH.read_text(encoding="utf-8"))
    return _QUERY_TEMPLATE


class AgodaProvider(BaseProvider):
    """Search Agoda hotels with live prices, availability, room counts, reviews, and booking links."""

    name = "agoda"
    SUGGEST_URL = "https://www.agoda.com/api/cronos/search/GetUnifiedSuggestResult/3/1/1/0/{locale}/"
    GRAPHQL_URL = "https://www.agoda.com/graphql/search"

    def resolve_city_id(self, destination: str, locale: str = "vi-vn") -> int:
        """Resolve a destination name (e.g. 'Da Nang') to an Agoda numeric cityId."""
        if destination.strip().isdigit():
            return int(destination.strip())

        resp = self.http.get(
            self.SUGGEST_URL.format(locale=locale),
            params={
                "searchText": destination,
                "guid": str(uuid.uuid4()),
                "isHotelLandSearch": "true",
            },
            headers={"Accept": "application/json"},
        )
        resp.raise_for_status()
        data = resp.json()
        for item in data.get("ViewModelList") or []:
            city_id = item.get("CityId") or 0
            if city_id:
                return int(city_id)
        for item in data.get("SuggestionList") or []:
            city_id = item.get("CityId") or 0
            if city_id:
                return int(city_id)
        raise ValueError(f"Could not resolve Agoda cityId for destination: {destination!r}")

    def _build_payload(self, city_id: int, query: SearchQuery) -> dict[str, Any]:
        payload = copy.deepcopy(_load_template())
        vars_ = payload["variables"]
        now_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        ci_iso = f"{query.check_in}T00:00:00.000Z"
        fresh_uid = str(uuid.uuid4())
        fresh_search_id = str(uuid.uuid4())

        csr = vars_["CitySearchRequest"]
        csr["cityId"] = city_id
        sr = csr["searchRequest"]
        sc = sr["searchCriteria"]
        sc["bookingDate"] = now_iso
        sc["checkInDate"] = ci_iso
        sc["localCheckInDate"] = query.check_in
        sc["los"] = query.nights
        sc["rooms"] = query.rooms
        sc["adults"] = query.adults
        sc["children"] = query.children
        sc["childAges"] = []
        sc["currency"] = query.currency.upper()
        sc["isUserLoggedIn"] = False

        if "searchContext" in sr:
            ctx = sr["searchContext"]
            ctx["userId"] = fresh_uid
            ctx["memberId"] = 0
            ctx["locale"] = query.locale
            if "searchId" in ctx:
                ctx["searchId"] = fresh_search_id
            if "trackSearchId" in ctx:
                ctx["trackSearchId"] = fresh_search_id

        if "page" in sr:
            sr["page"]["pageNumber"] = query.page
            target = query.limit if query.limit is not None else 50
            sr["page"]["pageSize"] = min(50, max(10, target))

        if query.filters and query.filters.keyword and "filters" in sr:
            sr["filters"]["hotelName"] = query.filters.keyword

        if "ContentSummaryRequest" in vars_:
            cs_ctx = vars_["ContentSummaryRequest"].get("context", {})
            cs_ctx["rawUserId"] = fresh_uid
            cs_ctx["memberId"] = 0
            cs_ctx["locale"] = query.locale
            if "searchCriteria" in cs_ctx:
                cs_ctx["searchCriteria"]["cityId"] = city_id
            if "occupancy" in cs_ctx:
                occ = cs_ctx["occupancy"]
                occ["numberOfAdults"] = query.adults
                occ["numberOfChildren"] = query.children
                occ["checkIn"] = ci_iso
                occ["lengthOfStay"] = query.nights
                occ["rooms"] = query.rooms

        if "PricingSummaryRequest" in vars_:
            pr = vars_["PricingSummaryRequest"]
            if "pricing" in pr and isinstance(pr["pricing"], dict):
                pr["pricing"]["currency"] = query.currency.upper()
            p_ctx = pr.get("context", {})
            if isinstance(p_ctx, dict):
                p_ctx["userId"] = fresh_uid
                p_ctx["memberId"] = 0
                p_ctx["locale"] = query.locale
                p_ctx["currency"] = query.currency.upper()
                if "checkIn" in p_ctx:
                    p_ctx["checkIn"] = ci_iso
                if "lengthOfStay" in p_ctx:
                    p_ctx["lengthOfStay"] = query.nights
                if "rooms" in p_ctx:
                    p_ctx["rooms"] = query.rooms
                if "adults" in p_ctx:
                    p_ctx["adults"] = query.adults
                if "children" in p_ctx:
                    p_ctx["children"] = query.children

        return payload

    def search(self, query: SearchQuery) -> list[HotelListing]:
        city_id = self.resolve_city_id(query.destination, locale=query.locale)
        collected: list[HotelListing] = []
        seen_ids: set[str] = set()
        need_multi = query.fetch_all or query.limit is None or query.limit > 50 or query.filters is not None
        max_pages = query.max_pages if need_multi else 1

        offset = 0
        while max_pages is None or offset < max_pages:
            page_query = query.model_copy(update={"page": query.page + offset})
            offset += 1
            payload = self._build_payload(city_id, page_query)
            resp = self.http.post(
                self.GRAPHQL_URL,
                json=payload,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "Origin": "https://www.agoda.com",
                    "Referer": f"https://www.agoda.com/{query.locale}/search?city={city_id}",
                    "ag-language-locale": query.locale,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            batch = self.parse_search_response(data, page_query)
            if not batch:
                break
            added = 0
            for item in batch:
                if item.hotel_id not in seen_ids:
                    seen_ids.add(item.hotel_id)
                    collected.append(item)
                    added += 1
            if added == 0:
                break
            if query.limit is not None and len(collected) >= query.limit and query.filters is None:
                break
            has_more = (
                (((data.get("data") or {}).get("citySearch") or {}).get("searchResult") or {})
                .get("searchInfo", {})
                .get("hasMoreResult", True)
            )
            if not has_more:
                break

        if query.limit is not None and query.filters is None:
            return collected[: query.limit]
        return collected

    @staticmethod
    def _build_booking_url(property_id: str, query: SearchQuery) -> str:
        params = {
            "selectedproperty": property_id,
            "checkIn": query.check_in,
            "checkOut": query.check_out,
            "los": query.nights,
            "rooms": query.rooms,
            "adults": query.adults,
            "children": query.children,
            "currencyCode": query.currency.upper(),
        }
        return f"https://www.agoda.com/{query.locale}/search?{urlencode(params)}"

    @classmethod
    def parse_search_response(cls, data: dict[str, Any], query: SearchQuery) -> list[HotelListing]:
        props = (
            ((data.get("data") or {}).get("citySearch") or {}).get("properties")
            or []
        )
        results: list[HotelListing] = []
        for prop in props:
            pid = prop.get("propertyId")
            if not pid:
                continue
            pid_str = str(pid)
            content = prop.get("content") or {}
            info = content.get("informationSummary") or {}
            name = (
                info.get("localeName")
                or info.get("displayName")
                or info.get("defaultName")
                or f"Agoda #{pid_str}"
            )
            addr_obj = info.get("address") or {}
            addr_parts = [
                addr_obj.get("address"),
                (addr_obj.get("area") or {}).get("name"),
                (addr_obj.get("city") or {}).get("name"),
                (addr_obj.get("country") or {}).get("name"),
            ]
            address = ", ".join(p for p in addr_parts if p) or None
            geo = info.get("geoInfo") or {}
            rev = (content.get("reviews") or {}).get("cumulative") or {}

            image_url: Optional[str] = None
            hotel_images = (content.get("images") or {}).get("hotelImages") or []
            if hotel_images:
                urls = hotel_images[0].get("urls") or []
                if urls and urls[0].get("value"):
                    u = urls[0]["value"]
                    image_url = f"https:{u}" if u.startswith("//") else u

            pricing = prop.get("pricing") or {}
            is_available = pricing.get("isAvailable")
            available_rooms: Optional[int] = None
            price_per_night: Optional[float] = None
            currency = query.currency.upper()

            offers = pricing.get("offers") or []
            for offer in offers:
                room_offers = offer.get("roomOffers") or []
                for ro in room_offers:
                    room = ro.get("room") or {}
                    if available_rooms is None and room.get("availableRooms") is not None:
                        available_rooms = int(room["availableRooms"])
                    r_pricing = room.get("pricing") or []
                    if r_pricing and price_per_night is None:
                        p0 = r_pricing[0] or {}
                        currency = (p0.get("currency") or currency).upper()
                        per_night = (p0.get("price") or {}).get("perRoomPerNight") or {}
                        val = (
                            (per_night.get("inclusive") or {}).get("display")
                            or (per_night.get("exclusive") or {}).get("display")
                        )
                        if val is not None:
                            price_per_night = float(val)
                    if price_per_night is not None:
                        break
                if price_per_night is not None:
                    break

            total_price = (
                round(price_per_night * query.nights, 2)
                if price_per_night is not None
                else None
            )

            results.append(
                HotelListing(
                    provider=cls.name,
                    hotel_id=pid_str,
                    name=name,
                    address=address,
                    latitude=geo.get("latitude"),
                    longitude=geo.get("longitude"),
                    star_rating=info.get("rating"),
                    price_per_night=price_per_night,
                    total_price=total_price,
                    currency=currency,
                    is_available=is_available,
                    available_rooms=available_rooms,
                    booking_url=cls._build_booking_url(pid_str, query),
                    rating=rev.get("score"),
                    rating_scale=10.0,
                    review_count=rev.get("reviewCount"),
                    image_url=image_url,
                )
            )
        return results

    REVIEWS_URL = "https://www.agoda.com/api/cronos/property/review/HotelReviews"

    def get_reviews(
        self,
        hotel_id: str,
        *,
        limit: int = 10,
        locale: str = "vi-vn",
    ) -> list[ReviewItem]:
        """Fetch real verified guest reviews from Agoda (author, date, rating/10, room type, text)."""
        payload = {
            "hotelId": int(hotel_id),
            "providerId": 332,
            "demographicId": 0,
            "page": 1,
            "pageSize": max(5, limit),
            "sorting": 1,
            "providerIds": [332],
            "isReviewPage": False,
            "isCrawlablePage": True,
            "filters": {"language": [], "room": []},
            "searchKeyword": "",
            "searchFilters": [],
        }
        resp = self.http.post(
            self.REVIEWS_URL,
            json=payload,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Origin": "https://www.agoda.com",
                "ag-language-locale": locale,
            },
        )
        resp.raise_for_status()
        return self.parse_reviews_response(resp.json())[:limit]

    @staticmethod
    def parse_reviews_response(data: dict[str, Any]) -> list[ReviewItem]:
        comments = ((data.get("commentList") or {}).get("comments")) or []
        items: list[ReviewItem] = []
        for c in comments:
            ri = c.get("reviewerInfo") or {}
            text = (c.get("reviewComments") or "").strip()
            title = (c.get("reviewTitle") or "").strip() or None
            if not text and not title:
                continue
            rating = c.get("rating")
            items.append(
                ReviewItem(
                    source="Agoda",
                    author=ri.get("displayMemberName") or None,
                    rating=float(rating) if rating is not None else None,
                    scale=10.0,
                    date=c.get("formattedReviewDate") or None,
                    title=title,
                    room_type=(ri.get("roomTypeName") or "").strip() or None,
                    text=text,
                )
            )
        return items

    SECONDARY_DATA_URL = "https://www.agoda.com/api/cronos/property/BelowFoldParams/GetSecondaryData"

    def _fetch_secondary_data(
        self,
        hotel_id: str,
        *,
        check_in: Optional[str] = None,
        check_out: Optional[str] = None,
        adults: int = 2,
        rooms: int = 1,
        currency: str = "VND",
        locale: str = "vi-vn",
    ) -> dict[str, Any]:
        ci = check_in or (dt.date.today() + dt.timedelta(days=14)).isoformat()
        co = check_out or (dt.date.fromisoformat(ci) + dt.timedelta(days=2)).isoformat()
        los = max(1, (dt.date.fromisoformat(co) - dt.date.fromisoformat(ci)).days)
        params = {
            "finalPriceView": 1,
            "isShowMobileAppPrice": "false",
            "cid": 1844104,
            "numberOfBedrooms": "",
            "familyMode": "false",
            "adults": adults,
            "children": 0,
            "rooms": rooms,
            "maxRooms": 0,
            "checkIn": ci,
            "isCalendarCallout": "false",
            "childAges": "",
            "numberOfGuest": 0,
            "missingChildAges": "false",
            "travellerType": 1,
            "showReviewSubmissionEntry": "false",
            "currencyCode": currency.upper(),
            "isFreeOccSearch": "false",
            "tspTypes": "16,5",
            "los": los,
            "searchrequestid": "",
            "hotel_id": int(hotel_id),
            "all": "false",
            "priceView": 1,
        }
        resp = self.http.get(
            self.SECONDARY_DATA_URL,
            params=params,
            headers={
                "Accept": "application/json",
                "Origin": "https://www.agoda.com",
                "Referer": f"https://www.agoda.com/{locale}/hotel/",
                "ag-language-locale": locale,
            },
        )
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def parse_rooms_response(data: dict[str, Any]) -> list[RoomOffer]:
        masters = ((data.get("roomGridData") or {}).get("masterRooms")) or []
        offers: list[RoomOffer] = []
        for master in masters:
            room_name = master.get("name") or master.get("description") or None
            variants = master.get("rooms") or []
            if not variants:
                continue
            # Pick the cheapest rate variant for this room type (or first available)
            best = None
            best_price = float("inf")
            for v in variants:
                incl = (v.get("inclusivePrice") or {}).get("display")
                excl = (v.get("exclusivePrice") or {}).get("display")
                p = incl if incl is not None else excl
                if p is not None and float(p) < best_price:
                    best_price = float(p)
                    best = v
            r0 = best or variants[0]
            avail = r0.get("availability")
            avail_int = int(avail) if avail is not None else None
            incl = (r0.get("inclusivePrice") or {}).get("display")
            excl = (r0.get("exclusivePrice") or {}).get("display")
            total = (r0.get("totalPrice") or {}).get("display")
            per_night = float(incl) if incl is not None else (float(excl) if excl is not None else None)
            total_val = float(total) if total is not None else None
            offers.append(
                RoomOffer(
                    name=room_name,
                    available_rooms=avail_int,
                    is_available=(avail_int > 0) if avail_int is not None else True,
                    price_per_night=per_night,
                    total_price=total_val,
                    currency=(r0.get("currency") or "USD").upper(),
                    refundable=r0.get("isFreeCancellation"),
                    breakfast_included=r0.get("isBreakfastIncluded"),
                )
            )
        return offers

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
        """List all available room types, remaining counts, prices, breakfast & cancellation info."""
        data = self._fetch_secondary_data(
            hotel_id,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            rooms=rooms,
            currency=currency,
            locale=locale,
        )
        return self.parse_rooms_response(data)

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
        """Fetch Agoda hotel detail: ALL room types, availability, prices, booking URL, and verified guest reviews."""
        ci = check_in or (dt.date.today() + dt.timedelta(days=14)).isoformat()
        co = check_out or (dt.date.fromisoformat(ci) + dt.timedelta(days=2)).isoformat()
        los = max(1, (dt.date.fromisoformat(co) - dt.date.fromisoformat(ci)).days)
        data = self._fetch_secondary_data(
            hotel_id,
            check_in=ci,
            check_out=co,
            adults=adults,
            rooms=rooms,
            locale=locale,
        )
        hotel_info = data.get("hotelInfo") or {}
        name = hotel_info.get("name") or f"Agoda #{hotel_id}"
        addr = None
        if isinstance(hotel_info.get("address"), dict):
            addr = hotel_info["address"].get("full") or hotel_info["address"].get("address1")
        room_offers = self.parse_rooms_response(data)
        review_items: list[ReviewItem] = []
        try:
            review_items = self.get_reviews(hotel_id, limit=10, locale=locale)
        except Exception:
            pass
        booking_url = (
            f"https://www.agoda.com/{locale}/search?"
            + urlencode(
                {
                    "selectedproperty": hotel_id,
                    "checkIn": ci,
                    "checkOut": co,
                    "los": los,
                    "rooms": rooms,
                    "adults": adults,
                }
            )
        )
        return HotelDetail(
            provider=self.name,
            hotel_id=str(hotel_id),
            name=name,
            address=addr,
            booking_url=booking_url,
            rooms=room_offers,
            reviews=ReviewSummary(score=None, scale=10.0, items=review_items) if review_items else None,
        )
