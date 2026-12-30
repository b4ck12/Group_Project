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

import asyncio
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
import logging
import re
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple
import unicodedata

from pydantic import ValidationError
from sqlalchemy import select

from app.ai_agents.context_loader import (
    AgentContextLoader,
    clean_optional_text,
)
from app.ai_agents.grounding.geo_clustering import (
    DEFAULT_MAX_RADIUS_KM,
    GeoClusteringService,
    build_geo_cluster_tool,
    get_half_day_bucket,
)
from app.ai_agents.grounding.map_verifier import (
    MapVerifierService,
    PlaceCandidateInput,
    VerificationStatus,
    build_verify_place_tool,
    haversine_km,
    is_valid_place_id,
)
from app.ai_agents.persistence import (
    AgentPlanPersistenceService,
    ensure_real_backup_options,
    ensure_real_candidate_options,
    get_overview_role,
    is_fixed_checkout_stop,
    is_ota_hotel_ref_id,
    is_transport_ref_id,
)
from app.ai_agents.schemas import (
    MacroDraftOutput,
    MicroCurationOutput,
    NextStopCurationOutput,
    SingleStopAdaptationOutput,
    build_budget_breakdown,
    classify_budget_tier,
)
from app.ai_agents.state import AgentMessageDTO, AgentState, PlaceStopDTO, TransitInfoDTO
from app.ai_agents.state_machine import VN_TIMEZONE, build_ask_user_tool, get_vietnam_now_context
from app.ai_agents.tools import BaseTool, FunctionTool, format_tool_definition, tool
from app.models.enums import EventScope, StopCategory, StopStatus, TimeSlot, TransportMode
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.schemas.consensus import BackupOption, CandidateOption
from app.services.currency_service import CurrencyService
from app.services.external_travel_service import ExternalTravelService
from app.services.flight_service import FlightService, resolve_airport_iata
from app.services.places_service import GooglePlacesService
from app.services.routing_and_reviews_service import GeoMasterService, _parse_coord_or_text
from app.services.weather_service import WeatherService

logger = logging.getLogger(__name__)

_INACTIVE_STOP_STATUSES = {StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE}
_TIME_SLOT_RANK = {
    TimeSlot.MORNING: 0,
    TimeSlot.AFTERNOON: 1,
    TimeSlot.EVENING: 2,
}
_TIME_SLOT_LOCAL_WINDOWS: Dict[TimeSlot, tuple[int, int, str]] = {
    TimeSlot.MORNING: (5 * 60, 12 * 60, "05:00–12:00"),
    TimeSlot.AFTERNOON: (11 * 60 + 30, 18 * 60, "11:30–18:00"),
    TimeSlot.EVENING: (17 * 60 + 30, 23 * 60 + 30, "17:30–23:30"),
}
_PRE_DAWN_DINING_END_MINUTES = 5 * 60 + 30  # 05:30 local Asia/Ho_Chi_Minh
_LATE_NIGHT_DINING_MARKERS = (
    "ăn đêm",
    "an dem",
    "ăn khuya",
    "an khuya",
    "xuyên đêm",
    "xuyen dem",
    "quán đêm",
    "quan dem",
    "late night",
    "late-night",
    "midnight",
    "pre-dawn",
    "predawn",
    "24/7",
    "24h",
    "rạng sáng",
    "rang sang",
)


