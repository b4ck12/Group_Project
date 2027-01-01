"""Stage 3 schedule-context builder and intercity flight/hotel Overview logistics helpers."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, time as dt_time, timedelta
from decimal import Decimal
import logging
import re
from typing import Any, Dict, List, Literal, Optional, Sequence

from app.ai_agents.context_loader import clean_optional_text
from app.ai_agents.grounding.map_verifier import haversine_km
from app.ai_agents.persistence import (
    get_overview_role,
    is_fixed_anchor_stop,
)
from app.ai_agents.shared_helpers import (
    VN_TIMEZONE,
    to_vn_datetime as _to_vn_dt,
)
from app.ai_agents.state import AgentState, PlaceStopDTO
from app.ai_agents.toolkits import (
    _estimate_mode_aware_haversine_route,
    _lookup_city_coords,
    _normalize_city_key,
)
from app.models.enums import EventScope, StopCategory, StopStatus, TimeSlot, TransportMode
from app.schemas.consensus import CandidateOption
from app.services.flight_service import (
    FlightService,
    _VN_AIRPORT_COORDS,
    is_hub_transfer_destination,
    resolve_airport_iata,
)
from app.services.routing_and_reviews_service import GeoMasterService

logger = logging.getLogger(__name__)

_TIME_WINDOW_TOKEN_RE = re.compile(
    r"(?<!\d)(\d{1,2})(?:\s*[:hH]\s*(\d{2})?)(?!\d)"
)


def _parse_time_window_hhmm(
    raw_window: Optional[str],
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Parse user-stated time window into `(preferred_hhmm, departure_after, departure_before)` (Issue 94)."""
    if not raw_window or not isinstance(raw_window, str):
        return None, None, None
    text = raw_window.strip()
    if not text:
        return None, None, None
    lowered = text.lower()

    parsed_mins: List[int] = []
    for match in _TIME_WINDOW_TOKEN_RE.finditer(text):
        h_val = int(match.group(1))
        m_val = int(match.group(2)) if match.group(2) else 0
        if 0 <= h_val <= 23 and 0 <= m_val <= 59:
            # Handle Vietnamese "2h chiều" / "7h tối" -> +12h when unambiguous
            if h_val <= 11 and any(tok in lowered for tok in ("chiều", "chieu", "tối", "toi", "pm")):
                if not any(tok in lowered for tok in ("sáng", "sang", "am")):
                    h_val += 12
            parsed_mins.append(h_val * 60 + m_val)

    def _fmt(total_min: int) -> str:
        clamped = max(0, min(23 * 60 + 59, total_min))
        hh, mm = divmod(clamped, 60)
        return f"{hh:02d}:{mm:02d}"

    if len(parsed_mins) >= 2:
        t1, t2 = parsed_mins[0], parsed_mins[1]
        if t2 < t1:
            t1, t2 = t2, t1
        return _fmt(t1), _fmt(t1), _fmt(t2)
    if len(parsed_mins) == 1:
        t0 = parsed_mins[0]
        return _fmt(t0), _fmt(max(0, t0 - 60)), _fmt(min(23 * 60 + 59, t0 + 120))

    if any(tok in lowered for tok in ("sáng sớm", "sang som", "early morning")):
        return "06:30", "05:00", "08:30"
    if any(tok in lowered for tok in ("sáng", "sang", "morning")):
        return "08:00", "06:00", "11:30"
    if any(tok in lowered for tok in ("trưa", "trua", "noon", "midday")):
        return "11:30", "11:00", "13:30"
    if any(tok in lowered for tok in ("chiều muộn", "chieu muon", "late afternoon")):
        return "16:30", "15:30", "18:30"
    if any(tok in lowered for tok in ("chiều", "chieu", "afternoon")):
        return "14:00", "13:00", "17:30"
    if any(tok in lowered for tok in ("tối", "toi", "evening", "night")):
        return "18:30", "17:30", "22:00"
    return None, None, None


