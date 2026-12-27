"""Data models for flight search results."""

from dataclasses import asdict, dataclass


@dataclass(frozen=True, slots=True)
class FlightSegment:
    """Single flight leg between two airports."""

    flight_number: str
    airline: str
    origin: str
    destination: str
    departure_date: str
    departure_time: str
    arrival_date: str
    arrival_time: str
    duration_minutes: int
    aircraft: str | None = None


@dataclass(frozen=True, slots=True)
class FlightOption:
    """Complete flight itinerary with price and direct booking link."""

    airlines: list[str]
    origin: str
    destination: str
    departure_date: str
    departure_time: str
    arrival_date: str
    arrival_time: str
    duration_minutes: int
    duration_text: str
    stops: int
    price: int | None
    currency: str
    booking_link: str
    is_best: bool
    segments: list[FlightSegment]


@dataclass(frozen=True, slots=True)
class FlightSearchResult:
    """Top-level search response."""

    origin: str
    destination: str
    departure_date: str
    return_date: str | None
    currency: str
    search_url: str
    flights: list[FlightOption]

    def to_dict(self) -> dict:
        """Convert the search result to a JSON-serializable dictionary."""
        return asdict(self)
