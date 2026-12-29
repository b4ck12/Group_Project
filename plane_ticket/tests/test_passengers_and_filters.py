from types import SimpleNamespace
import pytest

from plane_ticket.client import build_search_url, search_flights
from plane_ticket.models import (
    FlightOption,
    FlightSearchResult,
    FlightSegment,
    PassengerSpec,
    split_passenger_batches,
)


def _make_flight(price=1_500_000, duration=130, dep_time="08:00", stops=0):
    seg = FlightSegment(
        flight_number="VJ132",
        airline="Vietjet",
        origin="SGN",
        destination="HAN",
        departure_date="2027-01-15",
        departure_time=dep_time,
        arrival_date="2027-01-15",
        arrival_time="10:10",
        duration_minutes=duration,
    )
    return FlightOption(
        airlines=["Vietjet"],
        origin="SGN",
        destination="HAN",
        departure_date="2027-01-15",
        departure_time=dep_time,
        arrival_date="2027-01-15",
        arrival_time="10:10",
        duration_minutes=duration,
        duration_text="2h 10m",
        stops=stops,
        price=price,
        currency="VND",
        booking_link="https://www.google.com/travel/flights/booking?x=1",
        is_best=True,
        segments=[seg],
    )


def test_passenger_spec_validation():
    spec = PassengerSpec(adults=2, children=1, infants=1)
    assert spec.total == 4
    assert spec.seated == 3

    with pytest.raises(ValueError):
        PassengerSpec(adults=0)
    with pytest.raises(ValueError):
        PassengerSpec(adults=1, children=-1)
    with pytest.raises(ValueError):
        PassengerSpec(adults=1, infants=2)


def test_split_passenger_batches_for_20_people():
    spec = PassengerSpec(adults=20, children=0, infants=0)
    batches = split_passenger_batches(spec, max_per_booking=9)
    assert [b.total for b in batches] == [9, 9, 2]
    assert sum(b.adults for b in batches) == 20


def test_split_passenger_batches_with_children_and_infants():
    spec = PassengerSpec(adults=12, children=6, infants=2)
    batches = split_passenger_batches(spec, max_per_booking=9)
    assert sum(b.adults for b in batches) == 12
    assert sum(b.children for b in batches) == 6
    assert sum(b.infants for b in batches) == 2
    assert all(b.total <= 9 for b in batches)
    assert all(b.adults >= 1 for b in batches)
    assert all(b.infants <= b.adults for b in batches)


def test_build_search_url_includes_children_and_infants():
    url = build_search_url(
        "SGN",
        "HAN",
        "2027-01-15",
        adults=2,
        children=1,
        infants=1,
    )
    assert "2%20adults" in url
    assert "1%20child" in url
    assert "1%20infant" in url

    url_plural = build_search_url(
        "SGN",
        "HAN",
        "2027-01-15",
        adults=2,
        children=2,
        infants=2,
    )
    assert "2%20children" in url_plural
    assert "2%20infants" in url_plural


def test_search_flights_handles_20_passengers_as_group_booking(monkeypatch):
    queried_adults = []

    def fake_google(orig, dest, dep, *, adults, children, infants, **kwargs):
        queried_adults.append((adults, children, infants))
        return FlightSearchResult(
            origin=orig,
            destination=dest,
            departure_date=dep,
            return_date=None,
            currency="VND",
            search_url="https://www.google.com/travel/flights",
            flights=[_make_flight(price=9_000_000)],  # 9 pax = 1,000,000/pax
        )

    import plane_ticket.client as client_mod

    monkeypatch.setattr(client_mod, "_search_google_flights", fake_google)

    res = search_flights("SGN", "HAN", "2027-01-15", adults=20, currency="VND", provider="google")
    # Should query with max single-PNR cap (9), not 20 which returns 0 flights
    assert queried_adults == [(9, 0, 0)]
    assert res.passengers == PassengerSpec(adults=20, children=0, infants=0)
    assert res.group_info is not None
    assert res.group_info.is_group_booking is True
    assert res.group_info.max_verified_seats == 9
    assert res.group_info.seats_confirmed is False
    assert [b.total for b in res.group_info.batches] == [9, 9, 2]
    # Price scaled to estimated total for 20 passengers: (9_000_000 / 9) * 20 = 20_000_000
    assert res.flights[0].price == 20_000_000
    assert res.flights[0].price_per_person == 1_000_000


def test_search_flights_sorting_and_filtering(monkeypatch):
    def fake_google(orig, dest, dep, **kwargs):
        return FlightSearchResult(
            origin=orig,
            destination=dest,
            departure_date=dep,
            return_date=None,
            currency="VND",
            search_url="https://www.google.com/travel/flights",
            flights=[
                _make_flight(price=3_000_000, duration=120, dep_time="06:00", stops=0),
                _make_flight(price=1_500_000, duration=180, dep_time="14:00", stops=1),
                _make_flight(price=2_000_000, duration=130, dep_time="09:00", stops=0),
            ],
        )

    import plane_ticket.client as client_mod

    monkeypatch.setattr(client_mod, "_search_google_flights", fake_google)

    res = search_flights(
        "SGN",
        "HAN",
        "2027-01-15",
        provider="google",
        max_price=2_500_000,
        max_stops=0,
        sort_by="price",
    )
    assert len(res.flights) == 1
    assert res.flights[0].price == 2_000_000

    res_dur = search_flights("SGN", "HAN", "2027-01-15", provider="google", sort_by="duration")
    assert [f.duration_minutes for f in res_dur.flights] == [120, 130, 180]

    res_dep = search_flights("SGN", "HAN", "2027-01-15", provider="google", sort_by="departure")
    assert [f.departure_time for f in res_dep.flights] == ["06:00", "09:00", "14:00"]
