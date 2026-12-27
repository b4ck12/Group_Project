"""HTTP client for querying Google Flights without Playwright or API keys."""

from datetime import date
import re
from typing import Any
import urllib.parse

from curl_cffi import requests

from plane_ticket.kiwi import search_kiwi_flights
from plane_ticket.models import FlightSearchResult
from plane_ticket.parser import extract_ds1_payload, parse_ds1_flights

_IATA_RE = re.compile(r"^[A-Za-z]{3}$")
_VALID_CABINS = {"economy", "premium economy", "business", "first"}
_VALID_PROVIDERS = {"auto", "google", "kiwi"}


def _validate_iata(code: str, field_name: str) -> str:
    cleaned = code.strip().upper()
    if not _IATA_RE.fullmatch(cleaned):
        raise ValueError(f"{field_name} must be a 3-letter IATA airport code, got {code!r}")
    return cleaned


def _validate_date(value: str, field_name: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be in YYYY-MM-DD format, got {value!r}") from exc


def build_search_url(
    origin: str,
    destination: str,
    departure_date: str,
    *,
    return_date: str | None = None,
    currency: str = "VND",
    adults: int = 1,
    cabin: str = "economy",
    nonstop: bool = False,
    hl: str = "en",
) -> str:
    """Build a Google Flights search URL from validated query parameters."""
    orig = _validate_iata(origin, "origin")
    dest = _validate_iata(destination, "destination")
    dep = _validate_date(departure_date, "departure_date")

    if adults < 1:
        raise ValueError(f"adults must be >= 1, got {adults}")

    cabin_norm = cabin.strip().lower()
    if cabin_norm not in _VALID_CABINS:
        raise ValueError(f"cabin must be one of {sorted(_VALID_CABINS)}, got {cabin!r}")

    parts = [f"Flights to {dest} from {orig} on {dep.isoformat()}"]
    if return_date is not None:
        ret = _validate_date(return_date, "return_date")
        if ret < dep:
            raise ValueError("return_date cannot be earlier than departure_date")
        parts.append(f"through {ret.isoformat()}")
    else:
        parts.append("oneway")

    if cabin_norm != "economy":
        parts.append(cabin_norm)
    if adults > 1:
        parts.append(f"{adults} adults")
    if nonstop:
        parts.append("nonstop")

    query = urllib.parse.quote(" ".join(parts))
    curr = currency.strip().upper()
    return f"https://www.google.com/travel/flights?q={query}&curr={curr}&hl={hl}"


def _search_google_flights(
    orig: str,
    dest: str,
    departure_date: str,
    *,
    return_date: str | None,
    curr: str,
    adults: int,
    cabin: str,
    nonstop: bool,
    timeout: float,
    session: Any,
) -> FlightSearchResult:
    search_url = build_search_url(
        orig,
        dest,
        departure_date,
        return_date=return_date,
        currency=curr,
        adults=adults,
        cabin=cabin,
        nonstop=nonstop,
    )
    http = session or requests
    response = http.get(search_url, impersonate="chrome", timeout=timeout)
    if response.status_code != 200:
        raise RuntimeError(
            f"Google Flights request failed with HTTP {response.status_code}"
        )

    ds1 = extract_ds1_payload(response.text)
    flights = parse_ds1_flights(ds1, currency=curr, fallback_url=search_url)

    return FlightSearchResult(
        origin=orig,
        destination=dest,
        departure_date=departure_date,
        return_date=return_date,
        currency=curr,
        search_url=search_url,
        flights=flights,
    )


def search_flights(
    origin: str,
    destination: str,
    departure_date: str,
    *,
    return_date: str | None = None,
    currency: str = "VND",
    adults: int = 1,
    cabin: str = "economy",
    nonstop: bool = False,
    provider: str = "auto",
    timeout: float = 20.0,
    session: Any = None,
) -> FlightSearchResult:
    """Search flights for Vietnam domestic or worldwide routes."""
    orig = _validate_iata(origin, "origin")
    dest = _validate_iata(destination, "destination")
    _validate_date(departure_date, "departure_date")
    if return_date is not None:
        ret = _validate_date(return_date, "return_date")
        if ret < _validate_date(departure_date, "departure_date"):
            raise ValueError("return_date cannot be earlier than departure_date")
    if adults < 1:
        raise ValueError(f"adults must be >= 1, got {adults}")
    if cabin.strip().lower() not in _VALID_CABINS:
        raise ValueError(f"cabin must be one of {sorted(_VALID_CABINS)}, got {cabin!r}")

    prov = provider.strip().lower()
    if prov not in _VALID_PROVIDERS:
        raise ValueError(f"provider must be one of {sorted(_VALID_PROVIDERS)}, got {provider!r}")

    curr = currency.strip().upper()
    if prov == "google" or session is not None:
        return _search_google_flights(
            orig,
            dest,
            departure_date,
            return_date=return_date,
            curr=curr,
            adults=adults,
            cabin=cabin,
            nonstop=nonstop,
            timeout=timeout,
            session=session,
        )

    if prov == "kiwi":
        return search_kiwi_flights(
            orig,
            dest,
            departure_date,
            return_date=return_date,
            currency=curr,
            adults=adults,
            cabin=cabin,
            nonstop=nonstop,
            timeout=timeout,
        )

    # auto: Google Flights is always the primary source; fall back to Kiwi if challenged/unavailable
    try:
        res = _search_google_flights(
            orig,
            dest,
            departure_date,
            return_date=return_date,
            curr=curr,
            adults=adults,
            cabin=cabin,
            nonstop=nonstop,
            timeout=timeout,
            session=None,
        )
        if res.flights:
            return res
    except (RuntimeError, ValueError):
        pass

    return search_kiwi_flights(
        orig,
        dest,
        departure_date,
        return_date=return_date,
        currency=curr,
        adults=adults,
        cabin=cabin,
        nonstop=nonstop,
        timeout=timeout,
    )
