from plane_ticket.compare import compare_flights
from plane_ticket.models import FlightOption, FlightSearchResult, FlightSegment


def _make_option(
    *,
    airline="Vietnam Airlines",
    flight_number="VN195",
    dep_time="20:30",
    arr_time="21:55",
    price=2497181,
    currency="VND",
    booking_link="https://www.google.com/travel/flights/booking?x=1",
):
    seg = FlightSegment(
        flight_number=flight_number,
        airline=airline,
        origin="HAN",
        destination="DAD",
        departure_date="2026-12-28",
        departure_time=dep_time,
        arrival_date="2026-12-28",
        arrival_time=arr_time,
        duration_minutes=85,
    )
    return FlightOption(
        airlines=[airline],
        origin="HAN",
        destination="DAD",
        departure_date="2026-12-28",
        departure_time=dep_time,
        arrival_date="2026-12-28",
        arrival_time=arr_time,
        duration_minutes=85,
        duration_text="1h 25m",
        stops=0,
        price=price,
        currency=currency,
        booking_link=booking_link,
        is_best=True,
        segments=[seg],
    )


def test_compare_flights_matches_across_google_and_kiwi():
    google_res = FlightSearchResult(
        origin="HAN",
        destination="DAD",
        departure_date="2026-12-28",
        return_date=None,
        currency="VND",
        search_url="https://www.google.com/travel/flights",
        flights=[
            _make_option(flight_number="VN195", price=2497181, currency="VND"),
            _make_option(
                flight_number="VN163",
                dep_time="08:05",
                arr_time="09:30",
                price=3056000,
                currency="VND",
            ),
        ],
    )
    kiwi_res = FlightSearchResult(
        origin="HAN",
        destination="DAD",
        departure_date="2026-12-28",
        return_date=None,
        currency="USD",
        search_url="https://www.kiwi.com/en/",
        flights=[
            _make_option(
                flight_number="VN195",
                price=101,
                currency="USD",
                booking_link="https://www.kiwi.com/en/booking/?token=1",
            ),
        ],
    )

    def fake_search(origin, destination, departure_date, **kwargs):
        return google_res if kwargs.get("provider") == "google" else kiwi_res

    report = compare_flights(
        "HAN",
        "DAD",
        "2026-12-28",
        airline_filter="Vietnam Airlines",
        search_fn=fake_search,
    )
    assert len(report.rows) == 2
    vn195 = next(r for r in report.rows if r.flight_numbers == ["VN195"])
    assert vn195.prices["google"] == "2,497,181 VND"
    assert vn195.prices["kiwi"] == "101 USD"
    assert len(vn195.booking_links) == 2

    vn163 = next(r for r in report.rows if r.flight_numbers == ["VN163"])
    assert vn163.prices["google"] == "3,056,000 VND"
    assert "kiwi" not in vn163.prices
