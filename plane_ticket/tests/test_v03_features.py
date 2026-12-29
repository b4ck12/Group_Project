import asyncio
import pytest

from plane_ticket.airports import resolve_airport, search_airports
from plane_ticket.client import async_search_flights, search_date_range, search_flights
from plane_ticket.exceptions import (
    PlaneTicketError,
    ProviderBlockedError,
    ProviderHTTPError,
    ValidationError,
)
from plane_ticket.models import (
    FlightOption,
    FlightSearchResult,
    FlightSegment,
    compute_layovers,
)


def test_resolve_airport_vietnam_and_worldwide():
    assert resolve_airport("HAN") == "HAN"
    assert resolve_airport("Hà Nội") == "HAN"
    assert resolve_airport("ha noi") == "HAN"
    assert resolve_airport("Hanoi") == "HAN"
    assert resolve_airport("Đà Nẵng") == "DAD"
    assert resolve_airport("TP.HCM") == "SGN"
    assert resolve_airport("Ho Chi Minh City") == "SGN"
    assert resolve_airport("Phú Quốc") == "PQC"
    assert resolve_airport("Tokyo") == "NRT"
    assert resolve_airport("London") == "LHR"

    with pytest.raises(ValidationError):
        resolve_airport("Nonexistent City 999")


def test_search_airports_returns_matches():
    hits = search_airports("vietnam")
    codes = {a.code for a in hits}
    assert {"HAN", "SGN", "DAD", "PQC"}.issubset(codes)


def test_compute_layovers_calculates_wait_time():
    seg1 = FlightSegment(
        flight_number="CI782",
        airline="China Airlines",
        origin="SGN",
        destination="TPE",
        departure_date="2027-02-10",
        departure_time="11:00",
        arrival_date="2027-02-10",
        arrival_time="15:15",
        duration_minutes=195,
    )
    seg2 = FlightSegment(
        flight_number="CI106",
        airline="China Airlines",
        origin="TPE",
        destination="NRT",
        departure_date="2027-02-10",
        departure_time="16:25",
        arrival_date="2027-02-10",
        arrival_time="20:30",
        duration_minutes=185,
    )
    layovers = compute_layovers([seg1, seg2])
    assert len(layovers) == 1
    assert layovers[0].airport == "TPE"
    assert layovers[0].duration_minutes == 70
    assert layovers[0].duration_text == "1h 10m"
    assert compute_layovers([seg1]) == []


def test_exception_hierarchy_and_provider_blocked():
    from types import SimpleNamespace

    class BlockedSession:
        def get(self, url, impersonate=None, timeout=None):
            return SimpleNamespace(
                status_code=200,
                text="<html><title>Verifying...</title><h1>Verifying your request...</h1></html>",
                url=url,
            )

    with pytest.raises(ProviderBlockedError) as exc_info:
        search_flights("SGN", "HAN", "2027-01-15", session=BlockedSession())
    assert isinstance(exc_info.value, PlaneTicketError)

    class Error503Session:
        def get(self, url, impersonate=None, timeout=None):
            return SimpleNamespace(status_code=503, text="Service Unavailable", url=url)

    with pytest.raises(ProviderHTTPError) as http_exc:
        search_flights("SGN", "HAN", "2027-01-15", session=Error503Session())
    assert http_exc.value.status_code == 503


def test_search_date_range_scans_consecutive_days():
    prices_by_date = {
        "2027-01-15": 1_800_000,
        "2027-01-16": 1_500_000,
        "2027-01-17": 2_100_000,
    }

    def fake_search(origin, destination, departure_date, **kwargs):
        p = prices_by_date[departure_date]
        opt = FlightOption(
            airlines=["Vietjet"],
            origin=origin,
            destination=destination,
            departure_date=departure_date,
            departure_time="08:00",
            arrival_date=departure_date,
            arrival_time="10:10",
            duration_minutes=130,
            duration_text="2h 10m",
            stops=0,
            price=p,
            currency="VND",
            booking_link="https://example.com",
            is_best=True,
            segments=[],
            price_per_person=p,
        )
        return FlightSearchResult(
            origin=origin,
            destination=destination,
            departure_date=departure_date,
            return_date=None,
            currency="VND",
            search_url="https://example.com",
            flights=[opt],
        )

    summaries = search_date_range(
        "Hà Nội",
        "Đà Nẵng",
        "2027-01-15",
        days=3,
        delay_seconds=0,
        search_fn=fake_search,
    )
    assert len(summaries) == 3
    assert [s.departure_date for s in summaries] == ["2027-01-15", "2027-01-16", "2027-01-17"]
    assert [s.cheapest_price for s in summaries] == [1_800_000, 1_500_000, 2_100_000]
    assert summaries[1].cheapest_flight is not None


def test_async_search_flights_wraps_sync(monkeypatch):
    import plane_ticket.client as client_mod

    expected = FlightSearchResult(
        origin="HAN",
        destination="DAD",
        departure_date="2027-01-15",
        return_date=None,
        currency="VND",
        search_url="https://example.com",
        flights=[],
    )
    monkeypatch.setattr(client_mod, "search_flights", lambda *a, **kw: expected)

    res = asyncio.run(async_search_flights("HAN", "DAD", "2027-01-15"))
    assert res is expected
