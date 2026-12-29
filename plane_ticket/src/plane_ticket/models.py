"""Data models for flight search results, layovers, and passenger/group specifications."""

from dataclasses import asdict, dataclass, field
from datetime import datetime
import math

from plane_ticket.exceptions import ValidationError

MAX_SINGLE_BOOKING_PAX = 9


@dataclass(frozen=True, slots=True)
class PassengerSpec:
    """Validated passenger counts for a flight search."""

    adults: int = 1
    children: int = 0
    infants: int = 0

    def __post_init__(self) -> None:
        if self.adults < 1:
            raise ValidationError(f"adults must be >= 1, got {self.adults}")
        if self.children < 0:
            raise ValidationError(f"children must be >= 0, got {self.children}")
        if self.infants < 0:
            raise ValidationError(f"infants must be >= 0, got {self.infants}")
        if self.infants > self.adults:
            raise ValidationError(
                f"infants ({self.infants}) cannot exceed adults ({self.adults})"
            )

    @property
    def total(self) -> int:
        return self.adults + self.children + self.infants

    @property
    def seated(self) -> int:
        return self.adults + self.children


def split_passenger_batches(
    spec: PassengerSpec,
    max_per_booking: int = MAX_SINGLE_BOOKING_PAX,
) -> list[PassengerSpec]:
    """Split a large group into valid single-PNR batches (<= max_per_booking each).

    Every batch has at least 1 adult and infants <= adults.
    """
    if max_per_booking < 1:
        raise ValidationError(f"max_per_booking must be >= 1, got {max_per_booking}")
    if spec.total <= max_per_booking:
        return [spec]

    num_batches = math.ceil(spec.total / max_per_booking)
    if num_batches > spec.adults:
        raise ValidationError(
            f"Cannot split {spec.total} passengers into {num_batches} bookings "
            f"with only {spec.adults} adults (need at least 1 adult per booking)."
        )

    b_adults = [1] * num_batches
    b_children = [0] * num_batches
    b_infants = [0] * num_batches

    rem_adults = spec.adults - num_batches
    rem_infants = spec.infants
    rem_children = spec.children

    def _used(idx: int) -> int:
        return b_adults[idx] + b_children[idx] + b_infants[idx]

    for i in range(num_batches):
        if rem_infants > 0 and _used(i) + 1 <= max_per_booking:
            b_infants[i] += 1
            rem_infants -= 1

    for i in range(num_batches):
        while rem_infants > 0 and rem_adults > 0 and _used(i) + 2 <= max_per_booking:
            b_adults[i] += 1
            b_infants[i] += 1
            rem_adults -= 1
            rem_infants -= 1

    for i in range(num_batches):
        while rem_adults > 0 and _used(i) + 1 <= max_per_booking:
            b_adults[i] += 1
            rem_adults -= 1

    for i in range(num_batches):
        while rem_children > 0 and _used(i) + 1 <= max_per_booking:
            b_children[i] += 1
            rem_children -= 1

    if rem_adults or rem_children or rem_infants:
        raise ValidationError("Unable to distribute passengers within max_per_booking limit")

    return [
        PassengerSpec(adults=b_adults[i], children=b_children[i], infants=b_infants[i])
        for i in range(num_batches)
    ]


@dataclass(frozen=True, slots=True)
class GroupBookingInfo:
    """Metadata returned when a search exceeds the 9-passenger online booking cap."""

    is_group_booking: bool
    max_verified_seats: int
    seats_confirmed: bool
    batches: list[PassengerSpec]
    note: str


@dataclass(frozen=True, slots=True)
class Layover:
    """Transit wait between two consecutive flight segments."""

    airport: str
    duration_minutes: int
    duration_text: str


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


def _fmt_duration(minutes: int) -> str:
    total = max(0, int(minutes))
    hours, mins = divmod(total, 60)
    if hours == 0:
        return f"{mins}m"
    return f"{hours}h {mins:02d}m"


def compute_layovers(segments: list[FlightSegment]) -> list[Layover]:
    """Compute transit layovers between consecutive segments."""
    if len(segments) < 2:
        return []
    layovers: list[Layover] = []
    for prev_seg, next_seg in zip(segments, segments[1:]):
        try:
            arr_dt = datetime.fromisoformat(f"{prev_seg.arrival_date}T{prev_seg.arrival_time}")
            dep_dt = datetime.fromisoformat(f"{next_seg.departure_date}T{next_seg.departure_time}")
            mins = max(0, int((dep_dt - arr_dt).total_seconds() // 60))
        except ValueError:
            mins = 0
        layovers.append(
            Layover(
                airport=prev_seg.destination,
                duration_minutes=mins,
                duration_text=_fmt_duration(mins),
            )
        )
    return layovers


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
    price_per_person: int | None = None
    layovers: list[Layover] = field(default_factory=list)
    return_segments: list[FlightSegment] = field(default_factory=list)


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
    passengers: PassengerSpec = field(default_factory=PassengerSpec)
    group_info: GroupBookingInfo | None = None

    def to_dict(self) -> dict:
        """Convert the search result to a JSON-serializable dictionary."""
        return asdict(self)


@dataclass(frozen=True, slots=True)
class DateFareSummary:
    """Cheapest fare summary for a single departure date in a date-range scan."""

    departure_date: str
    cheapest_price: int | None
    currency: str
    flights_count: int
    cheapest_flight: FlightOption | None
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)
