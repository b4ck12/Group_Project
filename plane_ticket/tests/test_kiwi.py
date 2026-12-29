from types import SimpleNamespace
import pytest

from plane_ticket.kiwi import parse_kiwi_itineraries, search_kiwi_flights


def _make_kiwi_segment(
    code="140",
    carrier_code="VJ",
    carrier_name="VietJet Air",
    orig="SGN",
    dest="HAN",
    dep_iso="2027-01-15T23:10:00",
    arr_iso="2027-01-16T01:20:00",
    duration_sec=7800,
):
    return {
        "segment": {
            "code": code,
            "duration": duration_sec,
            "carrier": {"name": carrier_name, "code": carrier_code},
            "source": {"station": {"code": orig}, "localTime": dep_iso},
            "destination": {"station": {"code": dest}, "localTime": arr_iso},
        }
    }


def test_parse_kiwi_oneway_itinerary():
    raw = [
        {
            "id": "it-1",
            "price": {"amount": "67"},
            "duration": 7800,
            "bookingOptions": {
                "edges": [
                    {
                        "node": {
                            "bookingUrl": "/en/booking/?direct=true&token=ABC",
                            "price": {"amount": "67"},
                        }
                    }
                ]
            },
            "sector": {
                "duration": 7800,
                "sectorSegments": [_make_kiwi_segment()],
            },
        }
    ]
    flights = parse_kiwi_itineraries(raw, currency="USD", is_return=False)
    assert len(flights) == 1
    f = flights[0]
    assert f.airlines == ["VietJet Air"]
    assert f.origin == "SGN"
    assert f.destination == "HAN"
    assert f.departure_date == "2027-01-15"
    assert f.departure_time == "23:10"
    assert f.arrival_date == "2027-01-16"
    assert f.arrival_time == "01:20"
    assert f.duration_minutes == 130
    assert f.duration_text == "2h 10m"
    assert f.stops == 0
    assert f.price == 67
    assert f.currency == "USD"
    assert f.booking_link == "https://www.kiwi.com/en/booking/?direct=true&token=ABC"
    assert f.segments[0].flight_number == "VJ140"


def test_parse_kiwi_roundtrip_itinerary():
    raw = [
        {
            "id": "it-rt",
            "price": {"amount": "659"},
            "duration": 56100,
            "bookingOptions": {
                "edges": [
                    {
                        "node": {
                            "bookingUrl": "/en/booking/?direct=true&token=RT1",
                            "price": {"amount": "659"},
                        }
                    }
                ]
            },
            "outbound": {
                "duration": 20400,
                "sectorSegments": [
                    _make_kiwi_segment(
                        code="822",
                        orig="SGN",
                        dest="NRT",
                        dep_iso="2027-02-10T23:55:00",
                        arr_iso="2027-02-11T07:35:00",
                        duration_sec=20400,
                    )
                ],
            },
            "inbound": {
                "duration": 24000,
                "sectorSegments": [
                    _make_kiwi_segment(
                        code="823",
                        orig="NRT",
                        dest="SGN",
                        dep_iso="2027-02-17T08:55:00",
                        arr_iso="2027-02-17T13:35:00",
                        duration_sec=24000,
                    )
                ],
            },
        }
    ]
    flights = parse_kiwi_itineraries(raw, currency="USD", is_return=True)
    assert len(flights) == 1
    f = flights[0]
    assert f.origin == "SGN"
    assert f.destination == "NRT"
    assert f.departure_date == "2027-02-10"
    assert f.departure_time == "23:55"
    assert f.duration_minutes == 340
    assert f.price == 659
    assert len(f.segments) == 1
    assert len(f.return_segments) == 1
    assert f.return_segments[0].flight_number == "VJ823"


def test_search_kiwi_flights_retries_with_usd_on_invalid_currency():
    calls = []

    class FakeSession:
        def post(self, url, json=None, headers=None, impersonate=None, timeout=None):
            curr = json["variables"]["options"]["currency"]
            calls.append(curr)
            if curr == "vnd":
                return SimpleNamespace(
                    status_code=200,
                    json=lambda: {
                        "data": {
                            "onewayItineraries": {
                                "__typename": "AppError",
                                "error": "Currency not valid.",
                            }
                        }
                    },
                )
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "data": {
                        "onewayItineraries": {
                            "__typename": "Itineraries",
                            "itineraries": [
                                {
                                    "id": "it-1",
                                    "price": {"amount": "67"},
                                    "duration": 7800,
                                    "bookingOptions": {"edges": []},
                                    "sector": {
                                        "duration": 7800,
                                        "sectorSegments": [_make_kiwi_segment()],
                                    },
                                }
                            ],
                        }
                    }
                },
            )

    res = search_kiwi_flights(
        "SGN",
        "HAN",
        "2027-01-15",
        currency="VND",
        session=FakeSession(),
    )
    assert calls == ["vnd", "usd"]
    assert res.currency == "USD"
    assert len(res.flights) == 1
