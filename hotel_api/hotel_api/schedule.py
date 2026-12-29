"""Check-in / check-out time extraction and stay schedule calculation helpers."""
from __future__ import annotations

import datetime as dt
import re
from typing import Optional

from pydantic import BaseModel, Field


class StaySchedule(BaseModel):
    """Exact check-in / check-out timeline for trip planning."""

    check_in_date: str = Field(..., description="YYYY-MM-DD")
    check_out_date: str = Field(..., description="YYYY-MM-DD")
    nights: int = Field(..., ge=1)
    check_in_time: str = Field(default="14:00", description="Check-in time in HH:MM (24h)")
    check_out_time: str = Field(default="12:00", description="Check-out time in HH:MM (24h)")
    check_in_datetime: str = Field(..., description="ISO-8601 local datetime YYYY-MM-DDTHH:MM:00")
    check_out_datetime: str = Field(..., description="ISO-8601 local datetime YYYY-MM-DDTHH:MM:00")
    total_stay_hours: float = Field(..., description="Total hours between check-in and check-out")
    days_until_check_in: int = Field(..., description="Days from today until check-in date")
    is_default_time: bool = Field(
        default=True,
        description="False when check-in/check-out times were extracted directly from the hotel listing; True when standard 14:00/12:00 defaults were used",
    )


def parse_time_hhmm(raw: Optional[str]) -> Optional[str]:
    """Normalize a time string like '14:00', '2:00 PM', '14h00', '14:00 - 23:00' into 'HH:MM' (24h)."""
    if not raw:
        return None
    s = raw.strip()
    # Match 12-hour format with AM/PM first (e.g. '2:00 PM', '12:00 AM', '2 PM')
    m12 = re.search(r"\b(\d{1,2})(?:[:h](\d{2}))?\s*(AM|PM|SA|CH)\b", s, re.I)
    if m12:
        hr = int(m12.group(1))
        mn = int(m12.group(2) or 0)
        ampm = m12.group(3).upper()
        if ampm in ("PM", "CH") and hr < 12:
            hr += 12
        elif ampm in ("AM", "SA") and hr == 12:
            hr = 0
        if 0 <= hr <= 23 and 0 <= mn <= 59:
            return f"{hr:02d}:{mn:02d}"

    # Match 24-hour format (e.g. '14:00', '14h30')
    m24 = re.search(r"\b([01]?\d|2[0-3])[:h]([0-5]\d)\b", s)
    if m24:
        return f"{int(m24.group(1)):02d}:{int(m24.group(2)):02d}"
    return None


def extract_checkin_checkout_times(text: str) -> tuple[Optional[str], Optional[str]]:
    """Extract (check_in_time, check_out_time) in HH:MM from hotel HTML or plain text."""
    if not text:
        return None, None
    # Strip tags lightly so adjacent label + value match cleanly
    plain = re.sub(r"<[^>]+>", " ", text)
    plain = re.sub(r"\s+", " ", plain)

    ci_time: Optional[str] = None
    co_time: Optional[str] = None

    ci_patterns = [
        r"(?:giờ\s+nhận\s+phòng|nhận\s+phòng|check[\s\-]?in\s*(?:time|from)?)\s*[:\-]?\s*(?:từ|from|sau|after)?\s*(\d{1,2}(?:[:h]\d{2})?\s*(?:AM|PM|SA|CH)?)",
        r'"checkinTime"\s*:\s*"([^"]+)"',
    ]
    for pat in ci_patterns:
        m = re.search(pat, plain, re.I)
        if m:
            parsed = parse_time_hhmm(m.group(1))
            if parsed:
                ci_time = parsed
                break

    co_patterns = [
        r"(?:giờ\s+trả\s+phòng|trả\s+phòng|check[\s\-]?out\s*(?:time|until|before)?)\s*[:\-]?\s*(?:đến|trước|until|before|by)?\s*(\d{1,2}(?:[:h]\d{2})?\s*(?:AM|PM|SA|CH)?)",
        r'"checkoutTime"\s*:\s*"([^"]+)"',
    ]
    for pat in co_patterns:
        m = re.search(pat, plain, re.I)
        if m:
            parsed = parse_time_hhmm(m.group(1))
            if parsed:
                co_time = parsed
                break

    return ci_time, co_time


def build_stay_schedule(
    check_in: str,
    check_out: str,
    *,
    check_in_time: Optional[str] = None,
    check_out_time: Optional[str] = None,
    default_check_in_time: str = "14:00",
    default_check_out_time: str = "12:00",
) -> StaySchedule:
    """Compute a complete StaySchedule with ISO datetimes, nights, total hours, and countdown."""
    ci_date = dt.date.fromisoformat(check_in)
    co_date = dt.date.fromisoformat(check_out)
    nights = max(1, (co_date - ci_date).days)

    parsed_ci = parse_time_hhmm(check_in_time)
    parsed_co = parse_time_hhmm(check_out_time)
    is_default = parsed_ci is None and parsed_co is None

    ci_hhmm = parsed_ci or default_check_in_time
    co_hhmm = parsed_co or default_check_out_time

    ci_h, ci_m = (int(x) for x in ci_hhmm.split(":"))
    co_h, co_m = (int(x) for x in co_hhmm.split(":"))

    ci_dt = dt.datetime(ci_date.year, ci_date.month, ci_date.day, ci_h, ci_m, 0)
    co_dt = dt.datetime(co_date.year, co_date.month, co_date.day, co_h, co_m, 0)

    total_hours = round((co_dt - ci_dt).total_seconds() / 3600.0, 2)
    days_until = (ci_date - dt.date.today()).days

    return StaySchedule(
        check_in_date=check_in,
        check_out_date=check_out,
        nights=nights,
        check_in_time=ci_hhmm,
        check_out_time=co_hhmm,
        check_in_datetime=ci_dt.isoformat(timespec="seconds"),
        check_out_datetime=co_dt.isoformat(timespec="seconds"),
        total_stay_hours=total_hours,
        days_until_check_in=days_until,
        is_default_time=is_default,
    )
