"""Phase 1 (MACRO_PLANNING) tools and toolkit builder."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
import logging
from typing import Any, Callable, Dict, List, Literal, Optional

from app.ai_agents.context_loader import clean_optional_text
from app.ai_agents.grounding.map_verifier import haversine_km
from app.ai_agents.persistence import AgentPlanPersistenceService
from app.ai_agents.schemas import (
    MacroDraftOutput,
    build_budget_breakdown,
    classify_budget_tier,
)
from app.ai_agents.shared_helpers import to_decimal as _to_decimal
from app.ai_agents.state import AgentMessageDTO, AgentState, TransitInfoDTO
from app.ai_agents.state_machine import build_ask_user_tool
from app.ai_agents.toolkits.common import (
    _lookup_city_coords,
    _queue_room_ui_broadcast,
    build_get_room_context_tool,
)
from app.ai_agents.toolkits.travel import build_search_flights_tool
from app.ai_agents.tools import (
    BaseTool,
    FunctionTool,
    build_model_schema_tool_definition,
    format_tool_definition,
    tool,
)
from app.models.enums import EventScope
from app.services.flight_service import FlightService, resolve_airport_iata
from app.services.routing_and_reviews_service import GeoMasterService

logger = logging.getLogger(__name__)

_VALID_TRANSIT_MODES = ("FLIGHT", "TRAIN", "INTERCITY_BUS", "NONE")

def build_update_trip_facts_tool() -> FunctionTool:
    """Persist confirmed partial trip facts onto AgentState with strict schema enums (Issues 16, 43, 44)."""
    description = (
        "Save user-confirmed trip facts onto AgentState and sync live to the room Prep UI. "
        "Call before `ask_user` whenever facts are stated; never guess unstated fields."
    )
    tool_def = format_tool_definition(
        name="update_trip_facts",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "destination": {"type": "string", "description": "Destination city/region."},
                "origin_city": {"type": "string", "description": "Departure city."},
                "start_date": {"type": "string", "description": "Start date (YYYY-MM-DD)."},
                "end_date": {"type": "string", "description": "End date (YYYY-MM-DD)."},
                "duration_days": {"type": "integer", "description": "Trip duration in days (1..30)."},
                "total_budget_vnd": {"type": "number", "description": "Total group budget in VND."},
                "budget_per_person_vnd": {"type": "number", "description": "Per-person budget in VND (sets budget_mode='per_person')."},
                "budget_mode": {"type": "string", "enum": ["per_person", "total"], "description": "Budget display mode."},
                "available_window": {"type": "string", "description": "Human-readable date/time window (e.g. 'T6–CN', '28/12–29/12')."},
                "theme": {"type": "string", "description": "Travel style/theme."},
                "scope": {"type": "string", "enum": ["VACATION", "DAY_HANGOUT"], "description": "Trip scope."},
                "transit_mode": {
                    "type": "string",
                    "enum": ["FLIGHT", "TRAIN", "INTERCITY_BUS", "NONE"],
                    "description": "Intercity transit mode ('NONE' for self-drive/own motorbike; put details in transit_note).",
                },
                "transit_note": {"type": "string", "description": "User transit detail (e.g. 'xe máy tự có')."},
                "is_transit_prebooked": {"type": "boolean", "description": "Intercity tickets already booked."},
                "group_size": {"type": "integer", "description": "Travelers count (1..100)."},
                "outbound_time_window": {"type": "string", "description": "Preferred outbound departure window (e.g. '07:30', 'sáng 08:00-10:00')."},
                "return_time_window": {"type": "string", "description": "Preferred final-day return window (e.g. 'chiều 16:00-18:00')."},
                "flight_trip_type": {"type": "string", "enum": ["ROUND_TRIP", "ONE_WAY"], "description": "Flight trip type."},
                "preferred_airline": {"type": "string", "description": "Preferred airline."},
                "rooms_count": {"type": "integer", "description": "Requested hotel rooms (1..30)."},
                "hotel_preference": {"type": "string", "description": "Lodging preference (stars, area, style, nightly budget)."},
                "is_hotel_prebooked": {"type": "boolean", "description": "Accommodation already booked."},
            },
        },
    )

    def update_trip_facts(
        state: AgentState,
        destination: Optional[str] = None,
        origin_city: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        duration_days: Optional[int] = None,
        total_budget_vnd: Optional[float] = None,
        budget_per_person_vnd: Optional[float] = None,
        budget_mode: Optional[Literal["per_person", "total"]] = None,
        available_window: Optional[str] = None,
        theme: Optional[str] = None,
        scope: Optional[Literal["VACATION", "DAY_HANGOUT"]] = None,
        transit_mode: Optional[Literal["FLIGHT", "TRAIN", "INTERCITY_BUS", "NONE"]] = None,
        transit_note: Optional[str] = None,
        is_transit_prebooked: Optional[bool] = None,
        group_size: Optional[int] = None,
        outbound_time_window: Optional[str] = None,
        return_time_window: Optional[str] = None,
        flight_trip_type: Optional[Literal["ROUND_TRIP", "ONE_WAY"]] = None,
        preferred_airline: Optional[str] = None,
        rooms_count: Optional[int] = None,
        hotel_preference: Optional[str] = None,
        is_hotel_prebooked: Optional[bool] = None,
    ) -> Dict[str, Any]:
        updated: Dict[str, Any] = {}
        next_desires = dict(state.user_desires or {})

        clean_dest = clean_optional_text(destination)
        if clean_dest:
            state.destination = clean_dest[:255]
            updated["destination"] = state.destination

        clean_origin = clean_optional_text(origin_city)
        if clean_origin:
            state.origin_city = clean_origin[:255]
            updated["origin_city"] = state.origin_city

        if start_date:
            parsed_start = date.fromisoformat(str(start_date).strip()[:10])
            state.start_date = parsed_start
            updated["start_date"] = parsed_start.isoformat()
        if end_date:
            parsed_end = date.fromisoformat(str(end_date).strip()[:10])
            if state.start_date and parsed_end < state.start_date:
                raise ValueError("end_date must be on or after start_date.")
            state.end_date = parsed_end
            updated["end_date"] = parsed_end.isoformat()

        if duration_days is not None:
            if duration_days < 1 or duration_days > 30:
                raise ValueError("duration_days must be between 1 and 30.")
            next_desires["duration_days"] = int(duration_days)
            updated["duration_days"] = int(duration_days)

        if group_size is not None:
            if group_size < 1 or group_size > 100:
                raise ValueError("group_size must be between 1 and 100.")
            state.group_size = int(group_size)
            updated["group_size"] = state.group_size

        if budget_mode is not None:
            mode_clean = str(budget_mode).strip().lower()
            if mode_clean not in ("per_person", "total"):
                raise ValueError("budget_mode must be 'per_person' or 'total'.")
            next_desires["budget_mode"] = mode_clean
            updated["budget_mode"] = mode_clean

        if budget_per_person_vnd is not None:
            per_dec = _to_decimal(budget_per_person_vnd)
            if per_dec is None or per_dec <= Decimal("0"):
                raise ValueError("budget_per_person_vnd must be a positive number.")
            next_desires["budget_per_person_vnd"] = str(per_dec)
            next_desires["budget_mode"] = "per_person"
            updated["budget_per_person_vnd"] = str(per_dec)
            updated["budget_mode"] = "per_person"
            if total_budget_vnd is None:
                pax = state.group_size if state.group_size and state.group_size >= 1 else 1
                state.total_budget = (per_dec * Decimal(pax)).quantize(Decimal("1"))
                updated["total_budget_vnd"] = str(state.total_budget)

        if total_budget_vnd is not None:
            dec = _to_decimal(total_budget_vnd)
            if dec is None or dec <= Decimal("0"):
                raise ValueError("total_budget_vnd must be a positive number.")
            state.total_budget = dec
            updated["total_budget_vnd"] = str(dec)
            if budget_per_person_vnd is None:
                if budget_mode == "per_person" and state.group_size and state.group_size >= 1:
                    next_desires["budget_per_person_vnd"] = str(
                        (dec / Decimal(state.group_size)).quantize(Decimal("1"))
                    )
                else:
                    next_desires.pop("budget_per_person_vnd", None)
                    next_desires["budget_mode"] = budget_mode or "total"

        clean_window = clean_optional_text(available_window)
        if clean_window:
            next_desires["available_window"] = clean_window[:255]
            updated["available_window"] = clean_window[:255]

        clean_theme = clean_optional_text(theme)
        if clean_theme:
            next_desires["theme"] = clean_theme[:255]
            updated["theme"] = clean_theme[:255]

        clean_outbound_win = clean_optional_text(outbound_time_window)
        if clean_outbound_win:
            next_desires["outbound_time_window"] = clean_outbound_win[:120]
            updated["outbound_time_window"] = clean_outbound_win[:120]

        clean_return_win = clean_optional_text(return_time_window)
        if clean_return_win:
            next_desires["return_time_window"] = clean_return_win[:120]
            updated["return_time_window"] = clean_return_win[:120]

        if flight_trip_type is not None:
            ftt_upper = str(flight_trip_type).strip().upper()
            if ftt_upper not in ("ROUND_TRIP", "ONE_WAY"):
                raise ValueError("flight_trip_type must be 'ROUND_TRIP' or 'ONE_WAY'.")
            next_desires["flight_trip_type"] = ftt_upper
            updated["flight_trip_type"] = ftt_upper

        clean_airline = clean_optional_text(preferred_airline)
        if clean_airline:
            next_desires["preferred_airline"] = clean_airline[:120]
            updated["preferred_airline"] = clean_airline[:120]

        if rooms_count is not None:
            if rooms_count < 1 or rooms_count > 30:
                raise ValueError("rooms_count must be between 1 and 30.")
            next_desires["rooms_count"] = int(rooms_count)
            updated["rooms_count"] = int(rooms_count)

        clean_hotel_pref = clean_optional_text(hotel_preference)
        if clean_hotel_pref:
            next_desires["hotel_preference"] = clean_hotel_pref[:255]
            updated["hotel_preference"] = clean_hotel_pref[:255]

        if is_hotel_prebooked is not None:
            next_desires["is_hotel_prebooked"] = bool(is_hotel_prebooked)
            updated["is_hotel_prebooked"] = bool(is_hotel_prebooked)

        if scope is not None:
            scope_upper = str(scope).strip().upper()
            if scope_upper not in EventScope._value2member_map_:
                raise ValueError("scope must be 'VACATION' or 'DAY_HANGOUT'.")
            state.scope = EventScope(scope_upper)
            updated["scope"] = state.scope.value

        clean_transit_note = clean_optional_text(transit_note)
        if transit_mode is not None:
            mode_upper = str(transit_mode).strip().upper()
            if mode_upper not in _VALID_TRANSIT_MODES:
                raise ValueError(
                    f"Invalid transit_mode '{transit_mode}'. Allowed values: "
                    f"{', '.join(_VALID_TRANSIT_MODES)}. Use 'NONE' for self-drive, own motorbike, "
                    "own car, or no intercity ticket, and put extra detail in 'transit_note'."
                )
            existing = state.transit_info
            effective_prebooked = (
                bool(is_transit_prebooked)
                if is_transit_prebooked is not None
                else (existing.is_prebooked if existing else bool(next_desires.get("is_transit_prebooked", False)))
            )
            effective_hint = clean_transit_note or (existing.carrier_hint if existing else next_desires.get("transit_note"))
            state.transit_info = TransitInfoDTO(
                transit_mode=mode_upper,  # type: ignore[arg-type]
                is_prebooked=effective_prebooked,
                carrier_hint=effective_hint,
                origin_city=state.origin_city or (existing.origin_city if existing else None),
                destination_city=state.destination
                or (existing.destination_city if existing else None),
                roundtrip_cost_per_person=(
                    existing.roundtrip_cost_per_person if existing else Decimal("0")
                ),
                total_transit_cost=(
                    existing.total_transit_cost if existing else Decimal("0")
                ),
            )
            next_desires["transit_mode"] = mode_upper
            next_desires["is_transit_prebooked"] = effective_prebooked
            if effective_hint:
                next_desires["transit_note"] = effective_hint
                updated["transit_note"] = effective_hint
            updated["transit_mode"] = mode_upper
            updated["is_transit_prebooked"] = effective_prebooked
        elif is_transit_prebooked is not None or clean_transit_note:
            # Never fabricate transit_mode="FLIGHT" when transit_mode was omitted (Issue 43).
            existing = state.transit_info
            if existing is not None:
                upd_fields: Dict[str, Any] = {}
                if is_transit_prebooked is not None:
                    upd_fields["is_prebooked"] = bool(is_transit_prebooked)
                    next_desires["is_transit_prebooked"] = bool(is_transit_prebooked)
                    updated["is_transit_prebooked"] = bool(is_transit_prebooked)
                if clean_transit_note:
                    upd_fields["carrier_hint"] = clean_transit_note
                    next_desires["transit_note"] = clean_transit_note
                    updated["transit_note"] = clean_transit_note
                state.transit_info = existing.model_copy(update=upd_fields)
            else:
                if is_transit_prebooked is not None:
                    next_desires["is_transit_prebooked"] = bool(is_transit_prebooked)
                    updated["is_transit_prebooked"] = bool(is_transit_prebooked)
                if clean_transit_note:
                    next_desires["transit_note"] = clean_transit_note
                    updated["transit_note"] = clean_transit_note

        if updated:
            state.set_turn_value("confirmed_facts_updated", True)
            state.set_turn_value("last_updated_facts", updated)
        state.user_desires = next_desires

        # Refresh remaining missing fields after applying updates
        state.missing_fields = state.get_missing_macro_fields()
        return {
            "status": "updated",
            "updated_fields": updated,
            "remaining_missing_fields": state.missing_fields,
        }

    return FunctionTool(
        func=update_trip_facts,
        name="update_trip_facts",
        description=description,
        tool_definition=tool_def,
    )


def _evaluate_travel_feasibility(
    *,
    origin_city: str,
    destination: str,
    duration_days: int,
    total_budget_vnd: Optional[float] = None,
    group_size: int = 2,
    is_transit_prebooked: bool = False,
    live_road_km: Optional[float] = None,
    live_duration_hours: Optional[float] = None,
    live_duration_minutes: Optional[int] = None,
    live_route_mode: Optional[str] = None,
    live_origin_coords: Optional[tuple[float, float]] = None,
    live_dest_coords: Optional[tuple[float, float]] = None,
    route_source: str = "haversine_fallback",
) -> Dict[str, Any]:
    """Core deterministic travel feasibility evaluator supporting live road routes or Haversine fallback."""
    origin_coords = _lookup_city_coords(origin_city) or live_origin_coords
    dest_coords = _lookup_city_coords(destination) or live_dest_coords

    has_live_route = (
        live_road_km is not None
        and live_road_km > 0
        and live_duration_hours is not None
        and live_duration_hours > 0
    )

    if not has_live_route and (origin_coords is None or dest_coords is None):
        return {
            "known_route": False,
            "route_source": "unavailable",
            "note": (
                "Exact coordinates or live road route for one of the cities could not be resolved; "
                "apply realistic travel-time judgment without guessing exact km numbers."
            ),
        }

    if origin_coords is not None and dest_coords is not None:
        straight_km = haversine_km(
            origin_coords[0], origin_coords[1], dest_coords[0], dest_coords[1]
        )
    else:
        straight_km = float(live_road_km) / 1.25  # type: ignore[arg-type]

    if has_live_route:
        road_km = round(float(live_road_km), 1)  # type: ignore[arg-type]
    else:
        road_km = round(straight_km * 1.25, 0)

    trip_hours = max(1, duration_days) * 24.0

    # Approximate realistic one-way door-to-door hours, anchored to live road duration when available.
    flight_one_way_h = round(2.5 + (straight_km / 750.0), 1)
    train_one_way_h = round(road_km / 52.0, 1)
    if has_live_route and live_route_mode == "two_wheeler":
        motorbike_one_way_h = round(float(live_duration_hours), 1)  # type: ignore[arg-type]
        bus_one_way_h = round(max(float(live_duration_hours) * 0.95, road_km / 48.0), 1)  # type: ignore[arg-type]
    elif has_live_route and live_route_mode == "driving":
        bus_one_way_h = round(max(float(live_duration_hours) * 1.1, road_km / 55.0), 1)  # type: ignore[arg-type]
        motorbike_one_way_h = round(max(float(live_duration_hours) * 1.2, road_km / 42.0), 1)  # type: ignore[arg-type]
    else:
        bus_one_way_h = round(road_km / 48.0, 1)
        motorbike_one_way_h = round(road_km / 42.0, 1)

    mode_analysis: Dict[str, Dict[str, Any]] = {}
    feasible_modes: List[str] = []
    warnings: List[str] = []
    tradeoffs: List[str] = []

    if straight_km < 60:
        feasible_modes = ["NONE", "INTERCITY_BUS"]
        local_hours = (
            round(float(live_duration_hours), 1)  # type: ignore[arg-type]
            if has_live_route
            else round(road_km / 40.0, 1)
        )
        local_info: Dict[str, Any] = {
            "feasible": True,
            "estimated_one_way_hours": local_hours,
        }
        if has_live_route and live_duration_minutes is not None:
            local_info["estimated_one_way_minutes"] = int(live_duration_minutes)
        mode_analysis["local"] = local_info
    else:
        for mode_name, one_way_h in [
            ("FLIGHT", flight_one_way_h),
            ("TRAIN", train_one_way_h),
            ("INTERCITY_BUS", bus_one_way_h),
            ("MOTORBIKE_INTERCITY", motorbike_one_way_h),
        ]:
            if mode_name == "FLIGHT" and straight_km < 220:
                mode_analysis[mode_name] = {
                    "feasible": False,
                    "reason": "Quãng đường ngắn, không cần bay nội địa.",
                }
                continue
            if mode_name == "MOTORBIKE_INTERCITY" and road_km > 250:
                mode_analysis[mode_name] = {
                    "feasible": False,
                    "one_way_hours": one_way_h,
                    "reason": (
                        f"Quãng đường ~{int(round(road_km))} km (~{one_way_h} giờ/chiều) quá dài và mệt "
                        "để tự chạy xe máy liên tỉnh; chỉ nên thuê xe máy di chuyển nội địa tại điểm đến."
                    ),
                }
                continue
            round_trip_h = round(one_way_h * 2.0, 1)
            share = round_trip_h / trip_hours
            is_feasible = share <= 0.45 and not (duration_days <= 2 and one_way_h >= 10.0)
            mode_entry: Dict[str, Any] = {
                "feasible": is_feasible,
                "one_way_hours": one_way_h,
                "round_trip_hours": round_trip_h,
                "share_of_trip_hours": round(share, 2),
            }
            if (
                has_live_route
                and live_duration_minutes is not None
                and mode_name == "MOTORBIKE_INTERCITY"
                and live_route_mode == "two_wheeler"
            ):
                mode_entry["one_way_minutes"] = int(live_duration_minutes)
            mode_analysis[mode_name] = mode_entry
            if is_feasible:
                feasible_modes.append(mode_name)
            elif mode_name in {"TRAIN", "INTERCITY_BUS"}:
                warnings.append(
                    f"{mode_name}: mất khoảng {one_way_h} giờ/chiều ({round_trip_h} giờ khứ hồi) "
                    f"cho chuyến {duration_days} ngày — chiếm phần lớn thời gian ở điểm đến."
                )

    # Budget realism check when FLIGHT is the only time-feasible mode and not prebooked
    budget_dec = _to_decimal(total_budget_vnd)
    if (
        budget_dec is not None
        and not is_transit_prebooked
        and feasible_modes == ["FLIGHT"]
        and straight_km >= 350
    ):
        # Conservative realistic domestic Vietnam round-trip flight floor per person (~2.2M VND)
        est_flight_floor_group = Decimal("2200000") * Decimal(max(1, group_size))
        if est_flight_floor_group > budget_dec * Decimal("0.55"):
            warnings.append(
                f"Nếu chưa đặt vé máy bay, riêng vé khứ hồi cho {group_size} người thường tối thiểu "
                f"~{int(est_flight_floor_group):,} VNĐ, chiếm hơn nửa tổng ngân sách "
                f"({int(budget_dec):,} VNĐ) và gần như không đủ chi phí khách sạn + ăn uống."
            )
            tradeoffs.extend(
                [
                    "Xác nhận xem nhóm đã đặt vé máy bay trước chưa (ngân sách trên chỉ tính chi phí tại điểm đến).",
                    f"Tăng tổng ngân sách dự kiến nếu bao gồm vé máy bay khứ hồi cho {group_size} người.",
                    "Kéo dài chuyến đi (ví dụ 3-4 ngày) nếu muốn đi tàu/xe khách tiết kiệm.",
                    f"Chọn điểm đến gần {origin_city} hơn (cách 2-4 giờ di chuyển) cho lịch trình {duration_days} ngày.",
                ]
            )

    result: Dict[str, Any] = {
        "known_route": True,
        "route_source": route_source if has_live_route else "haversine_fallback",
        "origin_city": origin_city,
        "destination": destination,
        "estimated_road_distance_km": round(road_km, 1) if has_live_route else int(road_km),
        "duration_days": duration_days,
        "feasible_intercity_modes": feasible_modes,
        "mode_analysis": mode_analysis,
        "warnings": warnings,
        "tradeoff_suggestions": tradeoffs,
        "local_transport_note": (
            "Phân biệt rõ di chuyển liên tỉnh (từ điểm xuất phát tới điểm đến) và "
            "di chuyển nội địa (thuê xe máy / taxi / đi bộ trong điểm đến)."
        ),
    }
    if has_live_route and live_duration_minutes is not None:
        result["estimated_one_way_minutes"] = int(live_duration_minutes)
        result["route_mode_queried"] = live_route_mode
    return result


class _TravelFeasibilityTool(FunctionTool):
    """FunctionTool keeping sync `.func(...)` compatibility while using live GeoMasterService in async `execute()`."""

    def __init__(
        self,
        func: Callable[..., Any],
        *,
        geo_service: Optional[GeoMasterService] = None,
        flight_service: Optional[FlightService] = None,
        name: str = "check_travel_feasibility",
        description: str = "",
    ):
        super().__init__(func=func, name=name, description=description)
        self._geo_service = geo_service
        self._flight_service = flight_service

    async def execute(self, state: AgentState, **kwargs: Any) -> Any:
        origin_city = str(kwargs.get("origin_city") or "").strip()
        destination = str(kwargs.get("destination") or "").strip()
        duration_days = int(kwargs.get("duration_days") or 1)
        total_budget_vnd = kwargs.get("total_budget_vnd")
        group_size = int(kwargs.get("group_size") or 2)
        is_transit_prebooked = bool(kwargs.get("is_transit_prebooked") or False)

        origin_coords = _lookup_city_coords(origin_city)
        dest_coords = _lookup_city_coords(destination)
        straight_km = (
            haversine_km(origin_coords[0], origin_coords[1], dest_coords[0], dest_coords[1])
            if origin_coords is not None and dest_coords is not None
            else None
        )

        # Match Stage 3 intercity mode so Phase 1 Macro and Stage 3 Mốc #1 report consistent road km/duration (Issue 79).
        desires = state.user_desires or {}
        prep = desires.get("prep_state") if isinstance(desires.get("prep_state"), dict) else {}
        t_mode = (
            state.transit_info.transit_mode
            if state.transit_info is not None
            else str(desires.get("transit_mode") or prep.get("transitMode") or "").strip().upper()
        )
        note_text = " ".join(
            str(x)
            for x in (
                state.transit_info.carrier_hint if state.transit_info is not None else "",
                desires.get("transit_note") or "",
                prep.get("transitNote") or "",
            )
            if x
        ).lower()

        if straight_km is not None and straight_km > 250:
            route_mode = "driving"
        elif t_mode == "INTERCITY_BUS" or any(
            k in note_text for k in ("limousine", "xe khách", "xe khach", "ô tô", "o to", "car", "bus")
        ):
            route_mode = "driving"
        else:
            route_mode = "two_wheeler"

        live_road_km: Optional[float] = None
        live_duration_hours: Optional[float] = None
        live_duration_minutes: Optional[int] = None
        live_origin_coords: Optional[tuple[float, float]] = None
        live_dest_coords: Optional[tuple[float, float]] = None

        if origin_city and destination:
            geo = self._geo_service or GeoMasterService()
            origin_arg = (
                f"{origin_coords[0]},{origin_coords[1]}"
                if origin_coords is not None
                else origin_city
            )
            dest_arg = (
                f"{dest_coords[0]},{dest_coords[1]}"
                if dest_coords is not None
                else destination
            )
            near_lat = origin_coords[0] if origin_coords is not None else 21.0285
            near_lng = origin_coords[1] if origin_coords is not None else 105.8542
            try:
                resp = await asyncio.wait_for(
                    geo.compute_route(
                        origin_arg,
                        dest_arg,
                        mode=route_mode,
                        near_lat=float(near_lat),
                        near_lng=float(near_lng),
                    ),
                    timeout=3.5,
                )
                if (
                    resp is not None
                    and resp.distance_km is not None
                    and resp.duration_minutes is not None
                    and float(resp.distance_km) > 0
                    and float(resp.duration_minutes) > 0
                ):
                    live_road_km = float(resp.distance_km)
                    live_duration_minutes = max(1, round(float(resp.duration_minutes)))
                    live_duration_hours = float(resp.duration_minutes) / 60.0
                    if resp.origin_coords is not None:
                        live_origin_coords = (
                            float(resp.origin_coords[0]),
                            float(resp.origin_coords[1]),
                        )
                    if resp.destination_coords is not None:
                        live_dest_coords = (
                            float(resp.destination_coords[0]),
                            float(resp.destination_coords[1]),
                        )
            except Exception as exc:
                logger.info(
                    "check_travel_feasibility live route fallback (%s -> %s, mode=%s): %s",
                    origin_city,
                    destination,
                    route_mode,
                    exc,
                )

        res = _evaluate_travel_feasibility(
            origin_city=origin_city,
            destination=destination,
            duration_days=duration_days,
            total_budget_vnd=total_budget_vnd,
            group_size=group_size,
            is_transit_prebooked=is_transit_prebooked,
            live_road_km=live_road_km,
            live_duration_hours=live_duration_hours,
            live_duration_minutes=live_duration_minutes,
            live_route_mode=route_mode if live_road_km is not None else None,
            live_origin_coords=live_origin_coords,
            live_dest_coords=live_dest_coords,
            route_source="live_route" if live_road_km is not None else "haversine_fallback",
        )

        # Issue 84: Fail-open live flight fare/duration snapshot when FLIGHT is feasible and dates + IATA resolve.
        if (
            "FLIGHT" in (res.get("feasible_intercity_modes") or [])
            and state.start_date is not None
            and origin_city
            and destination
        ):
            orig_iata = resolve_airport_iata(origin_city)
            dest_iata = resolve_airport_iata(destination)
            if orig_iata and dest_iata and orig_iata != dest_iata:
                f_svc = self._flight_service or FlightService()
                ret_iso = (
                    state.end_date.isoformat()
                    if state.end_date is not None and state.end_date > state.start_date
                    else None
                )
                eff_pax = max(1, int(group_size or state.group_size or 1))
                try:
                    flight_snap = await asyncio.wait_for(
                        f_svc.search_flights(
                            orig_iata,
                            dest_iata,
                            state.start_date.isoformat(),
                            return_date=ret_iso,
                            currency="VND",
                            adults=eff_pax,
                            limit=3,
                            timeout=3.5,
                        ),
                        timeout=4.0,
                    )
                    if flight_snap.get("available") and flight_snap.get("flights"):
                        top_flight = flight_snap["flights"][0]
                        res["live_flight_snapshot"] = {
                            "origin_iata": orig_iata,
                            "destination_iata": dest_iata,
                            "departure_date": state.start_date.isoformat(),
                            "return_date": ret_iso,
                            "adults": eff_pax,
                            "lowest_price_per_person": flight_snap.get("lowest_price_per_person")
                            or flight_snap.get("lowest_price"),
                            "lowest_total_price": flight_snap.get("lowest_price"),
                            "currency": flight_snap.get("currency", "VND"),
                            "sample_flight": {
                                "airlines": top_flight.get("airlines"),
                                "flight_numbers": top_flight.get("flight_numbers"),
                                "departure_time": top_flight.get("departure_time"),
                                "arrival_time": top_flight.get("arrival_time"),
                                "duration_minutes": top_flight.get("duration_minutes"),
                                "duration_text": top_flight.get("duration_text"),
                                "price": top_flight.get("price"),
                                "price_per_person": top_flight.get("price_per_person"),
                            },
                            "source": "plane_ticket",
                        }
                        if flight_snap.get("group_batching"):
                            res["live_flight_snapshot"]["group_batching"] = flight_snap["group_batching"]
                except Exception as exc:
                    logger.info(
                        "check_travel_feasibility live flight snapshot skipped (%s -> %s): %s",
                        orig_iata,
                        dest_iata,
                        exc,
                    )
        return res


def build_check_travel_feasibility_tool(
    geo_service: Optional[GeoMasterService] = None,
    flight_service: Optional[FlightService] = None,
) -> FunctionTool:
    """Evaluate joint feasibility across origin->destination distance, duration_days, and budget (Issues 25, 79, 84)."""

    def check_travel_feasibility(
        origin_city: str,
        destination: str,
        duration_days: int,
        total_budget_vnd: Optional[float] = None,
        group_size: int = 2,
        is_transit_prebooked: bool = False,
    ) -> Dict[str, Any]:
        return _evaluate_travel_feasibility(
            origin_city=origin_city,
            destination=destination,
            duration_days=duration_days,
            total_budget_vnd=total_budget_vnd,
            group_size=group_size,
            is_transit_prebooked=is_transit_prebooked,
        )

    return _TravelFeasibilityTool(
        func=check_travel_feasibility,
        geo_service=geo_service,
        flight_service=flight_service,
        name="check_travel_feasibility",
        description=(
            "Evaluate cross-field travel feasibility across origin_city, destination, "
            "duration_days, total_budget_vnd, group_size, and is_transit_prebooked using live "
            "road routing and live flight fare snapshots when available (with automatic Haversine fallback). "
            "Flags impractical intercity modes whose round-trip transit consumes most of the trip "
            "and warns when unbooked flights cannot realistically fit the stated budget."
        ),
    )



def build_calculate_budget_matrix_tool() -> FunctionTool:
    """Deterministic budget allocator called ONLY with explicit user-supplied values."""

    @tool(
        name="calculate_budget_matrix",
        description=(
            "Compute TripMate's exact two-tier VND budget breakdown and BudgetTier from "
            "user-provided total_budget_vnd, scope ('VACATION' or 'DAY_HANGOUT'), "
            "transit_mode ('FLIGHT', 'TRAIN', 'INTERCITY_BUS', or 'NONE'), "
            "is_transit_prebooked, group_size, and duration_days. Never pass guessed values."
        ),
    )
    def calculate_budget_matrix(
        total_budget_vnd: float,
        scope: str,
        transit_mode: str,
        is_transit_prebooked: bool,
        group_size: int,
        duration_days: int,
    ) -> Dict[str, Any]:
        total = _to_decimal(total_budget_vnd)
        if total is None or total <= Decimal("0"):
            raise ValueError("total_budget_vnd must be a positive number supplied by the user.")
        scope_upper = scope.strip().upper()
        if scope_upper not in EventScope._value2member_map_:
            raise ValueError(f"Invalid scope '{scope}'. Use 'VACATION' or 'DAY_HANGOUT'.")
        parsed_scope = EventScope(scope_upper)

        mode_upper = transit_mode.strip().upper()
        if mode_upper not in ("FLIGHT", "TRAIN", "INTERCITY_BUS", "NONE"):
            raise ValueError(
                f"Invalid transit_mode '{transit_mode}'. "
                "Use 'FLIGHT', 'TRAIN', 'INTERCITY_BUS', or 'NONE'."
            )
        typed_mode: Literal["FLIGHT", "TRAIN", "INTERCITY_BUS", "NONE"] = mode_upper  # type: ignore[assignment]
        if group_size < 1 or duration_days < 1:
            raise ValueError("group_size and duration_days must be >= 1.")

        breakdown = build_budget_breakdown(
            total_budget=total,
            scope=parsed_scope,
            transit_mode=typed_mode,
            is_transit_prebooked=is_transit_prebooked,
        )
        daily_per_person = (
            breakdown.land_budget / Decimal(group_size) / Decimal(duration_days)
        )
        tier = classify_budget_tier(daily_per_person)
        return {
            "scope": parsed_scope.value,
            "budget_tier": tier.value,
            "daily_land_per_person_vnd": str(daily_per_person.quantize(Decimal("1"))),
            "budget_breakdown": breakdown.model_dump(mode="json"),
        }

    return calculate_budget_matrix


def build_commit_macro_plan_tool() -> FunctionTool:
    """Validate and commit Phase 1 MacroDraftOutput onto AgentState (zero external APIs)."""
    description = (
        "Validate and commit the Phase 1 MacroDraftOutput (daily themes + two-tier budget "
        "breakdown) onto AgentState. Fails if schema invariants or user-provided budget/scope "
        "constraints are violated."
    )
    tool_def = build_model_schema_tool_definition(
        name="commit_macro_plan",
        description=description,
        model_cls=MacroDraftOutput,
    )

    def _commit_macro_plan(state: AgentState, output: Dict[str, Any]) -> Dict[str, Any]:
        if state.macro_locked:
            raise ValueError("Macro plan is already locked by the Host; cannot overwrite.")
        draft = MacroDraftOutput.model_validate(output)
        if not state.destination:
            raise ValueError(
                "Cannot commit macro plan because destination is unknown. Call `ask_user` first."
            )
        if draft.budget_breakdown.total_budget <= Decimal("0"):
            raise ValueError(
                "total_budget must be a positive user-provided budget. Call `ask_user` if unknown."
            )

        state.scope = draft.scope
        state.budget_tier = draft.budget_tier
        state.total_budget = draft.budget_breakdown.total_budget
        state.transit_info = draft.transit_info
        state.budget_breakdown = draft.budget_breakdown
        state.daily_themes = draft.daily_themes
        state.running_cost = state.recalculate_running_cost()
        if draft.title and draft.title.strip():
            state.set_turn_value("macro_plan_title", draft.title.strip()[:200])
        state.pending_questions = []
        state.missing_fields = []
        state.suggested_options = []
        state.messages.append(AgentMessageDTO(role="assistant", content=draft.summary))
        return {
            "status": "committed",
            "duration_days": draft.duration_days,
            "scope": draft.scope.value,
            "budget_tier": draft.budget_tier.value,
            "total_budget": str(draft.budget_breakdown.total_budget),
            "summary": draft.summary,
        }

    return FunctionTool(
        func=_commit_macro_plan,
        name="commit_macro_plan",
        description=description,
        tool_definition=tool_def,
    )



def build_upsert_macro_proposal_tool(
    session_factory: Optional[Callable[[], Any]] = None,
) -> FunctionTool:
    """Guarded tool to append/update a votable macro direction in Phần 1 · Hướng đi tổng thể (Issue 45)."""
    description = (
        "Append a new votable macro direction option (e.g. Option B, C) or update an existing "
        "option in 'Phần 1 · Hướng đi tổng thể' BEFORE Host macro lock (`macro_locked == False`). "
        "Preserves existing options so the group can compare and vote. Omit `proposal_key` to "
        "append a new direction alongside Option A. Never locks the plan."
    )
    tool_def = format_tool_definition(
        name="upsert_macro_proposal",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Concise direction title (e.g. 'Đà Nẵng · Nghỉ dưỡng biển nhẹ nhàng').",
                },
                "vibe": {
                    "type": "string",
                    "description": "Short summary of pacing, style, and why it fits the group.",
                },
                "tag": {
                    "type": "string",
                    "description": "Optional short tag badge (e.g. 'Thư giãn · Ít di chuyển').",
                },
                "est_cost": {
                    "type": "string",
                    "description": "Optional estimated cost label (e.g. '1.600.000đ' or '800.000đ / người').",
                },
                "proposal_key": {
                    "type": "string",
                    "description": "Omit to append a new option (B, C, ...), or pass an existing key (e.g. 'A', 'B') to update it.",
                },
                "daily_themes": {
                    "type": "array",
                    "description": "Optional day-by-day theme breakdown for this direction.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "day": {"type": "integer"},
                            "theme": {"type": "string"},
                            "summary": {"type": "string"},
                        },
                        "required": ["day", "theme"],
                    },
                },
            },
            "required": ["title", "vibe"],
        },
    )

    async def upsert_macro_proposal(
        state: AgentState,
        title: str,
        vibe: str,
        tag: Optional[str] = None,
        est_cost: Optional[str] = None,
        proposal_key: Optional[str] = None,
        daily_themes: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        if state.macro_locked or state.final_locked:
            raise ValueError(
                "Macro plan is already locked by the Host; cannot add or modify macro directions."
            )
        if session_factory is None:
            raise ValueError("Database session_factory is required to persist macro proposals.")
        async with session_factory() as db_session:
            res = await AgentPlanPersistenceService.upsert_macro_proposal_in_room(
                db_session,
                state.event_id,
                title=title,
                vibe=vibe,
                tag=tag,
                est_cost=est_cost,
                daily_themes=daily_themes,
                proposal_key=proposal_key,
            )
        _queue_room_ui_broadcast(
            state,
            "room:state_updated",
            {
                "event_id": state.event_id,
                "plan_id": res.get("plan_id"),
                "proposals": res["proposals"],
                "plan_stage": res["plan_stage"],
            },
        )
        _queue_room_ui_broadcast(
            state,
            "plan:updated",
            {
                "action": "macro_proposal_upserted",
                "plan_id": res.get("plan_id"),
                "proposal_key": res["proposal_key"],
            },
        )
        return {
            "status": "updated",
            "action": res["action"],
            "proposal_key": res["proposal_key"],
            "proposals_count": res["proposals_count"],
            "plan_id": res.get("plan_id"),
        }

    return FunctionTool(
        func=upsert_macro_proposal,
        name="upsert_macro_proposal",
        description=description,
        tool_definition=tool_def,
    )


def build_upsert_day_theme_option_tool(
    session_factory: Optional[Callable[[], Any]] = None,
) -> FunctionTool:
    """Guarded tool to append/update a votable day theme option in Phần 2 · Chủ đề từng ngày (Issues 45, 57)."""
    description = (
        "Append a DISTINCT votable day-theme option (or edit one via `replace_option_id`) under "
        "'Phần 2 · Chủ đề từng ngày' before Host macro lock. Duplicate titles are rejected; never locks."
    )
    tool_def = format_tool_definition(
        name="upsert_day_theme_option",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "day_number": {"type": "integer", "description": "1-based day number."},
                "theme_title": {"type": "string", "description": "Distinct theme title for this day."},
                "main_mission": {"type": "string", "description": "Short activity/vibe summary."},
                "proposal_key": {"type": "string", "description": "Target direction key (default 'A')."},
                "replace_option_id": {"type": "string", "description": "Option id to overwrite; omit to append."},
            },
            "required": ["day_number", "theme_title"],
        },
    )

    async def upsert_day_theme_option(
        state: AgentState,
        day_number: int,
        theme_title: str,
        main_mission: Optional[str] = None,
        proposal_key: Optional[str] = None,
        replace_option_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if state.macro_locked or state.final_locked:
            raise ValueError(
                "Macro plan is already locked by the Host; cannot add or modify day themes."
            )
        if session_factory is None:
            raise ValueError("Database session_factory is required to persist day theme options.")
        async with session_factory() as db_session:
            res = await AgentPlanPersistenceService.upsert_day_theme_option_in_room(
                db_session,
                state.event_id,
                day_number=int(day_number),
                theme_title=theme_title,
                main_mission=main_mission,
                proposal_key=proposal_key,
                replace_option_id=replace_option_id,
            )
        _queue_room_ui_broadcast(
            state,
            "room:state_updated",
            {
                "event_id": state.event_id,
                "plan_id": res.get("plan_id"),
                "proposals": res["proposals"],
                "plan_stage": res["plan_stage"],
            },
        )
        _queue_room_ui_broadcast(
            state,
            "plan:updated",
            {
                "action": "day_theme_option_upserted",
                "plan_id": res.get("plan_id"),
                "proposal_key": res["proposal_key"],
                "day_number": res["day_number"],
                "option_id": res["option_id"],
            },
        )
        return {
            "status": "updated",
            "action": res["action"],
            "proposal_key": res["proposal_key"],
            "day_number": res["day_number"],
            "option_id": res["option_id"],
            "theme_title": res["theme_title"],
            "plan_id": res.get("plan_id"),
        }

    return FunctionTool(
        func=upsert_day_theme_option,
        name="upsert_day_theme_option",
        description=description,
        tool_definition=tool_def,
    )



def build_macro_toolkit(
    *,
    session_factory: Optional[Callable[[], Any]] = None,
    geo_service: Optional[GeoMasterService] = None,
    flight_service: Optional[FlightService] = None,
) -> List[BaseTool]:
    """Phase 1 toolkit: zero venue/POI APIs (optional live road & flight feasibility lookup)."""
    return [
        build_get_room_context_tool(session_factory),
        build_update_trip_facts_tool(),
        build_upsert_macro_proposal_tool(session_factory),
        build_upsert_day_theme_option_tool(session_factory),
        build_check_travel_feasibility_tool(
            geo_service=geo_service,
            flight_service=flight_service,
        ),
        build_search_flights_tool(flight_service=flight_service),
        build_calculate_budget_matrix_tool(),
        build_ask_user_tool(),
        build_commit_macro_plan_tool(),
    ]