def _to_vn_local(dt: datetime) -> datetime:
    """Convert an aware datetime to Asia/Ho_Chi_Minh (+07:00); interpret naive as +07:00."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=VN_TIMEZONE)
    return dt.astimezone(VN_TIMEZONE)


def _user_requested_late_night_dining(state: AgentState) -> bool:
    """Return True only if the user or room desires explicitly asked for pre-dawn / late-night dining."""
    texts: List[str] = []
    desires = state.user_desires or {}
    for key in ("theme", "notes", "user_request"):
        val = desires.get(key)
        if isinstance(val, str) and val.strip():
            texts.append(val)
    prep = desires.get("prep_state")
    if isinstance(prep, dict) and isinstance(prep.get("theme"), str):
        texts.append(prep["theme"])
    for msg in (state.messages or [])[-6:]:
        if msg.role == "user" and msg.content:
            texts.append(msg.content)
    recent_chat = desires.get("recent_chat")
    if isinstance(recent_chat, list):
        for item in recent_chat[-6:]:
            if isinstance(item, dict) and str(item.get("role", "")).upper() != "AI":
                content = item.get("content")
                if isinstance(content, str) and content.strip():
                    texts.append(content)
    combined = " ".join(texts).lower()
    return any(marker in combined for marker in _LATE_NIGHT_DINING_MARKERS)


def _prepare_half_day_guard_stops(
    same_day_stops: Sequence[PlaceStopDTO],
    candidate_stop: PlaceStopDTO,
) -> Tuple[List[PlaceStopDTO], List[PlaceStopDTO]]:
    """Return `(same_half_day_neighbors, ordered_with_sequential_index)` for Tier-3 guard (Issue 113).

    Excludes `StopCategory.TRANSPORT` and fixed Day N hotel check-out anchors consistently across
    `commit_next_stop`, `insert_plan_stop`, and `update_open_stop`, sorts chronologically by
    `start_time`, and assigns temporary sequential `order_index` `1..N` on copies so placeholder
    or stale `order_index` values never flip directional category limits.
    """
    target_bucket = get_half_day_bucket(candidate_stop.time_slot)
    neighbors = [
        s
        for s in same_day_stops
        if s.category != StopCategory.TRANSPORT
        and not is_fixed_checkout_stop(s.metadata, s.slot_title)
        and get_half_day_bucket(s.time_slot) == target_bucket
    ]
    if not neighbors:
        return [], []
    ordered = sorted(
        [*neighbors, candidate_stop],
        key=lambda s: (_normalize_sort_dt(s.start_time), s.order_index),
    )
    sequential = [
        s.model_copy(update={"order_index": idx})
        for idx, s in enumerate(ordered, start=1)
    ]
    return neighbors, sequential


def _validate_stop_local_time_guards(
    stop: PlaceStopDTO,
    *,
    prev_same_day_stop: Optional[PlaceStopDTO] = None,
    allow_late_night_dining: bool = False,
) -> PlaceStopDTO:
    """Enforce Asia/Ho_Chi_Minh (+07:00) date, time-slot, dining-hour, and chronological guards (Issue 61)."""
    local_start = _to_vn_local(stop.start_time)
    local_end = _to_vn_local(stop.end_time)

    # 1. Local Asia/Ho_Chi_Minh date MUST match stop_date
    if local_start.date() != stop.stop_date:
        raise ValueError(
            f"Time-zone date mismatch for '{stop.place_name}': start_time converts to "
            f"{local_start.isoformat(timespec='seconds')} (date {local_start.date().isoformat()}) in "
            f"Asia/Ho_Chi_Minh (+07:00), which does not match stop_date={stop.stop_date.isoformat()}. "
            "Always emit explicit '+07:00' local timestamps (YYYY-MM-DDTHH:MM:00+07:00) and never "
            "manually convert to UTC 'Z'."
        )

    start_minutes = local_start.hour * 60 + local_start.minute

    # 2. Reject pre-dawn RESTAURANT / CAFE (00:00–05:30 local) unless explicitly requested
    if (
        stop.category in (StopCategory.RESTAURANT, StopCategory.CAFE)
        and start_minutes < _PRE_DAWN_DINING_END_MINUTES
        and not allow_late_night_dining
    ):
        raise ValueError(
            f"Unrealistic dining hour for '{stop.place_name}' ({stop.category.value}): "
            f"{local_start.strftime('%H:%M')} (+07:00) falls in 00:00–05:30 pre-dawn hours. "
            "Schedule meals/cafes during realistic Vietnam hours (breakfast 07:00–09:30, "
            "lunch 11:30–13:30, afternoon 13:30–17:30, dinner 18:00–20:30) using '+07:00' timestamps."
        )

    # 3. Local start hour MUST match the declared time_slot window
    # Issue 74: Allow early morning intercity TRANSPORT departures from 04:00 local time.
    if stop.category == StopCategory.TRANSPORT and stop.time_slot == TimeSlot.MORNING:
        min_m, max_m, label = (4 * 60, 12 * 60, "04:00–12:00")
    else:
        min_m, max_m, label = _TIME_SLOT_LOCAL_WINDOWS[stop.time_slot]
    if not (min_m <= start_minutes <= max_m):
        raise ValueError(
            f"Time-slot mismatch for '{stop.place_name}': local start time "
            f"{local_start.strftime('%H:%M')} (+07:00) does not match time_slot={stop.time_slot.value} "
            f"(expected {label}). Allowed windows: MORNING 05:00–12:00 (04:00–12:00 for TRANSPORT), "
            "AFTERNOON 11:30–18:00, EVENING 17:30–23:30. Use explicit '+07:00' timestamps."
        )

    # 4. Same-day stops MUST progress chronologically (start_time >= previous stop's end_time)
    if prev_same_day_stop is not None:
        prev_end_local = _to_vn_local(prev_same_day_stop.end_time)
        if local_start < prev_end_local:
            raise ValueError(
                f"Chronological order violation on Day {stop.day_number}: '{stop.place_name}' "
                f"starts at {local_start.strftime('%H:%M')} ({local_start.isoformat(timespec='seconds')}), "
                f"which is earlier than previous stop '{prev_same_day_stop.place_name}' end_time "
                f"({prev_end_local.strftime('%H:%M')}, {prev_end_local.isoformat(timespec='seconds')}). "
                f"Schedule this stop at or after {prev_end_local.strftime('%H:%M')} (+07:00)."
            )

    # Normalize naive datetimes onto explicit +07:00 so DB persistence never mistakes them for UTC
    if stop.start_time.tzinfo is None or stop.end_time.tzinfo is None:
        return stop.model_copy(update={"start_time": local_start, "end_time": local_end})
    return stop


_CACHED_POI_POOL_MAX_TOTAL = 40
_CACHED_POI_POOL_MAX_PER_CATEGORY = 8


def _poi_pool_category_key(entry: Dict[str, Any]) -> str:
    raw = entry.get("search_category") or entry.get("category") or ""
    cleaned = str(raw).strip().upper()
    return cleaned if cleaned else "UNCATEGORIZED"


def balance_poi_pool_by_category(
    pool: List[Dict[str, Any]],
    *,
    max_total: int = _CACHED_POI_POOL_MAX_TOTAL,
    max_per_category: int = _CACHED_POI_POOL_MAX_PER_CATEGORY,
) -> List[Dict[str, Any]]:
    """Balance cached POIs across categories so cafe-heavy searches never crowd out other categories (Issue 62)."""
    if not pool or max_total <= 0 or max_per_category <= 0:
        return []

    # Deduplicate by place_id keeping the latest entry while preserving recency order
    deduped: Dict[str, Dict[str, Any]] = {}
    for entry in pool:
        if not isinstance(entry, dict):
            continue
        pid = str(entry.get("place_id") or entry.get("place_ref_id") or "").strip()
        if not pid:
            continue
        if pid in deduped:
            del deduped[pid]
        deduped[pid] = dict(entry)

    # Group by category, keeping the newest `max_per_category` items per category
    buckets: Dict[str, List[tuple[int, Dict[str, Any]]]] = {}
    for seq_idx, entry in enumerate(deduped.values()):
        cat = _poi_pool_category_key(entry)
        buckets.setdefault(cat, []).append((seq_idx, entry))

    capped_buckets: List[List[tuple[int, Dict[str, Any]]]] = [
        # Reverse each capped bucket so index 0 is the most recent within that category
        list(reversed(items[-max_per_category:]))
        for items in buckets.values()
    ]

    # Round-robin across categories (newest first inside each category) up to max_total
    selected: List[tuple[int, Dict[str, Any]]] = []
    round_idx = 0
    while len(selected) < max_total:
        progressed = False
        for bucket in capped_buckets:
            if round_idx < len(bucket):
                selected.append(bucket[round_idx])
                progressed = True
                if len(selected) >= max_total:
                    break
        if not progressed:
            break
        round_idx += 1

    # Restore chronological insertion order among selected items
    selected.sort(key=lambda pair: pair[0])
    return [entry for _, entry in selected]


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


_VALID_TRANSIT_MODES = ("FLIGHT", "TRAIN", "INTERCITY_BUS", "NONE")


def build_update_trip_facts_tool() -> FunctionTool:
    """Persist confirmed partial trip facts onto AgentState with strict schema enums (Issues 16, 43, 44)."""
    description = (
        "Save confirmed trip facts from the user onto AgentState so they persist across "
        "turns and sync live to the room database and Prep Form UI. Call this BEFORE calling "
        "`ask_user` whenever the user confirms destination, dates, duration_days, budget, "
        "available_window, origin_city, transit_mode, transit_note, is_transit_prebooked, "
        "theme, group_size, or scope. Never guess or fabricate unstated values."
    )
    tool_def = format_tool_definition(
        name="update_trip_facts",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "destination": {
                    "type": "string",
                    "description": "Confirmed destination city or region.",
                },
                "origin_city": {
                    "type": "string",
                    "description": "Confirmed departure / origin city.",
                },
                "start_date": {
                    "type": "string",
                    "description": "Confirmed start date in YYYY-MM-DD format.",
                },
                "end_date": {
                    "type": "string",
                    "description": "Confirmed end date in YYYY-MM-DD format.",
                },
                "duration_days": {
                    "type": "integer",
                    "description": "Confirmed trip duration in days (1..30).",
                },
                "total_budget_vnd": {
                    "type": "number",
                    "description": (
                        "Total group budget in VND across ALL members. "
                        "If the user states a per-person budget, pass `budget_per_person_vnd` instead "
                        "(or multiply by group_size for total_budget_vnd)."
                    ),
                },
                "budget_per_person_vnd": {
                    "type": "number",
                    "description": (
                        "Budget per person in VND when the user states a per-person amount "
                        "(e.g. 800000 for '800k/người'). Sets budget_mode='per_person' automatically."
                    ),
                },
                "budget_mode": {
                    "type": "string",
                    "enum": ["per_person", "total"],
                    "description": "Whether the Prep form budget display is per-person or group total.",
                },
                "available_window": {
                    "type": "string",
                    "description": (
                        "User-stated available date/time window (e.g. 'Cuối tuần này', 'T6–CN', "
                        "'Sáng mai đi · 28/12 – 29/12/2026'). When the user mentions concrete dates "
                        "or departure timing, also pass a concise human-readable `available_window` "
                        "alongside `start_date`/`end_date`."
                    ),
                },
                "theme": {
                    "type": "string",
                    "description": "User-stated travel style / theme (e.g. 'Thư giãn, biển, ẩm thực').",
                },
                "scope": {
                    "type": "string",
                    "enum": ["VACATION", "DAY_HANGOUT"],
                    "description": "Trip scope: 'VACATION' for multi-day/intercity trips, 'DAY_HANGOUT' for same-day local outings.",
                },
                "transit_mode": {
                    "type": "string",
                    "enum": ["FLIGHT", "TRAIN", "INTERCITY_BUS", "NONE"],
                    "description": (
                        "Strict intercity transit enum: 'FLIGHT', 'TRAIN', 'INTERCITY_BUS', or 'NONE'. "
                        "ALWAYS use 'NONE' for self-drive, own motorbike ('xe máy tự có', 'phượt xe máy'), "
                        "own car, or no intercity ticket, and record the exact user detail in `transit_note`."
                    ),
                },
                "transit_note": {
                    "type": "string",
                    "description": "Optional user-stated transit detail preserved verbatim (e.g. 'xe máy tự có', 'Vietnam Airlines').",
                },
                "is_transit_prebooked": {
                    "type": "boolean",
                    "description": "Whether intercity tickets are already booked / paid separately.",
                },
                "group_size": {
                    "type": "integer",
                    "description": "Confirmed number of travelers (1..100).",
                },
                "outbound_time_window": {
                    "type": "string",
                    "description": (
                        "Optional preferred outbound departure/start time window (transport-agnostic: "
                        "applies to flights, trains, buses, motorbike/car, or day hangouts, e.g. '07:30', "
                        "'sáng 08:00-10:00', '14:00')."
                    ),
                },
                "return_time_window": {
                    "type": "string",
                    "description": (
                        "Optional preferred return departure/flight time window on the final day "
                        "(e.g. '15:00', 'chiều 16:00-18:00')."
                    ),
                },
                "flight_trip_type": {
                    "type": "string",
                    "enum": ["ROUND_TRIP", "ONE_WAY"],
                    "description": "Optional flight trip type when transit_mode is FLIGHT: 'ROUND_TRIP' or 'ONE_WAY'.",
                },
                "preferred_airline": {
                    "type": "string",
                    "description": "Optional preferred airline when flying (e.g. 'Vietnam Airlines', 'Vietjet', 'Bamboo').",
                },
                "rooms_count": {
                    "type": "integer",
                    "description": "Optional requested number of hotel/homestay rooms (1..30, e.g. 2 rooms for 4 guests).",
                },
                "hotel_preference": {
                    "type": "string",
                    "description": (
                        "Optional lodging preference stated by the group (e.g. 'khách sạn 4 sao gần biển ~1.5tr/đêm', "
                        "'homestay view núi gần trung tâm')."
                    ),
                },
                "is_hotel_prebooked": {
                    "type": "boolean",
                    "description": "Optional: whether accommodation is already booked separately.",
                },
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
            next_desires["confirmed_facts_updated"] = True
            next_desires["last_updated_facts"] = updated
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
                    data = snapshot.to_compact_dict(include_recent_messages=False)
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
        if draft.title and draft.title.strip():
            desires = dict(state.user_desires or {})
            desires["macro_plan_title"] = draft.title.strip()[:200]
            state.user_desires = desires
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


def _estimate_mode_aware_haversine_route(
    origin_lat: float,
    origin_lng: float,
    dest_lat: float,
    dest_lng: float,
    mode: str,
) -> Dict[str, Any]:
    """Compute a mode-aware Haversine fallback when live directions fail or time out (Issue 72)."""
    straight_km = haversine_km(origin_lat, origin_lng, dest_lat, dest_lng)
    road_km = round(straight_km * 1.25, 2)
    norm_mode = mode.strip().lower()

    if norm_mode == "walking":
        duration_min = max(2, round(road_km * 12))
        transport_mode = TransportMode.WALKING.value
        est_cost = Decimal("0")
    elif norm_mode == "bicycling":
        duration_min = max(3, round((road_km / 15.0) * 60))
        transport_mode = TransportMode.OTHER.value
        est_cost = Decimal("0")
    elif norm_mode == "transit":
        duration_min = max(10, round((road_km / 20.0) * 60) + 10)
        transport_mode = TransportMode.BUS.value
        est_cost = Decimal("10000")
    elif norm_mode == "two_wheeler":
        duration_min = max(4, round((road_km / 28.0) * 60) + 2)
        transport_mode = TransportMode.MOTORBIKE.value
        est_cost = Decimal(str(max(15000, int(round(road_km * 12000, -3)))))
    else:
        duration_min = max(5, round((road_km / 32.0) * 60) + 3)
        transport_mode = TransportMode.TAXI_GRAB.value
        est_cost = Decimal(str(max(30000, int(round(road_km * 15000, -3)))))

    hours, mins = divmod(duration_min, 60)
    dur_text = f"{hours} giờ {mins} phút" if hours else f"{mins} phút"
    return {
        "distance_km": road_km,
        "duration_minutes": duration_min,
        "duration_text": dur_text,
        "static_duration_text": dur_text,
        "summary": "Ước lượng theo khoảng cách đường bộ (dự phòng khi không lấy được chỉ đường trực tiếp)",
        "transport_mode": transport_mode,
        "estimated_transit_cost_vnd": str(est_cost),
        "source": "haversine_fallback",
    }


def build_get_travel_route_tool(
    geo_service: Optional[GeoMasterService] = None,
) -> FunctionTool:
    """Wrap GeoMasterService.compute_route for live mode-specific motorbike/walking/driving directions (Issue 72)."""
    geo = geo_service or GeoMasterService()
    description = (
        "Compute live point-to-point road distance, travel time, and transit estimate between two "
        "places for a specific travel mode: 'two_wheeler' (motorbike — default for Vietnam), "
        "'walking', 'driving', 'bicycling', or 'transit'. Whenever coordinates are known from "
        "room stops or `search_places`, pass `origin_lat`/`origin_lng` and `dest_lat`/`dest_lng` "
        "to skip geocoding hops and maximize accuracy."
    )
    tool_def = format_tool_definition(
        name="get_travel_route",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "origin": {
                    "type": "string",
                    "description": "Origin place name, address, or 'lat,lng' string.",
                },
                "destination": {
                    "type": "string",
                    "description": "Destination place name, address, or 'lat,lng' string.",
                },
                "mode": {
                    "type": "string",
                    "enum": ["two_wheeler", "walking", "driving", "bicycling", "transit"],
                    "description": (
                        "Travel mode: 'two_wheeler' for motorbike, 'walking' for on-foot, "
                        "'driving' for car/taxi, 'bicycling' for bicycle, 'transit' for public transit. "
                        "Defaults to 'two_wheeler'."
                    ),
                },
                "origin_lat": {"type": "number", "description": "Optional origin latitude (skips geocoding)."},
                "origin_lng": {"type": "number", "description": "Optional origin longitude (skips geocoding)."},
                "dest_lat": {"type": "number", "description": "Optional destination latitude (skips geocoding)."},
                "dest_lng": {"type": "number", "description": "Optional destination longitude (skips geocoding)."},
                "near_lat": {"type": "number", "description": "Optional biasing latitude near the trip area."},
                "near_lng": {"type": "number", "description": "Optional biasing longitude near the trip area."},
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
        "Search live flight schedules, durations, per-person & group fares (default VND), layovers, "
        "and booking links via Google Flights / Kiwi (plus optional Vietnam Airlines fare matrix). "
        "Supports 1-100 adults (auto-splitting groups > 9 pax into PNR batches), children, infants, "
        "time-window filters (HH:MM), max_price_vnd, nonstop/max_stops, cabin, and sorting. "
        "Accepts Vietnam/global city names ('Hà Nội', 'Đà Nẵng', 'Tokyo') or 3-letter IATA codes."
    )
    tool_def = format_tool_definition(
        name="search_flights",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "origin": {
                    "type": "string",
                    "description": "Origin city name or 3-letter IATA airport code (e.g. 'Hà Nội' or 'HAN').",
                },
                "destination": {
                    "type": "string",
                    "description": "Destination city name or 3-letter IATA airport code (e.g. 'Đà Nẵng' or 'DAD').",
                },
                "departure_date": {
                    "type": "string",
                    "description": "Departure date in YYYY-MM-DD format.",
                },
                "return_date": {
                    "type": "string",
                    "description": "Optional return date in YYYY-MM-DD format for round-trip fares.",
                },
                "currency": {
                    "type": "string",
                    "description": "Currency code (default 'VND').",
                },
                "adults": {
                    "type": "integer",
                    "description": "Number of adult passengers (1-100; defaults to room group_size or 1).",
                },
                "children": {
                    "type": "integer",
                    "description": "Optional number of child passengers (0-50, default 0).",
                },
                "infants": {
                    "type": "integer",
                    "description": "Optional number of infant passengers (0..adults, default 0).",
                },
                "cabin": {
                    "type": "string",
                    "enum": ["economy", "premium economy", "business", "first"],
                    "description": "Cabin class (default 'economy').",
                },
                "nonstop": {
                    "type": "boolean",
                    "description": "If true, prefer direct nonstop flights.",
                },
                "max_stops": {
                    "type": "integer",
                    "description": "Optional maximum number of stops (0 = direct only, 1 = max 1 stop).",
                },
                "max_price_vnd": {
                    "type": "integer",
                    "description": "Optional max total fare cap in VND.",
                },
                "departure_after": {
                    "type": "string",
                    "description": "Optional earliest departure time in HH:MM (e.g. '07:00').",
                },
                "departure_before": {
                    "type": "string",
                    "description": "Optional latest departure time in HH:MM (e.g. '11:30').",
                },
                "arrival_before": {
                    "type": "string",
                    "description": "Optional latest arrival time in HH:MM (e.g. '14:00').",
                },
                "sort_by": {
                    "type": "string",
                    "enum": ["price", "duration", "departure"],
                    "description": "Sort order (default 'price').",
                },
                "airline_filter": {
                    "type": "string",
                    "description": "Optional airline name/code filter (e.g. 'Vietnam Airlines', 'VietJet', 'VN').",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max flight options to return (1-10, default 5).",
                },
                "include_vna_matrix": {
                    "type": "boolean",
                    "description": "Optional: when return_date is set, also query Vietnam Airlines official round-trip fare matrix.",
                },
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

    @tool(
        name="search_places",
        description=(
            "Search real venues/restaurants/cafes/attractions/hotels via Google Places / GG_Place. "
            "ALWAYS pass an explicit `category` ('ATTRACTION', 'RESTAURANT', 'CAFE', 'HOTEL', "
            "'ENTERTAINMENT', 'SHOPPING') matching the upcoming stop slot. "
            "Supports coordinate-radius nearby mode: pass `center_lat`, `center_lng`, and optional "
            "`radius_meters` (default 2000m) to find venues directly around a confirmed stop. "
            "Returns up to 8 compact verified records with place_id, coordinates, rating, price_level, "
            "and live parsed price when available (set `include_hours=True` only if weekday hours are "
            "needed). Raises an error if the upstream provider fails."
        ),
    )
    async def search_places(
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
        eff_radius = radius_meters or radius_m or (2000 if center_lat is not None else 5000)

        nearby_fn = getattr(places, "search_nearby", None)
        if (
            center_lat is not None
            and center_lng is not None
            and callable(nearby_fn)
        ):
            resp = await nearby_fn(
                lat=float(center_lat),
                lng=float(center_lng),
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

        # Issues 55, 56, 62: Persist category-balanced real POI results in cached_poi_pool
        # so subsequent progressive stops & retries reuse balanced venues without cafe domination.
        if items:
            desires = dict(state.user_desires or {})
            raw_pool = desires.get("cached_poi_pool")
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
            desires["cached_poi_pool"] = balance_poi_pool_by_category(
                pool_list,
                max_total=_CACHED_POI_POOL_MAX_TOTAL,
                max_per_category=_CACHED_POI_POOL_MAX_PER_CATEGORY,
            )
            state.user_desires = desires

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
        resp = await geo.get_place_reviews(place_id, max_pages=1)
        return {
            "place_id": resp.place_id,
            "count": resp.count,
            "snippets": resp.to_llm_compact_snippets(max_items=max(1, min(10, limit))),
        }

    @tool(
        name="search_hotels",
        description=(
            "Search live hotels, resorts, homestays, and villas via Google Hotels / Agoda / iVIVU / Airbnb "
            "(failing open to Google Places if OTA lookup is unavailable). Prefer this tool over "
            "`search_places(category='HOTEL')` for lodging lookup. Returns canonical `place_ref_id` "
            "(`google_hotels:<id>`, `agoda:<id>`, `ivivu:<id>`, `airbnb:<id>`), live nightly/total prices, "
            "room availability snapshots, check-in/out times, amenities, GPS coordinates, and direct booking links. "
            "Supports 1-100 guests, children, up to 30 rooms, `min_stars`, `homestay_only=True` for Airbnb/villas, "
            "and `center_lat`/`center_lng`/`max_distance_km`."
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
            # Issue 91: Cache live OTA hotel listings in state.user_desires["cached_hotel_pool"]
            # so commit_next_stop can accept canonical OTA place_ref_ids directly without flaky Places re-search.
            hotels_list = res.get("hotels") if isinstance(res, dict) else None
            if isinstance(hotels_list, list) and hotels_list:
                desires = dict(state.user_desires or {})
                existing_pool = desires.get("cached_hotel_pool")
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
                desires["cached_hotel_pool"] = list(pool_by_ref.values())[-20:]
                state.user_desires = desires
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
            "Inspect a specific hotel/homestay to fetch live room types, remaining available room "
            "counts, nightly/total prices, verified check-in/out times, amenities, breakfast & refundable flags, "
            "contact phone, official website, multi-OTA booking links, and compact guest reviews. "
            "Pass `agoda_hotel_id` (from `search_hotels`) or `hotel_name` + `destination`."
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
        inspect_hotel,
        build_search_flights_tool(flight_service=flights),
        search_tours,
        get_weather,
        get_exchange_rate,
        build_get_travel_route_tool(geo_service=geo),
    ]


_VN_THOUSAND_DOTS_RE = re.compile(r"^\d{1,3}(?:\.\d{3})+$")
_VN_K_SHORTHAND_RE = re.compile(
    r"^(\d+(?:[.,]\d+)?)\s*(?:k|nghìn|nghin|ngàn|ngan)$",
    re.IGNORECASE,
)
_VN_TR_SHORTHAND_RE = re.compile(
    r"^(\d+(?:[.,]\d+)?)\s*(?:tr|triệu|trieu)$",
    re.IGNORECASE,
)


def _sanitize_decimal_field(raw: Any) -> Any:
    """Clean harmless LLM Decimal quirks (null -> '0', '50k' -> '50000', strip currency/commas) (Issues 46, 50)."""
    if raw is None or raw == "":
        return "0"
    if isinstance(raw, (int, float, Decimal)):
        return raw
    if isinstance(raw, str):
        cleaned = raw.strip()
        if not cleaned:
            return "0"
        if cleaned.lower() in {"miễn phí", "mien phi", "free"}:
            return "0"
        cleaned = re.sub(r"(?:vnđ|vnd|đ|\s)+$", "", cleaned, flags=re.IGNORECASE).strip()
        if not cleaned:
            return "0"
        k_match = _VN_K_SHORTHAND_RE.match(cleaned)
        if k_match:
            val = Decimal(k_match.group(1).replace(",", ".")) * Decimal("1000")
            return str(val.quantize(Decimal("1")))
        tr_match = _VN_TR_SHORTHAND_RE.match(cleaned)
        if tr_match:
            val = Decimal(tr_match.group(1).replace(",", ".")) * Decimal("1000000")
            return str(val.quantize(Decimal("1")))
        if _VN_THOUSAND_DOTS_RE.match(cleaned):
            cleaned = cleaned.replace(".", "")
        else:
            cleaned = cleaned.replace(",", "")
        return cleaned
    return raw


def _parse_iso_dt_for_order(raw: Any) -> tuple[int, float]:
    if isinstance(raw, datetime):
        aware = raw if raw.tzinfo is not None else raw.replace(tzinfo=timezone.utc)
        return (0, aware.timestamp())
    if isinstance(raw, str) and raw.strip():
        text = raw.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
            aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
            return (0, aware.timestamp())
        except ValueError:
            return (1, 0.0)
    return (1, 0.0)


def _normalize_enum_str(raw: Any) -> Any:
    """Normalize harmless whitespace/lowercase casing on enum strings without guessing invalid values (Issue 56)."""
    if isinstance(raw, str):
        cleaned = raw.strip().upper().replace(" ", "_")
        return cleaned if cleaned else raw
    return raw


def _normalize_single_stop_dict(item: Any) -> Any:
    """Sanitize Decimal quirks and enum casing on one stop dict + its nested dishes/candidates/backups."""
    if not isinstance(item, dict):
        return item
    stop_copy = dict(item)
    for enum_key in ("category", "time_slot", "transport_mode", "stop_status"):
        if enum_key in stop_copy:
            stop_copy[enum_key] = _normalize_enum_str(stop_copy.get(enum_key))
    if "slot_title" in stop_copy:
        raw_slot_title = stop_copy.get("slot_title")
        if isinstance(raw_slot_title, str):
            trimmed_st = raw_slot_title.strip()[:120]
            stop_copy["slot_title"] = trimmed_st or None
        elif raw_slot_title is not None:
            stop_copy["slot_title"] = str(raw_slot_title).strip()[:120] or None
    for cost_key in ("estimated_cost", "cost_per_person", "transit_cost"):
        if cost_key in stop_copy:
            stop_copy[cost_key] = _sanitize_decimal_field(stop_copy.get(cost_key))

    # Issue 50: sanitize nested recommended_dishes[*].estimated_price
    raw_dishes = stop_copy.get("recommended_dishes")
    if isinstance(raw_dishes, list):
        cleaned_dishes: List[Any] = []
        for dish in raw_dishes:
            if isinstance(dish, dict):
                dish_copy = dict(dish)
                if "estimated_price" in dish_copy:
                    dish_copy["estimated_price"] = _sanitize_decimal_field(
                        dish_copy.get("estimated_price")
                    )
                cleaned_dishes.append(dish_copy)
            else:
                cleaned_dishes.append(dish)
        stop_copy["recommended_dishes"] = cleaned_dishes

    # Sanitize nested candidate_options and backup_options cost + category casing
    for pool_key in ("candidate_options", "backup_options"):
        raw_pool = stop_copy.get(pool_key)
        if isinstance(raw_pool, list):
            cleaned_pool: List[Any] = []
            for entry in raw_pool:
                if isinstance(entry, dict):
                    entry_copy = dict(entry)
                    if "category" in entry_copy:
                        entry_copy["category"] = _normalize_enum_str(entry_copy.get("category"))
                    if "estimated_cost" in entry_copy:
                        entry_copy["estimated_cost"] = _sanitize_decimal_field(
                            entry_copy.get("estimated_cost")
                        )
                    cleaned_pool.append(entry_copy)
                else:
                    cleaned_pool.append(entry)
            stop_copy[pool_key] = cleaned_pool
    return stop_copy


def _normalize_next_stop_output_payload(output: Any) -> Any:
    """Normalize a single-stop `NextStopCurationOutput` payload before strict Pydantic validation (Issues 55, 56)."""
    if not isinstance(output, dict):
        return output
    normalized = dict(output)
    if "stop" in normalized:
        normalized["stop"] = _normalize_single_stop_dict(normalized.get("stop"))
    return normalized


def _normalize_micro_output_payload(output: Any) -> Any:
    """Normalize LLM order_index numbering, enum casing & harmless Decimal quirks before MicroCurationOutput validation (Issues 46, 50, 56)."""
    if not isinstance(output, dict):
        return output
    normalized = dict(output)
    if "airport_transfer_cost" in normalized:
        normalized["airport_transfer_cost"] = _sanitize_decimal_field(
            normalized.get("airport_transfer_cost")
        )

    raw_stops = normalized.get("stops")
    if isinstance(raw_stops, list):
        cleaned_stops: List[Any] = []
        for idx, item in enumerate(raw_stops):
            if not isinstance(item, dict):
                cleaned_stops.append(item)
                continue
            stop_copy = _normalize_single_stop_dict(item)
            stop_copy["_orig_idx"] = idx
            cleaned_stops.append(stop_copy)

        # Assign monotonic 1..N order_index per day sorted chronologically by start_time
        dict_stops = [s for s in cleaned_stops if isinstance(s, dict)]
        grouped_by_day: Dict[int, List[Dict[str, Any]]] = {}
        for s in dict_stops:
            try:
                day_num = int(s.get("day_number") or 1)
            except (TypeError, ValueError):
                day_num = 1
            grouped_by_day.setdefault(day_num, []).append(s)

        for _day_num, day_items in grouped_by_day.items():
            day_items.sort(
                key=lambda s: (
                    _parse_iso_dt_for_order(s.get("start_time")),
                    int(s.get("order_index") or 0) if str(s.get("order_index") or "").isdigit() else 0,
                    int(s.get("_orig_idx") or 0),
                )
            )
            for monotonic_idx, s in enumerate(day_items, start=1):
                s["order_index"] = monotonic_idx

        for s in dict_stops:
            s.pop("_orig_idx", None)
        normalized["stops"] = cleaned_stops

    return normalized


def _match_cached_hotel_entry(
    state: AgentState,
    stop_dto: PlaceStopDTO,
) -> Optional[Dict[str, Any]]:
    """Match a `StopCategory.HOTEL` stop against live OTA listings cached by `search_hotels` (Issue 91)."""
    if stop_dto.category != StopCategory.HOTEL:
        return None
    raw_pool = (state.user_desires or {}).get("cached_hotel_pool")
    if not isinstance(raw_pool, list) or not raw_pool:
        return None

    ref_clean = (stop_dto.place_ref_id or "").strip()
    ref_lower = ref_clean.lower()
    name_norm = " ".join((stop_dto.place_name or "").strip().lower().split())

    for entry in raw_pool:
        if not isinstance(entry, dict):
            continue
        e_ref = str(entry.get("place_ref_id") or "").strip().lower()
        e_hid = str(entry.get("hotel_id") or "").strip().lower()
        if ref_lower and (ref_lower == e_ref or (e_hid and ref_lower == e_hid)):
            return entry

    if is_ota_hotel_ref_id(ref_clean):
        for entry in raw_pool:
            if not isinstance(entry, dict):
                continue
            e_name = " ".join(str(entry.get("name") or "").strip().lower().split())
            if name_norm and e_name and (name_norm == e_name or name_norm in e_name or e_name in name_norm):
                return entry
    return None


def _hydrate_stop_from_cached_hotel(
    stop_dto: PlaceStopDTO,
    entry: Dict[str, Any],
    state: AgentState,
) -> PlaceStopDTO:
    """Hydrate canonical OTA hotel ref, coordinates, address, check-in/out metadata, and candidates (Issue 91)."""
    canonical_ref = str(entry.get("place_ref_id") or stop_dto.place_ref_id).strip()
    addr = str(entry.get("address") or stop_dto.address or stop_dto.place_name).strip()[:500]
    lat_val = entry.get("lat")
    lng_val = entry.get("lng")
    eff_lat = float(lat_val) if isinstance(lat_val, (int, float)) and -90.0 <= float(lat_val) <= 90.0 else stop_dto.lat
    eff_lng = float(lng_val) if isinstance(lng_val, (int, float)) and -180.0 <= float(lng_val) <= 180.0 else stop_dto.lng

    next_meta = dict(stop_dto.metadata or {})
    if entry.get("provider"):
        next_meta["hotel_provider"] = str(entry["provider"])
    if entry.get("hotel_id"):
        next_meta["hotel_id"] = str(entry["hotel_id"])
    if entry.get("check_in_time"):
        next_meta["check_in_time"] = str(entry["check_in_time"])
    if entry.get("check_out_time"):
        next_meta["check_out_time"] = str(entry["check_out_time"])
    if isinstance(entry.get("check_in_out_is_default"), bool):
        next_meta["check_in_out_is_default"] = entry["check_in_out_is_default"]
    if isinstance(entry.get("amenities"), list) and entry["amenities"]:
        next_meta["amenities"] = [str(a).strip() for a in entry["amenities"] if str(a).strip()][:8]
    if entry.get("price_per_night") is not None:
        next_meta["price_per_night"] = float(entry["price_per_night"])

    # Also hydrate any candidate_options matching cached_hotel_pool entries
    pool_by_ref: Dict[str, Dict[str, Any]] = {}
    pool_by_hid: Dict[str, Dict[str, Any]] = {}
    for p in (state.user_desires or {}).get("cached_hotel_pool") or []:
        if not isinstance(p, dict):
            continue
        if p.get("place_ref_id"):
            pool_by_ref[str(p["place_ref_id"]).strip().lower()] = p
        if p.get("hotel_id"):
            pool_by_hid[str(p["hotel_id"]).strip().lower()] = p

    hydrated_cands: List[CandidateOption] = []
    for cand in stop_dto.candidate_options or []:
        c_key = (cand.place_ref_id or "").strip().lower()
        c_match = pool_by_ref.get(c_key) or pool_by_hid.get(c_key)
        if c_match:
            updates: Dict[str, Any] = {
                "place_ref_id": str(c_match.get("place_ref_id") or cand.place_ref_id),
            }
            if not cand.address and c_match.get("address"):
                updates["address"] = str(c_match["address"])[:500]
            if cand.lat is None and isinstance(c_match.get("lat"), (int, float)):
                updates["lat"] = float(c_match["lat"])
            if cand.lng is None and isinstance(c_match.get("lng"), (int, float)):
                updates["lng"] = float(c_match["lng"])
            hydrated_cands.append(cand.model_copy(update=updates))
        else:
            hydrated_cands.append(cand)

    return stop_dto.model_copy(
        update={
            "place_ref_id": canonical_ref,
            "address": addr,
            "lat": eff_lat,
            "lng": eff_lng,
            "candidate_options": hydrated_cands,
            "metadata": next_meta,
        }
    )


def build_commit_next_stop_tool(
    *,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
    geo_service: Optional[GeoMasterService] = None,
) -> FunctionTool:
    """Validating single-stop commit gate for Progressive Phase 2 Curation (Issues 55, 56, 61, 63)."""
    verifier = map_verifier or MapVerifierService(require_verified_hours=False)
    clustering = geo_clustering or GeoClusteringService(
        geo_service=geo_service or GeoMasterService(),
        category_aware=True,
    )
    valid_categories = ", ".join(c.value for c in StopCategory)
    valid_slots = ", ".join(s.value for s in TimeSlot)
    description = (
        "Validate and commit EXACTLY ONE next chronological `PlanStop` (`NextStopCurationOutput`) "
        "onto AgentState without modifying already-confirmed stops. "
        f"Strict StopCategory enum: [{valid_categories}]. "
        f"Strict TimeSlot enum: [{valid_slots}]. "
        "Runs Tier-1 strict validation, Asia/Ho_Chi_Minh (+07:00) time-slot & chronological guards, "
        "Tier-2 live map check on THIS stop only, Tier-3 category- & OSRM-travel-time-aware "
        "Distance Guard against already-confirmed stops in the same (day_number, half_day), "
        "running-budget check, and pre-populates 2-3 real nearby `candidate_options`."
    )
    tool_def = _build_schema_tool_definition(
        name="commit_next_stop",
        description=description,
        model_cls=NextStopCurationOutput,
    )

    async def _commit_next_stop(state: AgentState, output: Dict[str, Any]) -> Dict[str, Any]:
        if not state.macro_locked:
            raise ValueError("Progressive stop curation requires macro_locked=True.")
        if state.final_locked:
            raise ValueError("Cannot curate new stops because the itinerary is already final-locked.")

        normalized_output = _normalize_next_stop_output_payload(output)
        try:
            draft = NextStopCurationOutput.model_validate(normalized_output)
        except ValidationError as exc:
            concise_errors = [
                f"{'.'.join(str(p) for p in err.get('loc', ()))}: {err.get('msg')}"
                for err in exc.errors()[:6]
            ]
            raise ValueError(
                "Schema validation failed for `commit_next_stop`. "
                f"Allowed StopCategory: [{valid_categories}]; Allowed TimeSlot: [{valid_slots}]. "
                "Fix these exact fields and retry: " + "; ".join(concise_errors)
            ) from exc

        # Issue 114: Enforce requested_target_day deterministically when the user clicked
        # '+ Tìm điểm tiếp theo' on a specific Day tab.
        raw_req_day = (state.user_desires or {}).get("requested_target_day")
        if raw_req_day is not None:
            try:
                req_day_int: Optional[int] = int(raw_req_day)
            except (TypeError, ValueError):
                req_day_int = None
            if req_day_int is not None and req_day_int >= 1 and draft.stop.day_number != req_day_int:
                raise ValueError(
                    f"Day lock violation: the user requested a stop on Day {req_day_int} "
                    f"(requested_target_day={req_day_int}), but you attempted to commit a stop on "
                    f"Day {draft.stop.day_number}. Schedule this stop strictly inside a free "
                    f"non-overlapping window on Day {req_day_int}, or call `ask_user` if Day "
                    f"{req_day_int} genuinely has no valid time window left."
                )

        active_existing = [
            s for s in state.plan_stops if s.stop_status not in _INACTIVE_STOP_STATUSES
        ]
        is_checkout_anchor = (
            draft.stop.category == StopCategory.HOTEL
            and is_fixed_checkout_stop(draft.stop.metadata, draft.stop.slot_title)
        )
        is_grounded_transport = draft.stop.category == StopCategory.TRANSPORT

        # Issue 60 & 95: Enforce trip-wide cross-day place_ref_id uniqueness across ALL active stops,
        # exempting Day N fixed hotel check-out which intentionally reuses the Day 1 hotel place_ref_id.
        if not is_checkout_anchor:
            duplicate_existing = next(
                (s for s in active_existing if s.place_ref_id == draft.stop.place_ref_id),
                None,
            )
            if duplicate_existing is not None:
                raise ValueError(
                    f"Venue '{draft.stop.place_name}' ({draft.stop.place_ref_id}) is already scheduled "
                    f"on Day {duplicate_existing.day_number} (Stop #{duplicate_existing.order_index}). "
                    "Do NOT repeat venues across days — pick a genuinely different real venue for this slot."
                )

        same_day_active = [
            s for s in active_existing if s.day_number == draft.stop.day_number
        ]

        def _is_boundary_anchor(stop_obj: PlaceStopDTO) -> bool:
            if is_fixed_checkout_stop(stop_obj.metadata, stop_obj.slot_title):
                return True
            ov_r = get_overview_role(stop_obj.metadata)
            if ov_r in ("hotel_booking", "return_flight"):
                return True
            return False

        boundary_same_day = [s for s in same_day_active if _is_boundary_anchor(s)]
        non_boundary_same_day = [s for s in same_day_active if not _is_boundary_anchor(s)]

        # Issue 74 & 94: On the very first Day 1 curation of an intercity trip, deterministically
        # construct Mốc #1 (TRANSPORT, SELECTED_AFTER_VOTE) from the pre-computed live route
        # honoring any user-stated `preferred_departure_hhmm` (unless draft.stop is itself Mốc #1 TRANSPORT).
        pending_intercity_route = (
            (state.user_desires or {}).get("pending_intercity_departure_route")
            if len(active_existing) == 0
            and draft.stop.day_number == 1
            and not is_grounded_transport
            else None
        )
        departure_stop: Optional[PlaceStopDTO] = None
        if isinstance(pending_intercity_route, dict) and pending_intercity_route.get("origin_city"):
            dep_duration_min = max(15, int(pending_intercity_route.get("duration_minutes") or 60))
            stop2_start_vn = _to_vn_local(draft.stop.start_time)
            if draft.departure_start_time is not None:
                dep_start_vn = _to_vn_local(draft.departure_start_time)
            else:
                earliest_allowed = datetime.combine(
                    draft.stop.stop_date, time(4, 0), tzinfo=VN_TIMEZONE
                )
                inferred_start = stop2_start_vn - timedelta(minutes=dep_duration_min)
                pref_hhmm = pending_intercity_route.get("preferred_departure_hhmm")
                default_h, default_m = 7, 0
                if isinstance(pref_hhmm, str) and ":" in pref_hhmm:
                    try:
                        p_h, p_m = pref_hhmm.strip().split(":", 1)
                        cand_h, cand_m = int(p_h), int(p_m[:2])
                        if 4 <= cand_h <= 23 and 0 <= cand_m <= 59:
                            default_h, default_m = cand_h, cand_m
                    except ValueError:
                        pass
                default_start = datetime.combine(
                    draft.stop.stop_date, time(default_h, default_m), tzinfo=VN_TIMEZONE
                )
                dep_start_vn = (
                    default_start
                    if isinstance(pref_hhmm, str) and ":" in pref_hhmm and (default_start + timedelta(minutes=dep_duration_min)) <= stop2_start_vn
                    else max(earliest_allowed, min(inferred_start, default_start))
                )
            dep_end_vn = dep_start_vn + timedelta(minutes=dep_duration_min)
            if dep_start_vn.hour < 12:
                dep_slot = TimeSlot.MORNING
            elif dep_start_vn.hour < 18:
                dep_slot = TimeSlot.AFTERNOON
            else:
                dep_slot = TimeSlot.EVENING

            origin_label = str(pending_intercity_route["origin_city"]).strip()
            dest_label = str(
                pending_intercity_route.get("destination") or state.destination or ""
            ).strip()
            dist_km_val = float(pending_intercity_route.get("distance_km") or 0.0)
            dur_text = str(
                pending_intercity_route.get("duration_text") or f"{dep_duration_min} phút"
            )
            raw_tmode = str(pending_intercity_route.get("transport_mode") or "CAR").upper()
            tmode_enum = (
                TransportMode(raw_tmode)
                if raw_tmode in TransportMode._value2member_map_
                else TransportMode.CAR
            )
            raw_olat = pending_intercity_route.get("origin_lat")
            raw_olng = pending_intercity_route.get("origin_lng")
            dep_lat = (
                float(raw_olat)
                if isinstance(raw_olat, (int, float)) and -90.0 <= float(raw_olat) <= 90.0
                else draft.stop.lat
            )
            dep_lng = (
                float(raw_olng)
                if isinstance(raw_olng, (int, float)) and -180.0 <= float(raw_olng) <= 180.0
                else draft.stop.lng
            )
            dep_note = (
                draft.departure_note.strip()[:500]
                if isinstance(draft.departure_note, str) and draft.departure_note.strip()
                else f"Khởi hành từ {origin_label} đi {dest_label} (~{dist_km_val:.1f} km, khoảng {dur_text})."
            )
            departure_stop = PlaceStopDTO(
                day_number=1,
                stop_date=draft.stop.stop_date,
                time_slot=dep_slot,
                order_index=1,
                start_time=dep_start_vn,
                end_time=dep_end_vn,
                duration_minutes=dep_duration_min,
                slot_title="Khởi hành & Di chuyển",
                place_name=f"{origin_label} → {dest_label}"[:255],
                place_ref_id=f"intercity-departure-{state.event_id[:8]}-d1",
                address=f"{origin_label} → {dest_label}"[:500],
                category=StopCategory.TRANSPORT,
                lat=dep_lat,
                lng=dep_lng,
                estimated_cost=Decimal("0"),
                cost_per_person=Decimal("0"),
                transport_mode=tmode_enum,
                transit_duration_minutes=dep_duration_min,
                transit_distance_km=round(dist_km_val, 2),
                transit_cost=Decimal("0"),
                stop_status=StopStatus.SELECTED_AFTER_VOTE,
                is_initial_stop=True,
                is_finalized_stop=False,
                candidate_options=[],
                backup_options=[],
                note=dep_note,
            )
            departure_stop = _validate_stop_local_time_guards(
                departure_stop,
                prev_same_day_stop=None,
                allow_late_night_dining=True,
            )

        next_order_idx = (
            2
            if departure_stop is not None
            else max((s.order_index for s in same_day_active), default=0) + 1
        )
        candidate_stop = draft.stop.model_copy(
            update={
                "order_index": next_order_idx,
                "stop_status": (
                    StopStatus.SELECTED_AFTER_VOTE
                    if is_checkout_anchor
                    else StopStatus.VOTING_OPEN
                ),
                "is_initial_stop": True,
                "is_finalized_stop": False,
            }
        )

        # Issue 61, 74, 95 & 100: Gap-aware Asia/Ho_Chi_Minh (+07:00) chronological & non-overlap guards.
        # Allow filling intra-day free windows BEFORE pre-anchored boundary blocks (e.g., 08:45–14:00 before
        # Day 1 14:00 hotel check-in, or Day N morning before 11:00 check-out / afternoon before return_flight - 90m),
        # while enforcing strict chronological progression within regular stops and zero overlap with any stop!
        cand_end_preview = _to_vn_local(candidate_stop.end_time)

        if departure_stop is not None:
            prev_same_day_stop = departure_stop
        elif non_boundary_same_day:
            # Find boundary blocks strictly AFTER candidate_stop; if inserting in a gap before a boundary,
            # only enforce chronological ordering against non-boundary stops in or before that gap.
            has_boundary_after = any(
                _to_vn_local(b.start_time) >= cand_end_preview for b in boundary_same_day
            )
            if has_boundary_after:
                earlier_non_boundary = [
                    s
                    for s in non_boundary_same_day
                    if _to_vn_local(s.start_time) < cand_end_preview
                ]
                prev_same_day_stop = (
                    max(earlier_non_boundary, key=lambda s: (_normalize_sort_dt(s.end_time), s.order_index))
                    if earlier_non_boundary
                    else None
                )
            else:
                prev_same_day_stop = max(
                    non_boundary_same_day,
                    key=lambda s: (_normalize_sort_dt(s.end_time), s.order_index),
                )
        else:
            prev_same_day_stop = None

        candidate_stop = _validate_stop_local_time_guards(
            candidate_stop,
            prev_same_day_stop=prev_same_day_stop,
            allow_late_night_dining=_user_requested_late_night_dining(state) or is_grounded_transport,
        )

        if same_day_active and not is_checkout_anchor:
            cand_start_vn = _to_vn_local(candidate_stop.start_time)
            cand_end_vn = _to_vn_local(candidate_stop.end_time)
            for existing_s in same_day_active:
                e_start = _to_vn_local(existing_s.start_time)
                e_end = _to_vn_local(existing_s.end_time)
                ov_r = get_overview_role(existing_s.metadata)
                # Enforce 90-minute pre-flight airport check-in buffer before return_flight on Day N
                if ov_r == "return_flight" and not is_grounded_transport:
                    airport_cutoff = e_start - timedelta(minutes=90)
                    if cand_start_vn >= e_start:
                        raise ValueError(
                            f"Cannot schedule '{candidate_stop.place_name}' at {cand_start_vn.strftime('%H:%M')} "
                            f"after the locked return flight ({e_start.strftime('%H:%M')}–{e_end.strftime('%H:%M')} +07:00)."
                        )
                    if cand_end_vn > airport_cutoff:
                        raise ValueError(
                            f"Stop '{candidate_stop.place_name}' ({cand_start_vn.strftime('%H:%M')}–"
                            f"{cand_end_vn.strftime('%H:%M')} +07:00) violates the 90-minute airport check-in buffer "
                            f"before return flight at {e_start.strftime('%H:%M')} (+07:00). "
                            f"End this stop at or before {airport_cutoff.strftime('%H:%M')} (+07:00)."
                        )
                if cand_start_vn < e_end and e_start < cand_end_vn:
                    raise ValueError(
                        f"Time overlap on Day {candidate_stop.day_number}: "
                        f"{cand_start_vn.strftime('%H:%M')}–{cand_end_vn.strftime('%H:%M')} (+07:00) "
                        f"overlaps with existing stop '{existing_s.slot_title or existing_s.place_name}' "
                        f"({e_start.strftime('%H:%M')}–{e_end.strftime('%H:%M')} +07:00). "
                        "Schedule this stop strictly inside a free non-overlapping window."
                    )

        # Tier-2 live map & opening-hours check on THAT 1 destination stop only:
        # - Issue 94: Grounded intercity TRANSPORT legs (outbound/return flights or road legs) bypass MapVerifier.
        # - Issue 95: Fixed Day N HOTEL check-out reuses Day 1 hotel coords & bypasses MapVerifier / Distance Guard.
        # - Issue 91: StopCategory.HOTEL matching cached_hotel_pool accepts canonical OTA hotel IDs directly.
        if is_checkout_anchor:
            day1_hotel = next(
                (
                    s
                    for s in active_existing
                    if s.category == StopCategory.HOTEL
                    and not is_fixed_checkout_stop(s.metadata, s.slot_title)
                ),
                None,
            )
            co_meta = dict(candidate_stop.metadata or {})
            co_meta["fixed_anchor"] = True
            co_meta["is_hotel_checkout"] = True
            co_meta.setdefault("slot_title", "Trả phòng & dọn đồ")
            grounded_stop = candidate_stop.model_copy(
                update={
                    "slot_title": candidate_stop.slot_title or "Trả phòng & dọn đồ",
                    "place_name": day1_hotel.place_name if day1_hotel else candidate_stop.place_name,
                    "place_ref_id": day1_hotel.place_ref_id if day1_hotel else candidate_stop.place_ref_id,
                    "address": day1_hotel.address if day1_hotel else candidate_stop.address,
                    "lat": day1_hotel.lat if day1_hotel else candidate_stop.lat,
                    "lng": day1_hotel.lng if day1_hotel else candidate_stop.lng,
                    "estimated_cost": Decimal("0"),
                    "cost_per_person": Decimal("0"),
                    "transit_cost": Decimal("0"),
                    "stop_status": StopStatus.SELECTED_AFTER_VOTE,
                    "candidate_options": [],
                    "backup_options": [],
                    "metadata": co_meta,
                }
            )
        elif is_grounded_transport:
            # Issue 94 & 97: Keep real per-person flight fare on the stop card (never show "Miễn phí");
            # double-counting is prevented in the running-budget sum below instead of zeroing estimated_cost.
            grounded_stop = candidate_stop.model_copy(
                update={
                    "backup_options": [],
                }
            )
        else:
            ota_hotel_match = _match_cached_hotel_entry(state, candidate_stop)
            if ota_hotel_match is not None:
                grounded_stop = _hydrate_stop_from_cached_hotel(candidate_stop, ota_hotel_match, state)
            else:
                ver = await verifier.verify_stop(candidate_stop, destination=state.destination)
                if not ver.is_verified:
                    reasons = "; ".join(ver.rejection_reasons) or ver.status.value
                    raise ValueError(
                        f"Tier-2 map/opening-hours verification rejected '{candidate_stop.place_name}' "
                        f"({candidate_stop.place_ref_id}) [{ver.status.value}]: {reasons}. "
                        "Choose another real venue from search_places, search_hotels, or cached_poi_pool and retry."
                    )
                grounded_stop = ver.apply_to_stop(candidate_stop)

        # Tier-3 Distance Guard ONLY against already-confirmed/active DESTINATION stops in the same (day_number, half_day)
        # Issues 74, 94, 95, 100 & 113: Exclude StopCategory.TRANSPORT and fixed Day N check-out; preserve
        # chronological start_time order with sequential temp order_index so 2-opt never flips timed stops.
        last_guard_hop = None
        if not is_grounded_transport and not is_checkout_anchor:
            target_bucket = get_half_day_bucket(grounded_stop.time_slot)
            same_half_day_stops, ordered_half_day = _prepare_half_day_guard_stops(
                same_day_active,
                grounded_stop,
            )
            if same_half_day_stops:
                report = await clustering.enforce_distance_guard_async(
                    ordered_half_day,
                    group_size=state.group_size,
                    preserve_chronological_order=True,
                )
                if not report.passed or report.rejected_stops:
                    anchors_str = ", ".join(
                        f"'{s.place_name}' ({s.lat:.4f}, {s.lng:.4f})" for s in same_half_day_stops
                    )
                    violations_text = "; ".join(report.violations)
                    raise ValueError(
                        f"Tier-3 Distance Guard failed for '{grounded_stop.place_name}' "
                        f"[{grounded_stop.category.value}] in Day {grounded_stop.day_number} ({target_bucket}). "
                        f"Existing anchor(s): {anchors_str}. Violations: {violations_text}. "
                        "Keep dining/cafe/shopping stops within <= 2.5 km & <= 20 min, and attractions "
                        "within <= 30 min road time (<= 12 km), or schedule far landmarks as a solo MORNING stop."
                    )
                if report.clusters and report.clusters[-1].hops:
                    last_guard_hop = next(
                        (
                            h
                            for h in reversed(report.clusters[-1].hops)
                            if h.to_place_id == grounded_stop.place_ref_id
                        ),
                        report.clusters[-1].hops[-1],
                    )

        # Derive transit hop metrics from immediately preceding chronological DESTINATION stop on the same day
        cand_start_for_hop = _to_vn_local(grounded_stop.start_time)
        same_day_dest_preceding = [
            s
            for s in same_day_active
            if s.category != StopCategory.TRANSPORT
            and not is_fixed_checkout_stop(s.metadata, s.slot_title)
            and _to_vn_local(s.end_time) <= cand_start_for_hop
        ]
        if same_day_dest_preceding and not is_grounded_transport and not is_checkout_anchor:
            prev_stop = max(same_day_dest_preceding, key=lambda s: (_to_vn_local(s.end_time), s.order_index))
            if (
                last_guard_hop is not None
                and last_guard_hop.from_place_id == prev_stop.place_ref_id
                and last_guard_hop.to_place_id == grounded_stop.place_ref_id
            ):
                hop = last_guard_hop
            else:
                hop = await clustering.estimate_hop_metrics_async(
                    prev_stop,
                    grounded_stop,
                    group_size=state.group_size,
                )
            grounded_stop = grounded_stop.model_copy(
                update={
                    "transport_mode": hop.transport_mode,
                    "transit_duration_minutes": hop.duration_minutes,
                    "transit_distance_km": hop.road_distance_km,
                    "transit_cost": hop.transit_cost,
                }
            )
        elif departure_stop is not None:
            # First destination stop right after Mốc #1: intercity leg is already displayed on Mốc #1
            grounded_stop = grounded_stop.model_copy(
                update={
                    "transit_duration_minutes": 0,
                    "transit_distance_km": 0.0,
                    "transit_cost": Decimal("0"),
                }
            )

        # Pre-populate 2-3 real nearby (<= 2.5 km) votable candidate_options & real backup_options
        if not is_checkout_anchor:
            used_place_ids = {s.place_ref_id for s in active_existing if s.place_ref_id}
            if is_grounded_transport:
                # Keep supplied flight/transit candidate_options verbatim (with start_time/end_time), zero backups
                grounded_stop = grounded_stop.model_copy(update={"backup_options": []})
            else:
                filtered_backups = [
                    b
                    for b in (grounded_stop.backup_options or [])
                    if b.place_ref_id not in used_place_ids
                ]
                grounded_stop = grounded_stop.model_copy(update={"backup_options": filtered_backups})
                ensured_candidates = ensure_real_candidate_options(
                    grounded_stop,
                    excluded_place_ref_ids=used_place_ids,
                )
                grounded_stop = grounded_stop.model_copy(
                    update={"candidate_options": ensured_candidates}
                )
                hotel_or_poi_pool = (
                    state.user_desires.get("cached_hotel_pool")
                    if grounded_stop.category == StopCategory.HOTEL
                    and isinstance(state.user_desires, dict)
                    and state.user_desires.get("cached_hotel_pool")
                    else (
                        state.user_desires.get("cached_poi_pool")
                        if isinstance(state.user_desires, dict)
                        else None
                    )
                )
                ensured_backups = ensure_real_backup_options(
                    grounded_stop,
                    excluded_place_ref_ids=used_place_ids,
                    cached_poi_pool=hotel_or_poi_pool,
                )
                grounded_stop = grounded_stop.model_copy(
                    update={"backup_options": ensured_backups}
                )

        # Running-budget check across already-committed stops + this new stop.
        # Issue 97: Exclude StopCategory.TRANSPORT estimated_cost when `transit_info` already holds
        # intercity transit budget so displaying real flight fares on cards never double-counts budget.
        transit_cost = (
            state.transit_info.total_transit_cost
            if state.transit_info and not state.transit_info.is_prebooked
            else Decimal("0")
        )
        exclude_transport_fares = transit_cost > Decimal("0")
        already_committed_cost = transit_cost + sum(
            (
                (Decimal("0") if (exclude_transport_fares and s.category == StopCategory.TRANSPORT) else s.estimated_cost)
                + s.transit_cost
                for s in active_existing
            ),
            Decimal("0"),
        )
        new_stop_cost_for_budget = (
            Decimal("0")
            if (exclude_transport_fares and grounded_stop.category == StopCategory.TRANSPORT)
            else grounded_stop.estimated_cost
        )
        new_running_cost = (
            already_committed_cost + new_stop_cost_for_budget + grounded_stop.transit_cost
        )
        budget_limit = state.effective_total_budget()
        if (
            budget_limit is not None
            and budget_limit > Decimal("0")
            and new_running_cost > (budget_limit * Decimal("1.05"))
            and not draft.over_budget_warning
        ):
            overrun = new_running_cost - budget_limit
            raise ValueError(
                f"Adding '{grounded_stop.place_name}' brings running total to "
                f"{int(new_running_cost):,} VND, exceeding user budget ({int(budget_limit):,} VND) "
                f"by {int(overrun):,} VND (>5%). Pick a cheaper real venue or set over_budget_warning."
            )

        # Append cleanly without touching existing confirmed stops
        if departure_stop is not None:
            state.plan_stops = [*state.plan_stops, departure_stop, grounded_stop]
        else:
            state.plan_stops = [*state.plan_stops, grounded_stop]
        state.running_cost = new_running_cost
        state.pending_questions = []
        state.missing_fields = []
        state.suggested_options = []
        next_desires = {
            **(state.user_desires or {}),
            "last_curated_stop": grounded_stop.model_dump(mode="json"),
            "is_day_complete": bool(draft.is_day_complete),
            "is_itinerary_complete": bool(draft.is_itinerary_complete),
        }
        if departure_stop is not None:
            next_desires["last_curated_departure_stop"] = departure_stop.model_dump(mode="json")
        state.user_desires = next_desires
        state.messages.append(AgentMessageDTO(role="assistant", content=draft.summary))
        result_payload: Dict[str, Any] = {
            "status": "committed",
            "day_number": grounded_stop.day_number,
            "order_index": grounded_stop.order_index,
            "place_name": grounded_stop.place_name,
            "place_ref_id": grounded_stop.place_ref_id,
            "candidates_count": len(grounded_stop.candidate_options),
            "running_cost": str(new_running_cost),
            "is_day_complete": bool(draft.is_day_complete),
            "is_itinerary_complete": bool(draft.is_itinerary_complete),
            "over_budget_warning": draft.over_budget_warning,
            "summary": draft.summary,
        }
        if departure_stop is not None:
            result_payload["departure_stop"] = {
                "order_index": departure_stop.order_index,
                "place_name": departure_stop.place_name,
                "start_time": departure_stop.start_time.isoformat(timespec="seconds"),
                "end_time": departure_stop.end_time.isoformat(timespec="seconds"),
                "transport_mode": departure_stop.transport_mode.value,
                "distance_km": departure_stop.transit_distance_km,
                "duration_minutes": departure_stop.transit_duration_minutes,
            }
        return result_payload

    return FunctionTool(
        func=_commit_next_stop,
        name="commit_next_stop",
        description=description,
        tool_definition=tool_def,
    )


def build_commit_micro_plan_tool(
    *,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
    geo_service: Optional[GeoMasterService] = None,
) -> FunctionTool:
    """Validating commit gate for Phase 2 Micro Curation (surfaces rejections to LLM)."""
    verifier = map_verifier or MapVerifierService()
    clustering = geo_clustering or GeoClusteringService(
        geo_service=geo_service or GeoMasterService(),
        category_aware=True,
    )
    description = (
        "Validate and commit curated Phase 2 stops (`MicroCurationOutput`) onto AgentState. "
        "Runs Asia/Ho_Chi_Minh (+07:00) time guards, Tier-2 live map & opening-hours verification, "
        "Tier-3 category- & OSRM-travel-time-aware distance guard, and budget ceiling checks. "
        "Returns exact rejection reasons on failure so you can fix specific stops or call `ask_user`."
    )
    tool_def = _build_schema_tool_definition(
        name="commit_micro_plan",
        description=description,
        model_cls=MicroCurationOutput,
    )

    async def _commit_micro_plan(state: AgentState, output: Dict[str, Any]) -> Dict[str, Any]:
        if not state.macro_locked:
            raise ValueError("Phase 2 commit requires macro_locked=True.")
        normalized_output = _normalize_micro_output_payload(output)
        try:
            draft = MicroCurationOutput.model_validate(normalized_output)
        except ValidationError as exc:
            concise_errors = [
                f"{'.'.join(str(p) for p in err.get('loc', ()))}: {err.get('msg')}"
                for err in exc.errors()[:6]
            ]
            raise ValueError(
                "Schema validation failed for `commit_micro_plan`. Fix these exact fields and retry: "
                + "; ".join(concise_errors)
            ) from exc

        # Issue 60: Reject duplicate place_ref_ids across days in bulk commit_micro_plan
        seen_bulk_refs: Dict[str, PlaceStopDTO] = {}
        bulk_dups: List[str] = []
        for s in draft.stops:
            prev_s = seen_bulk_refs.get(s.place_ref_id)
            if prev_s is not None:
                bulk_dups.append(
                    f"'{s.place_name}' ({s.place_ref_id}) repeated on Day {prev_s.day_number} and Day {s.day_number}"
                )
            else:
                seen_bulk_refs[s.place_ref_id] = s
        if bulk_dups:
            raise ValueError(
                "Duplicate venues detected across itinerary stops. Replace repeated stops with "
                "distinct real venues: " + "; ".join(bulk_dups[:5])
            )

        # Issue 61: Enforce Asia/Ho_Chi_Minh (+07:00) date, time-slot, dining-hour & chronological guards
        allow_late_night = _user_requested_late_night_dining(state)
        validated_time_stops: List[PlaceStopDTO] = []
        last_by_day: Dict[int, PlaceStopDTO] = {}
        for stop in sorted(draft.stops, key=lambda s: (s.day_number, s.order_index)):
            checked_stop = _validate_stop_local_time_guards(
                stop,
                prev_same_day_stop=last_by_day.get(stop.day_number),
                allow_late_night_dining=allow_late_night,
            )
            last_by_day[checked_stop.day_number] = checked_stop
            validated_time_stops.append(checked_stop)
        draft = draft.model_copy(update={"stops": validated_time_stops})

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

        # Tier-3 Category- & Travel-Time-Aware Distance Guard (OSRM with Haversine fallback)
        report = await clustering.enforce_distance_guard_async(verified_stops)
        if not report.passed or report.rejected_stops:
            rejected_names = [s.place_name for s in report.rejected_stops]
            violations_text = "; ".join(report.violations)
            raise ValueError(
                "Tier-3 Distance Guard failed (dining/cafe/shopping <= 2.5 km & <= 20 min; "
                "attractions <= 30 min road time & <= 12 km). "
                f"Outliers: {rejected_names}. Violations: {violations_text}. "
                "Search closer venues, schedule far landmarks as a solo MORNING stop, or call `ask_user`."
            )

        ordered_stops = _sort_stops_chronologically(
            list(report.ordered_stops or verified_stops)
        )
        # Issue 54 & 60: pre-populate real votable candidate_options (primary + real nearby backups)
        # excluding venues already scheduled elsewhere in the trip
        all_scheduled_refs = {s.place_ref_id for s in ordered_stops if s.place_ref_id}
        ordered_stops = [
            stop.model_copy(
                update={
                    "candidate_options": ensure_real_candidate_options(
                        stop,
                        excluded_place_ref_ids=all_scheduled_refs - {stop.place_ref_id},
                    )
                }
            )
            for stop in ordered_stops
        ]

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


def _queue_room_ui_broadcast(
    state: AgentState,
    event_type: str,
    payload: Dict[str, Any],
) -> None:
    desires = dict(state.user_desires or {})
    queue = list(desires.get("room_ui_broadcasts") or [])
    queue.append({"event_type": event_type, "payload": payload})
    desires["room_ui_broadcasts"] = queue
    state.user_desires = desires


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
        "Append a genuinely DISTINCT alternative day theme option (opt2, opt3, ...) or edit an "
        "existing option under 'Phần 2 · Chủ đề từng ngày' for a specific day BEFORE Host macro lock "
        "(`macro_locked == False`). Option #1 on every day is ALREADY seeded when "
        "`upsert_macro_proposal` or `commit_macro_plan` ran — so when the user asks to add themes "
        "for each day ('thêm chủ đề cho từng ngày'), you MUST propose a fresh, different alternative "
        "angle/title for group voting rather than repeating Option #1 (duplicate titles are rejected). "
        "By default preserves existing options so members can vote between them. Never locks the plan."
    )
    tool_def = format_tool_definition(
        name="upsert_day_theme_option",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "day_number": {
                    "type": "integer",
                    "description": "1-based day number (e.g. 1 for Ngày 1, 2 for Ngày 2).",
                },
                "theme_title": {
                    "type": "string",
                    "description": (
                        "Concise, DISTINCT alternative theme title for that day (e.g. 'Về với biển' "
                        "or 'Săn mây & Cafe view núi'). Must NOT repeat Option #1's existing title "
                        "unless `replace_option_id` is explicitly provided."
                    ),
                },
                "main_mission": {
                    "type": "string",
                    "description": "Short description of activities/vibe for this day theme option.",
                },
                "proposal_key": {
                    "type": "string",
                    "description": "Target macro direction key (defaults to 'A').",
                },
                "replace_option_id": {
                    "type": "string",
                    "description": "Omit to append a new votable option alongside existing ones; pass an option id only if explicitly asked to overwrite it.",
                },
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


def build_add_stop_candidate_option_tool(
    session_factory: Optional[Callable[[], Any]] = None,
) -> FunctionTool:
    """Guarded tool to append a verified real place into a stop's candidate_options before final_locked (Issues 45, 65)."""
    description = (
        "Insert a real venue (obtained from `search_places` / `get_place_details`) into a target "
        "stop's votable `candidate_options` list for the SAME activity/time slot during detailed "
        "planning (`macro_locked == True` and `final_locked == False`). Automatically preserves the "
        "original AI stop as Candidate #1 AND automatically reopens an already-confirmed "
        "`SELECTED_AFTER_VOTE` stop back to `VOTING_OPEN` so the group can vote and the Host can "
        "re-confirm. Do NOT use this to insert a brand-new activity into a free gap (use "
        "`insert_plan_stop`) or to move an open stop's time (use `update_open_stop`). "
        "NEVER fabricate place_ref_id or coordinates — always call `search_places` first."
    )
    tool_def = format_tool_definition(
        name="add_stop_candidate_option",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "place_name": {"type": "string", "description": "Exact real venue name from search_places."},
                "place_ref_id": {"type": "string", "description": "Exact real place_id from search_places."},
                "category": {
                    "type": "string",
                    "enum": [
                        "ATTRACTION",
                        "RESTAURANT",
                        "CAFE",
                        "HOTEL",
                        "ENTERTAINMENT",
                        "TRANSPORT",
                        "SHOPPING",
                        "OTHER",
                    ],
                    "description": "Venue category.",
                },
                "address": {"type": "string", "description": "Real venue address from search_places."},
                "lat": {"type": "number", "description": "Real latitude from search_places."},
                "lng": {"type": "number", "description": "Real longitude from search_places."},
                "estimated_cost": {"type": "number", "description": "Estimated cost in VND (>= 0)."},
                "reason": {"type": "string", "description": "Short reason why this alternative fits the group."},
                "start_time": {
                    "type": "string",
                    "description": "Optional explicit +07:00 ISO start time for flight/scheduled candidates (e.g. '2027-01-03T09:15:00+07:00').",
                },
                "end_time": {
                    "type": "string",
                    "description": "Optional explicit +07:00 ISO end time for flight/scheduled candidates (e.g. '2027-01-03T10:35:00+07:00').",
                },
                "duration_minutes": {
                    "type": "integer",
                    "description": "Optional duration in minutes for flight/scheduled candidates.",
                },
                "stop_id": {"type": "string", "description": "Target PlanStop UUID if known from get_room_context."},
                "target_place_ref_id": {"type": "string", "description": "Target stop's current place_ref_id."},
                "target_place_name": {"type": "string", "description": "Target stop's current place name."},
                "day_number": {"type": "integer", "description": "Target stop day number (1-based)."},
                "order_index": {"type": "integer", "description": "Target stop order index within the day (1-based)."},
            },
            "required": ["place_name", "place_ref_id"],
        },
    )

    async def add_stop_candidate_option(
        state: AgentState,
        place_name: str,
        place_ref_id: str,
        category: Optional[str] = None,
        address: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        estimated_cost: Optional[float] = None,
        reason: Optional[str] = None,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        duration_minutes: Optional[int] = None,
        stop_id: Optional[str] = None,
        target_place_ref_id: Optional[str] = None,
        target_place_name: Optional[str] = None,
        day_number: Optional[int] = None,
        order_index: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not state.macro_locked:
            raise ValueError(
                "Cannot add stop candidates before the macro plan is locked by the Host."
            )
        if state.final_locked:
            raise ValueError(
                "Cannot add stop candidates because the plan is already final-locked."
            )
        if not place_ref_id or not place_ref_id.strip():
            raise ValueError("place_ref_id is required; call `search_places`, `search_hotels`, or `search_flights` first.")
        if session_factory is None:
            raise ValueError("Database session_factory is required to persist stop candidates.")
        parsed_start = _parse_vn_iso_datetime(start_time, "start_time") if start_time else None
        parsed_end = _parse_vn_iso_datetime(end_time, "end_time") if end_time else None
        async with session_factory() as db_session:
            res = await AgentPlanPersistenceService.add_stop_candidate_option_in_room(
                db_session,
                state.event_id,
                place_name=place_name,
                place_ref_id=place_ref_id,
                category=category,
                address=address,
                lat=lat,
                lng=lng,
                estimated_cost=estimated_cost,
                reason=reason,
                start_time=parsed_start,
                end_time=parsed_end,
                duration_minutes=duration_minutes,
                stop_id=stop_id,
                target_place_ref_id=target_place_ref_id,
                target_place_name=target_place_name,
                day_number=day_number,
                order_index=order_index,
            )
        ws_action = (
            "stop_reopened_with_candidate"
            if res.get("reopened")
            else "stop_candidate_suggested"
        )
        _queue_room_ui_broadcast(
            state,
            "plan:updated",
            {
                "action": ws_action,
                "plan_id": res["plan_id"],
                "stop_id": res["stop_id"],
                "day_number": res.get("day_number"),
                "overview_role": res.get("overview_role"),
                "added_candidate_id": res["added_candidate_id"],
                "reopened": bool(res.get("reopened")),
            },
        )
        return {
            "status": "reopened_and_added" if res.get("reopened") else "added",
            **res,
        }

    return FunctionTool(
        func=add_stop_candidate_option,
        name="add_stop_candidate_option",
        description=description,
        tool_definition=tool_def,
    )


def _parse_vn_iso_datetime(raw: Any, field_name: str) -> datetime:
    """Parse ISO datetime string (or datetime) into an aware Asia/Ho_Chi_Minh (+07:00) datetime."""
    if isinstance(raw, datetime):
        return _to_vn_local(raw)
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"'{field_name}' must be a valid ISO datetime string (YYYY-MM-DDTHH:MM:00+07:00).")
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(
            f"Invalid '{field_name}' value '{raw}'. Use explicit '+07:00' ISO format "
            "such as '2026-12-26T15:30:00+07:00'."
        ) from exc
    return _to_vn_local(dt)


