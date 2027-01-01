"""Read-only live travel lookup tools and room checklist tools."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict, List, Literal, Optional

from app.ai_agents.persistence import AgentPlanPersistenceService
from app.ai_agents.state import AgentState
from app.ai_agents.toolkits.common import (
    _CACHED_POI_POOL_MAX_PER_CATEGORY,
    _CACHED_POI_POOL_MAX_TOTAL,
    _estimate_mode_aware_haversine_route,
    _queue_room_ui_broadcast,
    balance_poi_pool_by_category,
)
from app.ai_agents.tools import BaseTool, FunctionTool, format_tool_definition, tool
from app.services.currency_service import CurrencyService
from app.services.external_travel_service import ExternalTravelService
from app.services.flight_service import FlightService
from app.services.places_service import GooglePlacesService
from app.services.routing_and_reviews_service import GeoMasterService, _parse_coord_or_text
from app.services.weather_service import WeatherService

logger = logging.getLogger(__name__)

def build_get_travel_route_tool(
    geo_service: Optional[GeoMasterService] = None,
) -> FunctionTool:
    """Wrap GeoMasterService.compute_route for live mode-specific motorbike/walking/driving directions (Issue 72)."""
    geo = geo_service or GeoMasterService()
    description = (
        "Compute live road distance, duration, and transit cost between two places "
        "('two_wheeler' default for Vietnam, 'walking', 'driving', 'bicycling', 'transit'). "
        "Pass coordinates when known to skip geocoding."
    )
    tool_def = format_tool_definition(
        name="get_travel_route",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "origin": {"type": "string", "description": "Origin name, address, or 'lat,lng'."},
                "destination": {"type": "string", "description": "Destination name, address, or 'lat,lng'."},
                "mode": {
                    "type": "string",
                    "enum": ["two_wheeler", "walking", "driving", "bicycling", "transit"],
                    "description": "Travel mode (default 'two_wheeler').",
                },
                "origin_lat": {"type": "number"},
                "origin_lng": {"type": "number"},
                "dest_lat": {"type": "number"},
                "dest_lng": {"type": "number"},
                "near_lat": {"type": "number"},
                "near_lng": {"type": "number"},
            },
            "required": ["origin", "destination"],
        },
    )

    async def get_travel_route(
        origin: str,
        destination: str,
        mode: Literal["two_wheeler", "walking", "driving", "bicycling", "transit"] = "two_wheeler",
        origin_lat: Optional[float] = None,
        origin_lng: Optional[float] = None,
        dest_lat: Optional[float] = None,
        dest_lng: Optional[float] = None,
        near_lat: Optional[float] = None,
        near_lng: Optional[float] = None,
    ) -> Dict[str, Any]:
        allowed_modes = ("two_wheeler", "walking", "driving", "bicycling", "transit")
        clean_mode = (mode or "two_wheeler").strip().lower()
        if clean_mode not in allowed_modes:
            raise ValueError(
                f"Invalid mode '{mode}'. Allowed values: {', '.join(allowed_modes)}."
            )

        clean_origin = (origin or "").strip()
        clean_dest = (destination or "").strip()
        if not clean_origin or not clean_dest:
            raise ValueError("Both 'origin' and 'destination' must be non-empty.")

        # Prefer explicit coordinates to avoid redundant geocoding inside GG_Place.
        orig_coords: Optional[tuple[float, float]] = None
        if origin_lat is not None and origin_lng is not None:
            orig_coords = (float(origin_lat), float(origin_lng))
        else:
            parsed_orig = _parse_coord_or_text(clean_origin)
            if isinstance(parsed_orig, tuple):
                orig_coords = parsed_orig

        dest_coords: Optional[tuple[float, float]] = None
        if dest_lat is not None and dest_lng is not None:
            dest_coords = (float(dest_lat), float(dest_lng))
        else:
            parsed_dest = _parse_coord_or_text(clean_dest)
            if isinstance(parsed_dest, tuple):
                dest_coords = parsed_dest

        route_origin_arg = (
            f"{orig_coords[0]},{orig_coords[1]}" if orig_coords is not None else clean_origin
        )
        route_dest_arg = (
            f"{dest_coords[0]},{dest_coords[1]}" if dest_coords is not None else clean_dest
        )

        eff_near_lat = near_lat
        eff_near_lng = near_lng
        if eff_near_lat is None or eff_near_lng is None:
            if orig_coords is not None and dest_coords is not None:
                eff_near_lat = (orig_coords[0] + dest_coords[0]) / 2.0
                eff_near_lng = (orig_coords[1] + dest_coords[1]) / 2.0
            elif orig_coords is not None:
                eff_near_lat, eff_near_lng = orig_coords
            elif dest_coords is not None:
                eff_near_lat, eff_near_lng = dest_coords
            else:
                eff_near_lat, eff_near_lng = 16.0544, 108.2022

        try:
            resp = await asyncio.wait_for(
                geo.compute_route(
                    route_origin_arg,
                    route_dest_arg,
                    mode=clean_mode,
                    near_lat=float(eff_near_lat),
                    near_lng=float(eff_near_lng),
                ),
                timeout=4.0,
            )
            if resp.distance_km is not None and resp.duration_minutes is not None:
                dur_min = max(1, round(float(resp.duration_minutes)))
                dist_km = max(0.0, round(float(resp.distance_km), 2))
                transit = resp.transit_estimate
                return {
                    "origin": clean_origin,
                    "destination": clean_dest,
                    "mode": clean_mode,
                    "distance_km": dist_km,
                    "duration_minutes": dur_min,
                    "duration_text": resp.duration_text or f"{dur_min} phút",
                    "static_duration_text": resp.static_duration_text,
                    "summary": resp.summary,
                    "transport_mode": transit.transport_mode.value,
                    "estimated_transit_cost_vnd": str(transit.transit_cost),
                    "source": "gmaps_directions",
                }
            logger.warning(
                "get_travel_route returned empty metrics for %s -> %s (mode=%s); failing open.",
                route_origin_arg,
                route_dest_arg,
                clean_mode,
            )
        except Exception as exc:
            logger.warning(
                "get_travel_route live lookup failed for %s -> %s (mode=%s): %s; failing open.",
                route_origin_arg,
                route_dest_arg,
                clean_mode,
                exc,
            )

        if orig_coords is not None and dest_coords is not None:
            fallback = _estimate_mode_aware_haversine_route(
                orig_coords[0],
                orig_coords[1],
                dest_coords[0],
                dest_coords[1],
                clean_mode,
            )
            return {
                "origin": clean_origin,
                "destination": clean_dest,
                "mode": clean_mode,
                **fallback,
            }

        return {
            "origin": clean_origin,
            "destination": clean_dest,
            "mode": clean_mode,
            "distance_km": None,
            "duration_minutes": None,
            "duration_text": None,
            "static_duration_text": None,
            "summary": None,
            "transport_mode": None,
            "estimated_transit_cost_vnd": None,
            "source": "unavailable",
            "note": (
                "Không thể tra cứu trực tiếp tuyến đường từ tên địa điểm này. "
                "Hãy gọi `search_places` để lấy tọa độ (lat, lng) của điểm đi và điểm đến rồi thử lại."
            ),
        }

    return FunctionTool(
        func=get_travel_route,
        name="get_travel_route",
        description=description,
        tool_definition=tool_def,
    )


def build_search_flights_tool(
    flight_service: Optional[FlightService] = None,
) -> FunctionTool:
    """Read-only live flight search tool wrapping plane_ticket v0.4.0 (Issues 84, 92)."""
    flights = flight_service or FlightService()
    description = (
        "Search live flights (schedules, durations, VND fares, layovers, booking links) "
        "by city name or IATA code. Supports 1-100 adults, children, infants, time windows (HH:MM), "
        "cabin, nonstop/max_stops, max_price_vnd, and airline_filter."
    )
    tool_def = format_tool_definition(
        name="search_flights",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "origin": {"type": "string", "description": "Origin city or IATA (e.g. 'Hà Nội', 'HAN')."},
                "destination": {"type": "string", "description": "Destination city or IATA (e.g. 'Đà Nẵng', 'DAD')."},
                "departure_date": {"type": "string", "description": "Departure date (YYYY-MM-DD)."},
                "return_date": {"type": "string", "description": "Return date (YYYY-MM-DD) for round-trip."},
                "currency": {"type": "string", "description": "Currency (default 'VND')."},
                "adults": {"type": "integer", "description": "Adults (1-100)."},
                "children": {"type": "integer", "description": "Children (0-50)."},
                "infants": {"type": "integer", "description": "Infants (0..adults)."},
                "cabin": {"type": "string", "enum": ["economy", "premium economy", "business", "first"]},
                "nonstop": {"type": "boolean"},
                "max_stops": {"type": "integer"},
                "max_price_vnd": {"type": "integer"},
                "departure_after": {"type": "string", "description": "Earliest departure (HH:MM)."},
                "departure_before": {"type": "string", "description": "Latest departure (HH:MM)."},
                "arrival_before": {"type": "string", "description": "Latest arrival (HH:MM)."},
                "sort_by": {"type": "string", "enum": ["price", "duration", "departure"]},
                "airline_filter": {"type": "string", "description": "Airline name/code filter."},
                "limit": {"type": "integer", "description": "Max options (1-10, default 5)."},
                "include_vna_matrix": {"type": "boolean", "description": "Also query VNA round-trip matrix."},
            },
            "required": ["origin", "destination", "departure_date"],
        },
    )

    async def search_flights(
        state: AgentState,
        origin: str,
        destination: str,
        departure_date: str,
        return_date: Optional[str] = None,
        currency: str = "VND",
        adults: Optional[int] = None,
        children: int = 0,
        infants: int = 0,
        cabin: str = "economy",
        nonstop: bool = False,
        max_stops: Optional[int] = None,
        max_price_vnd: Optional[int] = None,
        departure_after: Optional[str] = None,
        departure_before: Optional[str] = None,
        arrival_before: Optional[str] = None,
        sort_by: str = "price",
        airline_filter: Optional[str] = None,
        limit: int = 5,
        include_vna_matrix: bool = False,
    ) -> Dict[str, Any]:
        eff_adults = max(1, int(adults if adults is not None else (state.group_size or 1)))
        return await flights.search_flights(
            origin=origin,
            destination=destination,
            departure_date=departure_date,
            return_date=return_date,
            currency=currency,
            adults=eff_adults,
            children=max(0, int(children)),
            infants=max(0, int(infants)),
            cabin=cabin,
            nonstop=bool(nonstop),
            max_stops=max_stops,
            max_price_vnd=max_price_vnd,
            departure_after=departure_after,
            departure_before=departure_before,
            arrival_before=arrival_before,
            sort_by=sort_by,
            airline_filter=airline_filter,
            limit=max(1, min(10, int(limit))),
            include_vna_matrix=bool(include_vna_matrix),
        )

    return FunctionTool(
        func=search_flights,
        name="search_flights",
        description=description,
        tool_definition=tool_def,
    )


def build_list_checklist_items_tool(
    session_factory: Optional[Callable[[], Any]] = None,
) -> FunctionTool:
    """Read-only tool listing the room's shared packing & prep checklist items (Issue 85)."""

    @tool(
        name="list_checklist_items",
        description=(
            "List all current items in the room's shared Checklist tab (title, category, is_checked). "
            "Use this to check what the group has already added before suggesting or adding new items."
        ),
    )
    async def list_checklist_items(state: AgentState) -> Dict[str, Any]:
        if session_factory is None:
            return {"total": 0, "items": [], "note": "Checklist database session unavailable."}
        async with session_factory() as db_session:
            items = await AgentPlanPersistenceService.list_checklist_items_in_room(
                db_session,
                state.event_id,
            )
        return {"total": len(items), "items": items}

    return list_checklist_items