def _build_schedule_context(
    state: AgentState,
    active_stops: Sequence[PlaceStopDTO],
    *,
    requested_target_day: Optional[int] = None,
    remaining_vnd: Optional[Decimal] = None,
) -> Dict[str, Any]:
    """Build a compact, pure-facts multi-day schedule snapshot for Stage 3 curation & QA (Issue 114).

    Emits authoritative DB facts only — zero guessed gap windows or auto-day-jumping heuristics.
    """
    max_theme_day = max((t.day for t in (state.daily_themes or [])), default=1)
    max_stop_day = max((s.day_number for s in active_stops), default=1)
    span_days = (
        int((state.end_date - state.start_date).days) + 1
        if (state.start_date and state.end_date and state.end_date >= state.start_date)
        else 1
    )
    total_days = max(1, max_theme_day, max_stop_day, span_days)

    parsed_req_day: Optional[int] = None
    if requested_target_day is not None:
        try:
            day_val = int(requested_target_day)
            if day_val >= 1:
                parsed_req_day = day_val
                if day_val > total_days:
                    total_days = day_val
        except (TypeError, ValueError):
            parsed_req_day = None

    is_multi_day_trip = total_days >= 2

    desires = state.user_desires or {}
    prep = desires.get("prep_state") if isinstance(desires.get("prep_state"), dict) else {}
    is_hotel_prebooked = bool(
        desires.get("is_hotel_prebooked")
        if isinstance(desires.get("is_hotel_prebooked"), bool)
        else prep.get("isHotelPrebooked", False)
    )
    flight_trip_type = clean_optional_text(
        desires.get("flight_trip_type") or prep.get("flightTripType")
    )
    if flight_trip_type:
        flight_trip_type = flight_trip_type.upper()

    primary_hotel = next(
        (
            s
            for s in active_stops
            if s.category == StopCategory.HOTEL
            and not is_fixed_anchor_stop(s.metadata, s.slot_title)
        ),
        None,
    )
    has_hotel_in_plan = primary_hotel is not None
    has_open_overview_stops = any(
        get_overview_role(s.metadata) is not None
        and s.stop_status in (StopStatus.VOTING_OPEN, StopStatus.INITIAL_PROPOSED)
        for s in active_stops
    )
    has_return_transport_on_final_day = any(
        s.day_number == total_days and s.category == StopCategory.TRANSPORT
        for s in active_stops
    )
    needs_return_transit = bool(
        _is_intercity_trip(state)
        and flight_trip_type != "ONE_WAY"
        and not has_return_transport_on_final_day
    )

    themes_by_day: Dict[int, str] = {}
    summaries_by_day: Dict[int, str] = {}
    for t in state.daily_themes or []:
        if t.theme:
            themes_by_day[t.day] = t.theme
        if t.summary and t.summary.strip() and t.summary.strip() != (t.theme or "").strip():
            summaries_by_day[t.day] = t.summary.strip()

    ref_stop_with_date = next((s for s in active_stops if s.stop_date is not None), None)

    days_list: List[Dict[str, Any]] = []
    for day_num in range(1, total_days + 1):
        day_stops = sorted(
            (s for s in active_stops if s.day_number == day_num),
            key=lambda s: (_to_vn_dt(s.start_time), s.order_index),
        )
        day_date: Optional[str] = None
        if state.start_date is not None:
            day_date = (state.start_date + timedelta(days=day_num - 1)).isoformat()
        elif day_stops and day_stops[0].stop_date is not None:
            day_date = day_stops[0].stop_date.isoformat()
        elif ref_stop_with_date is not None and ref_stop_with_date.stop_date is not None:
            day_date = (
                ref_stop_with_date.stop_date + timedelta(days=day_num - ref_stop_with_date.day_number)
            ).isoformat()

        cat_counts: Dict[str, int] = {}
        compact_stops: List[Dict[str, Any]] = []
        for s in day_stops:
            is_fixed = bool(is_fixed_anchor_stop(s.metadata, s.slot_title))
            ov_role = get_overview_role(s.metadata)
            if not is_fixed:
                cat_key = s.category.value
                cat_counts[cat_key] = cat_counts.get(cat_key, 0) + 1
            start_vn = _to_vn_dt(s.start_time)
            end_vn = _to_vn_dt(s.end_time)
            entry: Dict[str, Any] = {
                "order": s.order_index,
                "time": f"{start_vn.strftime('%H:%M')}–{end_vn.strftime('%H:%M')}",
                "slot": s.time_slot.value,
                "cat": s.category.value,
                "title": s.slot_title or (s.metadata or {}).get("slot_title") or s.place_name,
                "place": s.place_name,
                "ref": s.place_ref_id,
                "lat": round(float(s.lat), 5),
                "lng": round(float(s.lng), 5),
            }
            if s.estimated_cost and s.estimated_cost > Decimal("0"):
                entry["cost"] = str(s.estimated_cost)
            if s.stop_status != StopStatus.SELECTED_AFTER_VOTE:
                entry["status"] = s.stop_status.value
            if is_fixed:
                entry["fixed"] = True
            if ov_role:
                entry["overview_role"] = ov_role
            compact_stops.append(entry)

        day_entry: Dict[str, Any] = {
            "day": day_num,
            "date": day_date,
            "theme": themes_by_day.get(day_num),
            "category_counts": cat_counts,
            "stops": compact_stops,
        }
        if day_num in summaries_by_day:
            day_entry["summary"] = summaries_by_day[day_num]
        days_list.append(day_entry)

    return {
        "requested_target_day": parsed_req_day,
        "target_day_locked": parsed_req_day is not None,
        "total_days": total_days,
        "remaining_budget_vnd": str(remaining_vnd) if remaining_vnd is not None else None,
        "is_multi_day_trip": is_multi_day_trip,
        "has_hotel_in_plan": has_hotel_in_plan,
        "is_hotel_prebooked": is_hotel_prebooked,
        "has_open_overview_stops": has_open_overview_stops,
        "needs_return_transit": needs_return_transit,
        "days": days_list,
    }


def _is_intercity_trip(state: AgentState) -> bool:
    """Return True when the trip travels from a distinct `origin_city` to `destination` (Issue 74)."""
    if state.scope == EventScope.DAY_HANGOUT:
        return False
    origin = (state.origin_city or "").strip()
    dest = (state.destination or "").strip()
    if not origin or not dest:
        return False
    norm_origin = _normalize_city_key(origin)
    norm_dest = _normalize_city_key(dest)
    if not norm_origin or not norm_dest:
        return False
    if norm_origin == norm_dest:
        return False
    # Treat "Hà Nội" vs "TP Hà Nội" as same city, but NOT "Hà Nội" vs "Đường Lâm, Sơn Tây, Hà Nội" if distinct?
    # Guard against exact city aliases ("ha noi" / "hanoi" / "ho chi minh" / "sai gon").
    o_coords = _lookup_city_coords(origin)
    d_coords = _lookup_city_coords(dest)
    if o_coords is not None and d_coords is not None and o_coords == d_coords:
        return False
    return True


def _resolve_intercity_modes(state: AgentState) -> tuple[str, TransportMode]:
    """Map room `transit_info` / `transit_note` into `(compute_route_mode, TransportMode)`."""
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

    if t_mode == "FLIGHT":
        return "driving", TransportMode.FLIGHT
    if t_mode == "TRAIN":
        return "transit", TransportMode.TRAIN
    if t_mode == "INTERCITY_BUS":
        return "driving", TransportMode.BUS
    if any(k in note_text for k in ("xe máy", "xe may", "motorbike", "phượt", "phuot", "motor")):
        return "two_wheeler", TransportMode.MOTORBIKE
    if any(k in note_text for k in ("limousine", "xe khách", "xe khach", "bus")):
        return "driving", TransportMode.BUS
    return "driving", TransportMode.CAR


def _flight_dep_minutes(fl: Dict[str, Any]) -> Optional[int]:
    dep_t = str(fl.get("departure_time") or "").strip()
    if ":" not in dep_t:
        return None
    try:
        h_str, m_str = dep_t.split(":", 1)
        h_val, m_val = int(h_str), int(m_str[:2])
        if 0 <= h_val <= 23 and 0 <= m_val <= 59:
            return h_val * 60 + m_val
    except ValueError:
        return None
    return None


def _flight_price_sort_key(fl: Dict[str, Any]) -> float:
    for key in ("price_per_person", "price"):
        val = fl.get(key)
        if isinstance(val, (int, float)) and val > 0:
            return float(val)
    return float("inf")


def _serialize_flight_candidate_dict(f: Dict[str, Any]) -> Dict[str, Any]:
    dep_t = str(f.get("departure_time") or "").strip()
    arr_t = str(f.get("arrival_time") or "").strip()
    return {
        "airlines": list(f.get("airlines") or []),
        "flight_numbers": list(f.get("flight_numbers") or []),
        "origin": f.get("origin"),
        "destination": f.get("destination"),
        "departure_date": f.get("departure_date"),
        "departure_time": dep_t or None,
        "arrival_date": f.get("arrival_date"),
        "arrival_time": arr_t or None,
        "duration_minutes": f.get("duration_minutes"),
        "duration_text": f.get("duration_text"),
        "stops": f.get("stops"),
        "price": f.get("price"),
        "price_per_person": f.get("price_per_person"),
        "currency": f.get("currency", "VND"),
        "booking_link": f.get("booking_link") or "",
    }


