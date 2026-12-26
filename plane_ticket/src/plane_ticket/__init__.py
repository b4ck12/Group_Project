"""Flight search package for Vietnam and worldwide routes without Playwright."""

from plane_ticket.airlines import VIETNAM_AIRLINES, AirlineInfo, get_airline_booking_url, matches_airline_query
from plane_ticket.client import build_search_url, search_flights
from plane_ticket.compare import FlightComparisonReport, MatchedFlightComparison, compare_flights
from plane_ticket.models import FlightOption, FlightSearchResult, FlightSegment
from plane_ticket.vna import VnaFareCell, VnaFareMatrixResult, search_vna_fare_matrix

__version__ = "0.1.0"

__all__ = [
    "AirlineInfo",
    "FlightComparisonReport",
    "FlightOption",
    "FlightSearchResult",
    "FlightSegment",
    "MatchedFlightComparison",
    "VIETNAM_AIRLINES",
    "VnaFareCell",
    "VnaFareMatrixResult",
    "__version__",
    "build_search_url",
    "compare_flights",
    "get_airline_booking_url",
    "matches_airline_query",
    "search_flights",
    "search_vna_fare_matrix",
]