def _db_plan_stop_to_dto(
    row: PlanStop,
    *,
    destination: Optional[str] = None,
) -> PlaceStopDTO:
    """Convert an authoritative SQLAlchemy PlanStop row to PlaceStopDTO for Tier-3 & time checks."""
    day_n = max(1, int(row.day_number or 1))
    order_i = max(1, int(row.order_index or 1))
    stop_d = row.stop_date or date.today()
    start_dt = (
        _to_vn_local(row.start_time)
        if isinstance(row.start_time, datetime)
        else datetime.combine(stop_d, time(9, 0), tzinfo=VN_TIMEZONE)
    )
    dur_min = int(row.duration_minutes or 60)
    if dur_min <= 0:
        dur_min = 60
    end_dt = (
        _to_vn_local(row.end_time)
        if isinstance(row.end_time, datetime)
        else datetime.fromtimestamp(start_dt.timestamp() + dur_min * 60, tz=VN_TIMEZONE)
    )
    if end_dt <= start_dt:
        end_dt = datetime.fromtimestamp(start_dt.timestamp() + dur_min * 60, tz=VN_TIMEZONE)
    slot_enum = (
        row.time_slot
        if isinstance(row.time_slot, TimeSlot)
        else TimeSlot(str(row.time_slot or "MORNING").upper())
    )
    cat_enum = (
        row.category
        if isinstance(row.category, StopCategory)
        else StopCategory(str(row.category or "OTHER").upper())
    )
    status_enum = (
        row.stop_status
        if isinstance(row.stop_status, StopStatus)
        else StopStatus(str(row.stop_status or "VOTING_OPEN").upper())
    )
    tmode_enum = (
        row.transport_mode
        if isinstance(row.transport_mode, TransportMode)
        else TransportMode(str(row.transport_mode or "TAXI_GRAB").upper())
    )
    return PlaceStopDTO(
        day_number=day_n,
        stop_date=stop_d,
        time_slot=slot_enum,
        order_index=order_i,
        start_time=start_dt,
        end_time=end_dt,
        duration_minutes=dur_min,
        slot_title=(
            str(row.metadata_.get("slot_title")).strip()[:120]
            if isinstance(row.metadata_, dict)
            and isinstance(row.metadata_.get("slot_title"), str)
            and row.metadata_.get("slot_title").strip()
            else None
        ),
        place_name=str(row.place_name or "Điểm dừng")[:255],
        place_ref_id=str(row.place_ref_id or row.id)[:255],
        address=str(row.address or destination or "Việt Nam")[:500],
        category=cat_enum,
        lat=float(row.lat) if row.lat is not None else 0.0,
        lng=float(row.lng) if row.lng is not None else 0.0,
        estimated_cost=_to_decimal(row.estimated_cost) or Decimal("0"),
        transport_mode=tmode_enum,
        transit_duration_minutes=int(row.transit_duration_minutes or 0),
        transit_distance_km=float(row.transit_distance_km or 0.0),
        transit_cost=_to_decimal(row.transit_cost) or Decimal("0"),
        stop_status=status_enum,
        selected_candidate_id=row.selected_candidate_id,
        note=row.note,
        metadata=dict(row.metadata_) if isinstance(row.metadata_, dict) else {},
    )


