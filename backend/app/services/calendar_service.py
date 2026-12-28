from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from typing import List, Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import StopStatus, TimeSlot
from app.models.event import Event
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.services.export_service import (
    _EXCLUDED_STOP_STATUSES,
    ExportService,
    _build_google_maps_stop_url,
    _slugify_filename,
)

_SLOT_DEFAULT_START = {
    TimeSlot.MORNING: time(8, 30),
    TimeSlot.AFTERNOON: time(14, 0),
    TimeSlot.EVENING: time(19, 0),
}

def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)

def _fmt_ics_utc(dt: datetime) -> str:
    return _to_utc(dt).strftime("%Y%m%dT%H%M%SZ")

def _escape_ics_text(value: str) -> str:
    normalized = (value or "").replace("\r\n", "\n").replace("\r", "\n")
    return(
        normalized.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )

def _fold_ics_line(line: str, limit: int = 75) -> str:
    if len(line.encode("utf-8")) <= limit:
        return line
    chunks: List[str] = []
    current = ""
    current_bytes = 0
    for ch in line:
        ch_bytes = len(ch.encode("utf-8"))
        if current and current_bytes + ch_bytes > limit:
            chunks.append(current)
            current = " " + ch
            current_bytes = 1 + ch_bytes
        else:
            current += ch
            current_bytes += ch_bytes
    if current:
        chunks.append(current)
    return "\r\n".join(chunks)

def _resolve_stop_window(stop: PlanStop, event: Event) -> Tuple[datetime, datetime]:
    duration_minutes = (stop.duration_minutes if stop.duration_minutes and stop.duration_minutes > 0 else 60)

    if stop.start_time is not None:
        start_utc = _to_utc(stop.start_time)
        if stop.end_time is not None and _to_utc(stop.end_time) > start_utc:
            end_utc = _to_utc(stop.end_time)
        else:
            end_utc = start_utc + timedelta(minutes=duration_minutes)
        return start_utc, end_utc

    fallback_start = event.start_date or datetime.now(timezone.utc)
    event_tz = fallback_start.tzinfo or timezone.utc
    event_start_local = (
        fallback_start.replace(tzinfo=timezone.utc)
        if fallback_start.tzinfo is None
        else fallback_start
    )
    base_date = stop.stop_date or (
        event_start_local.date() + timedelta(days=max(stop.day_number -1, 0))
    )
    slot_time= _SLOT_DEFAULT_START.get(stop.time_slot, time(9, 0))
    local_start = datetime.combine(base_date, slot_time).replace(tzinfo=event_tz)
    start_utc = _to_utc(local_start)
    return start_utc, start_utc + timedelta(minutes=duration_minutes)

def _build_stop_description(stop: PlanStop) -> str:
    lines: List[str] = [f"Ngày {stop.day_number}"]
    if stop.category:
        lines[0] += f" · {stop.category.value}"  
    if stop.address:
        lines.append(f"Địa chỉ: {stop.address}")

    dishes = [
        str(d.get("dish_name", "")).strip()
        for d in (stop.recommended_dishes or [])
        if isinstance(d, dict) and d.get("dish_name")
    ]
    if dishes:
        lines.append(f"Món gợi ý: {', '.join(dishes[:4])}")

    transit_parts: List[str] = []
    if stop.transport_mode:
        transit_parts.append(stop.transport_mode.value)
    if stop.transit_distance_km is not None:
        transit_parts.append(f"{stop.transit_distance_km:.1f} km")
    if stop.transit_duration_minutes is not None:
        transit_parts.append(f"{stop.transit_duration_minutes} phút")
    if transit_parts:
        lines.append(f"Di chuyển: {' · '.join(transit_parts)}")

    total_cost = Decimal(str(stop.estimated_cost or 0)) + Decimal(str(stop.transit_cost or 0))
    if total_cost > 0:
        lines.append(f"Chi phí dự kiến: {total_cost:,.0f} VNĐ")

    if stop.stop_status == StopStatus.ADAPTED_ON_TRIP and stop.change_reason:
        lines.append(f"Đã đổi lịch: {stop.change_reason}")
    elif stop.note:
        lines.append(f"Ghi chú: {stop.note}")

    map_url = _build_google_maps_stop_url(stop)
    if map_url:
        lines.append(f"Google Maps: {map_url}")
    return "\n".join(lines)