def build_upsert_checklist_items_tool(
    session_factory: Optional[Callable[[], Any]] = None,
) -> FunctionTool:
    """Guarded tool adding or updating items in the room's shared Checklist tab with live WS sync (Issue 85)."""
    description = (
        "Add new packing/prep items or update checked status (`is_checked`) in the room's shared "
        "Checklist tab (`core.checklist_items`). Automatically deduplicates by normalized item title "
        "and refreshes the Checklist UI live for all room members without F5."
    )
    tool_def = format_tool_definition(
        name="upsert_checklist_items",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 30,
                    "description": "List of checklist items to create or update.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {
                                "type": "string",
                                "description": "Concise Vietnamese item name (e.g. 'Áo khoác giữ ấm', 'Giấy tờ xe & GPLX').",
                            },
                            "category": {
                                "type": "string",
                                "description": "Optional category (e.g. 'Trang phục', 'Giấy tờ', 'Di chuyển', 'Y tế', 'Chung').",
                            },
                            "is_checked": {
                                "type": "boolean",
                                "description": "Optional checked state (defaults to false for new items).",
                            },
                        },
                        "required": ["title"],
                    },
                }
            },
            "required": ["items"],
        },
    )

    async def upsert_checklist_items(
        state: AgentState,
        items: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        if session_factory is None:
            raise ValueError("Database session_factory is required to persist checklist items.")
        async with session_factory() as db_session:
            res = await AgentPlanPersistenceService.upsert_checklist_items_in_room(
                db_session,
                state.event_id,
                items=items,
            )
        if res.get("created") or res.get("updated"):
            _queue_room_ui_broadcast(
                state,
                "checklist:updated",
                {
                    "action": "ai_upserted",
                    "created_count": len(res.get("created") or []),
                    "updated_count": len(res.get("updated") or []),
                    "total_items": res.get("total_items", 0),
                },
            )
        return {"status": "ok", **res}

    return FunctionTool(
        func=upsert_checklist_items,
        name="upsert_checklist_items",
        description=description,
        tool_definition=tool_def,
    )


def build_read_only_travel_tools(
    *,
    places_service: Optional[GooglePlacesService] = None,
    travel_service: Optional[ExternalTravelService] = None,
    geo_service: Optional[GeoMasterService] = None,
    weather_service: Optional[WeatherService] = None,
    currency_service: Optional[CurrencyService] = None,
    flight_service: Optional[FlightService] = None,
) -> List[BaseTool]:
    """Build read-only live grounding tools (errors propagate honestly as ToolResult errors)."""
    places = places_service or GooglePlacesService()
    travel = travel_service or ExternalTravelService(places_service=places)
    geo = geo_service or GeoMasterService()
    weather = weather_service or WeatherService()
    currency = currency_service or CurrencyService()
    flights = flight_service or FlightService()

    search_places_desc = (
        "Search real venues (restaurants, cafes, attractions, hotels) via Google Places / GG_Place. "
        "Pass explicit `category` ('ATTRACTION', 'RESTAURANT', 'CAFE', 'HOTEL', 'ENTERTAINMENT', "
        "'SHOPPING'); pass `lat`, `lng`, and `radius_m` (default 2000) to search nearby a stop. "
        "Returns up to 8 compact records (set `include_hours=True` only when weekday hours are needed)."
    )
    search_places_def = format_tool_definition(
        name="search_places",
        description=search_places_desc,
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search keyword or area."},
                "category": {"type": "string", "description": "Venue category (ATTRACTION, RESTAURANT, CAFE, HOTEL, ENTERTAINMENT, SHOPPING)."},
                "lat": {"type": "number", "description": "Center latitude for nearby search."},
                "lng": {"type": "number", "description": "Center longitude for nearby search."},
                "radius_m": {"type": "integer", "description": "Search radius in meters (default 2000 nearby / 5000 text)."},
                "open_now": {"type": "boolean"},
                "include_hours": {"type": "boolean"},
            },
        },
    )

    async def _search_places_fn(
        state: AgentState,
        query: str = "",
        category: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        radius_m: Optional[int] = None,
        center_lat: Optional[float] = None,
        center_lng: Optional[float] = None,
        radius_meters: Optional[int] = None,
        open_now: Optional[bool] = None,
        include_hours: bool = False,
    ) -> Dict[str, Any]:
        eff_lat = center_lat if center_lat is not None else lat
        eff_lng = center_lng if center_lng is not None else lng
        eff_radius = radius_meters or radius_m or (2000 if (center_lat is not None or (lat is not None and not query)) else 5000)

        nearby_fn = getattr(places, "search_nearby", None)
        use_nearby = (
            center_lat is not None
            and center_lng is not None
        ) or (
            lat is not None
            and lng is not None
            and not query
        )
        if use_nearby and eff_lat is not None and eff_lng is not None and callable(nearby_fn):
            resp = await nearby_fn(
                lat=float(eff_lat),
                lng=float(eff_lng),
                radius=int(eff_radius),
                category=category,
                keyword=query or None,
                open_now=bool(open_now) if open_now is not None else None,
            )
        else:
            resp = await places.search_places(
                keyword=query or (category or "point of interest"),
                category=category,
                lat=eff_lat,
                lng=eff_lng,
                radius=int(eff_radius),
                open_now=bool(open_now) if open_now is not None else False,
            )
        items: List[Dict[str, Any]] = []
        for poi in resp.results[:8]:
            raw_compact = poi.to_llm_compact_dict()
            compact = {
                k: v for k, v in raw_compact.items() if v is not None and v != ""
            }
            meta = poi.metadata or {}
            if meta.get("parsed_price_vnd"):
                compact["live_price_vnd"] = str(meta["parsed_price_vnd"])
            if include_hours and meta.get("weekday_hours"):
                compact["weekday_hours"] = meta["weekday_hours"]
            if meta.get("indoor") is not None:
                compact["indoor"] = bool(meta["indoor"])
            items.append(compact)

        # Issues 55, 56, 62: Persist category-balanced real POI results in state.cached_poi_pool
        # so subsequent progressive stops & retries reuse balanced venues without cafe domination.
        if items:
            raw_pool = state.cached_poi_pool
            pool_list: List[Dict[str, Any]] = (
                [dict(p) for p in raw_pool if isinstance(p, dict) and p.get("place_id")]
                if isinstance(raw_pool, list)
                else []
            )
            norm_search_cat = category.strip().upper() if isinstance(category, str) and category.strip() else None
            for item in items:
                pid = str(item.get("place_id") or "").strip()
                if not pid:
                    continue
                cached_entry: Dict[str, Any] = {
                    "place_id": pid,
                    "name": item.get("name"),
                }
                for ck in ("address", "lat", "lng", "rating", "price_level", "live_price_vnd"):
                    if item.get(ck) is not None and item.get(ck) != "":
                        cached_entry[ck] = item[ck]
                inferred_cat = norm_search_cat or (
                    str(item.get("category")).strip().upper()
                    if item.get("category")
                    else None
                )
                if inferred_cat:
                    cached_entry["search_category"] = inferred_cat
                pool_list.append(cached_entry)
            state.cached_poi_pool = balance_poi_pool_by_category(
                pool_list,
                max_total=_CACHED_POI_POOL_MAX_TOTAL,
                max_per_category=_CACHED_POI_POOL_MAX_PER_CATEGORY,
            )

        result_payload: Dict[str, Any] = {
            "provider": resp.provider,
            "total": len(items),
            "results": items,
        }
        if not items:
            result_payload["note"] = (
                "No venues matched this query. Try broadening search terms or call `ask_user`."
            )
        return result_payload

    search_places = FunctionTool(
        func=_search_places_fn,
        name="search_places",
        description=search_places_desc,
        tool_definition=search_places_def,
    )

    @tool(
        name="get_place_details",
        description=(
            "Fetch live details (address, coordinates, rating, opening hours, price) for a `place_id`. "
            "Set `include_reviews=True` to also attach real user review snippets (dishes, service, ambiance)."
        ),
    )
    async def get_place_details(
        place_id: str,
        include_reviews: bool = False,
        reviews_limit: int = 5,
    ) -> Dict[str, Any]:
        resp = await places.get_place_details(place_id=place_id)
        data = resp.place.to_llm_compact_dict()
        meta = resp.place.metadata or {}
        if meta.get("weekday_hours"):
            data["weekday_hours"] = meta["weekday_hours"]
        if meta.get("parsed_price_vnd"):
            data["live_price_vnd"] = str(meta["parsed_price_vnd"])
        out: Dict[str, Any] = {"provider": resp.provider, "place": data}
        if include_reviews:
            try:
                rev_resp = await geo.get_place_reviews(place_id, max_pages=1)
                out["reviews"] = {
                    "count": rev_resp.count,
                    "snippets": rev_resp.to_llm_compact_snippets(
                        max_items=max(1, min(10, int(reviews_limit)))
                    ),
                }
            except Exception as exc:
                logger.warning("get_place_details(include_reviews=True) failed for %s: %s", place_id, exc)
                out["reviews"] = {"count": 0, "snippets": [], "unavailable": True}
        return out

    @tool(
        name="search_hotels",
        description=(
            "Search live hotels, resorts, homestays, and villas via OTA APIs (Google Hotels/Agoda/iVIVU/Airbnb, "
            "with Places fallback). Prefer over `search_places(category='HOTEL')` for lodging; returns canonical "
            "`place_ref_id`, live prices, check-in/out times, amenities, coords, and booking links."
        ),
    )
    async def search_hotels(
        state: AgentState,
        destination: str,
        checkin: Optional[str] = None,
        checkout: Optional[str] = None,
        guests: Optional[int] = None,
        children: int = 0,
        rooms: int = 1,
        max_price_vnd: Optional[float] = None,
        min_rating: Optional[float] = None,
        min_stars: Optional[float] = None,
        available_only: bool = False,
        keyword: Optional[str] = None,
        homestay_only: bool = False,
        property_type: Optional[str] = None,
        center_lat: Optional[float] = None,
        center_lng: Optional[float] = None,
        max_distance_km: Optional[float] = None,
    ) -> Dict[str, Any]:
        eff_guests = max(1, int(guests if guests is not None else (state.group_size or 2)))
        live_fn = getattr(travel, "search_hotels_live", None)
        if callable(live_fn):
            res = await live_fn(
                destination=destination,
                checkin=checkin,
                checkout=checkout,
                guests=eff_guests,
                children=max(0, int(children)),
                rooms=max(1, int(rooms)),
                max_price_vnd=max_price_vnd,
                min_rating=min_rating,
                min_stars=min_stars,
                available_only=bool(available_only),
                keyword=keyword,
                homestay_only=bool(homestay_only),
                property_type=property_type,
                center_lat=center_lat,
                center_lng=center_lng,
                max_distance_km=max_distance_km,
            )
            # Issue 91: Cache live OTA hotel listings in state.cached_hotel_pool
            # so commit_next_stop can accept canonical OTA place_ref_ids directly without flaky Places re-search.
            hotels_list = res.get("hotels") if isinstance(res, dict) else None
            if isinstance(hotels_list, list) and hotels_list:
                existing_pool = state.cached_hotel_pool
                pool_by_ref: Dict[str, Dict[str, Any]] = {}
                if isinstance(existing_pool, list):
                    for item in existing_pool:
                        if isinstance(item, dict) and item.get("place_ref_id"):
                            pool_by_ref[str(item["place_ref_id"])] = dict(item)
                for h in hotels_list:
                    if not isinstance(h, dict):
                        continue
                    prov = str(h.get("provider") or "").strip().lower()
                    hid = str(h.get("hotel_id") or h.get("place_id") or "").strip()
                    ref_id = str(h.get("place_ref_id") or "").strip()
                    if not ref_id and prov and hid:
                        ref_id = hid if prov == "google_places" else f"{prov}:{hid}"
                    if not ref_id or not h.get("name"):
                        continue
                    cached_h: Dict[str, Any] = {
                        "place_ref_id": ref_id,
                        "provider": prov,
                        "hotel_id": hid,
                        "name": str(h["name"]).strip(),
                    }
                    for hk in (
                        "address",
                        "lat",
                        "lng",
                        "price_per_night",
                        "total_price",
                        "check_in_time",
                        "check_out_time",
                        "check_in_out_is_default",
                        "amenities",
                        "rating",
                        "star_rating",
                    ):
                        if h.get(hk) is not None and h.get(hk) != "":
                            cached_h[hk] = h[hk]
                    pool_by_ref[ref_id] = cached_h
                state.cached_hotel_pool = list(pool_by_ref.values())[-20:]
            return res
        resp = await travel.search_hotels(
            query=destination,
            checkin=checkin,
            checkout=checkout,
            guests=eff_guests,
        )
        hotels_out: List[Dict[str, Any]] = []
        for idx, item in enumerate(resp.hotels[:8]):
            hotel_entry: Dict[str, Any] = {
                "place": item.place.to_llm_compact_dict(),
            }
            if item.estimated_nightly_vnd is not None:
                hotel_entry["live_nightly_vnd"] = str(item.estimated_nightly_vnd)
            if item.stars:
                hotel_entry["stars"] = item.stars
            if item.amenities:
                hotel_entry["amenities"] = item.amenities
            if idx < 3 and item.provider_links:
                hotel_entry["provider_links"] = [
                    {
                        "provider": link.provider,
                        "booking_url": link.booking_url,
                        **(
                            {"price_vnd": str(link.estimated_price_vnd)}
                            if link.estimated_price_vnd is not None
                            else {}
                        ),
                        "is_live_price": link.is_live_price,
                    }
                    for link in item.provider_links[:2]
                ]
            hotels_out.append(hotel_entry)
        return {"total": len(hotels_out), "hotels": hotels_out}

    @tool(
        name="inspect_hotel",
        description=(
            "Inspect one hotel/homestay for live room types, availability, nightly/total prices, "
            "check-in/out times, amenities, contact info, and guest reviews. Pass `agoda_hotel_id` "
            "or `hotel_name` + `destination`."
        ),
    )
    async def inspect_hotel(
        state: AgentState,
        agoda_hotel_id: Optional[str] = None,
        hotel_name: Optional[str] = None,
        destination: str = "",
        check_in: Optional[str] = None,
        check_out: Optional[str] = None,
        adults: Optional[int] = None,
        children: int = 0,
        rooms: int = 1,
    ) -> Dict[str, Any]:
        inspect_fn = getattr(travel, "inspect_hotel", None)
        if not callable(inspect_fn):
            return {
                "found": False,
                "source": "unavailable",
                "note": "Hotel detail inspection is unavailable in this runtime.",
            }
        eff_adults = max(1, int(adults if adults is not None else (state.group_size or 2)))
        return await inspect_fn(
            agoda_hotel_id=agoda_hotel_id,
            hotel_name=hotel_name,
            destination=destination,
            check_in=check_in,
            check_out=check_out,
            adults=eff_adults,
            children=max(0, int(children)),
            rooms=max(1, int(rooms)),
        )

    @tool(
        name="get_weather",
        description="Fetch real current weather, daily forecast, and rain alert for (lat, lng).",
    )
    async def get_weather(lat: float, lng: float, days: int = 3) -> Dict[str, Any]:
        resp = await weather.get_weather(lat=lat, lng=lng, days=max(1, min(7, days)))
        return resp.model_dump(mode="json")

    @tool(
        name="get_exchange_rate",
        description="Fetch live currency exchange rate and optionally convert an amount.",
    )
    async def get_exchange_rate(
        base: str = "VND",
        target: Optional[str] = "USD",
        amount: Optional[float] = None,
    ) -> Dict[str, Any]:
        resp = await currency.get_exchange_rates(base=base, target=target, amount=amount)
        return resp.model_dump(mode="json")

    return [
        search_places,
        get_place_details,
        search_hotels,
        inspect_hotel,
        build_search_flights_tool(flight_service=flights),
        get_weather,
        get_exchange_rate,
        build_get_travel_route_tool(geo_service=geo),
    ]