async def _load_active_db_stops(
    session_factory: Callable[[], Any],
    event_id: str,
) -> tuple[Optional[Plan], List[PlanStop]]:
    async with session_factory() as db_session:
        plan_res = await db_session.execute(
            select(Plan)
            .where(Plan.event_id == event_id)
            .order_by(Plan.is_active.desc(), Plan.version_number.desc())
            .limit(1)
        )
        plan = plan_res.scalar_one_or_none()
        if plan is None:
            return None, []
        stops_rows = list(
            (
                await db_session.execute(
                    select(PlanStop)
                    .where(
                        PlanStop.plan_id == plan.id,
                        PlanStop.stop_status.not_in(_INACTIVE_STOP_STATUSES),
                    )
                    .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
                )
            )
            .scalars()
            .all()
        )
        return plan, stops_rows


def _parse_optional_candidates(
    raw_candidates: Optional[List[Dict[str, Any]]],
    *,
    day_number: int,
    fallback_category: StopCategory,
) -> List[CandidateOption]:
    parsed: List[CandidateOption] = []
    if not isinstance(raw_candidates, list):
        return parsed
    for idx, item in enumerate(raw_candidates, start=1):
        if not isinstance(item, dict):
            continue
        cname = str(item.get("place_name") or "").strip()
        cref = str(item.get("place_ref_id") or "").strip()
        if not cname or not cref:
            continue
        raw_cat = _normalize_enum_str(item.get("category"))
        cat_enum = (
            StopCategory(raw_cat)
            if isinstance(raw_cat, str) and raw_cat in StopCategory._value2member_map_
            else fallback_category
        )
        est_cost_dec = _to_decimal(_sanitize_decimal_field(item.get("estimated_cost"))) or Decimal("0")
        dist_val = item.get("distance_km")
        c_start: Optional[datetime] = None
        c_end: Optional[datetime] = None
        if item.get("start_time"):
            try:
                c_start = _parse_vn_iso_datetime(item.get("start_time"), "candidate.start_time")
            except ValueError:
                c_start = None
        if item.get("end_time"):
            try:
                c_end = _parse_vn_iso_datetime(item.get("end_time"), "candidate.end_time")
            except ValueError:
                c_end = None
        raw_dur = item.get("duration_minutes")
        c_dur: Optional[int] = None
        if isinstance(raw_dur, (int, float)) and int(raw_dur) > 0:
            c_dur = int(raw_dur)
        elif c_start is not None and c_end is not None and c_end > c_start:
            c_dur = max(1, int(round((c_end - c_start).total_seconds() / 60)))
        parsed.append(
            CandidateOption(
                candidate_id=str(item.get("candidate_id") or f"cand-d{day_number}-ins-{idx}"),
                place_name=cname[:255],
                place_ref_id=cref[:255],
                category=cat_enum,
                address=str(item["address"]).strip()[:500]
                if isinstance(item.get("address"), str) and item["address"].strip()
                else None,
                lat=float(item["lat"]) if item.get("lat") is not None else None,
                lng=float(item["lng"]) if item.get("lng") is not None else None,
                estimated_cost=float(est_cost_dec),
                distance_km=float(dist_val) if dist_val is not None and float(dist_val) >= 0 else None,
                description=str(item["description"]).strip()[:500]
                if isinstance(item.get("description"), str) and item["description"].strip()
                else None,
                start_time=c_start,
                end_time=c_end,
                duration_minutes=c_dur,
                votes=[],
            )
        )
    return parsed


