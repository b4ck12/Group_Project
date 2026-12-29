import json
from types import SimpleNamespace
import pytest

from plane_ticket.client import build_search_url, search_flights


def test_build_search_url_oneway_and_roundtrip():
    url_oneway = build_search_url(
        origin="sgn",
        destination="han",
        departure_date="2027-01-15",
        currency="vnd",
        adults=2,
        cabin="business",
        nonstop=True,
    )
    assert "from%20SGN" in url_oneway
    assert "to%20HAN" in url_oneway
    assert "2027-01-15" in url_oneway
    assert "oneway" in url_oneway
    assert "curr=VND" in url_oneway
    assert "business" in url_oneway
    assert "nonstop" in url_oneway
    assert "2%20adults" in url_oneway

    url_rt = build_search_url(
        origin="SGN",
        destination="NRT",
        departure_date="2027-02-10",
        return_date="2027-02-17",
        currency="USD",
    )
    assert "through%202027-02-17" in url_rt
    assert "oneway" not in url_rt


@pytest.mark.parametrize(
    "kwargs",
    [
        {"origin": "SG", "destination": "HAN", "departure_date": "2027-01-15"},
        {"origin": "SGN", "destination": "123", "departure_date": "2027-01-15"},
        {"origin": "SGN", "destination": "HAN", "departure_date": "15-01-2027"},
        {
            "origin": "SGN",
            "destination": "HAN",
            "departure_date": "2027-01-15",
            "return_date": "2027-01-10",
        },
        {
            "origin": "SGN",
            "destination": "HAN",
            "departure_date": "2027-01-15",
            "adults": 0,
        },
        {
            "origin": "SGN",
            "destination": "HAN",
            "departure_date": "2027-01-15",
            "cabin": "super-luxury",
        },
    ],
)
def test_search_flights_validates_inputs(kwargs):
    with pytest.raises(ValueError):
        search_flights(**kwargs)


def test_search_flights_raises_on_http_error():
    class FakeSession:
        def get(self, url, impersonate=None, timeout=None):
            return SimpleNamespace(status_code=429, text="Too Many Requests", url=url)

    with pytest.raises(RuntimeError, match="429"):
        search_flights("SGN", "HAN", "2027-01-15", session=FakeSession())


def test_search_flights_parses_mocked_response():
    leg = [None] * 23
    leg[3] = "SGN"
    leg[6] = "HAN"
    leg[8] = [8, 0]
    leg[10] = [10, 10]
    leg[11] = 130
    leg[17] = "Airbus A321"
    leg[20] = [2027, 1, 15]
    leg[21] = [2027, 1, 15]
    leg[22] = ["VN", "208", None, "Vietnam Airlines"]

    info = [None] * 10
    info[0] = "VN"
    info[1] = ["Vietnam Airlines"]
    info[2] = [leg]
    info[3] = "SGN"
    info[4] = [2027, 1, 15]
    info[5] = [8, 0]
    info[6] = "HAN"
    info[7] = [2027, 1, 15]
    info[8] = [10, 10]
    info[9] = 130

    ds1 = [None] * 13
    ds1[2] = [[[info, [[None, 2100000], "BOOK_TOKEN"]]]]
    ds1[12] = ["TFS_TOKEN"]

    html = (
        "<html><script>AF_initDataCallback({key: 'ds:1', "
        f"data:{json.dumps(ds1)}, sideChannel: {{}}}});</script></html>"
    )

    class FakeSession:
        def get(self, url, impersonate=None, timeout=None):
            return SimpleNamespace(status_code=200, text=html, url=url)

    result = search_flights("SGN", "HAN", "2027-01-15", currency="VND", session=FakeSession())
    assert result.origin == "SGN"
    assert result.destination == "HAN"
    assert result.currency == "VND"
    assert len(result.flights) == 1
    f = result.flights[0]
    assert f.airlines == ["Vietnam Airlines"]
    assert f.departure_date == "2027-01-15"
    assert f.departure_time == "08:00"
    assert f.arrival_time == "10:10"
    assert f.duration_minutes == 130
    assert f.price == 2100000
    assert f.booking_link.startswith("https://www.google.com/travel/flights/booking?")


def _dummy_result():
    from plane_ticket.models import FlightOption, FlightSearchResult

    opt = FlightOption(
        airlines=["TestAir"],
        origin="JFK",
        destination="LHR",
        departure_date="2027-02-10",
        departure_time="10:00",
        arrival_date="2027-02-10",
        arrival_time="22:00",
        duration_minutes=420,
        duration_text="7h 00m",
        stops=0,
        price=500,
        currency="USD",
        booking_link="https://example.com",
        is_best=True,
        segments=[],
    )
    return FlightSearchResult(
        origin="JFK",
        destination="LHR",
        departure_date="2027-02-10",
        return_date=None,
        currency="USD",
        search_url="https://example.com",
        flights=[opt],
    )


def test_auto_provider_prefers_google_first_even_for_usd(monkeypatch):
    calls = []

    def fake_google(*args, **kwargs):
        calls.append("google")
        return _dummy_result()

    def fake_kiwi(*args, **kwargs):
        calls.append("kiwi")
        return _dummy_result()

    import plane_ticket.client as client_mod

    monkeypatch.setattr(client_mod, "_search_google_flights", fake_google)
    monkeypatch.setattr(client_mod, "search_kiwi_flights", fake_kiwi)

    search_flights("JFK", "LHR", "2027-02-10", currency="USD", provider="auto")
    assert calls == ["google"]


def test_auto_provider_falls_back_to_kiwi_when_google_fails(monkeypatch):
    calls = []

    def fake_google(*args, **kwargs):
        calls.append("google")
        raise RuntimeError("temporary challenge")

    def fake_kiwi(*args, **kwargs):
        calls.append("kiwi")
        return _dummy_result()

    import plane_ticket.client as client_mod

    monkeypatch.setattr(client_mod, "_search_google_flights", fake_google)
    monkeypatch.setattr(client_mod, "search_kiwi_flights", fake_kiwi)

    search_flights("JFK", "LHR", "2027-02-10", currency="USD", provider="auto")
    assert calls == ["google", "kiwi"]
