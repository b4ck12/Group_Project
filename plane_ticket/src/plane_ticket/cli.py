"""Command-line interface for searching flights."""

import argparse
import json
import sys

from plane_ticket.airlines import get_airline_booking_url, matches_airline_query
from plane_ticket.client import search_flights
from plane_ticket.compare import compare_flights
from plane_ticket.vna import search_vna_fare_matrix


def _format_price(price: int | None, currency: str) -> str:
    if price is None:
        return "N/A"
    return f"{price:,} {currency}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="plane-ticket",
        description="Search flights in Vietnam and worldwide (no Playwright, no API key).",
    )
    parser.add_argument("origin", help="Origin IATA code (e.g. SGN, HAN, JFK)")
    parser.add_argument("destination", help="Destination IATA code (e.g. HAN, NRT, LHR)")
    parser.add_argument("departure_date", help="Departure date (YYYY-MM-DD)")
    parser.add_argument("--return-date", help="Optional return date (YYYY-MM-DD)")
    parser.add_argument("--currency", default="VND", help="Currency code (default: VND)")
    parser.add_argument("--adults", type=int, default=1, help="Number of adult passengers")
    parser.add_argument(
        "--cabin",
        default="economy",
        choices=["economy", "premium economy", "business", "first"],
        help="Cabin class",
    )
    parser.add_argument("--nonstop", action="store_true", help="Only nonstop flights")
    parser.add_argument("--airline", help="Filter by airline name (e.g. 'Vietnam Airlines')")
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Cross-check across both Google Flights and Kiwi.com",
    )
    parser.add_argument(
        "--provider",
        default="auto",
        choices=["auto", "google", "kiwi", "vna"],
        help="Search provider (default: auto; 'vna' queries official Vietnam Airlines fare-matrix)",
    )
    parser.add_argument("--limit", type=int, default=10, help="Max flights to display")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Output JSON")

    args = parser.parse_args(argv)
    if args.provider == "vna":
        if not args.return_date:
            parser.error("--provider vna requires --return-date YYYY-MM-DD")
        vna_res = search_vna_fare_matrix(
            args.origin,
            args.destination,
            args.departure_date,
            args.return_date,
            adults=args.adults,
        )
        if args.as_json:
            print(json.dumps(vna_res.to_dict(), indent=2, ensure_ascii=False))
            return 0
        print(
            f"Vietnam Airlines official fare matrix {vna_res.origin} <-> {vna_res.destination} "
            f"[{len(vna_res.fares)} available date pairs]"
        )
        if vna_res.exact_match:
            em = vna_res.exact_match
            print(
                f"Exact match {em.departure_date} -> {em.return_date}: "
                f"{em.price:.2f} {em.currency}"
            )
            print(f"Book: {em.booking_link}")
        for idx, cell in enumerate(vna_res.fares[: args.limit], start=1):
            tag = " [LOWEST]" if cell.is_lowest else ""
            print(
                f"{idx:2d}. {cell.departure_date} -> {cell.return_date} | "
                f"{cell.price:.2f} {cell.currency}{tag}"
            )
        return 0

    if args.compare:
        report = compare_flights(
            args.origin,
            args.destination,
            args.departure_date,
            return_date=args.return_date,
            adults=args.adults,
            cabin=args.cabin,
            nonstop=args.nonstop,
            airline_filter=args.airline,
        )
        if args.as_json:
            data = report.to_dict()
            data["rows"] = data["rows"][: args.limit]
            print(json.dumps(data, indent=2, ensure_ascii=False))
            return 0
        print(
            f"Compare {report.origin} -> {report.destination} on {report.departure_date} "
            f"[providers: {', '.join(report.providers_checked) or 'none'}]"
        )
        if report.errors:
            print(f"Warnings: {report.errors}")
        for idx, row in enumerate(report.rows[: args.limit], start=1):
            airlines = ", ".join(row.airlines) or "Unknown"
            fns = ", ".join(row.flight_numbers)
            prices = " | ".join(f"{k}: {v}" for k, v in row.prices.items())
            print(
                f"{idx:2d}. {airlines} ({fns}) | {row.departure_date} {row.departure_time} -> "
                f"{row.arrival_date} {row.arrival_time} | {row.duration_text} | {prices}"
            )
            for prov, link in row.booking_links.items():
                print(f"    [{prov}] {link}")
        if args.return_date and (not args.airline or "vietnam" in args.airline.lower()):
            try:
                vna_res = search_vna_fare_matrix(
                    args.origin,
                    args.destination,
                    args.departure_date,
                    args.return_date,
                    adults=args.adults,
                )
                if vna_res.exact_match:
                    em = vna_res.exact_match
                    print(
                        f"Official Vietnam Airlines ({em.departure_date} -> {em.return_date}): "
                        f"{em.price:.2f} {em.currency}"
                    )
                    print(f"    [vna] {em.booking_link}")
            except Exception as exc:
                print(f"Warnings: vna={exc}")
        return 0

    result = search_flights(
        args.origin,
        args.destination,
        args.departure_date,
        return_date=args.return_date,
        currency=args.currency,
        adults=args.adults,
        cabin=args.cabin,
        nonstop=args.nonstop,
        provider=args.provider,
    )
    flights = [f for f in result.flights if matches_airline_query(f.airlines, args.airline)]

    if args.as_json:
        data = result.to_dict()
        data["flights"] = [
            f for f in data["flights"] if matches_airline_query(f["airlines"], args.airline)
        ][: args.limit]
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0

    print(
        f"Flights {result.origin} -> {result.destination} on {result.departure_date}"
        + (f" (return {result.return_date})" if result.return_date else "")
        + f" [{len(flights)} found]"
    )
    for idx, f in enumerate(flights[: args.limit], start=1):
        airlines = ", ".join(f.airlines) or "Unknown"
        stops = "Nonstop" if f.stops == 0 else f"{f.stops} stop(s)"
        print(
            f"{idx:2d}. {airlines} | {f.departure_date} {f.departure_time} -> "
            f"{f.arrival_date} {f.arrival_time} | {f.duration_text} | {stops} | "
            f"{_format_price(f.price, f.currency)}"
        )
        print(f"    Book: {f.booking_link}")
        official_url = get_airline_booking_url(f.airlines[0]) if f.airlines else None
        if official_url:
            print(f"    Official: {official_url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
