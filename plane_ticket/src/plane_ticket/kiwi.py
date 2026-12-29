"""Kiwi.com public GraphQL flight search provider (no Playwright, no API key)."""

from datetime import datetime
from typing import Any

from curl_cffi import requests

from plane_ticket.exceptions import ProviderError, ProviderHTTPError
from plane_ticket.models import FlightOption, FlightSearchResult, FlightSegment, compute_layovers
from plane_ticket.parser import format_duration

_GRAPHQL_URL = "https://api.skypicker.com/umbrella/v2/graphql"
_CABIN_MAP = {
    "economy": "ECONOMY",
    "premium economy": "PREMIUM_ECONOMY",
    "business": "BUSINESS",
    "first": "FIRST_CLASS",
}

_ONEWAY_QUERY = """
query SearchOneWayItinerariesQuery($search: SearchOnewayInput!, $filter: ItinerariesFilterInput, $options: ItinerariesOptionsInput) {
  onewayItineraries(search: $search, filter: $filter, options: $options) {
    __typename
    ... on AppError {
      error: message
    }
    ... on Itineraries {
      itineraries {
        id
        price { amount }
        duration
        bookingOptions {
          edges {
            node {
              bookingUrl
              price { amount }
            }
          }
        }
        ... on ItineraryOneWay {
          sector {
            duration
            sectorSegments {
              segment {
                code
                duration
                carrier { name code }
                source { station { code } localTime }
                destination { station { code } localTime }
              }
            }
          }
        }
      }
    }
  }
}
"""

_RETURN_QUERY = """
query SearchReturnItinerariesQuery($search: SearchReturnInput!, $filter: ItinerariesFilterInput, $options: ItinerariesOptionsInput) {
  returnItineraries(search: $search, filter: $filter, options: $options) {
    __typename
    ... on AppError {
      error: message
    }
    ... on Itineraries {
      itineraries {
        id
        price { amount }
        duration
        bookingOptions {
          edges {
            node {
              bookingUrl
              price { amount }
            }
          }
        }
        ... on ItineraryReturn {
          outbound {
            duration
            sectorSegments {
              segment {
                code
                duration
                carrier { name code }
                source { station { code } localTime }
                destination { station { code } localTime }
              }
            }
          }
          inbound {
            duration
            sectorSegments {
              segment {
                code
                duration
                carrier { name code }
                source { station { code } localTime }
                destination { station { code } localTime }
              }
            }
          }
        }
      }
    }
  }
}
"""


def _split_iso_datetime(iso_str: str) -> tuple[str, str]:
    dt = datetime.fromisoformat(iso_str)
    return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M")


