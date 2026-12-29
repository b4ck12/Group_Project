"""Traveloka hotel search, server-side filters, room pricing & guest reviews via CloakBrowser/headless."""
from __future__ import annotations

import asyncio
import copy
import datetime as dt
import json
from typing import Any, Optional

from hotel_api.browser import detect_captcha, launch_sync_browser
from hotel_api.models import (
    HotelDetail,
    HotelListing,
    ReviewItem,
    ReviewSummary,
    RoomOffer,
    SearchQuery,
)
from hotel_api.providers.base import BaseProvider


def _date_obj(d: dt.date) -> dict[str, str]:
    return {"year": f"{d.year:04d}", "month": f"{d.month:02d}", "day": f"{d.day:02d}"}


def _amount_float(rate_obj: Optional[dict[str, Any]], field: str = "baseFare") -> Optional[float]:
    if not isinstance(rate_obj, dict):
        return None
    node = rate_obj.get(field)
    if not isinstance(node, dict):
        return None
    raw = node.get("amount")
    if raw is None or raw == "":
        return None
    try:
        return float(raw)
    except (ValueError, TypeError):
        return None


def _build_detail_url(
    hotel_id: str,
    *,
    check_in: Optional[str],
    check_out: Optional[str],
    adults: int,
    rooms: int,
    locale: str,
) -> str:
    ci = dt.date.fromisoformat(check_in) if check_in else (dt.date.today() + dt.timedelta(days=1))
    co = dt.date.fromisoformat(check_out) if check_out else (ci + dt.timedelta(days=1))
    nights = max(1, (co - ci).days)
    loc = (locale or "vi-vn").lower()

    if hotel_id.startswith("http://") or hotel_id.startswith("https://"):
        if "spec=" in hotel_id:
            return hotel_id
        import re

        m = re.search(r"-(\d{6,})(?:[/?#]|$)", hotel_id)
        if m:
            num_id = m.group(1)
            spec = f"{ci.strftime('%d-%m-%Y')}.{co.strftime('%d-%m-%Y')}.{nights}.{rooms}.HOTEL.{num_id}..{adults}"
            sep = "&" if "?" in hotel_id else "?"
            return f"{hotel_id}{sep}spec={spec}"
        return hotel_id

    spec = f"{ci.strftime('%d-%m-%Y')}.{co.strftime('%d-%m-%Y')}.{nights}.{rooms}.HOTEL.{hotel_id}..{adults}"
    return f"https://www.traveloka.com/{loc}/hotel/detail?spec={spec}"


