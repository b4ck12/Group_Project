import pytest

from plane_ticket.client import find_best_dates, search_date_range, search_flights
from plane_ticket.exceptions import ValidationError
from plane_ticket.models import FlightOption, FlightSearchResult, FlightSegment


def _make_opt(airline, dep_date, dep_time, arr_time, price, duration=120, stops=0):
    seg = FlightSegment(
        flight_number="VN100",
        airline=airline,
        origin="HAN",
        destination="DAD",
        departure_date=dep_date,
        departure_time=dep_time,
        arrival_date=dep_date,
        arrival_time=arr_time,
        duration_minutes=duration,
    )
    return FlightOption(
        airlines=[airline],
        origin="HAN",
        destination="DAD",
        departure_date=dep_date,
        departure_time=dep_time,
        arrival_date=dep_date,
        arrival_time=arr_time,
        duration_minutes=duration,
        duration_text="2h 00m",
        stops=stops,
        price=price,
        currency="VND",
        booking_link="https://example.com",
        is_best=True,
        segments=[seg],
    )


def test_search_flights_filters_by_airline_and_time_window(monkeypatch):
    def fake_google(orig, dest, dep, **kwargs):
        return FlightSearchResult(
            origin=orig,
            destination=dest,
            departure_date=dep,
            return_date=None,
            currency="VND",
            search_url="https://example.com",
            flights=[
                _make_opt("Vietnam Airlines", dep, "06:30", "08:00", 2_200_000),
                _make_opt("Vietnam Airlines", dep, "10:15", "11:45", 1_900_000),
                _make_opt("Vietnam Airlines", dep, "21:30", "23:00", 1_500_000),
                _make_opt("Vietjet", dep, "09:00", "10:30", 1_200_000),
            ],
        )

    import plane_ticket.client as client_mod

    monkeypatch.setattr(client_mod, "_search_google_flights", fake_google)

    res = search_flights(
        "HAN",
        "DAD",
        "2027-01-15",
        provider="google",
        airline="vna",
        departure_after="07:00",
        departure_before="18:00",
        arrival_before="12:00",
    )
    assert len(res.flights) == 1
    assert res.flights[0].airlines == ["Vietnam Airlines"]
    assert res.flights[0].departure_time == "10:15"


def test_search_flights_validates_time_window_format():
    with pytest.raises(ValidationError):
        search_flights("HAN", "DAD", "2027-01-15", departure_after="25:99")
    with pytest.raises(ValidationError):
        search_flights("HAN", "DAD", "2027-01-15", arrival_before="8am")


def test_find_best_dates_ranks_cheapest_and_passes_filters():
    data = {
        "2027-01-15": [
            _make_opt("Vietnam Airlines", "2027-01-15", "08:00", "09:30", 2_500_000),
        ],
        "2027-01-16": [
            _make_opt("Vietnam Airlines", "2027-01-16", "09:00", "10:30", 1_700_000),
        ],
        "2027-01-17": [
            _make_opt("Vietnam Airlines", "2027-01-17", "07:30", "09:00", 2_000_000),
        ],
    }
    captured_kwargs = []

    def fake_search(origin, destination, departure_date, **kwargs):
        captured_kwargs.append(kwargs)
        return FlightSearchResult(
            origin=origin,
            destination=destination,
            departure_date=departure_date,
            return_date=None,
            currency="VND",
            search_url="https://example.com",
            flights=data[departure_date],
        )

    best = find_best_dates(
        "Hà Nội",
        "Đà Nẵng",
        "2027-01-15",
        days=3,
        top_n=2,
        airline="vna",
        departure_after="07:00",
        departure_before="11:00",
        delay_seconds=0,
        search_fn=fake_search,
    )
    assert len(best) == 2
    assert [b.departure_date for b in best] == ["2027-01-16", "2027-01-17"]
    assert [b.cheapest_price for b in best] == [1_700_000, 2_000_000]
    assert captured_kwargs[0]["airline"] == "vna"
    assert captured_kwargs[0]["departure_after"] == "07:00"
    assert captured_kwargs[0]["departure_before"] == "11:00"

    # Also test search_date_range with sort_by="price"
    ranged = search_date_range(
        "HAN",
        "DAD",
        "2027-01-15",
        days=3,
        sort_by="price",
        delay_seconds=0,
        search_fn=fake_search,
    )
    assert [r.departure_date for r in ranged] == ["2027-01-16", "2027-01-17", "2027-01-15"]
