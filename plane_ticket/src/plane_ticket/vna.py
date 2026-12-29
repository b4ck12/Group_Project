"""Vietnam Airlines official public fare-matrix client (no Playwright, no API key)."""

from dataclasses import asdict, dataclass
from datetime import date
from plane_ticket.airports import resolve_airport
from plane_ticket.exceptions import ProviderHTTPError, ValidationError
from typing import Any

from curl_cffi import requests

_FARE_MATRIX_URL = (
    "https://integration-middleware-website.vietnamairlines.com"
    "/api/v1/public/flight/fare-matrix"
)
_VNA_HOME_URL = "https://www.vietnamairlines.com/vn/vi/home"


@dataclass(frozen=True, slots=True)
class VnaFareCell:
    """Single departure/return date pair lowest fare from Vietnam Airlines."""

    origin: str
    destination: str
    departure_date: str
    return_date: str
    price: float
    currency: str
    is_lowest: bool
    booking_link: str


@dataclass(frozen=True, slots=True)
class VnaFareMatrixResult:
    """Official Vietnam Airlines round-trip fare matrix result."""

    origin: str
    destination: str
    departure_date: str
    return_date: str
    currency: str
    exact_match: VnaFareCell | None
    fares: list[VnaFareCell]

    def to_dict(self) -> dict:
        return asdict(self)


def _validate_iata(code: str, field_name: str) -> str:
    return resolve_airport(code, field_name)


def _validate_date(value: str, field_name: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError(f"{field_name} must be in YYYY-MM-DD format, got {value!r}") from exc


def build_vna_booking_url(origin: str, destination: str) -> str:
    """Return the official Vietnam Airlines booking portal URL."""
    _ = _validate_iata(origin, "origin")
    _ = _validate_iata(destination, "destination")
    return _VNA_HOME_URL


def parse_vna_fare_matrix(
    payload: dict[str, Any],
    origin: str,
    destination: str,
) -> list[VnaFareCell]:
    """Parse VNA fare-matrix JSON response into VnaFareCell items."""
    orig = origin.strip().upper()
    dest = destination.strip().upper()
    booking_url = build_vna_booking_url(orig, dest)
    data = payload.get("data") or {}
    default_currency = str(data.get("currencyCode") or "USD").upper()

    cells: list[VnaFareCell] = []
    for row in data.get("rows") or []:
        for cell in row.get("cells") or []:
            if not cell.get("available"):
                continue
            raw_price = cell.get("totalPrice")
            if raw_price is None:
                continue
            curr = str(cell.get("currencyCode") or default_currency).upper()
            cells.append(
                VnaFareCell(
                    origin=orig,
                    destination=dest,
                    departure_date=str(cell.get("departureDate") or ""),
                    return_date=str(cell.get("returnDate") or ""),
                    price=round(float(raw_price) / 100.0, 2),
                    currency=curr,
                    is_lowest=bool(cell.get("lowest")),
                    booking_link=booking_url,
                )
            )
    return cells


def search_vna_fare_matrix(
    origin: str,
    destination: str,
    departure_date: str,
    return_date: str,
    *,
    adults: int = 1,
    children: int = 0,
    infants: int = 0,
    flexibility: int = 3,
    country_code: str = "VN",
    timeout: float = 20.0,
    verify_ssl: bool = False,
    session: Any = None,
) -> VnaFareMatrixResult:
    """Query Vietnam Airlines official fare-matrix API for lowest round-trip fares.

    Note: `verify_ssl` defaults to False because the middleware endpoint currently
    omits an intermediate CA from the default certifi bundle.
    """
    orig = _validate_iata(origin, "origin")
    dest = _validate_iata(destination, "destination")
    dep = _validate_date(departure_date, "departure_date")
    ret = _validate_date(return_date, "return_date")
    if ret < dep:
        raise ValueError("return_date cannot be earlier than departure_date")
    if adults < 1:
        raise ValueError(f"adults must be >= 1, got {adults}")
    if children < 0 or infants < 0 or infants > adults:
        raise ValueError("Invalid children/infants count")

    travelers = (
        [{"passengerTypeCode": "ADT"} for _ in range(adults)]
        + [{"passengerTypeCode": "CHD"} for _ in range(children)]
        + [{"passengerTypeCode": "INF"} for _ in range(infants)]
    )
    body = {
        "originLocationCode": orig,
        "destinationLocationCode": dest,
        "departureDate": dep.isoformat(),
        "returnDate": ret.isoformat(),
        "flexibility": flexibility,
        "commercialFareFamilies": ["WEB"],
        "travelers": travelers,
        "totalCol": 7,
        "countryCode": country_code.strip().upper(),
    }
    headers = {
        "origin": "https://www.vietnamairlines.com",
        "referer": "https://www.vietnamairlines.com/",
        "accept": "application/json",
        "content-type": "application/json",
    }

    http = session or requests
    resp = http.post(
        _FARE_MATRIX_URL,
        json=body,
        headers=headers,
        impersonate="chrome",
        verify=verify_ssl,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise ProviderHTTPError("vna", resp.status_code)

    payload = resp.json()
    fares = parse_vna_fare_matrix(payload, orig, dest)
    currency = fares[0].currency if fares else str(
        (payload.get("data") or {}).get("currencyCode") or "USD"
    ).upper()
    exact = next(
        (f for f in fares if f.departure_date == dep.isoformat() and f.return_date == ret.isoformat()),
        None,
    )

    return VnaFareMatrixResult(
        origin=orig,
        destination=dest,
        departure_date=dep.isoformat(),
        return_date=ret.isoformat(),
        currency=currency,
        exact_match=exact,
        fares=fares,
    )