class TravelokaProvider(BaseProvider):
    """Search Traveloka hotels, rooms, and reviews using CloakBrowser/headless session + in-page API."""

    name = "traveloka"
    is_browser_provider = True

    SORT_MAP = {
        "default": ("POPULARITY", False),
        "price_asc": ("PRICE", True),
        "price_desc": ("PRICE", False),
        "rating_desc": ("REVIEW_SCORE", False),
        "reviews_desc": ("REVIEW_SCORE", False),
        "stars_desc": ("STAR_RATING", False),
    }

    PROPERTY_TYPE_MAP = {
        "hotel": "HOTEL",
        "resort": "RESORT",
        "villa": "VILLA",
        "apartment": "APARTMENT",
        "homestay": "HOMESTAY",
        "guesthouse": "GUESTHOUSE",
        "hostel": "HOSTEL",
        "ryokan": "RYOKAN",
    }

    FACILITY_CATEGORY_MAP = {
        "RESTAURANT": "BASIC_FACILITIES",
        "BREAKFAST": "BASIC_FACILITIES",
        "EARLY_CHECK_IN": "BASIC_FACILITIES",
        "AIRPORT_TRANSFER": "BASIC_FACILITIES",
        "LATE_CHECK_OUT": "BASIC_FACILITIES",
        "POOL": "BASIC_FACILITIES",
        "24_HOUR_FRONT_DESK": "BASIC_FACILITIES",
        "PARKING": "BASIC_FACILITIES",
        "LUGGAGE_STORAGE": "BASIC_FACILITIES",
        "LAUNDRY": "BASIC_FACILITIES",
        "FRONT_DESK": "BASIC_FACILITIES",
        "ELEVATOR": "BASIC_FACILITIES",
        "SMOKING_AREA": "BASIC_FACILITIES",
        "ACCESSIBILITY": "BASIC_FACILITIES",
        "SPA": "BASIC_FACILITIES",
        "BAR": "UNIQUE_FACILITIES",
        "SHOPPING": "UNIQUE_FACILITIES",
        "ENTERTAINMENT": "UNIQUE_FACILITIES",
        "GOLF": "UNIQUE_FACILITIES",
        "TENNIS": "UNIQUE_FACILITIES",
        "CASINO": "UNIQUE_FACILITIES",
        "WATER_PARK": "UNIQUE_FACILITIES",
        "THEME_PARK": "UNIQUE_FACILITIES",
        "AIR_CONDITIONING": "ROOM_FACILITIES",
        "HAIR_DRYER": "ROOM_FACILITIES",
        "FAMILY_ROOM": "ROOM_FACILITIES",
        "REFRIGERATOR": "ROOM_FACILITIES",
        "BATHTUB": "ROOM_FACILITIES",
        "KITCHENETTE": "ROOM_FACILITIES",
        "CONNECTING_ROOMS": "ROOM_FACILITIES",
        "NON_SMOKING_ROOM": "ROOM_FACILITIES",
        "CRIBS": "ROOM_FACILITIES",
        "HEATER": "ROOM_FACILITIES",
        "PROMO_FOR_YOU": "PROMO_AND_DISCOUNT",
        "SECRETSALEVN1": "PROMO_AND_DISCOUNT",
        "EXTRA_BENEFIT": "PROMO_AND_DISCOUNT",
        "MERCH_CUSTOM_FILTER_VN_I": "PROMO_AND_DISCOUNT",
    }

    @classmethod
    def build_filter_sort_spec(
        cls,
        query: SearchQuery,
        *,
        skip: int = 0,
        top: int = 20,
    ) -> dict[str, Any]:
        """Build Traveloka server-side `filterSortRequestSpec` from a unified SearchQuery."""
        sort_type, ascending = cls.SORT_MAP.get(query.sort_by, ("POPULARITY", False))
        basic_filters: dict[str, list[str]] = {}
        range_filters: dict[str, Any] = {}

        f = query.filters
        if f is not None:
            if f.min_stars is not None:
                lo_star = max(1, int(f.min_stars))
                hi_star = min(5, int(f.max_stars)) if f.max_stars is not None else 5
                basic_filters["STAR_RATING"] = [f"STAR{s}" for s in range(lo_star, hi_star + 1)]
            if f.min_rating is not None:
                for bucket in (9, 8, 7):
                    if f.min_rating >= bucket:
                        basic_filters["GUEST_RATING"] = [f"GUEST_RATING_{bucket}"]
                        break
            if f.property_types:
                mapped = [
                    cls.PROPERTY_TYPE_MAP[p.strip().lower()]
                    for p in f.property_types
                    if p.strip().lower() in cls.PROPERTY_TYPE_MAP
                ]
                if mapped:
                    basic_filters["ACCOMMODATION_TYPE"] = mapped
            if f.facilities:
                for fac in f.facilities:
                    code = fac.strip().upper()
                    cat = cls.FACILITY_CATEGORY_MAP.get(code, "BASIC_FACILITIES")
                    basic_filters.setdefault(cat, []).append(code)
            if f.min_price is not None or f.max_price is not None:
                range_filters["PRICE_RANGE"] = {
                    "minValue": str(int(f.min_price) if f.min_price is not None else 0),
                    "maxValue": str(int(f.max_price) if f.max_price is not None else 24_000_000),
                }

        return {
            "basicFilterIds": basic_filters,
            "areaFilters": [],
            "rangeFilters": range_filters,
            "chainIds": None,
            "brandIds": None,
            "ascending": ascending,
            "basicSortType": sort_type,
            "skip": skip,
            "top": top,
        }

    @classmethod
    def parse_hotel_entry(cls, entry: dict[str, Any], query: SearchQuery) -> Optional[HotelListing]:
        """Convert a Traveloka `/api/v2/hotel/searchList` entry into a unified HotelListing."""
        d = entry.get("data")
        if not isinstance(d, dict) or not d.get("id") or not d.get("name"):
            return None
        inv = d.get("hotelInventorySummary") or {}
        cheapest = inv.get("cheapestRateDisplay") or {}
        orig = inv.get("originalRateDisplay") or inv.get("strikethroughRateDisplay") or {}
        ugc = (d.get("reviewSummary") or {}).get("ugcReviewSummary") or {}

        loc = (query.locale or "vi-vn").lower()
        seo_url = d.get("hotelSeoUrl") or ""
        if seo_url and not seo_url.startswith("http"):
            seo_url = f"https://www.traveloka.com/{loc}/{seo_url.lstrip('/')}"

        nights = max(1, query.nights)
        base_fare = _amount_float(cheapest, "baseFare")
        total_fare = _amount_float(cheapest, "totalFare")
        orig_fare = _amount_float(orig, "baseFare")

        if base_fare is not None and total_fare is None:
            total_fare = round(base_fare * nights, 2)
        elif total_fare is not None and base_fare is None:
            base_fare = round(total_fare / nights, 2)

        def _safe_float(v: Any) -> Optional[float]:
            if v is None or v == "":
                return None
            try:
                return float(v)
            except (ValueError, TypeError):
                return None

        def _safe_int(v: Any) -> Optional[int]:
            if v is None or v == "":
                return None
            try:
                return int(v)
            except (ValueError, TypeError):
                return None

        address_parts = [p for p in (d.get("address"), d.get("region")) if p]
        address = ", ".join(dict.fromkeys(address_parts)) or None

        return HotelListing(
            provider=cls.name,
            hotel_id=str(d["id"]),
            name=str(d.get("displayName") or d["name"]).strip(),
            address=address,
            latitude=_safe_float(d.get("latitude")),
            longitude=_safe_float(d.get("longitude")),
            star_rating=_safe_float(d.get("starRating")),
            price_per_night=base_fare,
            total_price=total_fare,
            original_price=orig_fare,
            currency=query.currency.upper(),
            is_available=True if (base_fare is not None or total_fare is not None) else None,
            booking_url=seo_url,
            rating=_safe_float(ugc.get("userRating")),
            rating_scale=10.0,
            review_count=_safe_int(ugc.get("numReviews")),
            image_url=d.get("imageUrl"),
            raw={
                "property_type": d.get("accomPropertyType"),
                "facilities": d.get("showedFacilityTypes") or [],
                "rating_label": ugc.get("userRatingInfo"),
            },
        )

    @classmethod
    def parse_rooms_response(
        cls,
        rooms_json: dict[str, Any],
        *,
        currency: str = "VND",
    ) -> list[RoomOffer]:
        """Parse Traveloka `/api/v2/hotel/search/rooms` payload into RoomOffer items."""
        entries = (rooms_json.get("data") or {}).get("recommendedEntries") or []
        offers: list[RoomOffer] = []
        for room in entries:
            room_name = (room.get("name") or "").strip()
            plans = room.get("hotelRoomInventoryList") or []
            if not plans and room_name:
                offers.append(RoomOffer(name=room_name, currency=currency))
                continue
            for inv in plans:
                rate = inv.get("rateDisplay") or {}
                plan_name = (inv.get("inventoryName") or "").strip()
                full_name = f"{room_name} - {plan_name}" if (room_name and plan_name and plan_name != room_name) else (room_name or plan_name or None)
                rem = inv.get("numRemainingRooms")
                try:
                    rem_int = int(rem) if rem is not None else None
                except (ValueError, TypeError):
                    rem_int = None
                price_night = _amount_float(rate, "baseFare")
                total_price = _amount_float(rate, "totalFare")
                offers.append(
                    RoomOffer(
                        name=full_name,
                        available_rooms=rem_int,
                        is_available=(rem_int > 0) if rem_int is not None else (price_night is not None or total_price is not None),
                        price_per_night=price_night,
                        total_price=total_price,
                        currency=currency,
                        refundable=bool(inv.get("isRefundable")),
                        breakfast_included=bool(inv.get("isBreakfastIncluded")),
                    )
                )
        return offers

    @classmethod
    def parse_reviews_response(cls, rev_json: dict[str, Any]) -> list[ReviewItem]:
        """Parse Traveloka `/api/v2/ugc/review/consumption/v2/getReviews` payload into ReviewItem items."""
        data = rev_json.get("data") or {}
        items = (
            data.get("reviewList")
            or data.get("reviews")
            or data.get("items")
            or data.get("data")
            or []
        )
        if isinstance(items, dict):
            items = items.get("reviews") or items.get("reviewList") or []

        out: list[ReviewItem] = []
        for r in items:
            if not isinstance(r, dict):
                continue
            text = (r.get("reviewContentText") or r.get("reviewOriginalText") or r.get("comment") or "").strip()
            if not text:
                continue
            reviewer = r.get("reviewer")
            author = reviewer.get("reviewerName") if isinstance(reviewer, dict) else (str(reviewer) if reviewer else None)
            score_raw = r.get("reviewScore") or r.get("overallRating") or r.get("rating")
            try:
                rating = float(score_raw) if score_raw is not None else None
            except (ValueError, TypeError):
                rating = None
            ts_raw = r.get("reviewTimestamp") or r.get("timestamp")
            submitted_iso = None
            if ts_raw:
                try:
                    submitted_iso = dt.datetime.fromtimestamp(int(ts_raw) / 1000).strftime("%Y-%m-%d")
                except (ValueError, TypeError, OSError):
                    submitted_iso = str(ts_raw)
            out.append(
                ReviewItem(
                    source=r.get("reviewProvider") or "Traveloka",
                    author=author,
                    rating=rating,
                    scale=10.0,
                    date=submitted_iso,
                    text=text,
                )
            )
        return out

    def _bootstrap_search_sync(
        self,
        page: Any,
        query: SearchQuery,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, str]]:
        captured: dict[str, Any] = {"req": None, "resp": None, "headers": {}}

        def on_response(resp: Any) -> None:
            if "/api/v2/hotel/searchList" in resp.url and captured["req"] is None:
                try:
                    captured["req"] = json.loads(resp.request.post_data or "{}")
                    captured["resp"] = resp.json()
                    captured["headers"] = {
                        k: v
                        for k, v in (resp.request.headers or {}).items()
                        if k.lower().startswith("x-")
                    }
                except Exception:
                    pass

        page.on("response", on_response)
        loc = (query.locale or "vi-vn").lower()
        page.goto(f"https://www.traveloka.com/{loc}", wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
        page.wait_for_timeout(3000)

        cap = detect_captcha(page.content())
        if cap:
            raise RuntimeError(f"Traveloka homepage blocked by {cap} CAPTCHA")

        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
        ov = page.locator('[data-testid="undefined-overlay"]')
        if ov.count() > 0 and ov.first.is_visible():
            try:
                ov.first.click(position={"x": 20, "y": 20}, force=True, timeout=2000)
                page.wait_for_timeout(500)
            except Exception:
                pass

        dest = page.locator('input[data-testid="autocomplete-field"]').first
        dest.scroll_into_view_if_needed()
        try:
            dest.click(timeout=8000)
        except Exception:
            dest.click(force=True)
        page.wait_for_timeout(400)
        dest.fill(query.destination)
        page.wait_for_timeout(2000)

        first_sug = page.locator('[data-testid*="autocomplete-item-name"]').first
        if first_sug.count() > 0:
            first_sug.click()
            page.wait_for_timeout(800)

        page.locator('[data-testid="search-submit-button"]').first.click()

        for _ in range(30):
            if captured["req"] is not None and captured["resp"] is not None:
                break
            page.wait_for_timeout(500)

        if captured["req"] is None:
            cap = detect_captcha(page.content())
            if cap:
                raise RuntimeError(f"Traveloka search blocked by {cap} CAPTCHA")
            raise RuntimeError("Failed to capture /api/v2/hotel/searchList from Traveloka")

        ci = dt.date.fromisoformat(query.check_in)
        co = dt.date.fromisoformat(query.check_out)
        req_data = captured["req"].setdefault("data", {})
        req_data["checkInDate"] = _date_obj(ci)
        req_data["checkOutDate"] = _date_obj(co)
        req_data["numOfNights"] = max(1, query.nights)
        req_data["numAdults"] = query.adults
        req_data["numChildren"] = query.children
        req_data["childAges"] = [5] * query.children
        req_data["numRooms"] = query.rooms
        return captured["req"], captured["resp"], captured["headers"]

    @staticmethod
    def _inpage_post_sync(
        page: Any,
        endpoint: str,
        payload: dict[str, Any],
        extra_headers: Optional[dict[str, str]] = None,
    ) -> dict[str, Any]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if extra_headers:
            headers.update(extra_headers)
        res = page.evaluate(
            """async ({endpoint, payload, headers}) => {
                const r = await fetch(endpoint, {
                    method: 'POST',
                    headers,
                    body: JSON.stringify(payload),
                    credentials: 'include'
                });
                return {status: r.status, text: await r.text()};
            }""",
            {"endpoint": endpoint, "payload": payload, "headers": headers},
        )
        if res["status"] != 200:
            raise RuntimeError(f"Traveloka POST {endpoint} returned HTTP {res['status']}: {res['text'][:300]}")
        return json.loads(res["text"])

    def search(self, query: SearchQuery) -> list[HotelListing]:
        page_size = 25
        target_limit = query.limit
        max_pages = query.max_pages

        with launch_sync_browser(self.browser_config) as browser:
            ctx = browser.new_context(viewport=self.browser_config.viewport())
            page = ctx.new_page()
            try:
                req_tpl, _, req_headers = self._bootstrap_search_sync(page, query)

                listings: list[HotelListing] = []
                seen_ids: set[str] = set()
                total_reported: Optional[int] = None
                skip = (query.page - 1) * page_size
                page_idx = 0

                while max_pages is None or page_idx < max_pages:
                    batch_top = page_size if target_limit is None else min(page_size, target_limit - len(listings))
                    if batch_top <= 0:
                        break
                    payload = copy.deepcopy(req_tpl)
                    payload["data"]["filterSortRequestSpec"] = self.build_filter_sort_spec(
                        query,
                        skip=skip,
                        top=batch_top,
                    )
                    payload["data"]["catalogContext"] = {
                        "catalogState": {"displayedEntryCount": skip, "displayedHotelCount": len(listings)}
                    }
                    resp_json = self._inpage_post_sync(page, "/api/v2/hotel/searchList", payload, req_headers)
                    data = resp_json.get("data") or {}
                    if total_reported is None and data.get("numOfHotels") is not None:
                        total_reported = int(data["numOfHotels"])
                    entries = data.get("entries") or []
                    if not entries:
                        break

                    added = 0
                    for entry in entries:
                        item = self.parse_hotel_entry(entry, query)
                        if not item or item.hotel_id in seen_ids:
                            continue
                        seen_ids.add(item.hotel_id)
                        listings.append(item)
                        added += 1
                        if target_limit is not None and len(listings) >= target_limit:
                            break

                    skip += len(entries)
                    page_idx += 1
                    if len(entries) < batch_top:
                        break
                    if target_limit is not None and len(listings) >= target_limit:
                        break
                    if total_reported is not None and skip >= total_reported:
                        break
                    if added == 0 and skip > 200:
                        break
                    page.wait_for_timeout(350)

                return listings
            finally:
                ctx.close()

    async def search_in_browser(self, browser: Any, query: SearchQuery) -> list[HotelListing]:
        """Run Traveloka search in an isolated tab on a shared async browser session."""
        ctx = await browser.new_context(viewport=self.browser_config.viewport())
        try:
            page = await ctx.new_page()
            captured: dict[str, Any] = {"req": None, "resp": None, "headers": {}}

            async def on_resp(resp: Any) -> None:
                if "/api/v2/hotel/searchList" in resp.url and captured["req"] is None:
                    try:
                        captured["req"] = json.loads(resp.request.post_data or "{}")
                        captured["resp"] = await resp.json()
                        captured["headers"] = {
                            k: v for k, v in (resp.request.headers or {}).items() if k.lower().startswith("x-")
                        }
                    except Exception:
                        pass

            page.on("response", lambda r: asyncio.create_task(on_resp(r)))
            loc = (query.locale or "vi-vn").lower()
            await page.goto(
                f"https://www.traveloka.com/{loc}",
                wait_until="domcontentloaded",
                timeout=self.browser_config.timeout_ms,
            )
            await page.wait_for_timeout(3000)
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(400)

            ov = page.locator('[data-testid="undefined-overlay"]')
            if await ov.count() > 0 and await ov.first.is_visible():
                try:
                    await ov.first.click(position={"x": 20, "y": 20}, force=True, timeout=2000)
                except Exception:
                    pass

            dest = page.locator('input[data-testid="autocomplete-field"]').first
            try:
                await dest.scroll_into_view_if_needed(timeout=6000)
                await dest.click(timeout=6000)
            except Exception:
                await dest.click(force=True)
            await page.wait_for_timeout(400)
            await dest.fill(query.destination)
            await page.wait_for_timeout(2500)

            sug = page.locator('[data-testid*="autocomplete-item-name"]').first
            if await sug.count() > 0:
                await sug.click(force=True)
                await page.wait_for_timeout(1000)
            await page.locator('[data-testid="search-submit-button"]').first.click(force=True)

            for _ in range(40):
                if captured["req"] is not None and captured["resp"] is not None:
                    break
                await page.wait_for_timeout(500)
            if captured["req"] is None:
                raise RuntimeError("Failed to capture /api/v2/hotel/searchList from Traveloka")

            req_tpl = captured["req"]
            ci = dt.date.fromisoformat(query.check_in)
            co = dt.date.fromisoformat(query.check_out)
            req_tpl["data"]["checkInDate"] = _date_obj(ci)
            req_tpl["data"]["checkOutDate"] = _date_obj(co)
            req_tpl["data"]["numOfNights"] = max(1, query.nights)
            req_tpl["data"]["numAdults"] = query.adults
            req_tpl["data"]["numChildren"] = query.children
            req_tpl["data"]["childAges"] = [5] * query.children
            req_tpl["data"]["numRooms"] = query.rooms

            headers = {"Content-Type": "application/json", "Accept": "application/json", **captured["headers"]}
            page_size = 25
            target_limit = query.limit
            listings: list[HotelListing] = []
            seen: set[str] = set()
            total_reported: Optional[int] = None
            skip = (query.page - 1) * page_size

            first_top = page_size if target_limit is None else min(page_size, target_limit)
            p0 = copy.deepcopy(req_tpl)
            p0["data"]["filterSortRequestSpec"] = self.build_filter_sort_spec(query, skip=skip, top=first_top)
            r0 = await page.evaluate(
                """async ({payload, headers}) => {
                    const r = await fetch('/api/v2/hotel/searchList', {
                        method:'POST', headers, body:JSON.stringify(payload), credentials:'include'
                    });
                    return await r.json();
                }""",
                {"payload": p0, "headers": headers},
            )
            d0 = r0.get("data") or {}
            if d0.get("numOfHotels") is not None:
                total_reported = int(d0["numOfHotels"])
            e0 = d0.get("entries") or []
            for entry in e0:
                item = self.parse_hotel_entry(entry, query)
                if item and item.hotel_id not in seen:
                    seen.add(item.hotel_id)
                    listings.append(item)
            skip += len(e0)

            target = total_reported if (target_limit is None and total_reported) else (target_limit or 200)
            if e0 and len(listings) < target:
                batch_payloads: list[dict[str, Any]] = []
                cur = skip
                max_batches = (query.max_pages - 1) if query.max_pages else 8
                while cur < target and len(batch_payloads) < max(0, max_batches):
                    pl = copy.deepcopy(req_tpl)
                    pl["data"]["filterSortRequestSpec"] = self.build_filter_sort_spec(query, skip=cur, top=page_size)
                    batch_payloads.append(pl)
                    cur += page_size
                    if target_limit is not None and len(listings) + len(batch_payloads) * page_size >= target_limit:
                        break
                if batch_payloads:
                    res_list = await page.evaluate(
                        """async ({payloads, headers}) => Promise.all(payloads.map(p =>
                            fetch('/api/v2/hotel/searchList', {
                                method:'POST', headers, body:JSON.stringify(p), credentials:'include'
                            }).then(r => r.json())
                        ))""",
                        {"payloads": batch_payloads, "headers": headers},
                    )
                    for rj in res_list:
                        for entry in (rj.get("data") or {}).get("entries") or []:
                            item = self.parse_hotel_entry(entry, query)
                            if item and item.hotel_id not in seen:
                                seen.add(item.hotel_id)
                                listings.append(item)

            if target_limit is not None:
                return listings[:target_limit]
            return listings
        finally:
            await ctx.close()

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
        url = _build_detail_url(
            hotel_id,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            rooms=rooms,
            locale=locale,
        )
        with launch_sync_browser(self.browser_config) as browser:
            ctx = browser.new_context(viewport=self.browser_config.viewport())
            page = ctx.new_page()
            try:
                captured: dict[str, Any] = {"rooms": None, "reviews": [], "review_req": None}

                def on_resp(resp: Any) -> None:
                    u = resp.url
                    if "/api/v2/hotel/search/rooms" in u and captured["rooms"] is None:
                        try:
                            captured["rooms"] = resp.json()
                        except Exception:
                            pass
                    elif "/api/v2/ugc/review/consumption/v2/getReviews" in u:
                        try:
                            if captured["review_req"] is None:
                                captured["review_req"] = json.loads(resp.request.post_data or "{}")
                            captured["reviews"].append(resp.json())
                        except Exception:
                            pass

                page.on("response", on_resp)
                loc = (locale or "vi-vn").lower()
                page.goto(f"https://www.traveloka.com/{loc}", wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
                page.wait_for_timeout(2500)

                # Extract a searchable hotel hint if hotel_id is a Traveloka SEO URL
                import re

                slug_hint = ""
                if hotel_id.startswith("http://") or hotel_id.startswith("https://"):
                    m_slug = re.search(r"/hotel/[^/]+/([a-z0-9-]+?)(?:-\d{6,})?(?:[/?#]|$)", hotel_id, re.I)
                    if m_slug:
                        slug_hint = m_slug.group(1).replace("-", " ").strip()
                elif not hotel_id.isdigit():
                    slug_hint = hotel_id.strip()

                detail_page = page
                if slug_hint:
                    # Navigate naturally via homepage autocomplete -> hotel detail (avoids DataDome on direct ?spec= URLs)
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(300)
                    ov = page.locator('[data-testid="undefined-overlay"]')
                    if ov.count() > 0 and ov.first.is_visible():
                        try:
                            ov.first.click(position={"x": 20, "y": 20}, force=True, timeout=2000)
                        except Exception:
                            pass
                    dest = page.locator('input[data-testid="autocomplete-field"]').first
                    if dest.count() > 0:
                        try:
                            dest.scroll_into_view_if_needed(timeout=5000)
                            dest.click(force=True)
                            dest.fill(slug_hint)
                            page.wait_for_timeout(2200)
                            first_sug = page.locator('[data-testid*="autocomplete-item-name"]').first
                            if first_sug.count() > 0:
                                first_sug.click(force=True)
                                page.wait_for_timeout(800)
                            ctx.on("page", lambda p: p.on("response", on_resp))
                            try:
                                with ctx.expect_page(timeout=6000) as np_info:
                                    page.locator('[data-testid="search-submit-button"]').first.click(force=True)
                                detail_page = np_info.value
                                detail_page.wait_for_load_state("domcontentloaded", timeout=self.browser_config.timeout_ms)
                            except Exception:
                                page.wait_for_timeout(4500)
                                # If we landed on search results instead of detail page, click first hotel card
                                cards = page.locator('[data-testid="tvat-hotelName"]')
                                if cards.count() > 0 and "/hotel/detail" not in page.url:
                                    try:
                                        with ctx.expect_page(timeout=8000) as np2:
                                            cards.first.click(force=True)
                                        detail_page = np2.value
                                        detail_page.wait_for_load_state("domcontentloaded", timeout=self.browser_config.timeout_ms)
                                    except Exception:
                                        page.wait_for_timeout(4000)
                        except Exception:
                            page.goto(url, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)
                else:
                    page.goto(url, wait_until="domcontentloaded", timeout=self.browser_config.timeout_ms)

                detail_page.wait_for_timeout(4500)
                cap = detect_captcha(detail_page.content())
                if cap:
                    raise RuntimeError(f"Traveloka detail page blocked by {cap} CAPTCHA")

                for y in (1400, 3000, 4800):
                    detail_page.evaluate(f"window.scrollTo(0, {y})")
                    detail_page.wait_for_timeout(1200)

                h1_loc = detail_page.locator("h1").first
                hotel_name = h1_loc.inner_text().strip() if h1_loc.count() > 0 else hotel_id

                room_offers = (
                    self.parse_rooms_response(captured["rooms"], currency=currency.upper())
                    if captured["rooms"]
                    else []
                )

                reviews: list[ReviewItem] = []
                seen_rev: set[str] = set()
                for rj in captured["reviews"]:
                    for rv in self.parse_reviews_response(rj):
                        key = f"{rv.author}:{rv.text[:60]}"
                        if key not in seen_rev:
                            seen_rev.add(key)
                            reviews.append(rv)

                if (reviews_limit == 0 or reviews_limit > len(reviews)) and captured["review_req"]:
                    rev_req = copy.deepcopy(captured["review_req"])
                    skip = len(reviews)
                    while reviews_limit == 0 or len(reviews) < reviews_limit:
                        d = rev_req.get("data") or {}
                        if "skip" in d:
                            d["skip"] = skip
                        elif "offset" in d:
                            d["offset"] = skip
                        elif "pageNumber" in d:
                            d["pageNumber"] = (skip // 10) + 1
                        else:
                            break
                        try:
                            rj = self._inpage_post_sync(detail_page, "/api/v2/ugc/review/consumption/v2/getReviews", rev_req)
                            batch = self.parse_reviews_response(rj)
                            if not batch:
                                break
                            added = 0
                            for rv in batch:
                                key = f"{rv.author}:{rv.text[:60]}"
                                if key not in seen_rev:
                                    seen_rev.add(key)
                                    reviews.append(rv)
                                    added += 1
                            skip += len(batch)
                            has_next = (rj.get("data") or {}).get("hasNext")
                            if added == 0 or has_next is False:
                                break
                        except Exception:
                            break

                sliced_reviews = reviews[:reviews_limit] if reviews_limit > 0 else reviews
                review_summary = (
                    ReviewSummary(scale=10.0, count=len(sliced_reviews), items=sliced_reviews)
                    if sliced_reviews
                    else None
                )
                return HotelDetail(
                    provider=self.name,
                    hotel_id=hotel_id,
                    name=hotel_name,
                    booking_url=detail_page.url,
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
        detail = self._fetch_detail_sync(
            hotel_id,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            rooms=rooms,
            currency=currency,
            locale=locale,
            reviews_limit=0,
        )
        return detail.rooms

    def get_reviews(
        self,
        hotel_id: str,
        *,
        limit: int = 10,
        locale: str = "vi-vn",
    ) -> list[ReviewItem]:
        detail = self._fetch_detail_sync(
            hotel_id,
            locale=locale,
            reviews_limit=limit,
        )
        return detail.reviews.items if detail.reviews else []
