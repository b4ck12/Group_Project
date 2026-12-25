"""Phase-scoped native OpenAI function-calling toolkits for TripMate AI (ADR-001).

Provides:
- Phase 1 (MACRO_PLANNING): zero external travel APIs — `get_room_context`,
  `calculate_budget_matrix`, `ask_user`, `commit_macro_plan`.
- Phase 2 (MICRO_CURATION): live grounding tools + Tier-2/3/budget validating
  `commit_micro_plan` that returns exact rejection reasons as ToolResult errors
  instead of silently overriding stops in Python.
- Phase 3 (FINALIZED / On-Trip Adaptation): weather + nearby search + Tier-2 +
  `ask_user` + validating `commit_stop_adaptation`.
- Chat / Q&A (Read-Only): `get_room_context` + read-only live travel/weather/forex tools
  with NO commit tools so chat never mutates the itinerary.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Dict, List, Literal, Optional
import unicodedata

from app.ai_agents.context_loader import (
    AgentContextLoader,
    clean_optional_text,
    normalize_transit_mode,
)
from app.ai_agents.grounding.geo_clustering import (
    DEFAULT_MAX_RADIUS_KM,
    GeoClusteringService,
    build_geo_cluster_tool,
)
from app.ai_agents.grounding.map_verifier import (
    MapVerifierService,
    VerificationStatus,
    build_verify_place_tool,
    haversine_km,
)
from app.ai_agents.schemas import (
    MacroDraftOutput,
    MicroCurationOutput,
    SingleStopAdaptationOutput,
    build_budget_breakdown,
    classify_budget_tier,
)
from app.ai_agents.state import AgentMessageDTO, AgentState, PlaceStopDTO, TransitInfoDTO
from app.ai_agents.state_machine import build_ask_user_tool, get_vietnam_now_context
from app.ai_agents.tools import BaseTool, FunctionTool, format_tool_definition, tool
from app.models.enums import EventScope, StopStatus, TimeSlot
from app.services.currency_service import CurrencyService
from app.services.external_travel_service import ExternalTravelService
from app.services.places_service import GooglePlacesService
from app.services.routing_and_reviews_service import GeoMasterService
from app.services.weather_service import WeatherService

_INACTIVE_STOP_STATUSES = {StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE}
_TIME_SLOT_RANK = {
    TimeSlot.MORNING: 0,
    TimeSlot.AFTERNOON: 1,
    TimeSlot.EVENING: 2,
}


def _normalize_sort_dt(dt: Optional[datetime]) -> tuple[int, float]:
    """Return a comparable chronological sort key for optional aware/naive datetimes."""
    if dt is None:
        return (1, 0.0)
    aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    return (0, aware.timestamp())


def _sort_stops_chronologically(stops: List[PlaceStopDTO]) -> List[PlaceStopDTO]:
    """Sort stops by (day_number, start_time, time_slot, order_index) and assign monotonic order_index per day (Issue 41)."""
    ordered = sorted(
        stops,
        key=lambda s: (
            s.day_number,
            _normalize_sort_dt(s.start_time),
            _TIME_SLOT_RANK.get(s.time_slot, 9),
            s.order_index,
        ),
    )
    per_day_idx: Dict[int, int] = {}
    reindexed: List[PlaceStopDTO] = []
    for stop in ordered:
        day = stop.day_number
        idx = per_day_idx.get(day, 1)
        per_day_idx[day] = idx + 1
        reindexed.append(stop.model_copy(update={"order_index": idx}))
    return reindexed


def _to_decimal(raw: Any) -> Optional[Decimal]:
    if raw is None or raw == "":
        return None
    try:
        return Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return None


def _build_schema_tool_definition(
    name: str,
    description: str,
    model_cls: Any,
) -> Dict[str, Any]:
    schema = model_cls.model_json_schema()
    schema.pop("title", None)
    defs = schema.pop("$defs", None)
    params: Dict[str, Any] = {
        "type": "object",
        "properties": {"output": schema},
        "required": ["output"],
    }
    if defs is not None:
        params["$defs"] = defs
    return format_tool_definition(name=name, description=description, parameters=params)


def build_get_current_time_tool() -> FunctionTool:
    """Return authoritative current date/time in Asia/Ho_Chi_Minh (UTC+7) (Issue 2)."""

    @tool(
        name="get_current_time",
        description=(
            "Return the exact current date, day of week, and 24-hour time in Vietnam "
            "(Asia/Ho_Chi_Minh, UTC+7). Use whenever the user asks what time/date it is or "
            "refers to relative dates like today, tomorrow, or this weekend."
        ),
    )
    def get_current_time() -> Dict[str, Any]:
        return get_vietnam_now_context()

    return get_current_time


def _normalize_city_key(name: str) -> str:
    replaced = name.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", replaced)
    ascii_str = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return " ".join(ascii_str.lower().strip().split())


# Reference centroids for Vietnam/regional cities used ONLY for intercity distance/time feasibility checks.
_CITY_COORDS: Dict[str, tuple[float, float]] = {
    "ha noi": (21.0285, 105.8542),
    "hanoi": (21.0285, 105.8542),
    "hn": (21.0285, 105.8542),
    "ho chi minh": (10.7769, 106.7009),
    "tp hcm": (10.7769, 106.7009),
    "tphcm": (10.7769, 106.7009),
    "hcm": (10.7769, 106.7009),
    "sai gon": (10.7769, 106.7009),
    "saigon": (10.7769, 106.7009),
    "da nang": (16.0544, 108.2022),
    "danang": (16.0544, 108.2022),
    "hoi an": (15.8801, 108.3380),
    "hoian": (15.8801, 108.3380),
    "hue": (16.4637, 107.5909),
    "nha trang": (12.2388, 109.1967),
    "da lat": (11.9404, 108.4583),
    "dalat": (11.9404, 108.4583),
    "phu quoc": (10.2899, 103.9840),
    "sa pa": (22.3364, 103.8438),
    "sapa": (22.3364, 103.8438),
    "ha long": (20.9599, 107.0425),
    "halong": (20.9599, 107.0425),
    "ninh binh": (20.2506, 105.9745),
    "hai phong": (20.8449, 106.6881),
    "quy nhon": (13.7829, 109.2197),
    "vung tau": (10.3460, 107.0843),
    "phan thiet": (10.9289, 108.1021),
    "mui ne": (10.9333, 108.2872),
    "can tho": (10.0452, 105.7469),
    "vinh": (18.6796, 105.6813),
    "moc chau": (20.8318, 104.6368),
    "tam dao": (21.4567, 105.6458),
    "cat ba": (20.7278, 107.0482),
    "ha giang": (22.8233, 104.9836),
    "con dao": (8.6833, 106.6000),
    "buon ma thuot": (12.6667, 108.0500),
}


def _lookup_city_coords(city_name: Optional[str]) -> Optional[tuple[float, float]]:
    if not city_name:
        return None
    norm = _normalize_city_key(city_name)
    if norm in _CITY_COORDS:
        return _CITY_COORDS[norm]
    for key, coords in _CITY_COORDS.items():
        if key in norm or norm in key:
            return coords
    return None


def build_update_trip_facts_tool() -> FunctionTool:
    """Persist confirmed partial trip facts onto AgentState before ask_user (Issue 16)."""

    @tool(
        name="update_trip_facts",
        description=(
            "Save confirmed trip facts from the user onto AgentState so they persist across "
            "turns and sync to the room database. Call this BEFORE calling `ask_user` whenever "
            "the user confirms destination, dates, duration_days, total_budget_vnd, origin_city, "
            "transit_mode, is_transit_prebooked, group_size, or scope."
        ),
    )
    def update_trip_facts(
        state: AgentState,
        destination: Optional[str] = None,
        origin_city: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        duration_days: Optional[int] = None,
        total_budget_vnd: Optional[float] = None,
        scope: Optional[str] = None,
        transit_mode: Optional[str] = None,
        is_transit_prebooked: Optional[bool] = None,
        group_size: Optional[int] = None,
    ) -> Dict[str, Any]:
        updated: Dict[str, Any] = {}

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
            state.user_desires = {**state.user_desires, "duration_days": int(duration_days)}
            updated["duration_days"] = int(duration_days)

        if total_budget_vnd is not None:
            dec = _to_decimal(total_budget_vnd)
            if dec is None or dec <= Decimal("0"):
                raise ValueError("total_budget_vnd must be a positive number.")
            state.total_budget = dec
            updated["total_budget_vnd"] = str(dec)

        if scope:
            scope_upper = scope.strip().upper()
            if scope_upper not in EventScope._value2member_map_:
                raise ValueError("scope must be 'VACATION' or 'DAY_HANGOUT'.")
            state.scope = EventScope(scope_upper)
            updated["scope"] = state.scope.value

        if group_size is not None:
            if group_size < 1 or group_size > 50:
                raise ValueError("group_size must be between 1 and 50.")
            state.group_size = int(group_size)
            updated["group_size"] = state.group_size

        norm_mode = normalize_transit_mode(transit_mode) if transit_mode else None
        if norm_mode is not None or is_transit_prebooked is not None:
            existing = state.transit_info
            effective_mode = norm_mode or (existing.transit_mode if existing else "FLIGHT")
            effective_prebooked = (
                bool(is_transit_prebooked)
                if is_transit_prebooked is not None
                else (existing.is_prebooked if existing else False)
            )
            state.transit_info = TransitInfoDTO(
                transit_mode=effective_mode,  # type: ignore[arg-type]
                is_prebooked=effective_prebooked,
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
            updated["transit_mode"] = effective_mode
            updated["is_transit_prebooked"] = effective_prebooked

        # Refresh remaining missing fields and mark DB sync flag for worker.py
        state.missing_fields = state.get_missing_macro_fields()
        if updated:
            state.user_desires = {
                **state.user_desires,
                "confirmed_facts_updated": True,
                "last_updated_facts": updated,
            }
        return {
            "status": "updated",
            "updated_fields": updated,
            "remaining_missing_fields": state.missing_fields,
        }

    return update_trip_facts


def build_check_travel_feasibility_tool() -> FunctionTool:
    """Evaluate joint feasibility across origin->destination distance, duration_days, and budget (Issue 25)."""

    @tool(
        name="check_travel_feasibility",
        description=(
            "Evaluate cross-field travel feasibility across origin_city, destination, "
            "duration_days, total_budget_vnd, group_size, and is_transit_prebooked. "
            "Flags impractical intercity modes whose round-trip transit consumes most of the trip "
            "and warns when unbooked flights cannot realistically fit the stated budget."
        ),
    )
    def check_travel_feasibility(
        origin_city: str,
        destination: str,
        duration_days: int,
        total_budget_vnd: Optional[float] = None,
        group_size: int = 2,
        is_transit_prebooked: bool = False,
    ) -> Dict[str, Any]:
        origin_coords = _lookup_city_coords(origin_city)
        dest_coords = _lookup_city_coords(destination)
        if origin_coords is None or dest_coords is None:
            return {
                "known_route": False,
                "note": (
                    "Exact coordinates for one of the cities are not in the built-in distance table; "
                    "apply realistic travel-time judgment before recommending modes."
                ),
            }

        straight_km = haversine_km(
            origin_coords[0], origin_coords[1], dest_coords[0], dest_coords[1]
        )
        road_km = round(straight_km * 1.25, 0)
        trip_hours = max(1, duration_days) * 24.0

        # Approximate realistic one-way door-to-door hours
        flight_one_way_h = round(2.5 + (straight_km / 750.0), 1)
        train_one_way_h = round(road_km / 52.0, 1)
        bus_one_way_h = round(road_km / 48.0, 1)
        motorbike_one_way_h = round(road_km / 42.0, 1)

        mode_analysis: Dict[str, Dict[str, Any]] = {}
        feasible_modes: List[str] = []
        warnings: List[str] = []
        tradeoffs: List[str] = []

        if straight_km < 60:
            feasible_modes = ["NONE", "INTERCITY_BUS"]
            mode_analysis["local"] = {
                "feasible": True,
                "estimated_one_way_hours": round(road_km / 40.0, 1),
            }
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
                            f"Quãng đường ~{int(road_km)} km (~{one_way_h} giờ/chiều) quá dài và mệt "
                            "để tự chạy xe máy liên tỉnh; chỉ nên thuê xe máy di chuyển nội địa tại điểm đến."
                        ),
                    }
                    continue
                round_trip_h = round(one_way_h * 2.0, 1)
                share = round_trip_h / trip_hours
                is_feasible = share <= 0.45 and not (duration_days <= 2 and one_way_h >= 10.0)
                mode_analysis[mode_name] = {
                    "feasible": is_feasible,
                    "one_way_hours": one_way_h,
                    "round_trip_hours": round_trip_h,
                    "share_of_trip_hours": round(share, 2),
                }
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

        return {
            "known_route": True,
            "origin_city": origin_city,
            "destination": destination,
            "estimated_road_distance_km": int(road_km),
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

    return check_travel_feasibility


def build_get_room_context_tool(
    session_factory: Optional[Callable[[], Any]] = None,
) -> FunctionTool:
    """Read authoritative PostgreSQL room/member/dietary/plan/chat facts (zero fabrication)."""

    @tool(
        name="get_room_context",
        description=(
            "Fetch authoritative room data from the database: event destination, dates, "
            "total budget, scope, actual member count, each member's dietary notes/preferences, "
            "prep form entries, active plan stops/votes, and recent chat history."
        ),
    )
    async def get_room_context(state: AgentState) -> Dict[str, Any]:
        if session_factory is not None:
            async with session_factory() as db_session:
                snapshot = await AgentContextLoader.load_room_context(db_session, state.event_id)
                if snapshot is not None:
                    data = snapshot.to_compact_dict()
                    data["missing_macro_fields"] = state.get_missing_macro_fields()
                    return data
        return {
            "event_id": state.event_id,
            "destination": state.destination,
            "scope": state.scope.value if state.scope else None,
            "start_date": state.start_date.isoformat() if state.start_date else None,
            "end_date": state.end_date.isoformat() if state.end_date else None,
            "group_size": state.group_size,
            "budget_tier": state.budget_tier.value if state.budget_tier else None,
            "total_budget": str(state.effective_total_budget())
            if state.effective_total_budget() is not None
            else None,
            "origin_city": state.origin_city,
            "macro_locked": state.macro_locked,
            "final_locked": state.final_locked,
            "dietary_preferences": state.dietary_preferences,
            "user_desires": state.user_desires,
            "daily_themes": [t.model_dump(mode="json") for t in state.daily_themes],
            "plan_stops": [
                {
                    "day_number": s.day_number,
                    "order_index": s.order_index,
                    "time_slot": s.time_slot.value,
                    "place_name": s.place_name,
                    "place_ref_id": s.place_ref_id,
                    "category": s.category.value,
                    "lat": s.lat,
                    "lng": s.lng,
                    "stop_status": s.stop_status.value,
                    "estimated_cost": str(s.estimated_cost),
                }
                for s in state.plan_stops
            ],
            "missing_macro_fields": state.get_missing_macro_fields(),
        }

    return get_room_context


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
    tool_def = _build_schema_tool_definition(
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


def build_read_only_travel_tools(
    *,
    places_service: Optional[GooglePlacesService] = None,
    travel_service: Optional[ExternalTravelService] = None,
    geo_service: Optional[GeoMasterService] = None,
    weather_service: Optional[WeatherService] = None,
    currency_service: Optional[CurrencyService] = None,
) -> List[BaseTool]:
    """Build read-only live grounding tools (errors propagate honestly as ToolResult errors)."""
    places = places_service or GooglePlacesService()
    travel = travel_service or ExternalTravelService(places_service=places)
    geo = geo_service or GeoMasterService()
    weather = weather_service or WeatherService()
    currency = currency_service or CurrencyService()

    @tool(
        name="search_places",
        description=(
            "Search real venues/restaurants/cafes/attractions/hotels via Google Places / GG_Place. "
            "Returns compact verified records with place_id, coordinates, rating, price_level, "
            "and live parsed price when available. Raises an error if the upstream provider fails."
        ),
    )
    async def search_places(
        query: str,
        category: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        radius_m: Optional[int] = None,
        open_now: Optional[bool] = None,
    ) -> Dict[str, Any]:
        resp = await places.search_places(
            keyword=query,
            category=category,
            lat=lat,
            lng=lng,
            radius=radius_m or 5000,
            open_now=bool(open_now) if open_now is not None else False,
        )
        items: List[Dict[str, Any]] = []
        for poi in resp.results[:12]:
            compact = poi.to_llm_compact_dict()
            meta = poi.metadata or {}
            if meta.get("parsed_price_vnd"):
                compact["live_price_vnd"] = str(meta["parsed_price_vnd"])
            if meta.get("weekday_hours"):
                compact["weekday_hours"] = meta["weekday_hours"]
            if meta.get("indoor") is not None:
                compact["indoor"] = bool(meta["indoor"])
            items.append(compact)
        return {
            "provider": resp.provider,
            "total": len(items),
            "results": items,
            "note": (
                "No venues matched this query. Try broadening search terms or call `ask_user`."
                if not items
                else None
            ),
        }

    @tool(
        name="get_place_details",
        description=(
            "Fetch live details (address, coordinates, rating, opening hours, price_level) "
            "for a specific `place_id`."
        ),
    )
    async def get_place_details(place_id: str) -> Dict[str, Any]:
        resp = await places.get_place_details(place_id=place_id)
        data = resp.place.to_llm_compact_dict()
        meta = resp.place.metadata or {}
        if meta.get("weekday_hours"):
            data["weekday_hours"] = meta["weekday_hours"]
        if meta.get("parsed_price_vnd"):
            data["live_price_vnd"] = str(meta["parsed_price_vnd"])
        return {"provider": resp.provider, "place": data}

    @tool(
        name="get_place_reviews",
        description="Fetch real user review snippets for a `place_id` (dishes, service, ambiance).",
    )
    async def get_place_reviews(place_id: str, limit: int = 5) -> Dict[str, Any]:
        resp = await geo.get_place_reviews(place_id=place_id, limit=max(1, min(10, limit)))
        return {
            "place_id": resp.place_id,
            "count": resp.count,
            "snippets": resp.to_llm_compact_snippets(max_items=max(1, min(10, limit))),
        }

    @tool(
        name="search_hotels",
        description=(
            "Search real lodging listings for a destination with live prices (when available) "
            "and OTA booking deep links. Prices are null when no live quote exists."
        ),
    )
    async def search_hotels(
        destination: str,
        checkin: Optional[str] = None,
        checkout: Optional[str] = None,
        guests: int = 2,
    ) -> Dict[str, Any]:
        resp = await travel.search_hotels(
            query=destination,
            checkin=checkin,
            checkout=checkout,
            guests=max(1, guests),
        )
        hotels_out: List[Dict[str, Any]] = []
        for item in resp.hotels[:8]:
            hotels_out.append(
                {
                    "place": item.place.to_llm_compact_dict(),
                    "live_nightly_vnd": str(item.estimated_nightly_vnd)
                    if item.estimated_nightly_vnd is not None
                    else None,
                    "stars": item.stars,
                    "amenities": item.amenities,
                    "provider_links": [
                        {
                            "provider": link.provider,
                            "booking_url": link.booking_url,
                            "price_vnd": str(link.estimated_price_vnd)
                            if link.estimated_price_vnd is not None
                            else None,
                            "is_live_price": link.is_live_price,
                        }
                        for link in item.provider_links[:4]
                    ],
                }
            )
        return {"total": len(hotels_out), "hotels": hotels_out}

    @tool(
        name="search_tours",
        description="Search real tours and attractions for a destination with booking links.",
    )
    async def search_tours(
        destination: str,
        keyword: Optional[str] = None,
    ) -> Dict[str, Any]:
        resp = await travel.search_tours_and_activities(
            destination=destination,
            keyword=keyword,
        )
        results_out: List[Dict[str, Any]] = []
        for item in resp.results[:8]:
            results_out.append(
                {
                    "place": item.place.to_llm_compact_dict(),
                    "live_ticket_vnd": str(item.estimated_ticket_vnd)
                    if item.estimated_ticket_vnd is not None
                    else None,
                    "duration_hours": item.duration_hours,
                    "provider_links": [
                        {
                            "provider": link.provider,
                            "booking_url": link.booking_url,
                            "price_vnd": str(link.estimated_price_vnd)
                            if link.estimated_price_vnd is not None
                            else None,
                            "is_live_price": link.is_live_price,
                        }
                        for link in item.provider_links
                    ],
                }
            )
        return {"total": len(results_out), "results": results_out}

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
        get_place_reviews,
        search_hotels,
        search_tours,
        get_weather,
        get_exchange_rate,
    ]


def build_commit_micro_plan_tool(
    *,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
) -> FunctionTool:
    """Validating commit gate for Phase 2 Micro Curation (surfaces rejections to LLM)."""
    verifier = map_verifier or MapVerifierService()
    clustering = geo_clustering or GeoClusteringService()
    description = (
        "Validate and commit curated Phase 2 stops (`MicroCurationOutput`) onto AgentState. "
        "Runs Tier-2 live map & opening-hours verification, Tier-3 <=2.5km/<=20min distance guard, "
        "and budget ceiling checks. Returns exact rejection reasons on failure so you can fix "
        "specific stops or call `ask_user` instead of silently swapping."
    )
    tool_def = _build_schema_tool_definition(
        name="commit_micro_plan",
        description=description,
        model_cls=MicroCurationOutput,
    )

    async def _commit_micro_plan(state: AgentState, output: Dict[str, Any]) -> Dict[str, Any]:
        if not state.macro_locked:
            raise ValueError("Phase 2 commit requires macro_locked=True.")
        draft = MicroCurationOutput.model_validate(output)

        # Tier-2 verification across every stop
        verifications = await verifier.verify_stops_batch(
            draft.stops, destination=state.destination
        )
        tier2_failures: List[str] = []
        verified_stops: List[PlaceStopDTO] = []
        for stop, ver in zip(draft.stops, verifications):
            if not ver.is_verified:
                reasons = "; ".join(ver.rejection_reasons) or ver.status.value
                tier2_failures.append(
                    f"Stop '{stop.place_name}' ({stop.place_ref_id}) rejected [{ver.status.value}]: {reasons}"
                )
            else:
                verified_stops.append(ver.apply_to_stop(stop))

        if tier2_failures:
            raise ValueError(
                "Tier-2 map/opening-hours verification failed. Replace or adjust these stops "
                "using real search_places/verify_place_on_map results, or call `ask_user`:\n"
                + "\n".join(tier2_failures)
            )

        # Tier-3 Distance Guard (<= 2.5 km, <= 20 min)
        report = await clustering.enforce_distance_guard_async(verified_stops)
        if not report.passed or report.rejected_stops:
            rejected_names = [s.place_name for s in report.rejected_stops]
            violations_text = "; ".join(report.violations)
            raise ValueError(
                "Tier-3 Distance Guard failed (half-day radius <= 2.5 km / <= 20 min). "
                f"Outliers: {rejected_names}. Violations: {violations_text}. "
                "Search closer venues or call `ask_user`."
            )

        ordered_stops = _sort_stops_chronologically(
            list(report.ordered_stops or verified_stops)
        )

        # Budget ceiling check (no silent Python swapping)
        transit_cost = (
            state.transit_info.total_transit_cost
            if state.transit_info and not state.transit_info.is_prebooked
            else Decimal("0")
        )
        running_cost = transit_cost + draft.airport_transfer_cost + sum(
            (s.estimated_cost + s.transit_cost for s in ordered_stops),
            Decimal("0"),
        )
        budget_limit = state.effective_total_budget()
        if (
            budget_limit is not None
            and budget_limit > Decimal("0")
            and running_cost > (budget_limit * Decimal("1.05"))
            and not draft.over_budget_warning
        ):
            overrun = running_cost - budget_limit
            raise ValueError(
                f"Estimated total ({int(running_cost):,} VND) exceeds user budget "
                f"({int(budget_limit):,} VND) by {int(overrun):,} VND (>5%). "
                "Either select cheaper real venues, ask the user via `ask_user` which stop to "
                "downgrade or whether to raise the budget, or include an explicit over_budget_warning."
            )

        state.plan_stops = ordered_stops
        state.running_cost = running_cost
        state.pending_questions = []
        state.missing_fields = []
        state.suggested_options = []
        state.messages.append(AgentMessageDTO(role="assistant", content=draft.summary))
        return {
            "status": "committed",
            "stops_count": len(ordered_stops),
            "running_cost": str(running_cost),
            "over_budget_warning": draft.over_budget_warning,
            "summary": draft.summary,
        }

    return FunctionTool(
        func=_commit_micro_plan,
        name="commit_micro_plan",
        description=description,
        tool_definition=tool_def,
    )


def build_commit_stop_adaptation_tool(
    *,
    map_verifier: Optional[MapVerifierService] = None,
) -> FunctionTool:
    """Validating commit gate for Phase 3 single-stop non-destructive adaptation."""
    verifier = map_verifier or MapVerifierService()
    description = (
        "Validate and commit a single-stop non-destructive replacement "
        "(`SingleStopAdaptationOutput`). Verifies the target stop exists, the replacement is "
        "verified via Tier-2 live map & opening hours, and lies within 2.5 km of the replaced stop."
    )
    tool_def = _build_schema_tool_definition(
        name="commit_stop_adaptation",
        description=description,
        model_cls=SingleStopAdaptationOutput,
    )

    async def _commit_stop_adaptation(state: AgentState, output: Dict[str, Any]) -> Dict[str, Any]:
        draft = SingleStopAdaptationOutput.model_validate(output)
        target_idx: Optional[int] = None
        target_stop: Optional[PlaceStopDTO] = None
        for idx, stop in enumerate(state.plan_stops):
            if (
                stop.place_ref_id == draft.target_place_ref_id
                and stop.stop_status not in _INACTIVE_STOP_STATUSES
            ):
                target_idx = idx
                target_stop = stop
                break

        if target_idx is None or target_stop is None:
            raise ValueError(
                f"Active stop with place_ref_id='{draft.target_place_ref_id}' not found. "
                "Inspect `get_room_context` or call `ask_user` to confirm which stop to replace."
            )

        # Preserve exact slot timing of target_stop
        replacement = draft.replacement_stop.model_copy(
            update={
                "day_number": target_stop.day_number,
                "stop_date": target_stop.stop_date,
                "time_slot": target_stop.time_slot,
                "order_index": target_stop.order_index,
                "start_time": target_stop.start_time,
                "end_time": target_stop.end_time,
                "duration_minutes": target_stop.duration_minutes,
                "stop_status": StopStatus.ADAPTED_ON_TRIP,
                "is_initial_stop": False,
                "is_finalized_stop": True,
            }
        )

        # Tier-2 live map verification (rejects NOT_FOUND, CLOSED_AT_TIME, PROVIDER_ERROR;
        # allows real GPS/place_id-verified venues when provider omits weekday_hours)
        ver = await verifier.verify_stop(replacement, destination=state.destination)
        if not ver.is_verified or ver.status not in (
            VerificationStatus.VERIFIED,
            VerificationStatus.UNVERIFIED_HOURS,
        ):
            reasons = "; ".join(ver.rejection_reasons) or ver.status.value
            raise ValueError(
                f"Replacement stop '{replacement.place_name}' failed Tier-2 verification "
                f"[{ver.status.value}]: {reasons}. Pick another verified venue or call `ask_user`."
            )

        grounded_replacement = ver.apply_to_stop(replacement)
        dist_km = haversine_km(
            target_stop.lat,
            target_stop.lng,
            grounded_replacement.lat,
            grounded_replacement.lng,
        )
        if dist_km > DEFAULT_MAX_RADIUS_KM:
            raise ValueError(
                f"Replacement stop '{replacement.place_name}' is {dist_km:.2f} km from "
                f"'{target_stop.place_name}' (exceeds {DEFAULT_MAX_RADIUS_KM} km Distance Guard). "
                "Search closer venues or call `ask_user`."
            )

        final_adaptation = draft.model_copy(update={"replacement_stop": grounded_replacement})

        updated_stops: List[PlaceStopDTO] = []
        for idx, stop in enumerate(state.plan_stops):
            if idx == target_idx:
                updated_stops.append(
                    stop.model_copy(update={"stop_status": StopStatus.SKIPPED_ON_TRIP})
                )
                updated_stops.append(grounded_replacement)
            else:
                updated_stops.append(stop)

        state.plan_stops = updated_stops
        active_cost = Decimal("0")
        if state.transit_info and not state.transit_info.is_prebooked:
            active_cost += state.transit_info.total_transit_cost
        for s in updated_stops:
            if s.stop_status not in _INACTIVE_STOP_STATUSES:
                active_cost += s.estimated_cost + s.transit_cost
        state.running_cost = active_cost
        state.pending_questions = []
        state.missing_fields = []
        state.suggested_options = []
        state.user_desires = {
            **state.user_desires,
            "last_adaptation": final_adaptation.model_dump(mode="json"),
        }
        state.messages.append(AgentMessageDTO(role="assistant", content=final_adaptation.summary))
        return {
            "status": "committed",
            "target_place_ref_id": final_adaptation.target_place_ref_id,
            "replacement_place_name": grounded_replacement.place_name,
            "replacement_place_ref_id": grounded_replacement.place_ref_id,
            "distance_km": round(dist_km, 2),
            "summary": final_adaptation.summary,
        }

    return FunctionTool(
        func=_commit_stop_adaptation,
        name="commit_stop_adaptation",
        description=description,
        tool_definition=tool_def,
    )


def build_macro_toolkit(
    *,
    session_factory: Optional[Callable[[], Any]] = None,
) -> List[BaseTool]:
    """Phase 1 toolkit: zero external travel APIs."""
    return [
        build_get_current_time_tool(),
        build_get_room_context_tool(session_factory),
        build_update_trip_facts_tool(),
        build_check_travel_feasibility_tool(),
        build_calculate_budget_matrix_tool(),
        build_ask_user_tool(),
        build_commit_macro_plan_tool(),
    ]


def build_micro_toolkit(
    *,
    session_factory: Optional[Callable[[], Any]] = None,
    places_service: Optional[GooglePlacesService] = None,
    travel_service: Optional[ExternalTravelService] = None,
    geo_service: Optional[GeoMasterService] = None,
    weather_service: Optional[WeatherService] = None,
    currency_service: Optional[CurrencyService] = None,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
) -> List[BaseTool]:
    """Phase 2 toolkit: live travel grounding + Tier-2/3 tools + validating commit."""
    places = places_service or GooglePlacesService()
    verifier = map_verifier or MapVerifierService(
        places_service=places,
        require_verified_hours=False,
    )
    clustering = geo_clustering or GeoClusteringService()
    return [
        build_get_current_time_tool(),
        build_get_room_context_tool(session_factory),
        *build_read_only_travel_tools(
            places_service=places,
            travel_service=travel_service,
            geo_service=geo_service,
            weather_service=weather_service,
            currency_service=currency_service,
        ),
        build_verify_place_tool(verifier),
        build_geo_cluster_tool(clustering),
        build_ask_user_tool(),
        build_commit_micro_plan_tool(map_verifier=verifier, geo_clustering=clustering),
    ]


def build_finalized_toolkit(
    *,
    session_factory: Optional[Callable[[], Any]] = None,
    places_service: Optional[GooglePlacesService] = None,
    weather_service: Optional[WeatherService] = None,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
) -> List[BaseTool]:
    """Phase 3 toolkit: on-trip weather & nearby indoor adaptation + validating commit."""
    places = places_service or GooglePlacesService()
    verifier = map_verifier or MapVerifierService(
        places_service=places,
        require_verified_hours=False,
    )
    clustering = geo_clustering or GeoClusteringService()
    read_tools = {
        t.name: t
        for t in build_read_only_travel_tools(
            places_service=places,
            weather_service=weather_service,
        )
    }
    return [
        build_get_current_time_tool(),
        build_get_room_context_tool(session_factory),
        read_tools["get_weather"],
        read_tools["search_places"],
        read_tools["get_place_details"],
        build_verify_place_tool(verifier),
        build_geo_cluster_tool(clustering),
        build_ask_user_tool(),
        build_commit_stop_adaptation_tool(map_verifier=verifier),
    ]


def build_chat_qa_toolkit(
    *,
    session_factory: Optional[Callable[[], Any]] = None,
    places_service: Optional[GooglePlacesService] = None,
    geo_service: Optional[GeoMasterService] = None,
    weather_service: Optional[WeatherService] = None,
    currency_service: Optional[CurrencyService] = None,
) -> List[BaseTool]:
    """Read-only toolkit for conversational @TripMate Q&A (zero plan mutation)."""
    read_tools = {
        t.name: t
        for t in build_read_only_travel_tools(
            places_service=places_service,
            geo_service=geo_service,
            weather_service=weather_service,
            currency_service=currency_service,
        )
    }
    return [
        build_get_current_time_tool(),
        build_get_room_context_tool(session_factory),
        read_tools["search_places"],
        read_tools["get_place_details"],
        read_tools["get_place_reviews"],
        read_tools["get_weather"],
        read_tools["get_exchange_rate"],
    ]


# Helper for date/time sanity in tests
def _unused_imports_guard() -> tuple[type[date], type[datetime]]:  # pragma: no cover
    return (date, datetime)
