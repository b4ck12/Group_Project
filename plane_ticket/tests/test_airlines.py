from plane_ticket.airlines import (
    get_airline_booking_url,
    matches_airline_query,
)


def test_get_airline_booking_url_vietnam_carriers():
    assert "vietjetair.com" in get_airline_booking_url("Vietjet")
    assert "vietjetair.com" in get_airline_booking_url("VJ")
    assert "vietnamairlines.com" in get_airline_booking_url("Vietnam Airlines")
    assert "vietnamairlines.com" in get_airline_booking_url("VN")
    assert "bambooairways.com" in get_airline_booking_url("Bamboo Airways")
    assert "bambooairways.com" in get_airline_booking_url("QH")
    assert "vietravelairlines.com" in get_airline_booking_url("Vietravel Airlines")
    assert "vietravelairlines.com" in get_airline_booking_url("VU")
    assert "sunphuquocairways.com" in get_airline_booking_url("Sun PhuQuoc Airways")
    assert "sunphuquocairways.com" in get_airline_booking_url("9G")
    assert get_airline_booking_url("Unknown Tiny Airline") is None


def test_matches_airline_query_aliases_and_codes():
    assert matches_airline_query(["Vietjet"], "vietjet") is True
    assert matches_airline_query(["Vietjet Air"], "VJ") is True
    assert matches_airline_query(["Vietnam Airlines"], "vna") is True
    assert matches_airline_query(["Vietnam Airlines"], "vn") is True
    assert matches_airline_query(["Bamboo Airways"], "bamboo") is True
    assert matches_airline_query(["Bamboo Airways"], "qh") is True
    assert matches_airline_query(["Vietravel Airlines"], "vietravel") is True
    assert matches_airline_query(["Sun PhuQuoc Airways"], "9g") is True
    assert matches_airline_query(["Vietjet"], "bamboo") is False
