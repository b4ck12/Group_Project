"""Shared low-level helpers for TripMate AI agent modules.

Single source of truth for Vietnam timezone normalization, ISO parsing,
decimal parsing, chronological stop sorting, DB PlanStop -> PlaceStopDTO
conversion, and assistant text extraction.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.ai_agents.model_abstraction import Message
from app.ai_agents.state import PlaceStopDTO
from app.models.enums import StopCategory, StopStatus, TimeSlot, TransportMode

VN_TIMEZONE = timezone(timedelta(hours=7))

TIME_SLOT_RANK: Dict[TimeSlot, int] = {
    TimeSlot.MORNING: 0,
    TimeSlot.AFTERNOON: 1,
    TimeSlot.EVENING: 2,
}


def to_vn_datetime(dt: datetime) -> datetime:
    """Convert an aware datetime to Asia/Ho_Chi_Minh (+07:00); interpret naive as +07:00."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=VN_TIMEZONE)
    return dt.astimezone(VN_TIMEZONE)


def parse_vn_iso_datetime(raw: Any, field_name: str = "datetime") -> datetime:
    """Parse an ISO datetime string (or datetime) into an aware Asia/Ho_Chi_Minh (+07:00) datetime."""
    if isinstance(raw, datetime):
        return to_vn_datetime(raw)
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(
            f"'{field_name}' must be a valid ISO datetime string (YYYY-MM-DDTHH:MM:00+07:00)."
        )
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
    return to_vn_datetime(dt)


def to_decimal(
    raw: Any,
    *,
    positive_only: bool = False,
    non_negative: bool = False,
) -> Optional[Decimal]:
    """Parse optional numeric input into Decimal with optional sign filtering."""
    if raw is None or raw == "":
        return None
    try:
        dec = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return None
    if positive_only and dec <= Decimal("0"):
        return None
    if non_negative and dec < Decimal("0"):
        return None
    return dec


def normalize_sort_dt(dt: Optional[datetime]) -> Tuple[int, float]:
    """Return a comparable chronological sort key for optional aware/naive datetimes."""
    if dt is None:
        return (1, 0.0)
    aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    return (0, aware.timestamp())


def chronological_stop_key(stop: Any) -> Tuple[int, Tuple[int, float], int, int]:
    """Canonical sort key ordering stops by `(day_number, start_time, time_slot, order_index)`."""
    start_dt = getattr(stop, "start_time", None)
    if isinstance(start_dt, datetime):
        time_key = (0, to_vn_datetime(start_dt).timestamp())
    else:
        time_key = (1, 0.0)
    slot = getattr(stop, "time_slot", None)
    return (
        int(getattr(stop, "day_number", 1) or 1),
        time_key,
        TIME_SLOT_RANK.get(slot, 9),
        int(getattr(stop, "order_index", 0) or 0),
    )


