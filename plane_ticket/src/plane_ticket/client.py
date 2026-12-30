"""HTTP client for querying Google Flights without Playwright or API keys."""

import asyncio
from dataclasses import replace
from datetime import date, timedelta
import re
import time
from typing import Any, Callable
import urllib.parse

from curl_cffi import requests

from plane_ticket.airlines import matches_airline_query
from plane_ticket.airports import resolve_airport, resolve_currency
from plane_ticket.exceptions import (
    ProviderBlockedError,
    ProviderError,
    ProviderHTTPError,
    ValidationError,
)
from plane_ticket.kiwi import search_kiwi_flights
from plane_ticket.models import (
    MAX_SINGLE_BOOKING_PAX,
    DateFareSummary,
    FlightOption,
    FlightSearchResult,
    GroupBookingInfo,
    PassengerSpec,
    split_passenger_batches,
)
from plane_ticket.parser import extract_ds1_payload, parse_ds1_flights

_VALID_CABINS = {"economy", "premium economy", "business", "first"}
_VALID_PROVIDERS = {"auto", "google", "kiwi"}
_VALID_SORTS = {"price", "duration", "departure"}
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def _validate_date(value: str, field_name: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError(f"{field_name} must be in YYYY-MM-DD format, got {value!r}") from exc


def _validate_hhmm(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not _HHMM_RE.fullmatch(cleaned):
        raise ValidationError(f"{field_name} must be in HH:MM (00:00-23:59) format, got {value!r}")
    return cleaned


def build_search_url(
    origin: str,
    destination: str,
    departure_date: str,
    *,
    return_date: str | None = None,
    currency: str = "auto",
    adults: int = 1,
    children: int = 0,
    infants: int = 0,
    cabin: str = "economy",
    nonstop: bool = False,
    hl: str = "en",
) -> str:
    """Build a Google Flights search URL from validated query parameters."""
    orig = resolve_airport(origin, "origin")
    dest = resolve_airport(destination, "destination")
    dep = _validate_date(departure_date, "departure_date")
    pax = PassengerSpec(adults=adults, children=children, infants=infants)
    curr = resolve_currency(currency, orig)

    cabin_norm = cabin.strip().lower()
    if cabin_norm not in _VALID_CABINS:
        raise ValidationError(f"cabin must be one of {sorted(_VALID_CABINS)}, got {cabin!r}")

    parts = [f"Flights to {dest} from {orig} on {dep.isoformat()}"]
    if return_date is not None:
        ret = _validate_date(return_date, "return_date")
        if ret < dep:
            raise ValidationError("return_date cannot be earlier than departure_date")
        parts.append(f"through {ret.isoformat()}")
    else:
        parts.append("oneway")

    if cabin_norm != "economy":
        parts.append(cabin_norm)
    if pax.adults > 1 or pax.children > 0 or pax.infants > 0:
        adult_label = "adult" if pax.adults == 1 else "adults"
        parts.append(f"{pax.adults} {adult_label}")
    if pax.children > 0:
        child_label = "child" if pax.children == 1 else "children"
        parts.append(f"{pax.children} {child_label}")
    if pax.infants > 0:
        infant_label = "infant" if pax.infants == 1 else "infants"
        parts.append(f"{pax.infants} {infant_label}")
    if nonstop:
        parts.append("nonstop")

    query = urllib.parse.quote(" ".join(parts))
    return f"https://www.google.com/travel/flights?q={query}&curr={curr}&hl={hl}"


def _search_google_flights(
    orig: str,
    dest: str,
    departure_date: str,
    *,
    return_date: str | None,
    curr: str,
    adults: int,
    children: int = 0,
    infants: int = 0,
    cabin: str,
    nonstop: bool,
    timeout: float,
    session: Any,
    retries: int = 1,
) -> FlightSearchResult:
    search_url = build_search_url(
        orig,
        dest,
        departure_date,
        return_date=return_date,
        currency=curr,
        adults=adults,
        children=children,
        infants=infants,
        cabin=cabin,
        nonstop=nonstop,
    )
    http = session or requests
    last_exc: Exception | None = None
    attempts = max(1, retries)

    for attempt in range(attempts):
        response = http.get(search_url, impersonate="chrome", timeout=timeout)
        if response.status_code != 200:
            last_exc = ProviderHTTPError("google", response.status_code)
            if attempt + 1 < attempts:
                time.sleep(0.5 * (attempt + 1))
                continue
            raise last_exc

        try:
            ds1 = extract_ds1_payload(response.text)
        except ValueError as exc:
            last_exc = ProviderBlockedError("google", str(exc))
            if attempt + 1 < attempts:
                time.sleep(0.5 * (attempt + 1))
                continue
            raise last_exc from exc

        flights = parse_ds1_flights(ds1, currency=curr, fallback_url=search_url)
        return FlightSearchResult(
            origin=orig,
            destination=dest,
            departure_date=departure_date,
            return_date=return_date,
            currency=curr,
            search_url=search_url,
            flights=flights,
            passengers=PassengerSpec(adults=adults, children=children, infants=infants),
        )

    assert last_exc is not None
    raise last_exc


def _apply_pricing_and_filters(
    flights: list[FlightOption],
    *,
    queried_pax: int,
    requested_pax: int,
    airline: str | None,
    max_price: int | None,
    max_stops: int | None,
    departure_after: str | None,
    departure_before: str | None,
    arrival_after: str | None,
    arrival_before: str | None,
    sort_by: str | None,
) -> list[FlightOption]:
    updated: list[FlightOption] = []
    for f in flights:
        if f.price is not None and queried_pax > 0:
            per_person = int(round(f.price / queried_pax))
            total_price = (
                f.price
                if requested_pax == queried_pax
                else int(round(f.price * requested_pax / queried_pax))
            )
            f = replace(f, price=total_price, price_per_person=per_person)
        if airline and not matches_airline_query(f.airlines, airline):
            continue
        if max_stops is not None and f.stops > max_stops:
            continue
        if max_price is not None and (f.price is None or f.price > max_price):
            continue
        if departure_after is not None and f.departure_time < departure_after:
            continue
        if departure_before is not None and f.departure_time > departure_before:
            continue
        if arrival_after is not None and f.arrival_time < arrival_after:
            continue
        if arrival_before is not None and f.arrival_time > arrival_before:
            continue
        updated.append(f)

    if sort_by == "price":
        updated.sort(key=lambda x: (x.price is None, x.price or 0))
    elif sort_by == "duration":
        updated.sort(key=lambda x: x.duration_minutes)
    elif sort_by == "departure":
        updated.sort(key=lambda x: (x.departure_date, x.departure_time))
    return updated


def search_flights(
    origin: str,
    destination: str,
    departure_date: str,
    *,
    return_date: str | None = None,
    currency: str = "auto",
    adults: int = 1,
    children: int = 0,
    infants: int = 0,
    cabin: str = "economy",
    nonstop: bool = False,
    airline: str | None = None,
    max_price: int | None = None,
    max_stops: int | None = None,
    departure_after: str | None = None,
    departure_before: str | None = None,
    arrival_after: str | None = None,
    arrival_before: str | None = None,
    sort_by: str | None = None,
    provider: str = "auto",
    retries: int = 1,
    timeout: float = 20.0,
    session: Any = None,
) -> FlightSearchResult:
    """Search flights for Vietnam domestic or worldwide routes.

    Accepts either 3-letter IATA codes ('HAN', 'DAD', 'NRT') or city names
    ('Hà Nội', 'Đà Nẵng', 'Tokyo'). When total passengers exceed 9, the search
    automatically splits passengers into valid <=9 batches, verifies >=9 seats
    on the largest batch, and returns estimated total group pricing.
    """
    orig = resolve_airport(origin, "origin")
    dest = resolve_airport(destination, "destination")
    dep = _validate_date(departure_date, "departure_date")
    if return_date is not None:
        ret = _validate_date(return_date, "return_date")
        if ret < dep:
            raise ValidationError("return_date cannot be earlier than departure_date")

    pax = PassengerSpec(adults=adults, children=children, infants=infants)
    if cabin.strip().lower() not in _VALID_CABINS:
        raise ValidationError(f"cabin must be one of {sorted(_VALID_CABINS)}, got {cabin!r}")

    prov = provider.strip().lower()
    if prov not in _VALID_PROVIDERS:
        raise ValidationError(f"provider must be one of {sorted(_VALID_PROVIDERS)}, got {provider!r}")

    sort_norm = sort_by.strip().lower() if sort_by else None
    if sort_norm is not None and sort_norm not in _VALID_SORTS:
        raise ValidationError(f"sort_by must be one of {sorted(_VALID_SORTS)}, got {sort_by!r}")

    dep_after = _validate_hhmm(departure_after, "departure_after")
    dep_before = _validate_hhmm(departure_before, "departure_before")
    arr_after = _validate_hhmm(arrival_after, "arrival_after")
    arr_before = _validate_hhmm(arrival_before, "arrival_before")

    curr = resolve_currency(currency, orig)

    group_info: GroupBookingInfo | None = None
    query_pax = pax
    if pax.total > MAX_SINGLE_BOOKING_PAX:
        batches = split_passenger_batches(pax, max_per_booking=MAX_SINGLE_BOOKING_PAX)
        query_pax = batches[0]
        batch_sizes = [b.total for b in batches]
        group_info = GroupBookingInfo(
            is_group_booking=True,
            max_verified_seats=query_pax.total,
            seats_confirmed=False,
            batches=batches,
            note=(
                f"Online search caps at {MAX_SINGLE_BOOKING_PAX} passengers/booking. "
                f"Verified >= {query_pax.total} seats available; total price is estimated for "
                f"{pax.total} passengers. Split into {len(batches)} bookings ({batch_sizes}) "
                f"or contact the airline Group Desk to confirm all {pax.total} seats."
            ),
        )

    def _run_provider() -> FlightSearchResult:
        if prov == "google" or session is not None:
            return _search_google_flights(
                orig,
                dest,
                departure_date,
                return_date=return_date,
                curr=curr,
                adults=query_pax.adults,
                children=query_pax.children,
                infants=query_pax.infants,
                cabin=cabin,
                nonstop=nonstop,
                timeout=timeout,
                session=session,
                retries=retries,
            )
        if prov == "kiwi":
            return search_kiwi_flights(
                orig,
                dest,
                departure_date,
                return_date=return_date,
                currency=curr,
                adults=query_pax.adults,
                children=query_pax.children,
                infants=query_pax.infants,
                cabin=cabin,
                nonstop=nonstop,
                timeout=timeout,
            )
        try:
            res = _search_google_flights(
                orig,
                dest,
                departure_date,
                return_date=return_date,
                curr=curr,
                adults=query_pax.adults,
                children=query_pax.children,
                infants=query_pax.infants,
                cabin=cabin,
                nonstop=nonstop,
                timeout=timeout,
                session=None,
                retries=retries,
            )
            if res.flights:
                return res
        except (ProviderError, RuntimeError, ValueError):
            pass

        return search_kiwi_flights(
            orig,
            dest,
            departure_date,
            return_date=return_date,
            currency=curr,
            adults=query_pax.adults,
            children=query_pax.children,
            infants=query_pax.infants,
            cabin=cabin,
            nonstop=nonstop,
            timeout=timeout,
        )

    raw_result = _run_provider()
    filtered_flights = _apply_pricing_and_filters(
        raw_result.flights,
        queried_pax=query_pax.total,
        requested_pax=pax.total,
        airline=airline,
        max_price=max_price,
        max_stops=max_stops,
        departure_after=dep_after,
        departure_before=dep_before,
        arrival_after=arr_after,
        arrival_before=arr_before,
        sort_by=sort_norm,
    )
    return FlightSearchResult(
        origin=raw_result.origin,
        destination=raw_result.destination,
        departure_date=raw_result.departure_date,
        return_date=raw_result.return_date,
        currency=raw_result.currency,
        search_url=raw_result.search_url,
        flights=filtered_flights,
        passengers=pax,
        group_info=group_info,
    )


async def async_search_flights(*args: Any, **kwargs: Any) -> FlightSearchResult:
    """Async wrapper around `search_flights` for FastAPI/asyncio/bot apps."""
    return await asyncio.to_thread(search_flights, *args, **kwargs)


def search_date_range(
    origin: str,
    destination: str,
    start_date: str,
    *,
    days: int = 7,
    trip_length_days: int | None = None,
    currency: str = "auto",
    adults: int = 1,
    children: int = 0,
    infants: int = 0,
    cabin: str = "economy",
    nonstop: bool = False,
    airline: str | None = None,
    max_price: int | None = None,
    max_stops: int | None = None,
    departure_after: str | None = None,
    departure_before: str | None = None,
    arrival_after: str | None = None,
    arrival_before: str | None = None,
    sort_by: str = "date",
    provider: str = "auto",
    delay_seconds: float = 0.3,
    search_fn: Callable[..., FlightSearchResult] = search_flights,
) -> list[DateFareSummary]:
    """Scan consecutive departure dates and return the cheapest fare per day."""
    if days < 1 or days > 31:
        raise ValidationError(f"days must be between 1 and 31, got {days}")
    if sort_by not in {"date", "price"}:
        raise ValidationError(f"sort_by must be 'date' or 'price', got {sort_by!r}")
    orig = resolve_airport(origin, "origin")
    dest = resolve_airport(destination, "destination")
    start = _validate_date(start_date, "start_date")
    resolved_curr = resolve_currency(currency, orig)

    summaries: list[DateFareSummary] = []
    for offset in range(days):
        dep = start + timedelta(days=offset)
        ret_str = (
            (dep + timedelta(days=trip_length_days)).isoformat()
            if trip_length_days is not None
            else None
        )
        try:
            res = search_fn(
                orig,
                dest,
                dep.isoformat(),
                return_date=ret_str,
                currency=resolved_curr,
                adults=adults,
                children=children,
                infants=infants,
                cabin=cabin,
                nonstop=nonstop,
                airline=airline,
                max_price=max_price,
                max_stops=max_stops,
                departure_after=departure_after,
                departure_before=departure_before,
                arrival_after=arrival_after,
                arrival_before=arrival_before,
                sort_by="price",
                provider=provider,
            )
            priced = [f for f in res.flights if f.price is not None]
            cheapest = min(priced, key=lambda f: (f.price or 0, f.duration_minutes)) if priced else None
            summaries.append(
                DateFareSummary(
                    departure_date=dep.isoformat(),
                    cheapest_price=cheapest.price if cheapest else None,
                    currency=res.currency,
                    flights_count=len(res.flights),
                    cheapest_flight=cheapest,
                )
            )
        except Exception as exc:
            summaries.append(
                DateFareSummary(
                    departure_date=dep.isoformat(),
                    cheapest_price=None,
                    currency=resolved_curr,
                    flights_count=0,
                    cheapest_flight=None,
                    error=str(exc),
                )
            )
        if delay_seconds > 0 and offset + 1 < days:
            time.sleep(delay_seconds)

    if sort_by == "price":
        summaries.sort(
            key=lambda s: (
                s.cheapest_price is None,
                s.cheapest_price or 0,
                s.cheapest_flight.duration_minutes if s.cheapest_flight else 999999,
                s.departure_date,
            )
        )
    return summaries


def find_best_dates(
    origin: str,
    destination: str,
    start_date: str,
    *,
    days: int = 7,
    top_n: int = 5,
    trip_length_days: int | None = None,
    currency: str = "auto",
    adults: int = 1,
    children: int = 0,
    infants: int = 0,
    cabin: str = "economy",
    nonstop: bool = False,
    airline: str | None = None,
    max_price: int | None = None,
    max_stops: int | None = None,
    departure_after: str | None = None,
    departure_before: str | None = None,
    arrival_after: str | None = None,
    arrival_before: str | None = None,
    provider: str = "auto",
    delay_seconds: float = 0.3,
    search_fn: Callable[..., FlightSearchResult] = search_flights,
) -> list[DateFareSummary]:
    """Return the top_n cheapest/best departure dates within a date window."""
    ranked = search_date_range(
        origin,
        destination,
        start_date,
        days=days,
        trip_length_days=trip_length_days,
        currency=currency,
        adults=adults,
        children=children,
        infants=infants,
        cabin=cabin,
        nonstop=nonstop,
        airline=airline,
        max_price=max_price,
        max_stops=max_stops,
        departure_after=departure_after,
        departure_before=departure_before,
        arrival_after=arrival_after,
        arrival_before=arrival_before,
        sort_by="price",
        provider=provider,
        delay_seconds=delay_seconds,
        search_fn=search_fn,
    )
    available = [s for s in ranked if s.cheapest_price is not None]
    return available[: max(1, top_n)]
