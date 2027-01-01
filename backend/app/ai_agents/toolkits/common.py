"""Shared helpers, city coords, POI balancer, hotel hydration, and room context tool."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import logging
import re
from typing import Any, Callable, Dict, List, Optional
import unicodedata

from sqlalchemy import select

from app.ai_agents.context_loader import AgentContextLoader
from app.ai_agents.grounding.map_verifier import haversine_km
from app.ai_agents.persistence import is_ota_hotel_ref_id
from app.ai_agents.shared_helpers import (
    VN_TIMEZONE,  # noqa: F401
    db_plan_stop_to_dto as _db_plan_stop_to_dto,  # noqa: F401
    normalize_sort_dt as _normalize_sort_dt,  # noqa: F401
    parse_vn_iso_datetime as _parse_vn_iso_datetime,  # noqa: F401
    sort_stops_chronologically as _sort_stops_chronologically,  # noqa: F401
    to_decimal as _to_decimal,
    to_vn_datetime as _to_vn_local,  # noqa: F401
)
from app.ai_agents.state import AgentState, PlaceStopDTO
from app.ai_agents.tools import FunctionTool, tool
from app.models.enums import StopCategory, StopStatus, TransportMode
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.schemas.consensus import BackupOption, CandidateOption

logger = logging.getLogger(__name__)

_INACTIVE_STOP_STATUSES = {StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE}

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

    # Ensure lean NextStopInputSchema payloads without order_index/candidate_id validate cleanly
    if stop_copy.get("order_index") is None:
        stop_copy["order_index"] = 1
    for pool_key in ("candidate_options", "backup_options"):
        raw_pool = stop_copy.get(pool_key)
        if isinstance(raw_pool, list):
            cleaned_pool: List[Any] = []
            for idx, entry in enumerate(raw_pool, start=1):
                if isinstance(entry, dict):
                    entry_copy = dict(entry)
                    if pool_key == "candidate_options":
                        if not entry_copy.get("candidate_id"):
                            entry_copy["candidate_id"] = f"cand-d{stop_copy.get('day_number', 1)}-{idx}"
                        raw_dur = entry_copy.get("duration_minutes")
                        if raw_dur is not None:
                            try:
                                if int(raw_dur) <= 0:
                                    entry_copy["duration_minutes"] = None
                            except (TypeError, ValueError):
                                entry_copy["duration_minutes"] = None
                        raw_dist = entry_copy.get("distance_km")
                        if raw_dist is not None:
                            try:
                                if float(raw_dist) < 0:
                                    entry_copy["distance_km"] = 0.0
                            except (TypeError, ValueError):
                                entry_copy["distance_km"] = None
                    elif pool_key == "backup_options":
                        raw_opt_idx = entry_copy.get("option_index")
                        try:
                            parsed_opt_idx = int(raw_opt_idx) if raw_opt_idx is not None else 0
                        except (TypeError, ValueError):
                            parsed_opt_idx = 0
                        if parsed_opt_idx < 2:
                            entry_copy["option_index"] = idx + 1
                        if entry_copy.get("distance_km") is None:
                            entry_copy["distance_km"] = 0.0
                        else:
                            try:
                                entry_copy["distance_km"] = max(0.0, float(entry_copy["distance_km"]))
                            except (TypeError, ValueError):
                                entry_copy["distance_km"] = 0.0
                        if entry_copy.get("estimated_cost") is None:
                            entry_copy["estimated_cost"] = 0.0
                    if "category" in entry_copy:
                        entry_copy["category"] = _normalize_enum_str(entry_copy.get("category"))
                    if "estimated_cost" in entry_copy:
                        sanitized_cost = _sanitize_decimal_field(entry_copy.get("estimated_cost"))
                        entry_copy["estimated_cost"] = (
                            0.0 if (pool_key == "backup_options" and sanitized_cost is None) else sanitized_cost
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


def _match_cached_hotel_entry(
    state: AgentState,
    stop_dto: PlaceStopDTO,
) -> Optional[Dict[str, Any]]:
    """Match a `StopCategory.HOTEL` stop against live OTA listings cached by `search_hotels` (Issue 91)."""
    if stop_dto.category != StopCategory.HOTEL:
        return None
    raw_pool = state.cached_hotel_pool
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
    for p in state.cached_hotel_pool or []:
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



def _queue_room_ui_broadcast(
    state: AgentState,
    event_type: str,
    payload: Dict[str, Any],
) -> None:
    queue = list(state.get_turn_value("room_ui_broadcasts") or [])
    queue.append({"event_type": event_type, "payload": payload})
    state.set_turn_value("room_ui_broadcasts", queue)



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