def _parse_kiwi_segment(item: dict[str, Any]) -> FlightSegment:
    seg = item["segment"]
    carrier = seg.get("carrier") or {}
    carrier_code = str(carrier.get("code") or "")
    carrier_name = str(carrier.get("name") or carrier_code)
    flight_code = str(seg.get("code") or "")

    dep_date, dep_time = _split_iso_datetime(seg["source"]["localTime"])
    arr_date, arr_time = _split_iso_datetime(seg["destination"]["localTime"])

    return FlightSegment(
        flight_number=f"{carrier_code}{flight_code}".strip(),
        airline=carrier_name,
        origin=str(seg["source"]["station"]["code"]),
        destination=str(seg["destination"]["station"]["code"]),
        departure_date=dep_date,
        departure_time=dep_time,
        arrival_date=arr_date,
        arrival_time=arr_time,
        duration_minutes=max(0, int(seg.get("duration") or 0) // 60),
    )


def parse_kiwi_itineraries(
    itineraries: list[dict[str, Any]],
    *,
    currency: str,
    is_return: bool,
    fallback_url: str = "https://www.kiwi.com/en/",
) -> list[FlightOption]:
    """Parse Kiwi GraphQL itineraries into FlightOption objects."""
    results: list[FlightOption] = []
    for idx, item in enumerate(itineraries):
        sector = item.get("outbound" if is_return else "sector") or {}
        raw_segments = sector.get("sectorSegments") or []
        if not raw_segments:
            continue

        segments = [_parse_kiwi_segment(s) for s in raw_segments]
        return_segments: list[FlightSegment] = []
        if is_return:
            inbound_raw = (item.get("inbound") or {}).get("sectorSegments") or []
            return_segments = [_parse_kiwi_segment(s) for s in inbound_raw]
        airlines = list(dict.fromkeys(s.airline for s in segments if s.airline))

        duration_sec = int(sector.get("duration") or item.get("duration") or 0)
        duration_minutes = max(0, duration_sec // 60)

        amount_raw = (item.get("price") or {}).get("amount")
        price = int(round(float(amount_raw))) if amount_raw is not None else None

        booking_link = fallback_url
        edges = ((item.get("bookingOptions") or {}).get("edges")) or []
        if edges:
            rel_url = ((edges[0].get("node") or {}).get("bookingUrl")) or ""
            if rel_url.startswith("/"):
                booking_link = f"https://www.kiwi.com{rel_url}"
            elif rel_url.startswith("https://"):
                booking_link = rel_url

        results.append(
            FlightOption(
                airlines=airlines,
                origin=segments[0].origin,
                destination=segments[-1].destination,
                departure_date=segments[0].departure_date,
                departure_time=segments[0].departure_time,
                arrival_date=segments[-1].arrival_date,
                arrival_time=segments[-1].arrival_time,
                duration_minutes=duration_minutes,
                duration_text=format_duration(duration_minutes),
                stops=max(0, len(segments) - 1),
                price=price,
                currency=currency.upper(),
                booking_link=booking_link,
                is_best=idx < 3,
                segments=segments,
                layovers=compute_layovers(segments),
                return_segments=return_segments,
            )
        )
    return results


def _build_kiwi_search_url(
    origin: str,
    destination: str,
    departure_date: str,
    return_date: str | None,
) -> str:
    ret_part = return_date if return_date else "oneway"
    return f"https://www.kiwi.com/en/search/results/{origin}/{destination}/{departure_date}/{ret_part}"


def search_kiwi_flights(
    origin: str,
    destination: str,
    departure_date: str,
    *,
    return_date: str | None = None,
    currency: str = "USD",
    adults: int = 1,
    children: int = 0,
    infants: int = 0,
    cabin: str = "economy",
    nonstop: bool = False,
    limit: int = 20,
    timeout: float = 20.0,
    session: Any = None,
) -> FlightSearchResult:
    """Query Kiwi.com GraphQL for one-way or round-trip flights."""
    orig = origin.strip().upper()
    dest = destination.strip().upper()
    is_return = return_date is not None

    itinerary_input: dict[str, Any] = {
        "source": {"ids": [f"Station:airport:{orig}"]},
        "destination": {"ids": [f"Station:airport:{dest}"]},
        "outboundDepartureDate": {
            "start": f"{departure_date}T00:00:00",
            "end": f"{departure_date}T23:59:59",
        },
    }
    if is_return:
        itinerary_input["inboundDepartureDate"] = {
            "start": f"{return_date}T00:00:00",
            "end": f"{return_date}T23:59:59",
        }

    filter_input: dict[str, Any] = {"limit": limit}
    if nonstop:
        filter_input["maxStopsCount"] = 0

    query = _RETURN_QUERY if is_return else _ONEWAY_QUERY
    feature = "SearchReturnItinerariesQuery" if is_return else "SearchOneWayItinerariesQuery"
    field_name = "returnItineraries" if is_return else "onewayItineraries"
    url = f"{_GRAPHQL_URL}?featureName={feature}"
    search_url = _build_kiwi_search_url(orig, dest, departure_date, return_date)
    http = session or requests

    curr_to_try = currency.strip().lower()
    for attempt_curr in (curr_to_try, "usd"):
        variables = {
            "search": {
                "itinerary": itinerary_input,
                "passengers": {"adults": adults, "children": children, "infants": infants},
                "cabinClass": {
                    "cabinClass": _CABIN_MAP[cabin.strip().lower()],
                    "applyMixedClasses": False,
                },
            },
            "filter": filter_input,
            "options": {"currency": attempt_curr, "locale": "en", "partner": "skypicker"},
        }
        resp = http.post(
            url,
            json={"query": query, "variables": variables},
            headers={"content-type": "application/json"},
            impersonate="chrome",
            timeout=timeout,
        )
        if resp.status_code != 200:
            raise ProviderHTTPError("kiwi", resp.status_code)

        payload = resp.json()
        node = (payload.get("data") or {}).get(field_name) or {}
        if node.get("__typename") == "AppError":
            err_msg = str(node.get("error") or "Unknown Kiwi error")
            if "Currency not valid" in err_msg and attempt_curr != "usd":
                continue
            raise ProviderError(f"Kiwi GraphQL error: {err_msg}")

        raw_itineraries = node.get("itineraries") or []
        final_curr = attempt_curr.upper()
        flights = parse_kiwi_itineraries(
            raw_itineraries,
            currency=final_curr,
            is_return=is_return,
            fallback_url=search_url,
        )
        return FlightSearchResult(
            origin=orig,
            destination=dest,
            departure_date=departure_date,
            return_date=return_date,
            currency=final_curr,
            search_url=search_url,
            flights=flights,
        )

    raise RuntimeError("Kiwi GraphQL failed for all currency attempts")