class CalendarService:
    @staticmethod
    def build_ics_content(
        event: Event,
        plan: Plan,
        stops: List[PlanStop],
        now: Optional[datetime] = None
    ) -> str:
        dtstamp = _fmt_ics_utc(now or datetime.now(timezone.utc))
        active_stops = sorted(
            (s for s in stops if s.stop_status not in _EXCLUDED_STOP_STATUSES),
            key=lambda s: (s.day_number, s.order_index),
        )

        raw_lines: List[str] = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//TripMate AI//Group Travel Itinerary//VI",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            f"X-WR-CALNAME:{_escape_ics_text(event.name)}",
            f"X-WR-CALDESC:{_escape_ics_text(f'{plan.title} (v{plan.version_number})')}",
        ]

        if not active_stops:
            trip_start = _to_utc(event.start_date or now or datetime.now(timezone.utc))
            trip_end = _to_utc(event.end_date or trip_start)
            if trip_end <= trip_start:
                trip_end = trip_start + timedelta(hours=2)
            raw_lines.extend(
                [
                    "BEGIN:VEVENT",
                    f"UID:tripmate-event-{event.id}-v{plan.version_number}@tripmate.ai",
                    f"DTSTAMP:{dtstamp}",
                    f"DTSTART:{_fmt_ics_utc(trip_start)}",
                    f"DTEND:{_fmt_ics_utc(trip_end)}",
                    f"SUMMARY:{_escape_ics_text(event.name)}",
                    f"LOCATION:{_escape_ics_text(event.destination or event.location or event.name)}",
                    f"DESCRIPTION:{_escape_ics_text(event.description or plan.title)}",
                    "STATUS:CONFIRMED",
                    "END:VEVENT",
                ]
            )
        else: 
            for stop in active_stops:
                start_dt, end_dt = _resolve_stop_window(stop, event)
                summary = f"[Ngày {stop.day_number}] {stop.place_name}"
                location = stop.address or stop.place_name
                description = _build_stop_description(stop)
                map_url = _build_google_maps_stop_url(stop)

                raw_lines.extend(
                    [
                        "BEGIN:VEVENT",
                        f"UID:tripmate-{stop.id}-v{plan.version_number}@tripmate.ai",
                        f"DTSTAMP:{dtstamp}",
                        f"DTSTART:{_fmt_ics_utc(start_dt)}",
                        f"DTEND:{_fmt_ics_utc(end_dt)}",
                        f"SUMMARY:{_escape_ics_text(summary)}",
                        f"LOCATION:{_escape_ics_text(location)}",
                        f"DESCRIPTION:{_escape_ics_text(description)}",
                    ]
                )
                if stop.lat is not None and stop.lng is not None:
                    raw_lines.append(f"GEO:{stop.lat:.6f};{stop.lng:.6f}")
                if map_url:
                    raw_lines.append(f"URL:{map_url}")
                raw_lines.extend(["STATUS:CONFIRMED", "END:VEVENT"])

        raw_lines.append("END:VCALENDAR")
        folded_lines = [_fold_ics_line(line) for line in raw_lines]
        return "\r\n".join(folded_lines) + "\r\n"

    @classmethod
    async def generate_event_calendar(
        cls,
        db: AsyncSession,
        event_id: str,
        plan_id: Optional[str] = None,
    ) -> Tuple[bytes, str]:
        event = (await db.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()
        if event is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Event room not found.",
            )

        plan = await ExportService._select_plan_for_export(
            db=db, event_id=event_id, plan_id=plan_id
        )

        stops_res = await db.execute(
            select(PlanStop)
            .where(PlanStop.plan_id == plan.id)
            .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
        )
        stops = list(stops_res.scalars().all())
        ics_text = cls.build_ics_content(event=event, plan=plan, stops=stops)
        filename = f"TripMate-{_slugify_filename(event.name)}-v{plan.version_number}.ics"
        return ics_text.encode("utf-8"), filename
