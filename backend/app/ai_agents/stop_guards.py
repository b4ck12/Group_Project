"""Authoritative stop-validation and target-lookup guards for TripMate AI.

Shared single source of truth used by Stage 3 & Stage 4 stop tools
(`commit_next_stop`, `insert_plan_stop`, `update_open_stop`, `remove_open_stop`,
`add_stop_candidate_option`) and `AgentPlanPersistenceService` so validation
invariants never diverge across entry points.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, TypeVar

from app.ai_agents.grounding.geo_clustering import (
    GeoClusteringService,
    TransitHopMetrics,
    get_half_day_bucket,
)
from app.ai_agents.grounding.map_verifier import MapVerifierService
from app.ai_agents.shared_helpers import normalize_sort_dt, to_vn_datetime
from app.ai_agents.state import AgentState, PlaceStopDTO
from app.models.enums import StopCategory, TimeSlot

StopT = TypeVar("StopT")

OVERVIEW_LOGISTICS_ROLES = ("outbound_flight", "return_flight", "hotel_booking")

_TIME_SLOT_LOCAL_WINDOWS: Dict[TimeSlot, Tuple[int, int, str]] = {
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


def get_overview_role(metadata: Any) -> Optional[str]:
    """Return normalized Stage 3 overview logistics role if present (Issue 100)."""
    if not isinstance(metadata, dict):
        return None
    raw = metadata.get("overview_role")
    if isinstance(raw, str):
        cleaned = raw.strip().lower()
        if cleaned in OVERVIEW_LOGISTICS_ROLES:
            return cleaned
    return None


def is_fixed_checkout_stop(metadata: Any = None, slot_title: Optional[str] = None) -> bool:
    """Return True if stop metadata marks a fixed check-out / non-swappable anchor (Issues 95, 96)."""
    if isinstance(metadata, dict):
        if metadata.get("is_hotel_checkout") or (
            metadata.get("fixed_anchor") and not metadata.get("is_luggage_drop")
        ):
            return True
    if isinstance(slot_title, str) and "trả phòng" in slot_title.lower():
        return True
    return False


def resolve_target_stop(
    stops: Sequence[StopT],
    *,
    stop_id: Optional[str] = None,
    target_place_ref_id: Optional[str] = None,
    target_place_name: Optional[str] = None,
    day_number: Optional[int] = None,
    order_index: Optional[int] = None,
    match_slot_title: bool = False,
    not_found_message: Optional[str] = None,
) -> StopT:
    """Resolve one target stop by `(stop_id | place_ref_id | (day, order) | place_name)`."""
    target: Optional[StopT] = None
    if stop_id:
        target = next((s for s in stops if getattr(s, "id", None) == stop_id), None)
    if target is None and target_place_ref_id:
        target = next(
            (s for s in stops if getattr(s, "place_ref_id", None) == target_place_ref_id),
            None,
        )
    if target is None and day_number is not None and order_index is not None:
        target = next(
            (
                s
                for s in stops
                if int(getattr(s, "day_number", 1) or 1) == int(day_number)
                and int(getattr(s, "order_index", 0) or 0) == int(order_index)
            ),
            None,
        )
    if target is None and target_place_name:
        needle = target_place_name.strip().lower()
        if needle:
            if match_slot_title:
                target = next(
                    (
                        s
                        for s in stops
                        if needle in (getattr(s, "place_name", None) or "").lower()
                        or needle
                        in str(
                            (getattr(s, "metadata_", None) or getattr(s, "metadata", None) or {}).get(
                                "slot_title"
                            )
                            or ""
                        ).lower()
                    ),
                    None,
                )
            else:
                target = next(
                    (s for s in stops if needle in (getattr(s, "place_name", None) or "").lower()),
                    None,
                )
    if target is None:
        raise ValueError(
            not_found_message
            or "Could not identify the target stop. Specify stop_id, target_place_ref_id, "
            "target_place_name, or (day_number, order_index)."
        )
    return target


def user_requested_late_night_dining(state: AgentState) -> bool:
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


def prepare_half_day_guard_stops(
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
        key=lambda s: (normalize_sort_dt(s.start_time), s.order_index),
    )
    sequential = [
        s.model_copy(update={"order_index": idx})
        for idx, s in enumerate(ordered, start=1)
    ]
    return neighbors, sequential


def validate_stop_local_time_guards(
    stop: PlaceStopDTO,
    *,
    prev_same_day_stop: Optional[PlaceStopDTO] = None,
    allow_late_night_dining: bool = False,
) -> PlaceStopDTO:
    """Enforce Asia/Ho_Chi_Minh (+07:00) date, time-slot, dining-hour, and chronological guards (Issue 61)."""
    local_start = to_vn_datetime(stop.start_time)
    local_end = to_vn_datetime(stop.end_time)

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
        prev_end_local = to_vn_datetime(prev_same_day_stop.end_time)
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


def check_trip_wide_place_uniqueness(
    candidate_stop: PlaceStopDTO,
    existing_stops: Sequence[PlaceStopDTO],
    *,
    hint: str = "Pick a distinct real venue.",
) -> None:
    """Reject scheduling a `place_ref_id` that already exists on any active stop in the trip."""
    dup = next(
        (s for s in existing_stops if s.place_ref_id == candidate_stop.place_ref_id),
        None,
    )
    if dup is not None:
        raise ValueError(
            f"Venue '{candidate_stop.place_name}' ({candidate_stop.place_ref_id}) is already scheduled "
            f"on Day {dup.day_number} (Stop #{dup.order_index}). {hint}"
        )


def check_day_time_non_overlap(
    candidate_start: datetime,
    candidate_end: datetime,
    other_same_day_stops: Sequence[Any],
    *,
    day_number: int,
    candidate_place_name: Optional[str] = None,
    is_grounded_transport: bool = False,
    check_return_flight_buffer: bool = False,
    hint: str = "",
) -> None:
    """Reject strict time-window overlaps (and optional 90-min pre-return-flight buffer)."""
    start_vn = to_vn_datetime(candidate_start)
    end_vn = to_vn_datetime(candidate_end)
    if end_vn <= start_vn:
        raise ValueError("end_time must be strictly after start_time.")

    for other in other_same_day_stops:
        o_start_raw = getattr(other, "start_time", None)
        o_end_raw = getattr(other, "end_time", None)
        if o_start_raw is None or o_end_raw is None:
            continue
        o_start = to_vn_datetime(o_start_raw)
        o_end = to_vn_datetime(o_end_raw)

        if check_return_flight_buffer and not is_grounded_transport:
            other_meta = getattr(other, "metadata", None) or getattr(other, "metadata_", None)
            if get_overview_role(other_meta) == "return_flight":
                airport_cutoff = o_start - timedelta(minutes=90)
                label = candidate_place_name or "this stop"
                if start_vn >= o_start:
                    raise ValueError(
                        f"Cannot schedule '{label}' at {start_vn.strftime('%H:%M')} "
                        f"after the locked return flight ({o_start.strftime('%H:%M')}–{o_end.strftime('%H:%M')} +07:00)."
                    )
                if end_vn > airport_cutoff:
                    raise ValueError(
                        f"Stop '{label}' ({start_vn.strftime('%H:%M')}–{end_vn.strftime('%H:%M')} +07:00) "
                        f"violates the 90-minute airport check-in buffer before return flight at "
                        f"{o_start.strftime('%H:%M')} (+07:00). "
                        f"End this stop at or before {airport_cutoff.strftime('%H:%M')} (+07:00)."
                    )

        # Touching boundaries (e.g. 15:30 == 15:30) are allowed; strict interior intersection is rejected.
        if start_vn < o_end and o_start < end_vn:
            other_order = getattr(other, "order_index", None)
            other_name = getattr(other, "slot_title", None) or getattr(other, "place_name", "Stop")
            stop_label = (
                f"Stop #{other_order} '{getattr(other, 'place_name', other_name)}'"
                if other_order is not None and not check_return_flight_buffer
                else f"existing stop '{other_name}'"
            )
            suffix = f" {hint.strip()}" if hint and hint.strip() else ""
            raise ValueError(
                f"Time overlap on Day {day_number}: requested window "
                f"{start_vn.strftime('%H:%M')}–{end_vn.strftime('%H:%M')} (+07:00) overlaps with "
                f"{stop_label} ({o_start.strftime('%H:%M')}–{o_end.strftime('%H:%M')} +07:00).{suffix}"
            )


async def verify_or_hydrate_stop_tier2(
    candidate_stop: PlaceStopDTO,
    *,
    state: AgentState,
    verifier: MapVerifierService,
    allow_ota_hotel_ref: bool = False,
    match_cached_hotel_fn: Optional[Callable[[AgentState, PlaceStopDTO], Optional[Dict[str, Any]]]] = None,
    hydrate_hotel_fn: Optional[Callable[[PlaceStopDTO, Dict[str, Any], AgentState], PlaceStopDTO]] = None,
    rejection_hint: str = "",
) -> PlaceStopDTO:
    """Run Tier-2 live map verification with cached OTA hotel hydration / canonical OTA bypass."""
    if match_cached_hotel_fn is not None and hydrate_hotel_fn is not None:
        ota_match = match_cached_hotel_fn(state, candidate_stop)
        if ota_match is not None:
            return hydrate_hotel_fn(candidate_stop, ota_match, state)
    if allow_ota_hotel_ref:
        return candidate_stop
    ver = await verifier.verify_stop(candidate_stop, destination=state.destination)
    if not ver.is_verified:
        reasons = "; ".join(ver.rejection_reasons) or ver.status.value
        suffix = f" {rejection_hint.strip()}" if rejection_hint and rejection_hint.strip() else ""
        raise ValueError(
            f"Tier-2 map/opening-hours verification rejected '{candidate_stop.place_name}' "
            f"({candidate_stop.place_ref_id}) [{ver.status.value}]: {reasons}.{suffix}"
        )
    return ver.apply_to_stop(candidate_stop)


async def enforce_half_day_distance_guard(
    candidate_stop: PlaceStopDTO,
    same_day_stops: Sequence[PlaceStopDTO],
    *,
    clustering: GeoClusteringService,
    group_size: Optional[int],
    extra_hint: str = "",
) -> Optional[TransitHopMetrics]:
    """Run Tier-3 category-/OSRM-aware Distance Guard against same-(day, half_day) destination neighbors."""
    if candidate_stop.category == StopCategory.TRANSPORT or is_fixed_checkout_stop(
        candidate_stop.metadata, candidate_stop.slot_title
    ):
        return None

    target_bucket = get_half_day_bucket(candidate_stop.time_slot)
    neighbors, ordered_half_day = prepare_half_day_guard_stops(same_day_stops, candidate_stop)
    if not neighbors:
        return None

    report = await clustering.enforce_distance_guard_async(
        ordered_half_day,
        group_size=group_size,
        preserve_chronological_order=True,
    )
    if not report.passed or report.rejected_stops:
        anchors_str = ", ".join(
            f"'{s.place_name}' ({s.lat:.4f}, {s.lng:.4f})" for s in neighbors
        )
        violations_text = "; ".join(report.violations)
        suffix = f" {extra_hint.strip()}" if extra_hint and extra_hint.strip() else ""
        raise ValueError(
            f"Tier-3 Distance Guard failed for '{candidate_stop.place_name}' "
            f"[{candidate_stop.category.value}] in Day {candidate_stop.day_number} ({target_bucket}). "
            f"Same half-day neighbor(s): {anchors_str}. Violations: {violations_text}.{suffix}"
        )

    if report.clusters and report.clusters[-1].hops:
        return next(
            (
                h
                for h in reversed(report.clusters[-1].hops)
                if h.to_place_id == candidate_stop.place_ref_id
            ),
            report.clusters[-1].hops[-1],
        )
    return None


async def compute_preceding_hop_metrics(
    candidate_stop: PlaceStopDTO,
    same_day_stops: Sequence[PlaceStopDTO],
    *,
    clustering: GeoClusteringService,
    group_size: Optional[int],
    exclude_fixed_checkout: bool = False,
    precomputed_hop: Optional[TransitHopMetrics] = None,
) -> Optional[TransitHopMetrics]:
    """Derive transit hop metrics from the immediately preceding chronological destination stop."""
    if candidate_stop.category == StopCategory.TRANSPORT or is_fixed_checkout_stop(
        candidate_stop.metadata, candidate_stop.slot_title
    ):
        return None

    cand_start_vn = to_vn_datetime(candidate_stop.start_time)
    preceding = [
        s
        for s in same_day_stops
        if s.category != StopCategory.TRANSPORT
        and (not exclude_fixed_checkout or not is_fixed_checkout_stop(s.metadata, s.slot_title))
        and to_vn_datetime(s.end_time) <= cand_start_vn
    ]
    if not preceding:
        return None

    prev_stop = max(preceding, key=lambda s: (to_vn_datetime(s.end_time), s.order_index))
    if (
        precomputed_hop is not None
        and precomputed_hop.from_place_id == prev_stop.place_ref_id
        and precomputed_hop.to_place_id == candidate_stop.place_ref_id
    ):
        return precomputed_hop
    return await clustering.estimate_hop_metrics_async(
        prev_stop,
        candidate_stop,
        group_size=group_size,
    )