def _parse_optional_backups(
    raw_backups: Optional[List[Dict[str, Any]]],
    *,
    fallback_category: StopCategory,
) -> List[BackupOption]:
    parsed: List[BackupOption] = []
    if not isinstance(raw_backups, list):
        return parsed
    for idx, item in enumerate(raw_backups, start=2):
        if not isinstance(item, dict):
            continue
        bname = str(item.get("place_name") or "").strip()
        bref = str(item.get("place_ref_id") or "").strip()
        if not bname or not bref:
            continue
        raw_cat = _normalize_enum_str(item.get("category"))
        cat_enum = (
            StopCategory(raw_cat)
            if isinstance(raw_cat, str) and raw_cat in StopCategory._value2member_map_
            else fallback_category
        )
        est_cost_dec = _to_decimal(_sanitize_decimal_field(item.get("estimated_cost"))) or Decimal("0")
        dist_val = float(item.get("distance_km") or 0.0)
        raw_addr = item.get("address")
        parsed_addr = str(raw_addr).strip()[:500] if isinstance(raw_addr, str) and raw_addr.strip() else None
        raw_lat = item.get("lat")
        raw_lng = item.get("lng")
        try:
            parsed_lat = float(raw_lat) if raw_lat is not None else None
            parsed_lng = float(raw_lng) if raw_lng is not None else None
        except (TypeError, ValueError):
            parsed_lat, parsed_lng = None, None
        parsed.append(
            BackupOption(
                option_index=max(2, int(item.get("option_index") or idx)),
                place_name=bname[:255],
                place_ref_id=bref[:255],
                category=cat_enum,
                estimated_cost=float(est_cost_dec),
                distance_km=max(0.0, dist_val),
                address=parsed_addr,
                lat=parsed_lat,
                lng=parsed_lng,
            )
        )
    return parsed


