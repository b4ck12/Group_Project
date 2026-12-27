import json
import pytest

from plane_ticket.parser import (
    build_booking_link,
    extract_ds1_payload,
    format_duration,
    parse_date,
    parse_ds1_flights,
    parse_time,
)


def _make_leg(
    origin="SGN",
    destination="HAN",
    dep_date=(2027, 1, 15),
    dep_time=(23, 10),
    arr_date=(2027, 1, 16),
    arr_time=(1, 20),
    duration=130,
    carrier="VJ",
    flight_num="132",
    airline="Vietjet",
    aircraft="Airbus A321",
):
    leg = [None] * 23
    leg[3] = origin
    leg[6] = destination
    leg[8] = list(dep_time)
    leg[10] = list(arr_time)
    leg[11] = duration
    leg[17] = aircraft
    leg[20] = list(dep_date)
    leg[21] = list(arr_date)
    leg[22] = [carrier, flight_num, None, airline]
    return leg


def _make_flight_entry(
    airlines=("Vietjet",),
    origin="SGN",
    destination="HAN",
    dep_date=(2027, 1, 15),
    dep_time=(23, 10),
    arr_date=(2027, 1, 16),
    arr_time=(1, 20),
    duration=130,
    legs=None,
    price=1568766,
    booking_token="TOKEN_ABC",
):
    if legs is None:
        legs = [
            _make_leg(
                origin=origin,
                destination=destination,
                dep_date=dep_date,
                dep_time=dep_time,
                arr_date=arr_date,
                arr_time=arr_time,
                duration=duration,
            )
        ]
    info = [None] * 10
    info[0] = "VJ"
    info[1] = list(airlines)
    info[2] = legs
    info[3] = origin
    info[4] = list(dep_date)
    info[5] = list(dep_time)
    info[6] = destination
    info[7] = list(arr_date)
    info[8] = list(arr_time)
    info[9] = duration

    price_block = [[None, price], booking_token] if price is not None else [[], booking_token]
    return [info, price_block]


def test_parse_time_handles_one_and_two_elements():
    assert parse_time([11]) == "11:00"
    assert parse_time([23, 5]) == "23:05"
    assert parse_time([0, 0]) == "00:00"
    assert parse_time([None, 45]) == "00:45"
    assert parse_time([]) == "00:00"
    assert parse_time(None) == "00:00"


def test_parse_date_and_duration():
    assert parse_date([2027, 1, 5]) == "2027-01-05"
    assert format_duration(130) == "2h 10m"
    assert format_duration(60) == "1h 00m"
    assert format_duration(45) == "45m"


def test_extract_ds1_payload_from_html():
    payload = [None, None, [[_make_flight_entry()]]]
    html = (
        "<html><script>AF_initDataCallback({key: 'ds:1', hash: '1', "
        f"data:{json.dumps(payload)}, sideChannel: {{}}}});</script></html>"
    )
    extracted = extract_ds1_payload(html)
    assert extracted[2][0][0][0][3] == "SGN"


def test_extract_ds1_payload_raises_when_missing():
    with pytest.raises(ValueError, match="ds:1"):
        extract_ds1_payload("<html><body>No data</body></html>")


def test_parse_ds1_flights_best_and_other_with_multileg():
    best_entry = _make_flight_entry(
        airlines=("Vietjet",),
        dep_time=(11,),  # Google omits minute when 0
        price=1568766,
        booking_token="TFU_BEST",
    )
    leg1 = _make_leg(
        origin="SGN",
        destination="TPE",
        dep_date=(2027, 2, 10),
        dep_time=(11,),
        arr_date=(2027, 2, 10),
        arr_time=(15, 15),
        duration=195,
        carrier="CI",
        flight_num="782",
        airline="China Airlines",
    )
    leg2 = _make_leg(
        origin="TPE",
        destination="NRT",
        dep_date=(2027, 2, 10),
        dep_time=(16, 25),
        arr_date=(2027, 2, 10),
        arr_time=(20, 30),
        duration=185,
        carrier="CI",
        flight_num="106",
        airline="China Airlines",
    )
    other_entry = _make_flight_entry(
        airlines=("China Airlines",),
        origin="SGN",
        destination="NRT",
        dep_date=(2027, 2, 10),
        dep_time=(11,),
        arr_date=(2027, 2, 10),
        arr_time=(20, 30),
        duration=450,
        legs=[leg1, leg2],
        price=15461000,
        booking_token="TFU_OTHER",
    )

    ds1 = [None] * 13
    ds1[2] = [[best_entry]]
    ds1[3] = [[other_entry]]
    ds1[12] = ["TFS_TOKEN_XYZ"]

    flights = parse_ds1_flights(
        ds1,
        currency="VND",
        fallback_url="https://www.google.com/travel/flights?q=fallback",
    )
    assert len(flights) == 2

    first = flights[0]
    assert first.is_best is True
    assert first.departure_date == "2027-01-15"
    assert first.departure_time == "11:00"
    assert first.arrival_date == "2027-01-16"
    assert first.arrival_time == "01:20"
    assert first.duration_minutes == 130
    assert first.duration_text == "2h 10m"
    assert first.stops == 0
    assert first.price == 1568766
    assert first.currency == "VND"
    assert "https://www.google.com/travel/flights/booking?" in first.booking_link
    assert "tfs=TFS_TOKEN_XYZ" in first.booking_link
    assert "tfu=TFU_BEST" in first.booking_link

    second = flights[1]
    assert second.is_best is False
    assert second.stops == 1
    assert len(second.segments) == 2
    assert second.segments[0].flight_number == "CI782"
    assert second.segments[1].flight_number == "CI106"


def test_parse_ds1_flights_handles_missing_price_and_missing_token():
    entry = _make_flight_entry(price=None, booking_token=None)
    ds1 = [None] * 13
    ds1[2] = [[entry]]
    ds1[12] = None

    flights = parse_ds1_flights(
        ds1,
        currency="USD",
        fallback_url="https://www.google.com/travel/flights?q=fallback",
    )
    assert len(flights) == 1
    assert flights[0].price is None
    assert flights[0].booking_link == "https://www.google.com/travel/flights?q=fallback"


def test_build_booking_link_encodes_parameters():
    link = build_booking_link(
        tfs="A+B/C=",
        booking_token="X/Y=",
        currency="VND",
        fallback_url="https://example.com",
    )
    assert link.startswith("https://www.google.com/travel/flights/booking?")
    assert "tfs=A%2BB%2FC%3D" in link
    assert "tfu=X%2FY%3D" in link
    assert "curr=VND" in link
