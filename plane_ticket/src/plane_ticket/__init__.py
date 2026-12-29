"""Flight search package for Vietnam and worldwide routes without Playwright."""

from plane_ticket.airlines import (
    VIETNAM_AIRLINES,
    AirlineInfo,
    get_airline_booking_url,
    matches_airline_query,
)
from plane_ticket.airports import AIRPORTS, AirportInfo, resolve_airport, search_airports
from plane_ticket.client import (
    async_search_flights,
    build_search_url,
    find_best_dates,
    search_date_range,
    search_flights,
)
from plane_ticket.compare import (
    FlightComparisonReport,
    MatchedFlightComparison,
    compare_flights,
)
from plane_ticket.exceptions import (
    PlaneTicketError,
    ProviderBlockedError,
    ProviderError,
    ProviderHTTPError,
    ValidationError,
)
from plane_ticket.models import (
    MAX_SINGLE_BOOKING_PAX,
    DateFareSummary,
    FlightOption,
    FlightSearchResult,
    FlightSegment,
    GroupBookingInfo,
    Layover,
    PassengerSpec,
    compute_layovers,
    split_passenger_batches,
)
from plane_ticket.vna import VnaFareCell, VnaFareMatrixResult, search_vna_fare_matrix

__version__ = "0.4.0"

__all__ = [
    "AIRPORTS",
    "AirlineInfo",
    "AirportInfo",
    "DateFareSummary",
    "FlightComparisonReport",
    "FlightOption",
    "FlightSearchResult",
    "FlightSegment",
    "GroupBookingInfo",
    "Layover",
    "MAX_SINGLE_BOOKING_PAX",
    "MatchedFlightComparison",
    "PassengerSpec",
    "PlaneTicketError",
    "ProviderBlockedError",
    "ProviderError",
    "ProviderHTTPError",
    "VIETNAM_AIRLINES",
    "ValidationError",
    "VnaFareCell",
    "VnaFareMatrixResult",
    "__version__",
    "async_search_flights",
    "build_search_url",
    "compare_flights",
    "compute_layovers",
    "find_best_dates",
    "get_airline_booking_url",
    "matches_airline_query",
    "resolve_airport",
    "search_airports",
    "search_date_range",
    "search_flights",
    "search_vna_fare_matrix",
    "split_passenger_batches",
]
