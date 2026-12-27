from types import SimpleNamespace
import pytest

from plane_ticket.vna import (
    build_vna_booking_url,
    parse_vna_fare_matrix,
    search_vna_fare_matrix,
)


def _sample_matrix_payload():
    return {
        "success": True,
        "code": "0",
        "data": {
            "currencyCode": "USD",
            "rows": [
                {
                    "departureDate": "2026-12-28",
                    "cells": [
                        {
                            "departureDate": "2026-12-28",
                            "returnDate": "2026-12-29",
                            "totalPrice": 14000,
                            "currencyCode": "USD",
                            "available": True,
                            "lowest": False,
                            "disabled": False,
                        },
                        {
                            "departureDate": "2026-12-28",
                            "returnDate": "2026-12-30",
                            "totalPrice": 13540,
                            "currencyCode": "USD",
                            "available": True,
                            "lowest": True,
                            "disabled": False,
                        },
                        {
                            "departureDate": "2026-12-28",
                            "returnDate": "2026-12-31",
                            "currencyCode": "",
                            "available": False,
                            "lowest": False,
                            "disabled": True,
                        },
                    ],
                }
            ],
        },
    }


def test_parse_vna_fare_matrix_converts_cents_and_skips_unavailable():
    cells = parse_vna_fare_matrix(_sample_matrix_payload(), "HAN", "DAD")
    assert len(cells) == 2
    assert cells[0].departure_date == "2026-12-28"
    assert cells[0].return_date == "2026-12-29"
    assert cells[0].price == 140.0
    assert cells[0].currency == "USD"
    assert cells[0].is_lowest is False

    assert cells[1].return_date == "2026-12-30"
    assert cells[1].price == 135.4
    assert cells[1].is_lowest is True
    assert cells[1].booking_link.startswith("https://www.vietnamairlines.com/")


def test_build_vna_booking_url():
    url = build_vna_booking_url("han", "dad")
    assert url.startswith("https://www.vietnamairlines.com/vn/vi/home")


def test_search_vna_fare_matrix_sends_expected_payload():
    captured = {}

    class FakeSession:
        def post(self, url, json=None, headers=None, impersonate=None, verify=None, timeout=None):
            captured["url"] = url
            captured["json"] = json
            return SimpleNamespace(status_code=200, json=_sample_matrix_payload)

    res = search_vna_fare_matrix(
        "han",
        "dad",
        "2026-12-28",
        "2026-12-30",
        session=FakeSession(),
    )
    assert captured["url"].endswith("/api/v1/public/flight/fare-matrix")
    assert captured["json"]["originLocationCode"] == "HAN"
    assert captured["json"]["destinationLocationCode"] == "DAD"
    assert captured["json"]["commercialFareFamilies"] == ["WEB"]
    assert captured["json"]["departureDate"] == "2026-12-28"
    assert captured["json"]["returnDate"] == "2026-12-30"
    assert res.origin == "HAN"
    assert res.destination == "DAD"
    assert res.exact_match is not None
    assert res.exact_match.price == 135.4
    assert res.exact_match.currency == "USD"


def test_search_vna_fare_matrix_validates_inputs():
    with pytest.raises(ValueError):
        search_vna_fare_matrix("HA", "DAD", "2026-12-28", "2026-12-30")
    with pytest.raises(ValueError):
        search_vna_fare_matrix("HAN", "DAD", "2026-12-30", "2026-12-28")


def test_search_vna_fare_matrix_raises_on_http_error():
    class FakeSession:
        def post(self, url, json=None, headers=None, impersonate=None, verify=None, timeout=None):
            return SimpleNamespace(status_code=500, json=lambda: {})

    with pytest.raises(RuntimeError, match="500"):
        search_vna_fare_matrix("HAN", "DAD", "2026-12-28", "2026-12-30", session=FakeSession())