def _select_distinct_flight_candidates(
    flights_list: Sequence[Dict[str, Any]],
    *,
    max_items: int = 3,
    diversify_time_buckets: bool = False,
    leg: str = "outbound",
    preferred_airline: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Select up to `max_items` distinct real flight schedules with optional time-bucket diversification & airline priority (Issues 94, 99)."""
    deduped: List[Dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    for f in flights_list:
        if not isinstance(f, dict):
            continue
        airlines_label = ", ".join(str(a).strip() for a in (f.get("airlines") or []) if str(a).strip())
        dep_t = str(f.get("departure_time") or "").strip()
        arr_t = str(f.get("arrival_time") or "").strip()
        key = (airlines_label.lower(), dep_t, arr_t)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        deduped.append(_serialize_flight_candidate_dict(f))

    if not deduped:
        return []

    # Prioritize matching preferred_airline when >= 2 matching flights exist; fail open otherwise
    pref_clean = (preferred_airline or "").strip().lower()
    working_pool = deduped
    if pref_clean:
        matched = [
            item
            for item in deduped
            if any(pref_clean in str(a).lower() for a in (item.get("airlines") or []))
        ]
        if len(matched) >= 2:
            working_pool = matched

    if not diversify_time_buckets or len(working_pool) <= max_items:
        return working_pool[:max_items]

    if leg == "return":
        # Avoid dawn 06:00 returns: midday/early afternoon, late afternoon, evening
        buckets: List[tuple[int, int]] = [
            (11 * 60 + 30, 15 * 60),
            (15 * 60, 18 * 60 + 30),
            (18 * 60 + 30, 22 * 60 + 30),
        ]
    else:
        # Outbound spread: early morning (<08:30), comfortable late morning (08:30-12:00), afternoon (12:00-18:00)
        buckets = [
            (0, 8 * 60 + 30),
            (8 * 60 + 30, 12 * 60),
            (12 * 60, 18 * 60),
        ]

    chosen: List[Dict[str, Any]] = []
    chosen_ids: set[int] = set()

    for b_start, b_end in buckets:
        in_bucket = [
            (idx, item)
            for idx, item in enumerate(working_pool)
            if idx not in chosen_ids
            and (dm := _flight_dep_minutes(item)) is not None
            and b_start <= dm < b_end
        ]
        if in_bucket:
            best_idx, best_item = min(in_bucket, key=lambda pair: _flight_price_sort_key(pair[1]))
            chosen.append(best_item)
            chosen_ids.add(best_idx)
            if len(chosen) >= max_items:
                break

    # Backfill from remaining flights (preferring non-dawn >= 08:30 for returns) if any bucket was empty
    if len(chosen) < max_items:
        remaining = [
            (idx, item) for idx, item in enumerate(working_pool) if idx not in chosen_ids
        ]
        if leg == "return":
            remaining.sort(
                key=lambda pair: (
                    0 if ((_flight_dep_minutes(pair[1]) or 0) >= 10 * 60) else 1,
                    _flight_price_sort_key(pair[1]),
                )
            )
        else:
            remaining.sort(key=lambda pair: _flight_price_sort_key(pair[1]))
        for idx, item in remaining:
            chosen.append(item)
            chosen_ids.add(idx)
            if len(chosen) >= max_items:
                break

    # Sort final selected candidates chronologically by departure time for intuitive reading
    chosen.sort(key=lambda item: _flight_dep_minutes(item) if _flight_dep_minutes(item) is not None else 24 * 60)
    return chosen[:max_items]


def _build_votable_flight_stop_dto(
    *,
    state: AgentState,
    route_info: Dict[str, Any],
    day_number: int,
    stop_date: date,
    leg: str = "outbound",
) -> Optional[PlaceStopDTO]:
    """Build a votable `StopCategory.TRANSPORT` (`VOTING_OPEN`) stop carrying 1-3 real flights with per-candidate times (Issues 94, 106)."""
    raw_cands = route_info.get("flight_candidates")
    if not isinstance(raw_cands, list) or len(raw_cands) < 1:
        return None
    origin_label = str(route_info.get("origin_city") or "").strip()
    dest_label = str(route_info.get("destination") or "").strip()
    dist_km_val = float(route_info.get("distance_km") or 0.0)
    orig_lat = route_info.get("origin_lat")
    orig_lng = route_info.get("origin_lng")
    stop_lat = float(orig_lat) if isinstance(orig_lat, (int, float)) else 21.0285
    stop_lng = float(orig_lng) if isinstance(orig_lng, (int, float)) else 105.8542

    candidate_objs: List[CandidateOption] = []
    primary_start_dt: Optional[datetime] = None
    primary_end_dt: Optional[datetime] = None
    primary_dur = 90
    primary_name = f"Bay {origin_label} → {dest_label}"
    primary_ref = f"flight-{leg}-{state.event_id[:8]}-d{day_number}-1"
    primary_price_pp = Decimal("0")

    for idx, fl in enumerate(raw_cands[:3], start=1):
        airlines = ", ".join(str(a) for a in (fl.get("airlines") or []) if str(a).strip()) or "Chuyến bay"
        f_nums = " / ".join(str(n) for n in (fl.get("flight_numbers") or []) if str(n).strip())
        dep_t = str(fl.get("departure_time") or "").strip()
        arr_t = str(fl.get("arrival_time") or "").strip()
        dep_date_str = str(fl.get("departure_date") or stop_date.isoformat())[:10]
        arr_date_str = str(fl.get("arrival_date") or dep_date_str)[:10]
        dur_min = max(45, int(fl.get("duration_minutes") or 90))
        try:
            dep_d = date.fromisoformat(dep_date_str)
        except ValueError:
            dep_d = stop_date
        try:
            arr_d = date.fromisoformat(arr_date_str)
        except ValueError:
            arr_d = dep_d

        if dep_t and ":" in dep_t:
            dh, dm = [int(p) for p in dep_t.split(":", 1)]
            c_start = datetime.combine(dep_d, dt_time(dh, dm), tzinfo=VN_TIMEZONE)
        else:
            c_start = datetime.combine(dep_d, dt_time(8 + idx * 2, 0), tzinfo=VN_TIMEZONE)
        if arr_t and ":" in arr_t:
            ah, am = [int(p) for p in arr_t.split(":", 1)]
            c_end = datetime.combine(arr_d, dt_time(ah, am), tzinfo=VN_TIMEZONE)
            if c_end <= c_start:
                c_end = c_start + timedelta(minutes=dur_min)
        else:
            c_end = c_start + timedelta(minutes=dur_min)

        real_dur = max(30, int(round((c_end - c_start).total_seconds() / 60)))
        code_tag = f" ({f_nums})" if f_nums else ""
        time_tag = f" · {c_start.strftime('%H:%M')}–{c_end.strftime('%H:%M')}"
        cand_label = f"{airlines}{code_tag}{time_tag}"[:255]
        price_pp = fl.get("price_per_person") or fl.get("price")
        price_total = fl.get("price")
        fl_curr = str(fl.get("currency") or "VND").strip().upper()
        is_vnd = fl_curr == "VND"
        cand_cost_val = float(price_pp) if isinstance(price_pp, (int, float)) and price_pp > 0 else 0.0
        price_note = ""
        if cand_cost_val > 0:
            if is_vnd:
                price_note = f"Giá tham khảo ~{int(round(cand_cost_val)):,}đ/người"
                if isinstance(price_total, (int, float)) and price_total > cand_cost_val:
                    price_note += f" (tổng nhóm ~{int(round(price_total)):,}đ)"
            else:
                price_note = f"Giá tham khảo ~{cand_cost_val:g} {fl_curr}/người"
                if isinstance(price_total, (int, float)) and price_total > cand_cost_val:
                    price_note += f" (tổng nhóm ~{price_total:g} {fl_curr})"
        else:
            price_note = "Chưa có giá trực tuyến (kiểm tra link đặt vé)"
        stops_label = "Bay thẳng" if fl.get("stops") == 0 else f"{fl.get('stops')} điểm dừng"
        hub_note = str(route_info.get("hub_transfer_note") or "").strip()
        desc_parts = [
            f"{fl.get('origin') or origin_label} → {fl.get('destination') or dest_label}",
            stops_label,
            fl.get("duration_text") or f"{real_dur} phút",
            price_note,
            hub_note,
            "Kiểm tra lại giá & hành lý trực tiếp trên hãng/Google Flights trước khi xuất vé.",
        ]
        cand_ref = f"flight-{leg}-{state.event_id[:8]}-d{day_number}-{idx}"
        cand_est_vnd: Optional[float] = round(cand_cost_val, 0) if (is_vnd and cand_cost_val > 0) else None
        candidate_objs.append(
            CandidateOption(
                candidate_id=f"cand-flight-{leg}-d{day_number}-{idx}",
                place_name=cand_label,
                place_ref_id=cand_ref,
                category=StopCategory.TRANSPORT,
                address=f"{origin_label} → {dest_label}",
                lat=stop_lat,
                lng=stop_lng,
                estimated_cost=cand_est_vnd,
                distance_km=round(dist_km_val, 2),
                description=" · ".join(p for p in desc_parts if p),
                start_time=c_start,
                end_time=c_end,
                duration_minutes=real_dur,
                votes=[],
            )
        )
        if idx == 1:
            primary_start_dt = c_start
            primary_end_dt = c_end
            primary_dur = real_dur
            primary_name = cand_label
            primary_ref = cand_ref
            primary_price_pp = (
                Decimal(str(int(round(cand_cost_val))))
                if (is_vnd and cand_cost_val > 0)
                else Decimal("0")
            )

    if primary_start_dt is None or primary_end_dt is None:
        return None
    slot_enum = (
        TimeSlot.MORNING
        if primary_start_dt.hour < 12
        else TimeSlot.AFTERNOON
        if primary_start_dt.hour < 18
        else TimeSlot.EVENING
    )
    slot_title = (
        f"Chọn chuyến bay đi ({origin_label} → {dest_label})"[:120]
        if leg == "outbound"
        else f"Chọn chuyến bay về ({origin_label} → {dest_label})"[:120]
    )
    overview_role = "outbound_flight" if leg == "outbound" else "return_flight"
    return PlaceStopDTO(
        day_number=day_number,
        stop_date=stop_date,
        time_slot=slot_enum,
        order_index=1,
        start_time=primary_start_dt,
        end_time=primary_end_dt,
        duration_minutes=primary_dur,
        slot_title=slot_title,
        place_name=primary_name,
        place_ref_id=primary_ref,
        address=f"{origin_label} → {dest_label}"[:500],
        category=StopCategory.TRANSPORT,
        lat=stop_lat,
        lng=stop_lng,
        estimated_cost=primary_price_pp,
        cost_per_person=primary_price_pp,
        transport_mode=TransportMode.FLIGHT,
        transit_duration_minutes=primary_dur,
        transit_distance_km=round(dist_km_val, 2),
        transit_cost=Decimal("0"),
        stop_status=StopStatus.VOTING_OPEN,
        is_initial_stop=True,
        is_finalized_stop=False,
        candidate_options=candidate_objs,
        backup_options=[],
        note=(
            f"Chọn chuyến bay {origin_label} → {dest_label} phù hợp giờ đi của nhóm; "
            "giờ của chặng tiếp theo sẽ tự căn theo giờ hạ cánh chuyến bay được chốt."
            if leg == "outbound"
            else f"Chọn chuyến bay về {origin_label} → {dest_label} cho ngày cuối."
        ),
        metadata={
            "flight_leg": leg,
            "overview_role": overview_role,
            "slot_title": slot_title,
            "price_unit": "per_person",
            "price_unknown": primary_price_pp <= Decimal("0"),
            **(
                {"origin_iata": route_info.get("origin_iata")}
                if route_info.get("origin_iata")
                else {}
            ),
            **(
                {"destination_iata": route_info.get("destination_iata")}
                if route_info.get("destination_iata")
                else {}
            ),
        },
    )


def _build_confirmed_road_departure_stop_dto(
    *,
    state: AgentState,
    route_info: Dict[str, Any],
    stop_date: date,
) -> PlaceStopDTO:
    """Build a confirmed Day 1 intercity road/train/bus departure milestone when seeding Overview hotel voting (Issue 100)."""
    dur_min = max(15, int(route_info.get("duration_minutes") or 60))
    pref_hhmm = route_info.get("preferred_departure_hhmm")
    dep_h, dep_m = 7, 0
    if isinstance(pref_hhmm, str) and ":" in pref_hhmm:
        try:
            ph, pm = pref_hhmm.strip().split(":", 1)
            ch, cm = int(ph), int(pm[:2])
            if 4 <= ch <= 23 and 0 <= cm <= 59:
                dep_h, dep_m = ch, cm
        except ValueError:
            pass
    dep_start = datetime.combine(stop_date, dt_time(dep_h, dep_m), tzinfo=VN_TIMEZONE)
    dep_end = dep_start + timedelta(minutes=dur_min)
    dep_slot = (
        TimeSlot.MORNING
        if dep_start.hour < 12
        else TimeSlot.AFTERNOON
        if dep_start.hour < 18
        else TimeSlot.EVENING
    )
    origin_label = str(route_info.get("origin_city") or state.origin_city or "").strip()
    dest_label = str(route_info.get("destination") or state.destination or "").strip()
    dist_km_val = float(route_info.get("distance_km") or 0.0)
    dur_text = str(route_info.get("duration_text") or f"{dur_min} phút")
    raw_tmode = str(route_info.get("transport_mode") or "CAR").upper()
    tmode_enum = (
        TransportMode(raw_tmode)
        if raw_tmode in TransportMode._value2member_map_
        else TransportMode.CAR
    )
    orig_lat = route_info.get("origin_lat")
    orig_lng = route_info.get("origin_lng")
    dep_lat = float(orig_lat) if isinstance(orig_lat, (int, float)) else 21.0285
    dep_lng = float(orig_lng) if isinstance(orig_lng, (int, float)) else 105.8542
    return PlaceStopDTO(
        day_number=1,
        stop_date=stop_date,
        time_slot=dep_slot,
        order_index=1,
        start_time=dep_start,
        end_time=dep_end,
        duration_minutes=dur_min,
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
        transit_duration_minutes=dur_min,
        transit_distance_km=round(dist_km_val, 2),
        transit_cost=Decimal("0"),
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        is_initial_stop=True,
        is_finalized_stop=False,
        candidate_options=[],
        backup_options=[],
        note=f"Khởi hành từ {origin_label} đi {dest_label} (~{dist_km_val:.1f} km, khoảng {dur_text}).",
        metadata={"slot_title": "Khởi hành & Di chuyển"},
    )


def _build_votable_hotel_stop_dto(
    *,
    state: AgentState,
    hotel_result: Dict[str, Any],
    stop_date: date,
    rooms_count: int = 1,
    nights: int = 1,
) -> Optional[PlaceStopDTO]:
    """Build a votable Stage 3 Overview `hotel_booking` (`VOTING_OPEN`) stop from live `search_hotels_live` (Issue 100)."""
    raw_hotels = hotel_result.get("hotels") if isinstance(hotel_result, dict) else None
    if not isinstance(raw_hotels, list) or not raw_hotels:
        return None

    eff_nights = max(1, int(nights))
    eff_rooms = max(1, int(rooms_count))

    # Issue 103: Compute soft accommodation stay budget ceiling so Overview hotel ranking prioritizes
    # priced, available, budget-aligned properties instead of unpriced motels or extreme luxury outliers.
    target_stay_budget_vnd: Optional[float] = None
    if state.budget_breakdown is not None and state.budget_breakdown.accommodation_budget > Decimal("0"):
        target_stay_budget_vnd = float(state.budget_breakdown.accommodation_budget)
    else:
        eff_total_b = state.effective_total_budget()
        if eff_total_b is not None and eff_total_b > Decimal("0"):
            target_stay_budget_vnd = float(eff_total_b) * 0.35

    def _hotel_total_quote(item: Dict[str, Any]) -> Optional[float]:
        tot_raw = item.get("total_price")
        if isinstance(tot_raw, (int, float)) and tot_raw > 0:
            return float(tot_raw)
        ppn_raw = item.get("price_per_night")
        if isinstance(ppn_raw, (int, float)) and ppn_raw > 0:
            return float(ppn_raw) * eff_nights * eff_rooms
        return None

    valid_hotels = [
        (idx, h)
        for idx, h in enumerate(raw_hotels)
        if isinstance(h, dict) and str(h.get("name") or "").strip()
    ]

    def _hotel_rank_key(pair: tuple[int, Dict[str, Any]]) -> tuple[int, int, int, int]:
        orig_idx, h = pair
        avail_rank = 0 if h.get("is_available") is True else 1
        quote = _hotel_total_quote(h)
        has_price_rank = 0 if (quote is not None and quote > 0) else 1
        over_budget_rank = 0
        if quote is not None and target_stay_budget_vnd is not None and target_stay_budget_vnd > 0:
            if quote > target_stay_budget_vnd * 1.35:
                over_budget_rank = 1
        return (has_price_rank, avail_rank, over_budget_rank, orig_idx)

    ranked = [h for _, h in sorted(valid_hotels, key=_hotel_rank_key)]

    picked: List[Dict[str, Any]] = []
    seen_names: set[str] = set()
    for h in ranked:
        nm = str(h.get("name") or "").strip()
        norm_nm = " ".join(nm.lower().split())
        if not norm_nm or norm_nm in seen_names:
            continue
        seen_names.add(norm_nm)
        picked.append(h)
        if len(picked) >= 3:
            break

    if not picked:
        return None

    dest_coords = _lookup_city_coords(state.destination or "")
    fallback_lat = dest_coords[0] if dest_coords else 16.0544
    fallback_lng = dest_coords[1] if dest_coords else 108.2022

    candidate_objs: List[CandidateOption] = []
    hotel_candidates_meta: Dict[str, Dict[str, Any]] = {}

    primary_name = ""
    primary_ref = ""
    primary_addr = state.destination or "Việt Nam"
    primary_lat = fallback_lat
    primary_lng = fallback_lng
    primary_cost = Decimal("0")
    primary_ci = "14:00"
    primary_co = "12:00"
    primary_is_def = True
    primary_amenities: List[str] = []
    primary_phone: Optional[str] = None

    for idx, h in enumerate(picked, start=1):
        name = str(h.get("name") or "").strip()[:255]
        prov = str(h.get("provider") or "").strip().lower()
        hid = str(h.get("hotel_id") or "").strip()
        cand_ref = str(
            h.get("place_ref_id")
            or (f"{prov}:{hid}" if prov and hid else h.get("place_id") or f"hotel-{state.event_id[:8]}-{idx}")
        ).strip()[:255]
        addr = str(h.get("address") or state.destination or "Việt Nam").strip()[:500]
        h_lat = float(h["lat"]) if isinstance(h.get("lat"), (int, float)) and h["lat"] != 0 else fallback_lat
        h_lng = float(h["lng"]) if isinstance(h.get("lng"), (int, float)) and h["lng"] != 0 else fallback_lng

        ppn = h.get("price_per_night")
        tot_p = h.get("total_price")
        ppn_val = float(ppn) if isinstance(ppn, (int, float)) and ppn > 0 else None
        tot_val = float(tot_p) if isinstance(tot_p, (int, float)) and tot_p > 0 else None
        if tot_val is None and ppn_val is not None:
            tot_val = ppn_val * eff_nights * eff_rooms
        est_cost_val: Optional[float] = round(tot_val, 0) if tot_val is not None else None
        price_unknown = est_cost_val is None

        raw_ci = str(h.get("check_in_time") or "").strip()
        raw_co = str(h.get("check_out_time") or "").strip()
        is_def = bool(h.get("check_in_out_is_default", not (bool(raw_ci) and bool(raw_co))))
        ci_label = raw_ci if (raw_ci and not is_def) else "14:00"
        co_label = raw_co if (raw_co and not is_def) else "12:00"

        amenities = [
            str(a).strip() for a in (h.get("amenities") or []) if isinstance(a, str) and a.strip()
        ][:8]
        phone = str(h.get("phone")).strip() if isinstance(h.get("phone"), str) and h.get("phone").strip() else None
        rating = h.get("rating")
        rating_scale = h.get("rating_scale") or (10.0 if isinstance(rating, (int, float)) and rating > 5.0 else 5.0)
        stars = h.get("star_rating") or h.get("stars")

        desc_parts: List[str] = []
        if stars:
            desc_parts.append(f"{stars}★")
        if isinstance(rating, (int, float)) and rating > 0:
            desc_parts.append(f"Đánh giá {rating:g}/{int(rating_scale)}")
        if ppn_val is not None:
            price_seg = f"~{int(round(ppn_val)):,}đ/phòng/đêm"
            if tot_val is not None and (eff_nights > 1 or eff_rooms > 1):
                price_seg += f" (tổng {eff_nights} đêm · {eff_rooms} phòng ~{int(round(tot_val)):,}đ)"
            desc_parts.append(price_seg)
        elif tot_val is not None:
            desc_parts.append(f"Tổng {eff_nights} đêm · {eff_rooms} phòng ~{int(round(tot_val)):,}đ")
        else:
            desc_parts.append("Chưa có giá trực tuyến (kiểm tra link đặt phòng)")
        time_note = (
            f"Nhận {ci_label} – Trả {co_label} (giờ chuẩn tham khảo, xác nhận lại lễ tân)"
            if is_def
            else f"Nhận {ci_label} – Trả {co_label}"
        )
        desc_parts.append(time_note)
        if amenities:
            desc_parts.append("Tiện ích: " + ", ".join(amenities[:4]))
        if phone:
            desc_parts.append(f"SĐT: {phone}")
        desc_parts.append("Kiểm tra lại giá & phòng trống trước khi đặt.")

        cand_id = f"cand-hotel-d1-{idx}"
        candidate_objs.append(
            CandidateOption(
                candidate_id=cand_id,
                place_name=name,
                place_ref_id=cand_ref,
                category=StopCategory.HOTEL,
                address=addr,
                lat=h_lat,
                lng=h_lng,
                estimated_cost=est_cost_val,
                distance_km=0.0,
                description=" · ".join(p for p in desc_parts if p)[:500],
                votes=[],
            )
        )
        meta_entry: Dict[str, Any] = {
            "place_ref_id": cand_ref,
            "check_in_time": ci_label,
            "check_out_time": co_label,
            "check_in_out_is_default": is_def,
            "amenities": amenities,
            "phone": phone,
            "booking_url": h.get("booking_url"),
            "price_per_night": ppn_val,
            "total_price": tot_val,
            "price_unknown": price_unknown,
            "rooms_count": eff_rooms,
            "nights": eff_nights,
            "provider": prov or None,
        }
        hotel_candidates_meta[cand_id] = meta_entry
        hotel_candidates_meta[cand_ref] = meta_entry

        if idx == 1:
            primary_name = name
            primary_ref = cand_ref
            primary_addr = addr
            primary_lat = h_lat
            primary_lng = h_lng
            primary_cost = (
                Decimal(str(int(round(est_cost_val))))
                if (est_cost_val is not None and est_cost_val > 0)
                else Decimal("0")
            )
            primary_ci = ci_label
            primary_co = co_label
            primary_is_def = is_def
            primary_amenities = amenities
            primary_phone = phone

    ci_h, ci_m = 14, 0
    if ":" in primary_ci:
        try:
            ph, pm = primary_ci.split(":", 1)
            ch, cm = int(ph), int(pm[:2])
            if 10 <= ch <= 22 and 0 <= cm <= 59:
                ci_h, ci_m = ch, cm
        except ValueError:
            pass
    start_dt = datetime.combine(stop_date, dt_time(ci_h, ci_m), tzinfo=VN_TIMEZONE)
    end_dt = start_dt + timedelta(minutes=60)
    slot_enum = TimeSlot.MORNING if ci_h < 12 else TimeSlot.AFTERNOON if ci_h < 18 else TimeSlot.EVENING
    pax = max(1, int(state.group_size or 1))
    cost_pp = (
        (primary_cost / Decimal(pax)).quantize(Decimal("1"))
        if primary_cost > Decimal("0")
        else Decimal("0")
    )
    slot_title = "Chọn chỗ lưu trú"
    return PlaceStopDTO(
        day_number=1,
        stop_date=stop_date,
        time_slot=slot_enum,
        order_index=2,
        start_time=start_dt,
        end_time=end_dt,
        duration_minutes=60,
        slot_title=slot_title,
        place_name=primary_name,
        place_ref_id=primary_ref,
        address=primary_addr,
        category=StopCategory.HOTEL,
        lat=primary_lat,
        lng=primary_lng,
        estimated_cost=primary_cost,
        cost_per_person=cost_pp,
        transport_mode=TransportMode.TAXI_GRAB,
        transit_duration_minutes=0,
        transit_distance_km=0.0,
        transit_cost=Decimal("0"),
        stop_status=StopStatus.VOTING_OPEN,
        is_initial_stop=True,
        is_finalized_stop=False,
        candidate_options=candidate_objs,
        backup_options=[],
        note=(
            f"Chọn chỗ lưu trú cho {eff_nights} đêm ({eff_rooms} phòng); sau khi chốt, mốc nhận phòng, "
            "gửi hành lý (nếu tới sớm) và trả phòng ngày cuối sẽ tự động đồng bộ."
        ),
        metadata={
            "overview_role": "hotel_booking",
            "slot_title": slot_title,
            "price_unit": "total_stay",
            "price_unknown": primary_cost <= Decimal("0"),
            "rooms_count": eff_rooms,
            "nights": eff_nights,
            "check_in_time": primary_ci,
            "check_out_time": primary_co,
            "check_in_out_is_default": primary_is_def,
            "amenities": primary_amenities,
            "phone": primary_phone,
            "hotel_candidates_meta": hotel_candidates_meta,
        },
    )


def _build_overview_logistics_fallback_message(
    *,
    overview_stops: Sequence[PlaceStopDTO],
    group_size: Optional[int],
    has_default_hotel_times: bool,
    missing_flights_notice: Optional[str] = None,
) -> str:
    """Solo/group-aware deterministic fail-open intro when the 1-shot LLM composer times out or fails (Issue 98, 106)."""
    is_solo = group_size == 1
    labels: List[str] = []
    for s in overview_stops:
        role = get_overview_role(s.metadata)
        cnt = len(s.candidate_options or [])
        if role == "outbound_flight":
            labels.append(f"**Chuyến bay đi** ({cnt} khung giờ thật)")
        elif role == "return_flight":
            labels.append(f"**Chuyến bay về** ({cnt} khung giờ thật)")
        elif role == "hotel_booking":
            labels.append(f"**Chỗ lưu trú** ({cnt} lựa chọn từ OTA)")
    joined = ", ".join(labels) if labels else "các hạng mục hậu cần chính"
    default_time_note = (
        " Lưu ý một số chỗ nghỉ chưa công bố giờ nhận/trả phòng trên OTA nên đang xếp tạm chuẩn 14:00 nhận / 12:00 trả phòng — nhớ xác nhận lại với lễ tân khi đặt nhé."
        if has_default_hotel_times
        else ""
    )
    flight_notice = f" {missing_flights_notice}" if missing_flights_notice else ""
    if is_solo:
        return (
            f"Mình đã chuẩn bị sẵn {joined} trên tab **Tổng Quan** để bạn chọn trước khi lên lịch từng ngày! "
            "Giá vé và giá phòng là ảnh chụp thời điểm hiện tại nên bạn nhớ kiểm tra lại trước khi đặt."
            f"{flight_notice}{default_time_note} Chọn phương án ưng ý rồi bấm **Chốt điểm này** (hoặc nhắn **@TripMate** nếu muốn lọc giờ bay / khu vực khác), sau đó mình sẽ xếp chi tiết **Ngày 1** sát theo giờ thực tế nhé."
        )
    return (
        f"Mình đã chuẩn bị sẵn {joined} trên tab **Tổng Quan** để cả nhóm bình chọn trước khi lên lịch từng ngày! "
        "Giá vé và giá phòng là ảnh chụp thời điểm hiện tại nên cả nhóm nhớ kiểm tra lại trước khi đặt."
        f"{flight_notice}{default_time_note} Cả nhóm cứ thả tim chọn phương án ưng ý rồi Trưởng nhóm bấm **Chốt điểm này** (hoặc tag **@TripMate** nếu muốn lọc giờ bay / khách sạn khác), xong phần Tổng Quan mình sẽ xếp chi tiết **Ngày 1** thật khớp giờ nhé!"
    )


async def _precompute_intercity_route(
    state: AgentState,
    *,
    leg: Literal["outbound", "return"] = "outbound",
    travel_date_iso: Optional[str] = None,
    geo_service: Optional[GeoMasterService] = None,
    flight_service: Optional[FlightService] = None,
) -> Optional[Dict[str, Any]]:
    """Pre-compute intercity outbound or return leg with fail-open live flight/road lookup (Issues 74, 84, 94)."""
    if not _is_intercity_trip(state):
        return None
    is_return = leg == "return"
    origin = ((state.destination if is_return else state.origin_city) or "").strip()
    dest = ((state.origin_city if is_return else state.destination) or "").strip()
    route_mode, transport_enum = _resolve_intercity_modes(state)
    desires = state.user_desires or {}
    prep = desires.get("prep_state") if isinstance(desires.get("prep_state"), dict) else {}
    raw_win = (
        desires.get("return_time_window") or prep.get("returnTimeWindow")
        if is_return
        else desires.get("outbound_time_window") or prep.get("outboundTimeWindow")
    )
    pref_hhmm, dep_after, dep_before = _parse_time_window_hhmm(raw_win)
    preferred_airline = clean_optional_text(
        desires.get("preferred_airline") or prep.get("preferredAirline")
    )

    orig_coords = _lookup_city_coords(origin)
    dest_coords = _lookup_city_coords(dest)

    if transport_enum == TransportMode.FLIGHT:
        orig_iata = resolve_airport_iata(origin, allow_nearest_hub=True, coords=orig_coords)
        dest_iata = resolve_airport_iata(dest, allow_nearest_hub=True, coords=dest_coords)
        if orig_coords is None and orig_iata:
            orig_coords = _VN_AIRPORT_COORDS.get(orig_iata)
        if dest_coords is None and dest_iata:
            dest_coords = _VN_AIRPORT_COORDS.get(dest_iata)
        if orig_coords is not None and dest_coords is not None:
            air_km = round(haversine_km(orig_coords[0], orig_coords[1], dest_coords[0], dest_coords[1]), 1)
        else:
            air_km = 500.0
        flight_min = max(60, round((air_km / 700.0) * 60)) + 90
        source = "flight_estimate"
        sample_flight: Optional[Dict[str, Any]] = None
        flight_candidates: List[Dict[str, Any]] = []
        flight_lookup_failed = False

        eff_date = travel_date_iso or (
            (state.end_date.isoformat() if state.end_date else None)
            if is_return
            else (state.start_date.isoformat() if state.start_date else None)
        )
        if eff_date and orig_iata and dest_iata and orig_iata != dest_iata:
            f_svc = flight_service or FlightService()
            has_explicit_window = bool(dep_after or dep_before)
            fetch_limit = 10 if has_explicit_window else 15
            try:
                flight_snap = await asyncio.wait_for(
                    f_svc.search_flights(
                        orig_iata,
                        dest_iata,
                        eff_date,
                        currency="VND",
                        adults=max(1, int(state.group_size or 1)),
                        departure_after=dep_after,
                        departure_before=dep_before,
                        limit=fetch_limit,
                        timeout=8.0,
                    ),
                    timeout=9.0,
                )
                flights_list = flight_snap.get("flights") if isinstance(flight_snap, dict) else None
                used_window_fallback = False
                if (not flights_list) and has_explicit_window:
                    used_window_fallback = True
                    flight_snap = await asyncio.wait_for(
                        f_svc.search_flights(
                            orig_iata,
                            dest_iata,
                            eff_date,
                            currency="VND",
                            adults=max(1, int(state.group_size or 1)),
                            limit=15,
                            timeout=6.0,
                        ),
                        timeout=7.0,
                    )
                    flights_list = flight_snap.get("flights") if isinstance(flight_snap, dict) else None
                if flight_snap.get("available") and flights_list:
                    flight_candidates = _select_distinct_flight_candidates(
                        flights_list,
                        max_items=3,
                        diversify_time_buckets=(not has_explicit_window or used_window_fallback),
                        leg=leg,
                        preferred_airline=preferred_airline,
                    )
                    top = flights_list[0]
                    live_dur = top.get("duration_minutes")
                    if isinstance(live_dur, (int, float)) and live_dur > 0:
                        flight_min = max(60, int(round(live_dur))) + 90
                        source = "live_flight_schedule"
                    if not is_return:
                        sample_flight = {
                            "airlines": top.get("airlines"),
                            "flight_numbers": top.get("flight_numbers"),
                            "departure_time": top.get("departure_time"),
                            "arrival_time": top.get("arrival_time"),
                            "duration_minutes": live_dur,
                            "price": top.get("price"),
                            "price_per_person": top.get("price_per_person"),
                            "currency": top.get("currency", "VND"),
                        }
                else:
                    flight_lookup_failed = True
            except Exception as exc:
                flight_lookup_failed = True
                logger.info(
                    "%s flight lookup skipped for %s -> %s: %s",
                    "Return" if is_return else "Intercity live",
                    orig_iata,
                    dest_iata,
                    exc,
                )
        elif eff_date and (not orig_iata or not dest_iata):
            flight_lookup_failed = True

        hours, mins = divmod(flight_min, 60)
        dur_text = f"{hours} giờ {mins} phút" if hours else f"{mins} phút"
        if is_return:
            hub_transfer_note = (
                f"Khởi hành từ sân bay gần nhất ({orig_iata}) — nhớ tính thời gian di chuyển từ {origin} ra sân bay"
                if orig_iata and is_hub_transfer_destination(origin)
                else None
            )
        else:
            hub_transfer_note = (
                f"Hạ cánh sân bay gần nhất ({dest_iata}) — cần trung chuyển tiếp tới {dest}"
                if dest_iata and is_hub_transfer_destination(dest)
                else None
            )
        out: Dict[str, Any] = {
            "origin_city": origin,
            "destination": dest,
            "origin_iata": orig_iata,
            "destination_iata": dest_iata,
            "route_mode": "flight",
            "transport_mode": TransportMode.FLIGHT.value,
            "distance_km": air_km,
            "duration_minutes": flight_min,
            "duration_text": dur_text,
            "origin_lat": orig_coords[0] if orig_coords else None,
            "origin_lng": orig_coords[1] if orig_coords else None,
            "dest_lat": dest_coords[0] if dest_coords else None,
            "dest_lng": dest_coords[1] if dest_coords else None,
            "source": source,
            "preferred_departure_hhmm": pref_hhmm,
            "flight_lookup_failed": flight_lookup_failed,
        }
        if hub_transfer_note:
            out["hub_transfer_note"] = hub_transfer_note
        if sample_flight is not None:
            out["sample_flight"] = sample_flight
        if is_return or flight_candidates:
            out["flight_candidates"] = flight_candidates
        return out

    if not is_return:
        geo = geo_service or GeoMasterService()
        origin_arg = f"{orig_coords[0]},{orig_coords[1]}" if orig_coords is not None else origin
        dest_arg = f"{dest_coords[0]},{dest_coords[1]}" if dest_coords is not None else dest
        near_lat = orig_coords[0] if orig_coords is not None else 21.0285
        near_lng = orig_coords[1] if orig_coords is not None else 105.8542
        try:
            resp = await asyncio.wait_for(
                geo.compute_route(
                    origin_arg,
                    dest_arg,
                    mode=route_mode,
                    near_lat=float(near_lat),
                    near_lng=float(near_lng),
                ),
                timeout=4.0,
            )
            if resp.distance_km is not None and resp.duration_minutes is not None:
                dur_min = max(15, round(float(resp.duration_minutes)))
                dist_km = round(float(resp.distance_km), 2)
                hours, mins = divmod(dur_min, 60)
                dur_text = resp.duration_text or (f"{hours} giờ {mins} phút" if hours else f"{mins} phút")
                return {
                    "origin_city": origin,
                    "destination": dest,
                    "route_mode": route_mode,
                    "transport_mode": transport_enum.value,
                    "distance_km": dist_km,
                    "duration_minutes": dur_min,
                    "duration_text": dur_text,
                    "origin_lat": orig_coords[0] if orig_coords else None,
                    "origin_lng": orig_coords[1] if orig_coords else None,
                    "dest_lat": dest_coords[0] if dest_coords else None,
                    "dest_lng": dest_coords[1] if dest_coords else None,
                    "source": "gmaps_directions",
                    "preferred_departure_hhmm": pref_hhmm,
                }
        except Exception as exc:
            logger.warning(
                "Intercity compute_route failed for %s -> %s (mode=%s): %s; falling back to Haversine.",
                origin,
                dest,
                route_mode,
                exc,
            )

    if orig_coords is not None and dest_coords is not None:
        fallback = _estimate_mode_aware_haversine_route(
            orig_coords[0],
            orig_coords[1],
            dest_coords[0],
            dest_coords[1],
            route_mode,
        )
        return {
            "origin_city": origin,
            "destination": dest,
            "route_mode": route_mode,
            "transport_mode": transport_enum.value,
            "distance_km": fallback["distance_km"],
            "duration_minutes": max(15, int(fallback["duration_minutes"])),
            "duration_text": fallback["duration_text"],
            "origin_lat": orig_coords[0],
            "origin_lng": orig_coords[1],
            "dest_lat": dest_coords[0],
            "dest_lng": dest_coords[1],
            "source": "haversine_fallback",
            "preferred_departure_hhmm": pref_hhmm,
        }
    return None


async def _precompute_intercity_departure_route(
    state: AgentState,
    *,
    geo_service: Optional[GeoMasterService] = None,
    flight_service: Optional[FlightService] = None,
) -> Optional[Dict[str, Any]]:
    """Pre-compute real intercity departure route for Day 1 Mốc #1 with 4.0s fail-open fallback (Issues 74, 84, 94)."""
    return await _precompute_intercity_route(
        state,
        leg="outbound",
        geo_service=geo_service,
        flight_service=flight_service,
    )


async def _precompute_intercity_return_route(
    state: AgentState,
    *,
    return_date_iso: Optional[str],
    flight_service: Optional[FlightService] = None,
) -> Optional[Dict[str, Any]]:
    """Pre-compute reverse intercity return leg (destination -> origin_city) for Day N (Issue 94)."""
    return await _precompute_intercity_route(
        state,
        leg="return",
        travel_date_iso=return_date_iso,
        flight_service=flight_service,
    )