def sort_stops_chronologically(stops: List[PlaceStopDTO]) -> List[PlaceStopDTO]:
    """Sort stops chronologically and assign monotonic `order_index` `1..N` per day."""
    ordered = sorted(
        stops,
        key=lambda s: (
            s.day_number,
            normalize_sort_dt(s.start_time),
            TIME_SLOT_RANK.get(s.time_slot, 9),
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


def _parse_stop_date(value: Any) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None


def _coerce_enum(raw: Any, enum_cls: Any, default: Any) -> Any:
    if isinstance(raw, enum_cls):
        return raw
    val = str(raw or default.value).upper()
    return enum_cls(val) if val in enum_cls._value2member_map_ else default


def db_plan_stop_to_dto(
    row: Any,
    *,
    destination: Optional[str] = None,
    fallback_date: Optional[date] = None,
    normalize_to_vn: bool = True,
    default_tz: timezone = VN_TIMEZONE,
) -> PlaceStopDTO:
    """Convert an ORM `PlanStop` row or snapshot stop dict into a validated `PlaceStopDTO`."""
    is_dict = isinstance(row, dict)
    get = row.get if is_dict else (lambda k, d=None: getattr(row, k, d))

    day_n = max(1, int(get("day_number") or 1))
    order_i = max(1, int(get("order_index") or 1))
    stop_d = _parse_stop_date(get("stop_date")) or fallback_date or date.today()

    raw_start = get("start_time")
    if isinstance(raw_start, datetime):
        start_dt = to_vn_datetime(raw_start) if normalize_to_vn else raw_start
    elif isinstance(raw_start, str) and raw_start.strip():
        parsed_s = datetime.fromisoformat(raw_start.strip().replace("Z", "+00:00"))
        start_dt = to_vn_datetime(parsed_s) if normalize_to_vn else parsed_s
    else:
        start_dt = datetime.combine(stop_d, time(9, 0), tzinfo=default_tz)

    dur_min = int(get("duration_minutes") or 60)
    if dur_min <= 0:
        dur_min = 60

    raw_end = get("end_time")
    if isinstance(raw_end, datetime):
        end_dt = to_vn_datetime(raw_end) if normalize_to_vn else raw_end
    elif isinstance(raw_end, str) and raw_end.strip():
        parsed_e = datetime.fromisoformat(raw_end.strip().replace("Z", "+00:00"))
        end_dt = to_vn_datetime(parsed_e) if normalize_to_vn else parsed_e
    else:
        end_dt = start_dt + timedelta(minutes=dur_min)

    if end_dt <= start_dt:
        end_dt = start_dt + timedelta(minutes=dur_min)

    slot_enum = _coerce_enum(get("time_slot"), TimeSlot, TimeSlot.MORNING)
    cat_enum = _coerce_enum(get("category"), StopCategory, StopCategory.OTHER)
    status_enum = _coerce_enum(get("stop_status"), StopStatus, StopStatus.VOTING_OPEN)
    tmode_enum = _coerce_enum(get("transport_mode"), TransportMode, TransportMode.TAXI_GRAB)

    raw_meta = (get("metadata") or get("metadata_")) if is_dict else getattr(row, "metadata_", None)
    meta_dict = dict(raw_meta) if isinstance(raw_meta, dict) else {}

    raw_slot_title = get("slot_title") if is_dict else None
    if not (isinstance(raw_slot_title, str) and raw_slot_title.strip()):
        raw_slot_title = meta_dict.get("slot_title")
    slot_title = (
        str(raw_slot_title).strip()[:120]
        if isinstance(raw_slot_title, str) and raw_slot_title.strip()
        else None
    )

    lat_raw = get("lat")
    lng_raw = get("lng")
    est_cost = to_decimal(get("estimated_cost"), non_negative=True) or Decimal("0")
    t_cost = to_decimal(get("transit_cost"), non_negative=True) or Decimal("0")

    return PlaceStopDTO(
        day_number=day_n,
        stop_date=stop_d,
        time_slot=slot_enum,
        order_index=order_i,
        start_time=start_dt,
        end_time=end_dt,
        duration_minutes=dur_min,
        slot_title=slot_title,
        place_name=str(get("place_name") or "Điểm dừng")[:255],
        place_ref_id=str(get("place_ref_id") or get("id") or f"stop-{day_n}-{order_i}")[:255],
        address=str(get("address") or destination or "Việt Nam")[:500],
        category=cat_enum,
        lat=float(lat_raw) if lat_raw is not None else 0.0,
        lng=float(lng_raw) if lng_raw is not None else 0.0,
        estimated_cost=est_cost,
        transport_mode=tmode_enum,
        transit_duration_minutes=int(get("transit_duration_minutes") or 0),
        transit_distance_km=float(get("transit_distance_km") or 0.0),
        transit_cost=t_cost,
        stop_status=status_enum,
        selected_candidate_id=get("selected_candidate_id"),
        note=get("note"),
        metadata=meta_dict,
    )


def extract_assistant_text(
    content: Sequence[Any],
    *,
    join_all: bool = False,
) -> Optional[str]:
    """Extract assistant message text from an `LlmResponse.content` sequence."""
    if join_all:
        parts = [
            item.content
            for item in content
            if isinstance(item, Message) and item.role == "assistant" and item.content
        ]
        joined = "\n".join(parts).strip()
        return joined or None
    for item in content:
        if isinstance(item, Message) and item.role == "assistant":
            return item.content
    return None
