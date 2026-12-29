"""Parser for Google Flights AF_initDataCallback ds:1 payloads."""

import json
import re
import urllib.parse
from typing import Any

from plane_ticket.models import FlightOption, FlightSegment, compute_layovers

_DS1_PATTERN = re.compile(
    r"AF_initDataCallback\(\{key:\s*'ds:1'[^}]*?data:(\[.*?\]),\s*sideChannel:",
    re.S,
)


def parse_time(raw_time: list[int | None] | None) -> str:
    """Format Google Flights [hour] or [hour, minute] array into HH:MM."""
    if not raw_time:
        return "00:00"
    hour = raw_time[0] if len(raw_time) >= 1 and raw_time[0] is not None else 0
    minute = raw_time[1] if len(raw_time) >= 2 and raw_time[1] is not None else 0
    return f"{int(hour):02d}:{int(minute):02d}"


def parse_date(raw_date: list[int] | None) -> str:
    """Format Google Flights [year, month, day] array into YYYY-MM-DD."""
    if not raw_date or len(raw_date) < 3:
        return ""
    return f"{int(raw_date[0]):04d}-{int(raw_date[1]):02d}-{int(raw_date[2]):02d}"


def format_duration(minutes: int) -> str:
    """Format duration in minutes into 'Xh Ym' or 'Ym'."""
    total = max(0, int(minutes))
    hours, mins = divmod(total, 60)
    if hours == 0:
        return f"{mins}m"
    return f"{hours}h {mins:02d}m"


def extract_ds1_payload(html: str) -> list[Any]:
    """Extract and decode the ds:1 JSON array from Google Flights HTML."""
    match = _DS1_PATTERN.search(html)
    if not match:
        raise ValueError("Could not locate AF_initDataCallback ds:1 payload in response")
    return json.loads(match.group(1))


def build_booking_link(
    tfs: str | None,
    booking_token: str | None,
    currency: str,
    fallback_url: str,
    hl: str = "en",
) -> str:
    """Build a direct Google Flights booking link from tfs and tfu tokens."""
    if not tfs or not booking_token:
        return fallback_url
    params = urllib.parse.urlencode(
        {
            "tfs": tfs,
            "tfu": booking_token,
            "curr": currency.upper(),
            "hl": hl,
        }
    )
    return f"https://www.google.com/travel/flights/booking?{params}"


def _parse_segment(raw_leg: list[Any]) -> FlightSegment:
    flight_meta = raw_leg[22] if len(raw_leg) > 22 and raw_leg[22] else []
    carrier = flight_meta[0] if len(flight_meta) > 0 and flight_meta[0] else ""
    number = flight_meta[1] if len(flight_meta) > 1 and flight_meta[1] else ""
    airline = flight_meta[3] if len(flight_meta) > 3 and flight_meta[3] else carrier

    return FlightSegment(
        flight_number=f"{carrier}{number}".strip(),
        airline=str(airline),
        origin=str(raw_leg[3] or ""),
        destination=str(raw_leg[6] or ""),
        departure_date=parse_date(raw_leg[20] if len(raw_leg) > 20 else None),
        departure_time=parse_time(raw_leg[8] if len(raw_leg) > 8 else None),
        arrival_date=parse_date(raw_leg[21] if len(raw_leg) > 21 else None),
        arrival_time=parse_time(raw_leg[10] if len(raw_leg) > 10 else None),
        duration_minutes=int(raw_leg[11] or 0),
        aircraft=raw_leg[17] if len(raw_leg) > 17 else None,
    )


def _parse_flight_entry(
    entry: list[Any],
    *,
    is_best: bool,
    tfs: str | None,
    currency: str,
    fallback_url: str,
) -> FlightOption:
    info = entry[0]
    price_block = entry[1] if len(entry) > 1 and entry[1] else []

    raw_legs = info[2] or []
    segments = [_parse_segment(leg) for leg in raw_legs]

    price: int | None = None
    if price_block and isinstance(price_block[0], list) and len(price_block[0]) >= 2:
        raw_price = price_block[0][1]
        if raw_price is not None:
            price = int(raw_price)

    booking_token = (
        str(price_block[1]) if len(price_block) > 1 and price_block[1] else None
    )
    duration_minutes = int(info[9] or 0)

    return FlightOption(
        airlines=[str(a) for a in (info[1] or [])],
        origin=str(info[3] or ""),
        destination=str(info[6] or ""),
        departure_date=parse_date(info[4]),
        departure_time=parse_time(info[5]),
        arrival_date=parse_date(info[7]),
        arrival_time=parse_time(info[8]),
        duration_minutes=duration_minutes,
        duration_text=format_duration(duration_minutes),
        stops=max(0, len(segments) - 1),
        price=price,
        currency=currency.upper(),
        booking_link=build_booking_link(tfs, booking_token, currency, fallback_url),
        is_best=is_best,
        segments=segments,
        layovers=compute_layovers(segments),
    )


def parse_ds1_flights(
    ds1: list[Any],
    *,
    currency: str,
    fallback_url: str,
) -> list[FlightOption]:
    """Parse best and other flight options from a ds:1 payload."""
    tfs = ds1[12][0] if len(ds1) > 12 and ds1[12] else None

    results: list[FlightOption] = []
    groups = (
        (True, ds1[2][0] if len(ds1) > 2 and ds1[2] and ds1[2][0] else []),
        (False, ds1[3][0] if len(ds1) > 3 and ds1[3] and ds1[3][0] else []),
    )
    for is_best, entries in groups:
        for entry in entries:
            results.append(
                _parse_flight_entry(
                    entry,
                    is_best=is_best,
                    tfs=tfs,
                    currency=currency,
                    fallback_url=fallback_url,
                )
            )
    return results
