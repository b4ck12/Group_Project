import pytest

from plane_ticket.airports import (
    get_airport_info,
    get_currency_for_airport,
    resolve_currency,
)
from plane_ticket.client import build_search_url, search_flights
from plane_ticket.compare import compare_flights
from plane_ticket.exceptions import ValidationError
from plane_ticket.models import FlightOption, FlightSearchResult, FlightSegment


def test_get_currency_for_airport_matches_country():
    assert get_currency_for_airport("HAN") == "VND"
    assert get_currency_for_airport("Hà Nội") == "VND"
    assert get_currency_for_airport("SGN") == "VND"
    assert get_currency_for_airport("NRT") == "JPY"
    assert get_currency_for_airport("Tokyo") == "JPY"
    assert get_currency_for_airport("LHR") == "GBP"
    assert get_currency_for_airport("London") == "GBP"
    assert get_currency_for_airport("CDG") == "EUR"
    assert get_currency_for_airport("BKK") == "THB"
    assert get_currency_for_airport("SIN") == "SGD"
    assert get_currency_for_airport("ICN") == "KRW"
    assert get_currency_for_airport("JFK") == "USD"
    assert get_currency_for_airport("SYD") == "AUD"
    # Unknown 3-letter IATA falls back to USD
    assert get_currency_for_airport("ZZZ") == "USD"


def test_get_airport_info():
    ap = get_airport_info("Tokyo")
    assert ap is not None
    assert ap.code == "NRT"
    assert ap.country == "Japan"


def test_resolve_currency_auto_explicit_and_validation():
    assert resolve_currency("auto", "HAN") == "VND"
    assert resolve_currency(None, "LHR") == "GBP"
    assert resolve_currency("auto", "NRT") == "JPY"
    assert resolve_currency("usd", "HAN") == "USD"
    assert resolve_currency("VND", "JFK") == "VND"

    with pytest.raises(ValidationError):
        resolve_currency("VN", "HAN")
    with pytest.raises(ValidationError):
        resolve_currency("123", "HAN")


def test_build_search_url_auto_currency_by_origin():
    assert "curr=VND" in build_search_url("HAN", "DAD", "2027-02-15")
    assert "curr=JPY" in build_search_url("NRT", "SGN", "2027-02-15")
    assert "curr=GBP" in build_search_url("LHR", "JFK", "2027-02-15")
    assert "curr=EUR" in build_search_url("CDG", "LHR", "2027-02-15")
    assert "curr=USD" in build_search_url("JFK", "LHR", "2027-02-15")
    # Explicit override
    assert "curr=VND" in build_search_url("LHR", "JFK", "2027-02-15", currency="VND")


def test_compare_flights_uses_currency_param_and_auto():
    seen = []

    def fake_search(origin, destination, departure_date, **kwargs):
        seen.append((kwargs["provider"], kwargs["currency"]))
        seg = FlightSegment(
            flight_number="BA117",
            airline="British Airways",
            origin=origin,
            destination=destination,
            departure_date=departure_date,
            departure_time="08:30",
            arrival_date=departure_date,
            arrival_time="11:30",
            duration_minutes=480,
        )
        opt = FlightOption(
            airlines=["British Airways"],
            origin=origin,
            destination=destination,
            departure_date=departure_date,
            departure_time="08:30",
            arrival_date=departure_date,
            arrival_time="11:30",
            duration_minutes=480,
            duration_text="8h 00m",
            stops=0,
            price=400,
            currency=kwargs["currency"],
            booking_link="https://example.com",
            is_best=True,
            segments=[seg],
        )
        return FlightSearchResult(
            origin=origin,
            destination=destination,
            departure_date=departure_date,
            return_date=None,
            currency=kwargs["currency"],
            search_url="https://example.com",
            flights=[opt],
        )

    compare_flights("LHR", "JFK", "2027-02-15", currency="auto", search_fn=fake_search)
    assert seen == [("google", "GBP"), ("kiwi", "GBP")]

    seen.clear()
    compare_flights("LHR", "JFK", "2027-02-15", currency="VND", search_fn=fake_search)
    assert seen == [("google", "VND"), ("kiwi", "VND")]
