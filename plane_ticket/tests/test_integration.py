import re
from datetime import date, timedelta

from plane_ticket.client import search_flights
from plane_ticket.vna import search_vna_fare_matrix


def _future_date(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def _assert_valid_flights(
    result,
    expected_origin: str,
    expected_dest: str,
    expected_date: str,
    expected_currencies: set[str],
):
    assert result.origin == expected_origin
    assert result.destination == expected_dest
    assert result.departure_date == expected_date
    assert result.currency in expected_currencies
    assert len(result.flights) > 0, "Expected at least 1 flight from live network"

    for flight in result.flights[:5]:
        assert flight.airlines, "Airline name must not be empty"
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", flight.departure_date)
        assert re.fullmatch(r"\d{2}:\d{2}", flight.departure_time)
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", flight.arrival_date)
        assert re.fullmatch(r"\d{2}:\d{2}", flight.arrival_time)
        assert flight.duration_minutes > 0
        assert flight.duration_text
        assert flight.booking_link.startswith("https://")
        assert len(flight.segments) >= 1

    priced = [f for f in result.flights if f.price is not None]
    assert len(priced) > 0, "Expected at least 1 flight with a price"
    assert all(f.price > 0 for f in priced)


def test_live_vietnam_domestic_sgn_to_han():
    dep = _future_date(20)
    result = search_flights(
        origin="SGN",
        destination="HAN",
        departure_date=dep,
        currency="VND",
    )
    _assert_valid_flights(result, "SGN", "HAN", dep, {"VND", "USD"})


def test_live_worldwide_jfk_to_lhr():
    dep = _future_date(30)
    result = search_flights(
        origin="JFK",
        destination="LHR",
        departure_date=dep,
        currency="USD",
    )
    _assert_valid_flights(result, "JFK", "LHR", dep, {"USD"})


def test_live_roundtrip_sgn_to_nrt():
    dep = _future_date(35)
    ret = _future_date(42)
    result = search_flights(
        origin="SGN",
        destination="NRT",
        departure_date=dep,
        return_date=ret,
        currency="VND",
    )
    _assert_valid_flights(result, "SGN", "NRT", dep, {"VND", "USD"})
    assert result.return_date == ret


def test_live_vna_official_fare_matrix_han_to_dad():
    dep = _future_date(20)
    ret = _future_date(23)
    res = search_vna_fare_matrix("HAN", "DAD", dep, ret)
    assert res.origin == "HAN"
    assert res.destination == "DAD"
    assert len(res.fares) > 0, "Expected at least 1 available fare from Vietnam Airlines official API"
    assert all(f.price > 0 for f in res.fares)