def build_insert_plan_stop_tool(
    session_factory: Optional[Callable[[], Any]] = None,
    *,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
    geo_service: Optional[GeoMasterService] = None,
) -> FunctionTool:
    """Guarded tool to insert a brand-new VOTING_OPEN PlanStop into a free non-overlapping gap (Issue 64)."""
    verifier = map_verifier or MapVerifierService(require_verified_hours=False)
    clustering = geo_clustering or GeoClusteringService(
        geo_service=geo_service or GeoMasterService(),
        category_aware=True,
    )
    description = (
        "Insert a brand-new real `PlanStop` (`stop_status = VOTING_OPEN`, with 2–3 real "
        "`candidate_options`) into a free, non-overlapping time gap on a target day BEFORE final "
        "lock (`macro_locked == True` and `final_locked == False`), e.g. inserting an afternoon "
        "sightseeing stop (`15:30–17:00`) between check-in (`14:00–15:30`) and dinner (`18:00–19:30`). "
        "ALWAYS call `search_places` first to obtain real `place_ref_id`, coordinates, and 1–2 "
        "nearby alternative venues to pass in `candidate_options`. Automatically validates "
        "Asia/Ho_Chi_Minh (+07:00) date/time-slot/pre-dawn guards, non-overlap across the day, "
        "trip-wide cross-day uniqueness, Tier-2 verification, Tier-3 category-/OSRM-aware Distance "
        "Guard against same-half-day neighbors, and re-indexes the day `1..N` chronologically."
    )
    tool_def = format_tool_definition(
        name="insert_plan_stop",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "day_number": {"type": "integer", "description": "1-based day number (e.g. 1)."},
                "stop_date": {
                    "type": "string",
                    "description": "Local YYYY-MM-DD date of this day (optional; inferred from start_time if omitted).",
                },
                "time_slot": {
                    "type": "string",
                    "enum": ["MORNING", "AFTERNOON", "EVENING"],
                    "description": "Time slot matching start_time in +07:00 (MORNING 05:00-12:00, AFTERNOON 11:30-18:00, EVENING 17:30-23:30).",
                },
                "start_time": {
                    "type": "string",
                    "description": "Explicit +07:00 ISO start timestamp (e.g. '2026-12-26T15:30:00+07:00').",
                },
                "end_time": {
                    "type": "string",
                    "description": "Explicit +07:00 ISO end timestamp (e.g. '2026-12-26T17:00:00+07:00').",
                },
                "slot_title": {
                    "type": "string",
                    "description": "Concise 2–6 word Vietnamese activity title for this slot (e.g. 'Tham quan & chụp ảnh', 'Ăn trưa đặc sản', 'Cà phê chiều ngắm mây') — NEVER a venue name.",
                },
                "place_name": {"type": "string", "description": "Exact real venue name from search_places."},
                "place_ref_id": {"type": "string", "description": "Exact real place_id from search_places."},
                "category": {
                    "type": "string",
                    "enum": [
                        "ATTRACTION",
                        "RESTAURANT",
                        "CAFE",
                        "HOTEL",
                        "ENTERTAINMENT",
                        "TRANSPORT",
                        "SHOPPING",
                        "OTHER",
                    ],
                    "description": "Venue category.",
                },
                "address": {"type": "string", "description": "Real venue address from search_places."},
                "lat": {"type": "number", "description": "Real latitude from search_places."},
                "lng": {"type": "number", "description": "Real longitude from search_places."},
                "estimated_cost": {"type": "number", "description": "Estimated total group cost in VND (>= 0)."},
                "overview_role": {
                    "type": "string",
                    "enum": ["outbound_flight", "return_flight", "hotel_booking"],
                    "description": (
                        "Optional Stage 3 Overview logistics role. Pass 'outbound_flight' or 'return_flight' "
                        "when inserting a missing round-trip flight stop (or 'hotel_booking' for lodging) "
                        "so it renders on the Overview ('Tổng Quan') voting tab instead of only Day 1..N."
                    ),
                },
                "note": {"type": "string", "description": "Short helpful description in Vietnamese."},
                "candidate_options": {
                    "type": "array",
                    "description": "Optional list of 2-3 real nearby votable alternatives from search_places (primary venue is automatically preserved as Candidate #1).",
                    "items": {
                        "type": "object",
                        "properties": {
                            "place_name": {"type": "string"},
                            "place_ref_id": {"type": "string"},
                            "category": {"type": "string"},
                            "address": {"type": "string"},
                            "lat": {"type": "number"},
                            "lng": {"type": "number"},
                            "estimated_cost": {"type": "number"},
                            "distance_km": {"type": "number"},
                            "description": {"type": "string"},
                        },
                        "required": ["place_name", "place_ref_id"],
                    },
                },
                "backup_options": {
                    "type": "array",
                    "description": "Optional nearby backup venues (<= 2.5 km) from search_places.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "place_name": {"type": "string"},
                            "place_ref_id": {"type": "string"},
                            "category": {"type": "string"},
                            "estimated_cost": {"type": "number"},
                            "distance_km": {"type": "number"},
                        },
                        "required": ["place_name", "place_ref_id"],
                    },
                },
            },
            "required": [
                "day_number",
                "time_slot",
                "start_time",
                "end_time",
                "place_name",
                "place_ref_id",
                "category",
                "address",
                "lat",
                "lng",
            ],
        },
    )

    async def insert_plan_stop(
        state: AgentState,
        day_number: int,
        time_slot: str,
        start_time: str,
        end_time: str,
        place_name: str,
        place_ref_id: str,
        category: str,
        address: str,
        lat: float,
        lng: float,
        stop_date: Optional[str] = None,
        slot_title: Optional[str] = None,
        estimated_cost: Optional[Any] = 0,
        overview_role: Optional[Literal["outbound_flight", "return_flight", "hotel_booking"]] = None,
        note: Optional[str] = None,
        candidate_options: Optional[List[Dict[str, Any]]] = None,
        backup_options: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        if not state.macro_locked:
            raise ValueError("Cannot insert a new stop before the macro plan is locked by the Host.")
        if state.final_locked:
            raise ValueError("Cannot insert a new stop because the itinerary is already final-locked.")
        if session_factory is None:
            raise ValueError("Database session_factory is required to insert a PlanStop.")

        norm_cat = _normalize_enum_str(category)
        if norm_cat not in StopCategory._value2member_map_:
            raise ValueError(
                f"Invalid category '{category}'. Allowed: {[c.value for c in StopCategory]}."
            )
        cat_enum = StopCategory(norm_cat)

        clean_ref = (place_ref_id or "").strip()
        clean_overview_role = (overview_role or "").strip().lower() or None
        if clean_overview_role not in (None, "outbound_flight", "return_flight", "hotel_booking"):
            raise ValueError(
                "overview_role must be one of 'outbound_flight', 'return_flight', or 'hotel_booking'."
            )
        is_flight_or_transport = cat_enum == StopCategory.TRANSPORT or clean_overview_role in (
            "outbound_flight",
            "return_flight",
        )
        is_ota_hotel_ref = cat_enum == StopCategory.HOTEL and is_ota_hotel_ref_id(clean_ref)
        if not clean_ref or (not is_flight_or_transport and not is_ota_hotel_ref and not is_valid_place_id(clean_ref)):
            raise ValueError(
                f"Invalid `place_ref_id='{place_ref_id}'`. Call `search_places` first and use its exact real `place_id`."
            )

        norm_slot = _normalize_enum_str(time_slot)
        if norm_slot not in TimeSlot._value2member_map_:
            raise ValueError(
                f"Invalid time_slot '{time_slot}'. Allowed: {[s.value for s in TimeSlot]}."
            )
        slot_enum = TimeSlot(norm_slot)

        start_dt = _parse_vn_iso_datetime(start_time, "start_time")
        end_dt = _parse_vn_iso_datetime(end_time, "end_time")
        if end_dt <= start_dt:
            raise ValueError("end_time must be strictly after start_time.")
        duration_min = max(1, int((end_dt - start_dt).total_seconds() // 60))

        parsed_stop_date = (
            date.fromisoformat(stop_date.strip()[:10])
            if isinstance(stop_date, str) and stop_date.strip()
            else start_dt.date()
        )
        cost_dec = _to_decimal(_sanitize_decimal_field(estimated_cost)) or Decimal("0")

        parsed_cands = _parse_optional_candidates(
            candidate_options, day_number=int(day_number), fallback_category=cat_enum
        )
        parsed_backups = _parse_optional_backups(backup_options, fallback_category=cat_enum)

        stop_metadata: Dict[str, Any] = {}
        if isinstance(slot_title, str) and slot_title.strip():
            stop_metadata["slot_title"] = slot_title.strip()[:120]
        if clean_overview_role:
            stop_metadata["overview_role"] = clean_overview_role
            if clean_overview_role == "outbound_flight":
                stop_metadata["flight_leg"] = "outbound"
                stop_metadata["price_unit"] = "per_person"
            elif clean_overview_role == "return_flight":
                stop_metadata["flight_leg"] = "return"
                stop_metadata["price_unit"] = "per_person"
            elif clean_overview_role == "hotel_booking":
                stop_metadata["price_unit"] = "total_stay"

        candidate_dto = PlaceStopDTO(
            day_number=int(day_number),
            stop_date=parsed_stop_date,
            time_slot=slot_enum,
            order_index=1,
            start_time=start_dt,
            end_time=end_dt,
            duration_minutes=duration_min,
            slot_title=(
                slot_title.strip()[:120]
                if isinstance(slot_title, str) and slot_title.strip()
                else None
            ),
            place_name=place_name.strip()[:255],
            place_ref_id=clean_ref[:255],
            address=address.strip()[:500],
            category=cat_enum,
            lat=float(lat),
            lng=float(lng),
            estimated_cost=cost_dec,
            transport_mode=(
                TransportMode.FLIGHT
                if clean_overview_role in ("outbound_flight", "return_flight")
                else TransportMode.TAXI_GRAB
            ),
            stop_status=StopStatus.VOTING_OPEN,
            is_initial_stop=True,
            is_finalized_stop=False,
            candidate_options=parsed_cands,
            backup_options=parsed_backups,
            note=note.strip()[:500] if isinstance(note, str) and note.strip() else None,
            metadata=stop_metadata,
        )

        # Round 8 local +07:00 date, time-slot, and pre-dawn dining guards (mid-day insert: no append-only prev_end)
        candidate_dto = _validate_stop_local_time_guards(
            candidate_dto,
            prev_same_day_stop=None,
            allow_late_night_dining=_user_requested_late_night_dining(state),
        )

        _plan, db_active_stops = await _load_active_db_stops(session_factory, state.event_id)
        existing_dtos = [
            _db_plan_stop_to_dto(row, destination=state.destination) for row in db_active_stops
        ]

        # Trip-wide cross-day place_ref_id uniqueness
        dup = next(
            (s for s in existing_dtos if s.place_ref_id == candidate_dto.place_ref_id),
            None,
        )
        if dup is not None:
            raise ValueError(
                f"Venue '{candidate_dto.place_name}' ({candidate_dto.place_ref_id}) is already scheduled "
                f"on Day {dup.day_number} (Stop #{dup.order_index}). Pick a distinct real venue."
            )

        # Non-overlap check against all active stops on target day_number
        same_day_dtos = [s for s in existing_dtos if s.day_number == candidate_dto.day_number]
        for other in same_day_dtos:
            o_start = _to_vn_local(other.start_time)
            o_end = _to_vn_local(other.end_time)
            if start_dt < o_end and o_start < end_dt:
                raise ValueError(
                    f"Time overlap on Day {candidate_dto.day_number}: requested "
                    f"{start_dt.strftime('%H:%M')}–{end_dt.strftime('%H:%M')} (+07:00) overlaps with "
                    f"Stop #{other.order_index} '{other.place_name}' "
                    f"({o_start.strftime('%H:%M')}–{o_end.strftime('%H:%M')} +07:00). "
                    "Choose a free gap or call `update_open_stop` to shift the conflicting open stop first."
                )

        # Tier-2 live map & opening-hours check (bypass for TRANSPORT / Overview flight legs)
        if is_flight_or_transport or is_ota_hotel_ref:
            grounded_stop = candidate_dto
        else:
            ver = await verifier.verify_stop(candidate_dto, destination=state.destination)
            if not ver.is_verified:
                reasons = "; ".join(ver.rejection_reasons) or ver.status.value
                raise ValueError(
                    f"Tier-2 verification rejected '{candidate_dto.place_name}' "
                    f"({candidate_dto.place_ref_id}) [{ver.status.value}]: {reasons}. "
                    "Pick another real venue from search_places."
                )
            grounded_stop = ver.apply_to_stop(candidate_dto)

        # Tier-3 category-/OSRM-aware Distance Guard against same-(day_number, half_day) DESTINATION neighbors
        # Issues 74 & 113: Exclude StopCategory.TRANSPORT & fixed check-out; preserve chronological order.
        target_bucket = get_half_day_bucket(grounded_stop.time_slot)
        if grounded_stop.category != StopCategory.TRANSPORT and not is_fixed_checkout_stop(
            grounded_stop.metadata, grounded_stop.slot_title
        ):
            same_half_day_neighbors, ordered_half_day = _prepare_half_day_guard_stops(
                same_day_dtos,
                grounded_stop,
            )
            if same_half_day_neighbors:
                report = await clustering.enforce_distance_guard_async(
                    ordered_half_day,
                    group_size=state.group_size,
                    preserve_chronological_order=True,
                )
                if not report.passed or report.rejected_stops:
                    anchors_str = ", ".join(
                        f"'{s.place_name}' ({s.lat:.4f}, {s.lng:.4f})" for s in same_half_day_neighbors
                    )
                    violations_text = "; ".join(report.violations)
                    raise ValueError(
                        f"Tier-3 Distance Guard failed for '{grounded_stop.place_name}' "
                        f"[{grounded_stop.category.value}] in Day {grounded_stop.day_number} ({target_bucket}). "
                        f"Same half-day neighbor(s): {anchors_str}. Violations: {violations_text}."
                    )

        # Compute transit metrics from immediately preceding chronological DESTINATION stop on the same day
        preceding = [
            s
            for s in same_day_dtos
            if s.category != StopCategory.TRANSPORT and _to_vn_local(s.end_time) <= start_dt
        ]
        if preceding:
            prev_stop = max(preceding, key=lambda s: _to_vn_local(s.end_time))
            hop = await clustering.estimate_hop_metrics_async(
                prev_stop,
                grounded_stop,
                group_size=state.group_size,
            )
            grounded_stop = grounded_stop.model_copy(
                update={
                    "transport_mode": hop.transport_mode,
                    "transit_duration_minutes": hop.duration_minutes,
                    "transit_distance_km": hop.road_distance_km,
                    "transit_cost": hop.transit_cost,
                }
            )

        used_place_ids = {s.place_ref_id for s in existing_dtos if s.place_ref_id}
        filtered_backups = [
            b for b in (grounded_stop.backup_options or []) if b.place_ref_id not in used_place_ids
        ]
        grounded_stop = grounded_stop.model_copy(update={"backup_options": filtered_backups})
        ensured_cands = ensure_real_candidate_options(
            grounded_stop, excluded_place_ref_ids=used_place_ids
        )
        grounded_stop = grounded_stop.model_copy(update={"candidate_options": ensured_cands})

        async with session_factory() as db_session:
            res = await AgentPlanPersistenceService.insert_plan_stop_in_room(
                db_session,
                state.event_id,
                grounded_stop,
            )

        _queue_room_ui_broadcast(
            state,
            "plan:updated",
            {
                "action": "stop_inserted",
                "plan_id": res["plan_id"],
                "stop_id": res["stop_id"],
                "day_number": res["day_number"],
                "order_index": res["order_index"],
            },
        )
        return {"status": "inserted", **res}

    return FunctionTool(
        func=insert_plan_stop,
        name="insert_plan_stop",
        description=description,
        tool_definition=tool_def,
    )


def build_update_open_stop_tool(
    session_factory: Optional[Callable[[], Any]] = None,
    *,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
    geo_service: Optional[GeoMasterService] = None,
) -> FunctionTool:
    """Guarded tool to reschedule and/or replace an unconfirmed VOTING_OPEN stop (Issue 64)."""
    verifier = map_verifier or MapVerifierService(require_verified_hours=False)
    clustering = geo_clustering or GeoClusteringService(
        geo_service=geo_service or GeoMasterService(),
        category_aware=True,
    )
    description = (
        "Reschedule (`start_time`/`end_time`/`time_slot`/`slot_title`) and/or replace the "
        "venue/category/cost/`candidate_options` of an unconfirmed `VOTING_OPEN` stop BEFORE "
        "final lock (`macro_locked == True` and `final_locked == False`). On an already-confirmed "
        "`SELECTED_AFTER_VOTE` stop prior to final lock, ALSO allows schedule-time/title-only "
        "updates (`start_time`, `end_time`, `time_slot`, `stop_date`, `slot_title`) while keeping "
        "`SELECTED_AFTER_VOTE` and its confirmed venue untouched (venue/candidate edits on "
        "confirmed stops remain rejected — use `add_stop_candidate_option` or ask the Host to "
        "click 'Mở lại chọn'). Validates +07:00 time guards, non-overlap against neighboring "
        "stops on the day, trip-wide uniqueness, Tier-2/Tier-3 checks, and re-indexes `1..N`."
    )
    tool_def = format_tool_definition(
        name="update_open_stop",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "stop_id": {"type": "string", "description": "Target PlanStop UUID from active_plan_summary.stops."},
                "target_place_ref_id": {"type": "string", "description": "Target stop's current place_ref_id."},
                "target_place_name": {"type": "string", "description": "Target stop's current place name."},
                "day_number": {"type": "integer", "description": "Target stop day number (1-based)."},
                "order_index": {"type": "integer", "description": "Target stop order index within the day (1-based)."},
                "stop_date": {"type": "string", "description": "Optional updated local YYYY-MM-DD date."},
                "time_slot": {
                    "type": "string",
                    "enum": ["MORNING", "AFTERNOON", "EVENING"],
                    "description": "Optional updated time_slot matching start_time in +07:00.",
                },
                "start_time": {
                    "type": "string",
                    "description": "Optional updated explicit +07:00 ISO start timestamp (e.g. '2026-12-26T19:00:00+07:00').",
                },
                "end_time": {
                    "type": "string",
                    "description": "Optional updated explicit +07:00 ISO end timestamp (e.g. '2026-12-26T20:30:00+07:00').",
                },
                "slot_title": {
                    "type": "string",
                    "description": "Optional updated 2–6 word Vietnamese activity title (e.g. 'Check-in nhận phòng', 'Ăn tối địa phương') — NOT a venue name.",
                },
                "place_name": {"type": "string", "description": "Optional new real venue name from search_places."},
                "place_ref_id": {"type": "string", "description": "Optional new real place_id from search_places."},
                "category": {
                    "type": "string",
                    "enum": [
                        "ATTRACTION",
                        "RESTAURANT",
                        "CAFE",
                        "HOTEL",
                        "ENTERTAINMENT",
                        "TRANSPORT",
                        "SHOPPING",
                        "OTHER",
                    ],
                    "description": "Optional updated venue category.",
                },
                "address": {"type": "string", "description": "Optional updated real address."},
                "lat": {"type": "number", "description": "Optional updated real latitude."},
                "lng": {"type": "number", "description": "Optional updated real longitude."},
                "estimated_cost": {"type": "number", "description": "Optional updated total group cost in VND (>= 0)."},
                "note": {"type": "string", "description": "Optional updated Vietnamese note."},
                "candidate_options": {
                    "type": "array",
                    "description": "Optional replacement list of 2-3 real nearby votable candidates (or real flights with start_time/end_time/duration_minutes).",
                    "items": {
                        "type": "object",
                        "properties": {
                            "place_name": {"type": "string"},
                            "place_ref_id": {"type": "string"},
                            "category": {"type": "string"},
                            "address": {"type": "string"},
                            "lat": {"type": "number"},
                            "lng": {"type": "number"},
                            "estimated_cost": {"type": "number"},
                            "distance_km": {"type": "number"},
                            "description": {"type": "string"},
                            "start_time": {"type": "string"},
                            "end_time": {"type": "string"},
                            "duration_minutes": {"type": "integer"},
                        },
                        "required": ["place_name", "place_ref_id"],
                    },
                },
                "backup_options": {
                    "type": "array",
                    "description": "Optional updated backup venues.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "place_name": {"type": "string"},
                            "place_ref_id": {"type": "string"},
                            "category": {"type": "string"},
                            "estimated_cost": {"type": "number"},
                            "distance_km": {"type": "number"},
                        },
                        "required": ["place_name", "place_ref_id"],
                    },
                },
            },
            "required": [],
        },
    )

    async def update_open_stop(
        state: AgentState,
        stop_id: Optional[str] = None,
        target_place_ref_id: Optional[str] = None,
        target_place_name: Optional[str] = None,
        day_number: Optional[int] = None,
        order_index: Optional[int] = None,
        stop_date: Optional[str] = None,
        time_slot: Optional[str] = None,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        slot_title: Optional[str] = None,
        place_name: Optional[str] = None,
        place_ref_id: Optional[str] = None,
        category: Optional[str] = None,
        address: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        estimated_cost: Optional[Any] = None,
        note: Optional[str] = None,
        candidate_options: Optional[List[Dict[str, Any]]] = None,
        backup_options: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        if not state.macro_locked:
            raise ValueError("Cannot update stops before the macro plan is locked by the Host.")
        if state.final_locked:
            raise ValueError("Cannot update open stops because the itinerary is already final-locked.")
        if session_factory is None:
            raise ValueError("Database session_factory is required to update an open PlanStop.")

        _plan, db_active_stops = await _load_active_db_stops(session_factory, state.event_id)
        if not db_active_stops:
            raise ValueError("No active stops exist in this plan.")

        target_row: Optional[PlanStop] = None
        if stop_id:
            target_row = next((s for s in db_active_stops if s.id == stop_id), None)
        if target_row is None and target_place_ref_id:
            target_row = next(
                (s for s in db_active_stops if s.place_ref_id == target_place_ref_id), None
            )
        if target_row is None and day_number is not None and order_index is not None:
            target_row = next(
                (
                    s
                    for s in db_active_stops
                    if s.day_number == day_number and s.order_index == order_index
                ),
                None,
            )
        if target_row is None and target_place_name:
            needle = target_place_name.strip().lower()
            target_row = next(
                (s for s in db_active_stops if needle in (s.place_name or "").lower()),
                None,
            )
        if target_row is None:
            raise ValueError(
                "Could not identify the target stop. Specify stop_id, target_place_ref_id, "
                "target_place_name, or (day_number, order_index)."
            )

        has_venue_or_candidate_change = any(
            val is not None
            for val in (
                place_name,
                place_ref_id,
                address,
                category,
                lat,
                lng,
                estimated_cost,
                candidate_options,
                backup_options,
            )
        )
        if target_row.stop_status == StopStatus.SELECTED_AFTER_VOTE:
            if has_venue_or_candidate_change:
                raise ValueError(
                    f"Stop '{target_row.place_name}' is already confirmed ({target_row.stop_status.value}) "
                    "and venue/candidate changes are blocked via `update_open_stop`. Call "
                    "`add_stop_candidate_option` to add a new alternative and reopen voting, or ask "
                    "the Host to click 'Mở lại chọn'. Schedule-time-only adjustments (`start_time`, "
                    "`end_time`, `time_slot`, `stop_date`, `slot_title`) are allowed while keeping "
                    "the stop confirmed."
                )
        elif target_row.stop_status != StopStatus.VOTING_OPEN:
            raise ValueError(
                f"Stop '{target_row.place_name}' has status ({target_row.stop_status.value}) "
                "and cannot be modified with `update_open_stop`."
            )

        base_dto = _db_plan_stop_to_dto(target_row, destination=state.destination)
        new_start_dt = (
            _parse_vn_iso_datetime(start_time, "start_time")
            if start_time is not None
            else base_dto.start_time
        )
        new_end_dt = (
            _parse_vn_iso_datetime(end_time, "end_time")
            if end_time is not None
            else base_dto.end_time
        )
        if new_end_dt <= new_start_dt:
            raise ValueError("end_time must be strictly after start_time.")
        new_duration_min = max(1, int((new_end_dt - new_start_dt).total_seconds() // 60))

        new_stop_date = (
            date.fromisoformat(stop_date.strip()[:10])
            if isinstance(stop_date, str) and stop_date.strip()
            else (new_start_dt.date() if start_time is not None else base_dto.stop_date)
        )

        new_slot_enum = base_dto.time_slot
        if time_slot is not None:
            norm_slot = _normalize_enum_str(time_slot)
            if norm_slot not in TimeSlot._value2member_map_:
                raise ValueError(
                    f"Invalid time_slot '{time_slot}'. Allowed: {[s.value for s in TimeSlot]}."
                )
            new_slot_enum = TimeSlot(norm_slot)

        new_cat_enum = base_dto.category
        if category is not None:
            norm_cat = _normalize_enum_str(category)
            if norm_cat not in StopCategory._value2member_map_:
                raise ValueError(
                    f"Invalid category '{category}'. Allowed: {[c.value for c in StopCategory]}."
                )
            new_cat_enum = StopCategory(norm_cat)

        venue_changed = any(
            val is not None for val in (place_name, place_ref_id, lat, lng, address)
        )
        new_ref = (place_ref_id.strip() if isinstance(place_ref_id, str) and place_ref_id.strip() else base_dto.place_ref_id)
        is_transport_update = new_cat_enum == StopCategory.TRANSPORT
        is_ota_hotel_update = new_cat_enum == StopCategory.HOTEL and is_ota_hotel_ref_id(new_ref)
        if (
            place_ref_id is not None
            and not is_valid_place_id(new_ref)
            and not (is_transport_update and is_transport_ref_id(new_ref))
            and not is_ota_hotel_update
        ):
            raise ValueError(
                f"Invalid `place_ref_id='{place_ref_id}'`. Call `search_places`, `search_hotels`, or `search_flights` first and use its real ID."
            )

        new_cost_dec = (
            _to_decimal(_sanitize_decimal_field(estimated_cost))
            if estimated_cost is not None
            else base_dto.estimated_cost
        ) or Decimal("0")

        parsed_cands = (
            _parse_optional_candidates(
                candidate_options,
                day_number=base_dto.day_number,
                fallback_category=new_cat_enum,
            )
            if candidate_options is not None
            else None
        )
        parsed_backups = (
            _parse_optional_backups(backup_options, fallback_category=new_cat_enum)
            if backup_options is not None
            else None
        )

        merged_dto = base_dto.model_copy(
            update={
                "stop_date": new_stop_date,
                "time_slot": new_slot_enum,
                "start_time": new_start_dt,
                "end_time": new_end_dt,
                "duration_minutes": new_duration_min,
                "place_name": (
                    place_name.strip()[:255]
                    if isinstance(place_name, str) and place_name.strip()
                    else base_dto.place_name
                ),
                "place_ref_id": new_ref[:255],
                "address": (
                    address.strip()[:500]
                    if isinstance(address, str) and address.strip()
                    else base_dto.address
                ),
                "category": new_cat_enum,
                "lat": float(lat) if lat is not None else base_dto.lat,
                "lng": float(lng) if lng is not None else base_dto.lng,
                "estimated_cost": new_cost_dec,
                "note": (
                    note.strip()[:500]
                    if isinstance(note, str)
                    else base_dto.note
                ),
                "candidate_options": parsed_cands if parsed_cands is not None else base_dto.candidate_options,
                "backup_options": parsed_backups if parsed_backups is not None else base_dto.backup_options,
            }
        )

        # Round 8 local +07:00 date, time-slot, and pre-dawn dining guards
        merged_dto = _validate_stop_local_time_guards(
            merged_dto,
            prev_same_day_stop=None,
            allow_late_night_dining=_user_requested_late_night_dining(state) or is_transport_update,
        )

        other_rows = [s for s in db_active_stops if s.id != target_row.id]
        other_dtos = [_db_plan_stop_to_dto(row, destination=state.destination) for row in other_rows]

        # Trip-wide cross-day uniqueness if place_ref_id changed
        if merged_dto.place_ref_id != base_dto.place_ref_id:
            dup = next(
                (s for s in other_dtos if s.place_ref_id == merged_dto.place_ref_id),
                None,
            )
            if dup is not None:
                raise ValueError(
                    f"Venue '{merged_dto.place_name}' ({merged_dto.place_ref_id}) is already scheduled "
                    f"on Day {dup.day_number} (Stop #{dup.order_index}). Pick a distinct real venue."
                )

        # Non-overlap check against all OTHER active stops on the same day
        other_same_day = [s for s in other_dtos if s.day_number == merged_dto.day_number]
        for other in other_same_day:
            o_start = _to_vn_local(other.start_time)
            o_end = _to_vn_local(other.end_time)
            if new_start_dt < o_end and o_start < new_end_dt:
                raise ValueError(
                    f"Time overlap on Day {merged_dto.day_number}: updated window "
                    f"{new_start_dt.strftime('%H:%M')}–{new_end_dt.strftime('%H:%M')} (+07:00) "
                    f"overlaps with Stop #{other.order_index} '{other.place_name}' "
                    f"({o_start.strftime('%H:%M')}–{o_end.strftime('%H:%M')} +07:00)."
                )

        grounded_dto = merged_dto
        if venue_changed and not is_transport_update:
            ota_match = _match_cached_hotel_entry(state, merged_dto) if new_cat_enum == StopCategory.HOTEL else None
            if ota_match is not None:
                grounded_dto = _hydrate_stop_from_cached_hotel(merged_dto, ota_match, state)
            elif is_ota_hotel_update:
                grounded_dto = merged_dto
            else:
                ver = await verifier.verify_stop(merged_dto, destination=state.destination)
                if not ver.is_verified:
                    reasons = "; ".join(ver.rejection_reasons) or ver.status.value
                    raise ValueError(
                        f"Tier-2 verification rejected '{merged_dto.place_name}' "
                        f"({merged_dto.place_ref_id}) [{ver.status.value}]: {reasons}."
                    )
                grounded_dto = ver.apply_to_stop(merged_dto)

        if (
            (venue_changed or time_slot is not None)
            and grounded_dto.category != StopCategory.TRANSPORT
            and not is_fixed_checkout_stop(grounded_dto.metadata, grounded_dto.slot_title)
        ):
            target_bucket = get_half_day_bucket(grounded_dto.time_slot)
            same_half_day_neighbors, ordered_half_day = _prepare_half_day_guard_stops(
                other_same_day,
                grounded_dto,
            )
            if same_half_day_neighbors:
                report = await clustering.enforce_distance_guard_async(
                    ordered_half_day,
                    group_size=state.group_size,
                    preserve_chronological_order=True,
                )
                if not report.passed or report.rejected_stops:
                    anchors_str = ", ".join(
                        f"'{s.place_name}' ({s.lat:.4f}, {s.lng:.4f})"
                        for s in same_half_day_neighbors
                    )
                    violations_text = "; ".join(report.violations)
                    raise ValueError(
                        f"Tier-3 Distance Guard failed for '{grounded_dto.place_name}' "
                        f"[{grounded_dto.category.value}] in Day {grounded_dto.day_number} ({target_bucket}). "
                        f"Same half-day neighbor(s): {anchors_str}. Violations: {violations_text}."
                    )

        # Recompute transit hop metrics from immediately preceding chronological DESTINATION stop if schedule or venue changed
        updated_tmode: Optional[TransportMode] = None
        updated_tdur: Optional[int] = None
        updated_tdist: Optional[float] = None
        updated_tcost: Optional[Decimal] = None
        if (venue_changed or start_time is not None) and grounded_dto.category != StopCategory.TRANSPORT:
            preceding = [
                s
                for s in other_same_day
                if s.category != StopCategory.TRANSPORT and _to_vn_local(s.end_time) <= new_start_dt
            ]
            if preceding:
                prev_stop = max(preceding, key=lambda s: _to_vn_local(s.end_time))
                hop = await clustering.estimate_hop_metrics_async(
                    prev_stop,
                    grounded_dto,
                    group_size=state.group_size,
                )
                updated_tmode = hop.transport_mode
                updated_tdur = hop.duration_minutes
                updated_tdist = hop.road_distance_km
                updated_tcost = hop.transit_cost

        serialized_cands: Optional[List[Dict[str, Any]]] = None
        if parsed_cands is not None:
            if is_transport_update:
                # Issue 99: Preserve flight candidate_options verbatim (with per-flight times & fares)
                serialized_cands = [c.model_dump(mode="json") for c in parsed_cands]
            else:
                used_other_refs = {s.place_ref_id for s in other_dtos if s.place_ref_id}
                ensured = ensure_real_candidate_options(
                    grounded_dto.model_copy(update={"candidate_options": parsed_cands}),
                    excluded_place_ref_ids=used_other_refs,
                )
                serialized_cands = [c.model_dump(mode="json") for c in ensured]
        elif venue_changed and parsed_backups and not is_transport_update:
            used_other_refs = {s.place_ref_id for s in other_dtos if s.place_ref_id}
            ensured = ensure_real_candidate_options(
                grounded_dto.model_copy(update={"candidate_options": [], "backup_options": parsed_backups}),
                excluded_place_ref_ids=used_other_refs,
            )
            if ensured:
                serialized_cands = [c.model_dump(mode="json") for c in ensured]

        serialized_backups: Optional[List[Dict[str, Any]]] = (
            [b.model_dump(mode="json") for b in parsed_backups]
            if parsed_backups is not None
            else None
        )

        async with session_factory() as db_session:
            res = await AgentPlanPersistenceService.update_open_stop_in_room(
                db_session,
                state.event_id,
                stop_id=target_row.id,
                stop_date=grounded_dto.stop_date,
                start_time=grounded_dto.start_time,
                end_time=grounded_dto.end_time,
                time_slot=grounded_dto.time_slot,
                slot_title=(
                    slot_title.strip()[:120]
                    if isinstance(slot_title, str) and slot_title.strip()
                    else None
                ),
                place_name=grounded_dto.place_name if venue_changed else None,
                place_ref_id=grounded_dto.place_ref_id if venue_changed else None,
                address=grounded_dto.address if venue_changed else None,
                category=grounded_dto.category if category is not None else None,
                lat=grounded_dto.lat if venue_changed else None,
                lng=grounded_dto.lng if venue_changed else None,
                estimated_cost=grounded_dto.estimated_cost if estimated_cost is not None else None,
                note=grounded_dto.note if note is not None else None,
                candidate_options=serialized_cands,
                backup_options=serialized_backups,
                transport_mode=updated_tmode,
                transit_duration_minutes=updated_tdur,
                transit_distance_km=updated_tdist,
                transit_cost=updated_tcost,
            )

        _queue_room_ui_broadcast(
            state,
            "plan:updated",
            {
                "action": "stop_updated",
                "plan_id": res["plan_id"],
                "stop_id": res["stop_id"],
                "day_number": res["day_number"],
                "order_index": res["order_index"],
                "overview_role": res.get("overview_role"),
            },
        )
        return {"status": "updated", **res}

    return FunctionTool(
        func=update_open_stop,
        name="update_open_stop",
        description=description,
        tool_definition=tool_def,
    )


def build_remove_open_stop_tool(
    session_factory: Optional[Callable[[], Any]] = None,
) -> FunctionTool:
    """Guarded Stage 3 chat tool to cancel/remove an unconfirmed VOTING_OPEN stop (Issue 101)."""
    description = (
        "Remove/cancel an unwanted unconfirmed (`VOTING_OPEN` / `INITIAL_PROPOSED`) stop in Stage 3 "
        "(`macro_locked == True`, `final_locked == False`) and re-index remaining stops on that day `1..N`. "
        "Protects Host-confirmed (`SELECTED_AFTER_VOTE`) stops and trip logistics anchors (flights, hotel "
        "booking, luggage drop, hotel checkout). Prefer `update_open_stop` when the user wants to edit/move "
        "a stop instead of cancelling it."
    )
    tool_def = format_tool_definition(
        name="remove_open_stop",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "stop_id": {
                    "type": "string",
                    "description": "Target PlanStop UUID from `active_plan_summary.stops`.",
                },
                "target_place_name": {
                    "type": "string",
                    "description": "Target stop's place_name or slot_title if stop_id is omitted.",
                },
                "target_place_ref_id": {
                    "type": "string",
                    "description": "Target stop's place_ref_id if stop_id is omitted.",
                },
                "day_number": {
                    "type": "integer",
                    "description": "Target stop's 1-based day number (paired with order_index).",
                },
                "order_index": {
                    "type": "integer",
                    "description": "Target stop's 1-based order index on day_number.",
                },
                "reason": {
                    "type": "string",
                    "description": "Brief user-stated reason for removing this stop.",
                },
            },
        },
    )

    async def remove_open_stop(
        state: AgentState,
        stop_id: Optional[str] = None,
        target_place_name: Optional[str] = None,
        target_place_ref_id: Optional[str] = None,
        day_number: Optional[int] = None,
        order_index: Optional[int] = None,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not state.macro_locked:
            raise ValueError("Cannot remove stops before the macro plan is locked by the Host.")
        if state.final_locked:
            raise ValueError("Cannot remove stops because the itinerary is already final-locked.")
        if session_factory is None:
            raise ValueError("Database session_factory is required to remove a PlanStop.")

        async with session_factory() as db_session:
            res = await AgentPlanPersistenceService.remove_plan_stop_in_room(
                db_session,
                state.event_id,
                stop_id=stop_id,
                target_place_ref_id=target_place_ref_id,
                target_place_name=target_place_name,
                day_number=day_number,
                order_index=order_index,
                allow_confirmed=False,
            )

        _queue_room_ui_broadcast(
            state,
            "plan:updated",
            {
                "action": "stop_removed",
                "plan_id": res["plan_id"],
                "stop_id": res["removed_stop_id"],
                "day_number": res["day_number"],
            },
        )
        return {
            "status": "removed",
            "reason": (reason or "").strip() or None,
            **res,
        }

    return FunctionTool(
        func=remove_open_stop,
        name="remove_open_stop",
        description=description,
        tool_definition=tool_def,
    )


def build_adapt_finalized_stop_tool(
    session_factory: Optional[Callable[[], Any]] = None,
    map_verifier: Optional[MapVerifierService] = None,
) -> FunctionTool:
    """Guarded tool for on-trip single-stop adaptation (`v2 FINALIZED -> v3 ONGOING`) from chat (Issue 53)."""
    verifier = map_verifier
    description = (
        "Non-destructively replace ONE stop in a finalized/ongoing itinerary (`final_locked == True`) "
        "by auto-cloning `v2 FINALIZED -> v3 ONGOING` (or updating `v3 ONGOING`), keeping `v2` immutable. "
        "ALWAYS call `search_places` first to get a real verified `new_place_ref_id`, `new_place_name`, "
        "`address`, `lat`, and `lng` within ~2.5 km of the target stop. NEVER fabricate place IDs."
    )
    tool_def = format_tool_definition(
        name="adapt_finalized_stop",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "new_place_name": {"type": "string", "description": "Exact real replacement venue name from search_places."},
                "new_place_ref_id": {"type": "string", "description": "Exact real place_id from search_places."},
                "change_reason": {"type": "string", "description": "Concise human reason for the on-trip change (e.g. 'Trời mưa to, đổi sang quán cafe trong nhà gần đó')."},
                "address": {"type": "string", "description": "Real replacement venue address from search_places."},
                "lat": {"type": "number", "description": "Real latitude from search_places."},
                "lng": {"type": "number", "description": "Real longitude from search_places."},
                "estimated_cost": {"type": "number", "description": "Estimated cost in VND (>= 0)."},
                "category": {
                    "type": "string",
                    "enum": [
                        "ATTRACTION",
                        "RESTAURANT",
                        "CAFE",
                        "HOTEL",
                        "ENTERTAINMENT",
                        "TRANSPORT",
                        "SHOPPING",
                        "OTHER",
                    ],
                    "description": "Replacement venue category.",
                },
                "note": {"type": "string", "description": "Short helpful note about the replacement stop."},
                "stop_id": {"type": "string", "description": "Target active PlanStop UUID from room context."},
                "target_place_ref_id": {"type": "string", "description": "Target stop's current place_ref_id."},
                "target_place_name": {"type": "string", "description": "Target stop's current place name."},
                "day_number": {"type": "integer", "description": "Target stop day number (1-based)."},
                "order_index": {"type": "integer", "description": "Target stop order index within the day (1-based)."},
            },
            "required": ["new_place_name", "new_place_ref_id", "change_reason"],
        },
    )

    async def adapt_finalized_stop(
        state: AgentState,
        new_place_name: str,
        new_place_ref_id: str,
        change_reason: str,
        address: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        estimated_cost: Optional[float] = None,
        category: Optional[str] = None,
        note: Optional[str] = None,
        stop_id: Optional[str] = None,
        target_place_ref_id: Optional[str] = None,
        target_place_name: Optional[str] = None,
        day_number: Optional[int] = None,
        order_index: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not state.final_locked:
            raise ValueError(
                "Cannot run on-trip adaptation because the itinerary is not final-locked yet. "
                "Use `add_stop_candidate_option` during voting instead."
            )
        clean_ref_id = (new_place_ref_id or "").strip()
        if not is_valid_place_id(clean_ref_id):
            raise ValueError(
                f"Invalid `new_place_ref_id='{new_place_ref_id}'`. "
                "Call `search_places` first and copy the exact real `place_id`."
            )

        verified_name = new_place_name.strip()
        verified_ref_id = clean_ref_id
        verified_address = address
        verified_lat = lat
        verified_lng = lng
        if verifier is not None:
            candidate = PlaceCandidateInput(
                place_name=verified_name,
                place_ref_id=verified_ref_id,
                address=verified_address,
                destination=state.destination,
                category=category,
                lat=verified_lat,
                lng=verified_lng,
            )
            ver = await verifier.verify_place(candidate)
            if not ver.is_verified or ver.status not in (
                VerificationStatus.VERIFIED,
                VerificationStatus.UNVERIFIED_HOURS,
            ):
                reasons = "; ".join(ver.rejection_reasons) or ver.status.value
                raise ValueError(
                    f"Tier-2 verification rejected '{verified_name}' [{ver.status.value}]: {reasons}"
                )
            verified_name = ver.verified_name or verified_name
            verified_ref_id = ver.verified_place_id or verified_ref_id
            verified_address = ver.verified_address or verified_address
            verified_lat = ver.verified_lat if ver.verified_lat is not None else verified_lat
            verified_lng = ver.verified_lng if ver.verified_lng is not None else verified_lng

        if session_factory is None:
            raise ValueError("Database session_factory is required to persist on-trip adaptation.")
        async with session_factory() as db_session:
            res = await AgentPlanPersistenceService.adapt_finalized_stop_in_room(
                db_session,
                state.event_id,
                new_place_name=verified_name,
                new_place_ref_id=verified_ref_id,
                change_reason=change_reason,
                address=verified_address,
                lat=verified_lat,
                lng=verified_lng,
                estimated_cost=estimated_cost,
                category=category,
                note=note,
                stop_id=stop_id,
                target_place_ref_id=target_place_ref_id,
                target_place_name=target_place_name,
                day_number=day_number,
                order_index=order_index,
            )
        _queue_room_ui_broadcast(
            state,
            "plan:updated",
            {
                "action": "stop_adapted",
                "plan_id": res["plan_id"],
                "cloned_plan_id": res.get("cloned_plan_id"),
                "version_number": res["version_number"],
                "previous_stop_id": res["previous_stop_id"],
                "new_stop_id": res["new_stop_id"],
            },
        )
        return {
            "status": "adapted",
            **res,
        }

    return FunctionTool(
        func=adapt_finalized_stop,
        name="adapt_finalized_stop",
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
        build_get_current_time_tool(),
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


def build_micro_toolkit(
    *,
    session_factory: Optional[Callable[[], Any]] = None,
    places_service: Optional[GooglePlacesService] = None,
    travel_service: Optional[ExternalTravelService] = None,
    geo_service: Optional[GeoMasterService] = None,
    weather_service: Optional[WeatherService] = None,
    currency_service: Optional[CurrencyService] = None,
    flight_service: Optional[FlightService] = None,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
) -> List[BaseTool]:
    """Phase 2 toolkit: live travel grounding + Tier-2/3 tools + validating commit (`commit_next_stop` & `commit_micro_plan`)."""
    places = places_service or GooglePlacesService()
    geo = geo_service or GeoMasterService()
    verifier = map_verifier or MapVerifierService(
        places_service=places,
        require_verified_hours=False,
    )
    clustering = geo_clustering or GeoClusteringService(
        geo_service=geo,
        category_aware=True,
    )
    return [
        build_get_current_time_tool(),
        build_get_room_context_tool(session_factory),
        *build_read_only_travel_tools(
            places_service=places,
            travel_service=travel_service,
            geo_service=geo,
            weather_service=weather_service,
            currency_service=currency_service,
            flight_service=flight_service,
        ),
        build_verify_place_tool(verifier),
        build_geo_cluster_tool(clustering),
        build_add_stop_candidate_option_tool(session_factory),
        build_ask_user_tool(),
        build_commit_next_stop_tool(map_verifier=verifier, geo_clustering=clustering),
        build_commit_micro_plan_tool(map_verifier=verifier, geo_clustering=clustering),
    ]


def build_next_stop_toolkit(
    *,
    session_factory: Optional[Callable[[], Any]] = None,
    places_service: Optional[GooglePlacesService] = None,
    travel_service: Optional[ExternalTravelService] = None,
    geo_service: Optional[GeoMasterService] = None,
    weather_service: Optional[WeatherService] = None,
    currency_service: Optional[CurrencyService] = None,
    flight_service: Optional[FlightService] = None,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
) -> List[BaseTool]:
    """Focused Phase 2 progressive toolkit exposing ONLY `commit_next_stop` (Issue 55)."""
    places = places_service or GooglePlacesService()
    geo = geo_service or GeoMasterService()
    verifier = map_verifier or MapVerifierService(
        places_service=places,
        require_verified_hours=False,
    )
    clustering = geo_clustering or GeoClusteringService(
        geo_service=geo,
        category_aware=True,
    )
    return [
        build_get_current_time_tool(),
        build_get_room_context_tool(session_factory),
        *build_read_only_travel_tools(
            places_service=places,
            travel_service=travel_service,
            geo_service=geo,
            weather_service=weather_service,
            currency_service=currency_service,
            flight_service=flight_service,
        ),
        build_verify_place_tool(verifier),
        build_geo_cluster_tool(clustering),
        build_ask_user_tool(),
        build_commit_next_stop_tool(map_verifier=verifier, geo_clustering=clustering),
    ]


def build_finalized_toolkit(
    *,
    session_factory: Optional[Callable[[], Any]] = None,
    places_service: Optional[GooglePlacesService] = None,
    geo_service: Optional[GeoMasterService] = None,
    weather_service: Optional[WeatherService] = None,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
) -> List[BaseTool]:
    """Phase 3 toolkit: on-trip weather & nearby indoor adaptation + validating commit."""
    places = places_service or GooglePlacesService()
    geo = geo_service or GeoMasterService()
    verifier = map_verifier or MapVerifierService(
        places_service=places,
        require_verified_hours=False,
    )
    clustering = geo_clustering or GeoClusteringService(geo_service=geo)
    read_tools = {
        t.name: t
        for t in build_read_only_travel_tools(
            places_service=places,
            geo_service=geo,
            weather_service=weather_service,
        )
    }
    return [
        build_get_current_time_tool(),
        build_get_room_context_tool(session_factory),
        read_tools["get_weather"],
        read_tools["search_places"],
        read_tools["get_place_details"],
        read_tools["get_travel_route"],
        build_verify_place_tool(verifier),
        build_geo_cluster_tool(clustering),
        build_ask_user_tool(),
        build_commit_stop_adaptation_tool(map_verifier=verifier),
    ]


def build_chat_qa_toolkit(
    *,
    session_factory: Optional[Callable[[], Any]] = None,
    places_service: Optional[GooglePlacesService] = None,
    travel_service: Optional[ExternalTravelService] = None,
    geo_service: Optional[GeoMasterService] = None,
    weather_service: Optional[WeatherService] = None,
    currency_service: Optional[CurrencyService] = None,
    flight_service: Optional[FlightService] = None,
) -> List[BaseTool]:
    """Read-only toolkit for conversational @TripMate Q&A (zero plan mutation)."""
    read_tools = {
        t.name: t
        for t in build_read_only_travel_tools(
            places_service=places_service,
            travel_service=travel_service,
            geo_service=geo_service,
            weather_service=weather_service,
            currency_service=currency_service,
            flight_service=flight_service,
        )
    }
    return [
        build_get_current_time_tool(),
        build_get_room_context_tool(session_factory),
        build_list_checklist_items_tool(session_factory),
        read_tools["search_places"],
        read_tools["get_place_details"],
        read_tools["get_place_reviews"],
        read_tools["search_hotels"],
        read_tools["inspect_hotel"],
        read_tools["search_flights"],
        read_tools["get_weather"],
        read_tools["get_exchange_rate"],
        read_tools["get_travel_route"],
    ]


# Helper for date/time sanity in tests
def _unused_imports_guard() -> tuple[type[date], type[datetime]]:  # pragma: no cover
    return (date, datetime)
