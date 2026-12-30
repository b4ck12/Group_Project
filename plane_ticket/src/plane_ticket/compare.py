"""Cross-provider flight comparison across Google Flights and Kiwi.com."""

from dataclasses import asdict, dataclass
from typing import Callable

from plane_ticket.airlines import matches_airline_query
from plane_ticket.airports import resolve_airport, resolve_currency
from plane_ticket.client import search_flights
from plane_ticket.models import FlightOption, FlightSearchResult


@dataclass(frozen=True, slots=True)
class MatchedFlightComparison:
    """Single flight itinerary compared across multiple providers."""

    airlines: list[str]
    flight_numbers: list[str]
    origin: str
    destination: str
    departure_date: str
    departure_time: str
    arrival_date: str
    arrival_time: str
    duration_text: str
    stops: int
    prices: dict[str, str]
    booking_links: dict[str, str]


@dataclass(frozen=True, slots=True)
class FlightComparisonReport:
    """Cross-provider comparison report."""

    origin: str
    destination: str
    departure_date: str
    return_date: str | None
    providers_checked: list[str]
    errors: dict[str, str]
    rows: list[MatchedFlightComparison]

    def to_dict(self) -> dict:
        return asdict(self)


def _match_key(flight: FlightOption) -> tuple[tuple[str, ...], str, str, str]:
    fns = tuple(seg.flight_number for seg in flight.segments if seg.flight_number)
    return (fns, flight.departure_date, flight.departure_time, flight.arrival_time)


def _matches_airline(flight: FlightOption, airline_filter: str | None) -> bool:
    return matches_airline_query(flight.airlines, airline_filter)


def _format_price_str(flight: FlightOption) -> str:
    if flight.price is None:
        return "N/A"
    return f"{flight.price:,} {flight.currency}"


def compare_flights(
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
    airline_filter: str | None = None,
    search_fn: Callable[..., FlightSearchResult] = search_flights,
) -> FlightComparisonReport:
    """Query Google Flights and Kiwi.com in the matching currency and cross-check flights."""
    orig = resolve_airport(origin, "origin")
    dest = resolve_airport(destination, "destination")
    curr = resolve_currency(currency, orig)
    provider_specs = [
        ("google", curr),
        ("kiwi", curr),
    ]
    providers_checked: list[str] = []
    errors: dict[str, str] = {}
    grouped: dict[tuple[tuple[str, ...], str, str, str], dict] = {}

    for prov_name, curr in provider_specs:
        try:
            search_kwargs: dict = {
                "return_date": return_date,
                "currency": curr,
                "adults": adults,
                "cabin": cabin,
                "nonstop": nonstop,
                "provider": prov_name,
            }
            if children:
                search_kwargs["children"] = children
            if infants:
                search_kwargs["infants"] = infants
            res = search_fn(
                origin,
                destination,
                departure_date,
                **search_kwargs,
            )
            providers_checked.append(prov_name)
        except Exception as exc:
            errors[prov_name] = str(exc)
            continue

        for flight in res.flights:
            if not _matches_airline(flight, airline_filter):
                continue
            key = _match_key(flight)
            if key not in grouped:
                grouped[key] = {
                    "airlines": flight.airlines,
                    "flight_numbers": [s.flight_number for s in flight.segments if s.flight_number],
                    "origin": flight.origin,
                    "destination": flight.destination,
                    "departure_date": flight.departure_date,
                    "departure_time": flight.departure_time,
                    "arrival_date": flight.arrival_date,
                    "arrival_time": flight.arrival_time,
                    "duration_text": flight.duration_text,
                    "stops": flight.stops,
                    "prices": {},
                    "booking_links": {},
                }
            grouped[key]["prices"][prov_name] = _format_price_str(flight)
            grouped[key]["booking_links"][prov_name] = flight.booking_link

    rows = [MatchedFlightComparison(**item) for item in grouped.values()]
    return FlightComparisonReport(
        origin=orig,
        destination=dest,
        departure_date=departure_date,
        return_date=return_date,
        providers_checked=providers_checked,
        errors=errors,
        rows=rows,
    )
