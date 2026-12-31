"""Async fail-open Flight Service wrapping plane_ticket (Google Flights, Kiwi, VNA Fare Matrix)."""

from __future__ import annotations

import asyncio
from datetime import date
import importlib
import logging
from pathlib import Path
import re
import sys
from typing import Any, Callable, Dict, List, Optional
import unicodedata

import pybreaker

from app.core.config import settings
from app.services import cache_service
from app.services.currency_service import CurrencyService
from app.services.places_service import call_with_breaker

logger = logging.getLogger(__name__)

_IATA_CODE_RE = re.compile(r"^[A-Za-z]{3}$")


def _ensure_plane_ticket_importable() -> tuple[
    Optional[Callable[..., Any]],
    Optional[Callable[..., Any]],
    Optional[Callable[..., Any]],
    Optional[Callable[..., bool]],
    tuple[Any, ...],
]:
    """Import plane_ticket functions gracefully (supports Docker mount and local repo layout)."""
    try:
        from plane_ticket import (
            compare_flights,
            matches_airline_query,
            search_flights,
            search_vna_fare_matrix,
        )
        from plane_ticket.airports import AIRPORTS as PT_AIRPORTS

        return (
            search_flights,
            compare_flights,
            search_vna_fare_matrix,
            matches_airline_query,
            tuple(PT_AIRPORTS),
        )
    except ImportError:
        candidates = [
            Path(__file__).resolve().parents[3] / "plane_ticket" / "src",
            Path("/plane_ticket/src"),
            Path("/plane_ticket"),
        ]
        for candidate in candidates:
            if candidate.is_dir() and str(candidate) not in sys.path:
                sys.path.insert(0, str(candidate))
        try:
            mod = importlib.import_module("plane_ticket")
            pt_airports: tuple[Any, ...] = ()
            try:
                airports_mod = importlib.import_module("plane_ticket.airports")
                pt_airports = tuple(getattr(airports_mod, "AIRPORTS", ()))
            except ImportError:
                pass
            return (
                mod.search_flights,
                mod.compare_flights,
                mod.search_vna_fare_matrix,
                mod.matches_airline_query,
                pt_airports,
            )
        except ImportError as exc:
            logger.info("plane_ticket package not importable (failing open): %s", exc)
            return None, None, None, None, ()


(
    _pt_search_flights,
    _pt_compare_flights,
    _pt_search_vna_fare_matrix,
    _pt_matches_airline_query,
    _PT_AIRPORTS,
) = _ensure_plane_ticket_importable()


def create_flight_api_breaker(
    fail_max: int = settings.CIRCUIT_BREAKER_FAIL_MAX,
    reset_timeout: int = settings.CIRCUIT_BREAKER_RESET_TIMEOUT,
) -> pybreaker.CircuitBreaker:
    """Create an isolated PyBreaker instance for plane_ticket lookups."""
    return pybreaker.CircuitBreaker(
        fail_max=fail_max,
        reset_timeout=reset_timeout,
        name="flight_api_breaker",
    )


flight_api_breaker = create_flight_api_breaker()


def _strip_accents_lower(text: str) -> str:
    """Normalize Vietnamese/Unicode city labels to ASCII lowercase for IATA matching."""
    replaced = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", replaced)
    ascii_only = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    cleaned = re.sub(r"[^a-z0-9]+", " ", ascii_only.lower()).strip()
    return cleaned


_CITY_TO_IATA: Dict[str, str] = {
    # Vietnam domestic & international hubs
    "ha noi": "HAN",
    "hanoi": "HAN",
    "noi bai": "HAN",
    "ho chi minh": "SGN",
    "tp hcm": "SGN",
    "tphcm": "SGN",
    "hcm": "SGN",
    "hcmc": "SGN",
    "sai gon": "SGN",
    "saigon": "SGN",
    "tan son nhat": "SGN",
    "da nang": "DAD",
    "danang": "DAD",
    "hoi an": "DAD",
    "hoian": "DAD",
    "da lat": "DLI",
    "dalat": "DLI",
    "lien khuong": "DLI",
    "lam dong": "DLI",
    "phu quoc": "PQC",
    "phuquoc": "PQC",
    "nha trang": "CXR",
    "nhatrang": "CXR",
    "cam ranh": "CXR",
    "khanh hoa": "CXR",
    "hue": "HUI",
    "phu bai": "HUI",
    "thua thien hue": "HUI",
    "hai phong": "HPH",
    "haiphong": "HPH",
    "cat bi": "HPH",
    "cat ba": "HPH",
    "quy nhon": "UIH",
    "quynhon": "UIH",
    "phu cat": "UIH",
    "binh dinh": "UIH",
    "vinh": "VII",
    "nghe an": "VII",
    "can tho": "VCA",
    "cantho": "VCA",
    "buon ma thuot": "BMV",
    "dak lak": "BMV",
    "pleiku": "PXU",
    "gia lai": "PXU",
    "thanh hoa": "THD",
    "tho xuan": "THD",
    "dong hoi": "VDH",
    "quang binh": "VDH",
    "phong nha": "VDH",
    "chu lai": "VCL",
    "tam ky": "VCL",
    "tuy hoa": "TBB",
    "phu yen": "TBB",
    "con dao": "VCS",
    "condao": "VCS",
    "dien bien": "DIN",
    "rach gia": "VKG",
    "ca mau": "CAH",
    "van don": "VDO",
    "ha long": "VDO",
    "halong": "VDO",
    "quang ninh": "VDO",
    # Regional coastal / resort hubs served by nearby commercial airports (Issue 106)
    "ba ria vung tau": "SGN",
    "ba ria": "SGN",
    "vung tau": "SGN",
    "vungtau": "SGN",
    "ho tram": "SGN",
    "long hai": "SGN",
    "binh chau": "SGN",
    "mui ne": "SGN",
    "muine": "SGN",
    "phan thiet": "SGN",
    "phanthiet": "SGN",
    "binh thuan": "SGN",
    "phan rang": "CXR",
    "vinh hy": "CXR",
    "ninh thuan": "CXR",
    "mang den": "PXU",
    "kon tum": "PXU",
    # Major ASEAN & East Asia hubs
    "bangkok": "BKK",
    "singapore": "SIN",
    "kuala lumpur": "KUL",
    "seoul": "ICN",
    "incheon": "ICN",
    "tokyo": "NRT",
    "osaka": "KIX",
    "taipei": "TPE",
    "hong kong": "HKG",
    "bali": "DPS",
    "denpasar": "DPS",
    "phuket": "HKT",
    "chiang mai": "CNX",
    "manila": "MNL",
    "jakarta": "CGK",
    "siem reap": "SAI",
    "phnom penh": "PNH",
    "vientiane": "VTE",
}

_SORTED_CITY_KEYS = sorted(_CITY_TO_IATA.keys(), key=len, reverse=True)

# Non-airport mountain/inland destinations mapped to their nearest commercial hub ONLY when
# `allow_nearest_hub=True` (preserves strict `None` for direct airport checks like Tam Đảo / Sa Pa).
_NEAREST_HUB_CITY_TO_IATA: Dict[str, str] = {
    "sa pa": "HAN",
    "sapa": "HAN",
    "lao cai": "HAN",
    "ninh binh": "HAN",
    "trang an": "HAN",
    "tam coc": "HAN",
    "moc chau": "HAN",
    "son la": "HAN",
    "mai chau": "HAN",
    "hoa binh": "HAN",
    "tam dao": "HAN",
    "vinh phuc": "HAN",
    "ha giang": "HAN",
    "cao bang": "HAN",
}
_SORTED_NEAREST_HUB_KEYS = sorted(_NEAREST_HUB_CITY_TO_IATA.keys(), key=len, reverse=True)

# Destinations whose flight hub is in a different city/province so callers can disclose transfer info.
_HUB_TRANSFER_DESTINATIONS: Dict[str, str] = {
    "hoi an": "DAD",
    "hoian": "DAD",
    "cat ba": "HPH",
    "ba ria vung tau": "SGN",
    "ba ria": "SGN",
    "vung tau": "SGN",
    "vungtau": "SGN",
    "ho tram": "SGN",
    "long hai": "SGN",
    "binh chau": "SGN",
    "mui ne": "SGN",
    "muine": "SGN",
    "phan thiet": "SGN",
    "phanthiet": "SGN",
    "binh thuan": "SGN",
    "phan rang": "CXR",
    "vinh hy": "CXR",
    "ninh thuan": "CXR",
    "mang den": "PXU",
    "kon tum": "PXU",
    **_NEAREST_HUB_CITY_TO_IATA,
}

# Coordinates of major Vietnamese commercial airports for nearest-airport coordinate fallback.
_VN_AIRPORT_COORDS: Dict[str, tuple[float, float]] = {
    "HAN": (21.2212, 105.8072),
    "SGN": (10.8188, 106.6519),
    "DAD": (16.0439, 108.1994),
    "DLI": (11.7506, 108.3736),
    "PQC": (10.1698, 103.9931),
    "CXR": (11.9982, 109.2194),
    "HUI": (16.4015, 107.7026),
    "HPH": (20.8194, 106.7250),
    "UIH": (13.9550, 109.0422),
    "VII": (18.7376, 105.6708),
    "VCA": (10.0851, 105.7119),
    "BMV": (12.6683, 108.1203),
    "PXU": (14.0045, 108.0172),
    "THD": (19.9017, 105.4678),
    "VDH": (17.5150, 106.5906),
    "VCL": (15.4061, 108.7056),
    "TBB": (13.0496, 109.3337),
    "VCS": (8.7318, 106.6289),
    "VDO": (21.1178, 107.4142),
}


def resolve_nearest_airport_by_coords(
    lat: float,
    lng: float,
    *,
    max_distance_km: float = 350.0,
) -> Optional[str]:
    """Return the nearest commercial airport IATA code within `max_distance_km` of (lat, lng)."""
    from math import asin, cos, radians, sin, sqrt

    def _hav(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        dlat = radians(lat2 - lat1)
        dlon = radians(lon2 - lon1)
        a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
        return 6371.0 * 2.0 * asin(sqrt(min(1.0, a)))

    best_code: Optional[str] = None
    best_dist = float("inf")
    for code, (a_lat, a_lng) in _VN_AIRPORT_COORDS.items():
        d = _hav(lat, lng, a_lat, a_lng)
        if d < best_dist:
            best_dist = d
            best_code = code
    if best_code is not None and best_dist <= max_distance_km:
        return best_code
    return None


def is_hub_transfer_destination(location: Optional[str]) -> bool:
    """Return True if `location` is served via a regional hub airport in another city."""
    if not location:
        return False
    norm = _strip_accents_lower(str(location))
    if not norm:
        return False
    if norm in _HUB_TRANSFER_DESTINATIONS:
        return True
    padded = f" {norm} "
    return any(f" {key} " in padded for key in _HUB_TRANSFER_DESTINATIONS)


def _build_exact_pt_airport_map() -> Dict[str, str]:
    """Build exact-match-only normalized city/airport/alias map from plane_ticket.airports.AIRPORTS (Issue 92)."""
    exact_map: Dict[str, str] = {}
    for ap in _PT_AIRPORTS:
        code = str(getattr(ap, "code", "") or "").strip().upper()
        if not code:
            continue
        candidates = [
            getattr(ap, "city", ""),
            getattr(ap, "name", ""),
            *(getattr(ap, "aliases", ()) or ()),
        ]
        for cand in candidates:
            norm = _strip_accents_lower(str(cand or ""))
            if norm and norm not in exact_map:
                exact_map[norm] = code
    return exact_map


_PT_EXACT_AIRPORT_MAP: Dict[str, str] = _build_exact_pt_airport_map()
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_VALID_SORT_MODES = {"price", "duration", "departure"}


def _sanitize_hhmm(value: Optional[str]) -> Optional[str]:
    if not value or not isinstance(value, str):
        return None
    cleaned = value.strip()
    if _HHMM_RE.fullmatch(cleaned):
        return cleaned
    return None


def resolve_airport_iata(
    location: Optional[str],
    *,
    allow_nearest_hub: bool = False,
    coords: Optional[tuple[float, float]] = None,
) -> Optional[str]:
    """Resolve an explicit 3-letter IATA code or city name to its IATA airport code.

    Uses curated Vietnam/ASEAN `_CITY_TO_IATA` first, then falls back to `plane_ticket.airports.AIRPORTS`
    on **exact normalized city/alias equality only** (never substring matching, preventing false matches
    on non-airport mountain towns like 'Tam Đảo' or 'Sa Pa').
    When `allow_nearest_hub=True` (used for flight-first Overview seeding once the group explicitly
    chose `FLIGHT`), also resolves regional nearest-hub destinations (e.g., Sa Pa / Ninh Bình -> HAN)
    and optional `(lat, lng)` coordinates to the nearest commercial airport.
    """
    if not location:
        if allow_nearest_hub and coords is not None:
            return resolve_nearest_airport_by_coords(coords[0], coords[1])
        return None
    raw = str(location).strip()
    if not raw:
        if allow_nearest_hub and coords is not None:
            return resolve_nearest_airport_by_coords(coords[0], coords[1])
        return None
    # Explicit 3-letter IATA code
    if _IATA_CODE_RE.fullmatch(raw):
        upper = raw.upper()
        # Avoid falsely treating Vietnamese city "Hue" as IATA code "HUE" instead of "HUI"
        if upper == "HUE":
            return "HUI"
        return upper

    # Check parenthesized 3-letter IATA code like "Hà Nội (HAN)"
    paren_match = re.search(r"\(([A-Za-z]{3})\)", raw)
    if paren_match:
        return paren_match.group(1).upper()

    norm = _strip_accents_lower(raw)
    if not norm:
        return None
    if norm in _CITY_TO_IATA:
        return _CITY_TO_IATA[norm]

    # Longest whole-phrase match for qualified strings like "TP. Đà Nẵng, Việt Nam"
    padded = f" {norm} "
    for key in _SORTED_CITY_KEYS:
        if f" {key} " in padded:
            return _CITY_TO_IATA[key]

    # Exact-only global fallback via plane_ticket.airports.AIRPORTS (Issue 92)
    if norm in _PT_EXACT_AIRPORT_MAP:
        return _PT_EXACT_AIRPORT_MAP[norm]

    if allow_nearest_hub:
        if norm in _NEAREST_HUB_CITY_TO_IATA:
            return _NEAREST_HUB_CITY_TO_IATA[norm]
        for key in _SORTED_NEAREST_HUB_KEYS:
            if f" {key} " in padded:
                return _NEAREST_HUB_CITY_TO_IATA[key]
        if coords is not None:
            return resolve_nearest_airport_by_coords(coords[0], coords[1])
    return None


def _matches_airline_fallback(airlines: List[str], query: Optional[str]) -> bool:
    if not query or not query.strip():
        return True
    if _pt_matches_airline_query is not None:
        return bool(_pt_matches_airline_query(airlines, query))
    needle = query.strip().lower()
    return any(needle in (a or "").lower() for a in airlines)


def _serialize_flight_option(flight: Any) -> Dict[str, Any]:
    """Serialize a plane_ticket.FlightOption into a compact dict for LLM prompts."""
    segments = getattr(flight, "segments", None) or []
    flight_numbers = [
        str(getattr(seg, "flight_number", "")).strip()
        for seg in segments
        if str(getattr(seg, "flight_number", "")).strip()
    ]
    out: Dict[str, Any] = {
        "airlines": list(getattr(flight, "airlines", None) or []),
        "flight_numbers": flight_numbers,
        "origin": getattr(flight, "origin", None),
        "destination": getattr(flight, "destination", None),
        "departure_date": getattr(flight, "departure_date", None),
        "departure_time": getattr(flight, "departure_time", None),
        "arrival_date": getattr(flight, "arrival_date", None),
        "arrival_time": getattr(flight, "arrival_time", None),
        "duration_minutes": getattr(flight, "duration_minutes", None),
        "duration_text": getattr(flight, "duration_text", None),
        "stops": getattr(flight, "stops", None),
        "price": getattr(flight, "price", None),
        "currency": getattr(flight, "currency", "VND"),
        "is_best": bool(getattr(flight, "is_best", False)),
        "booking_link": getattr(flight, "booking_link", "") or "",
    }
    price_per_person = getattr(flight, "price_per_person", None)
    if price_per_person is not None:
        out["price_per_person"] = price_per_person
    raw_layovers = getattr(flight, "layovers", None) or []
    if raw_layovers:
        out["layovers"] = [
            {
                "airport": getattr(lv, "airport", None),
                "duration_minutes": getattr(lv, "duration_minutes", None),
                "duration_text": getattr(lv, "duration_text", None),
            }
            for lv in raw_layovers[:3]
        ]
    return out


def _serialize_group_booking_info(group_info: Any) -> Optional[Dict[str, Any]]:
    """Serialize plane_ticket.GroupBookingInfo into a compact JSON-friendly dict (Issue 92)."""
    if group_info is None:
        return None
    batches_raw = getattr(group_info, "batches", None) or []
    batches = [
        {
            "adults": int(getattr(b, "adults", 0) or 0),
            "children": int(getattr(b, "children", 0) or 0),
            "infants": int(getattr(b, "infants", 0) or 0),
        }
        for b in batches_raw
    ]
    return {
        "is_group_booking": bool(getattr(group_info, "is_group_booking", True)),
        "max_verified_seats": int(getattr(group_info, "max_verified_seats", 9) or 9),
        "seats_confirmed": bool(getattr(group_info, "seats_confirmed", False)),
        "batches": batches,
        "note": str(getattr(group_info, "note", "") or ""),
    }


class FlightService:
    """Async fail-open wrapper around plane_ticket with Redis L2 caching and PyBreaker."""

    def __init__(
        self,
        *,
        search_fn: Optional[Callable[..., Any]] = None,
        compare_fn: Optional[Callable[..., Any]] = None,
        vna_matrix_fn: Optional[Callable[..., Any]] = None,
        breaker: Optional[pybreaker.CircuitBreaker] = None,
        enabled: Optional[bool] = None,
        currency_service: Optional[Any] = None,
    ) -> None:
        self._search_fn = search_fn if search_fn is not None else _pt_search_flights
        self._compare_fn = compare_fn if compare_fn is not None else _pt_compare_flights
        self._vna_matrix_fn = vna_matrix_fn if vna_matrix_fn is not None else _pt_search_vna_fare_matrix
        self.breaker = breaker or flight_api_breaker
        self.enabled = bool(settings.FLIGHT_API_ENABLED if enabled is None else enabled)
        self._currency_service = currency_service

    async def _convert_flights_to_vnd(
        self,
        flights: List[Dict[str, Any]],
    ) -> None:
        """Convert non-VND flight fares (e.g., Kiwi USD fallback) to VND using live exchange rates (Issue 102)."""
        foreign_currencies = {
            str(fl.get("currency") or "").strip().upper()
            for fl in flights
            if str(fl.get("currency") or "VND").strip().upper() not in ("", "VND")
            and (
                (isinstance(fl.get("price"), (int, float)) and fl["price"] > 0)
                or (isinstance(fl.get("price_per_person"), (int, float)) and fl["price_per_person"] > 0)
            )
        }
        if not foreign_currencies:
            return

        svc = self._currency_service if self._currency_service is not None else CurrencyService()
        rates_to_vnd: Dict[str, float] = {}
        for src_curr in foreign_currencies:
            try:
                rate_resp = await asyncio.wait_for(
                    svc.get_exchange_rates(base=src_curr, target="VND"),
                    timeout=4.0,
                )
                rate_map = getattr(rate_resp, "rates", None)
                rate_val = rate_map.get("VND") if isinstance(rate_map, dict) else None
                if isinstance(rate_val, (int, float)) and rate_val > 0:
                    rates_to_vnd[src_curr] = float(rate_val)
            except Exception as exc:
                logger.warning(
                    "Live FX conversion %s -> VND skipped for flight fares: %s",
                    src_curr,
                    exc,
                )

        for fl in flights:
            src_curr = str(fl.get("currency") or "VND").strip().upper()
            if src_curr in ("", "VND"):
                continue
            rate = rates_to_vnd.get(src_curr)
            if rate is None or rate <= 0:
                fl["converted_to_vnd"] = False
                continue
            raw_price = fl.get("price")
            raw_pp = fl.get("price_per_person")
            fl["original_currency"] = src_curr
            if isinstance(raw_price, (int, float)) and raw_price > 0:
                fl["original_price"] = raw_price
                fl["price"] = int(round(float(raw_price) * rate))
            if isinstance(raw_pp, (int, float)) and raw_pp > 0:
                fl["original_price_per_person"] = raw_pp
                fl["price_per_person"] = int(round(float(raw_pp) * rate))
            fl["currency"] = "VND"
            fl["converted_to_vnd"] = True
            fl["fx_rate_to_vnd"] = round(rate, 2)

    async def search_flights(
        self,
        origin: str,
        destination: str,
        departure_date: str,
        *,
        return_date: Optional[str] = None,
        currency: str = "VND",
        adults: int = 1,
        children: int = 0,
        infants: int = 0,
        cabin: str = "economy",
        nonstop: bool = False,
        max_stops: Optional[int] = None,
        max_price_vnd: Optional[int] = None,
        departure_after: Optional[str] = None,
        departure_before: Optional[str] = None,
        arrival_before: Optional[str] = None,
        sort_by: str = "price",
        airline_filter: Optional[str] = None,
        limit: int = 5,
        include_vna_matrix: bool = False,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Search live flights by city name or IATA code with Redis L2 caching & fail-open safety."""
        orig_iata = resolve_airport_iata(origin)
        dest_iata = resolve_airport_iata(destination)
        if not orig_iata or not dest_iata:
            missing = []
            if not orig_iata:
                missing.append(f"điểm đi '{origin}'")
            if not dest_iata:
                missing.append(f"điểm đến '{destination}'")
            return {
                "available": False,
                "source": "unresolved_airport",
                "origin_iata": orig_iata,
                "destination_iata": dest_iata,
                "flights": [],
                "note": (
                    f"Không xác định được mã sân bay IATA cho {', '.join(missing)}. "
                    "Điểm này có thể chưa có sân bay thương mại gần trực tiếp; hãy truyền mã IATA 3 chữ cái "
                    "(VD: HAN, SGN, DAD, DLI, PQC, CXR) nếu muốn tra cứu chuyến bay."
                ),
            }
        if orig_iata == dest_iata:
            return {
                "available": False,
                "source": "same_airport",
                "origin_iata": orig_iata,
                "destination_iata": dest_iata,
                "flights": [],
                "note": f"Điểm đi và điểm đến cùng dùng sân bay {orig_iata}, không cần bay nội địa.",
            }

        clean_dep = (departure_date or "").strip()[:10]
        clean_ret = (return_date or "").strip()[:10] or None
        try:
            dep_d = date.fromisoformat(clean_dep)
            if clean_ret is not None:
                ret_d = date.fromisoformat(clean_ret)
                if ret_d < dep_d:
                    raise ValueError("return_date cannot be earlier than departure_date")
        except ValueError as exc:
            raise ValueError(f"Invalid flight date parameter: {exc}") from exc

        eff_currency = (currency or "VND").strip().upper()
        eff_adults = max(1, min(100, int(adults)))
        eff_children = max(0, min(50, int(children)))
        eff_infants = max(0, min(eff_adults, int(infants)))
        total_pax = eff_adults + eff_children + eff_infants
        eff_cabin = (cabin or "economy").strip().lower()
        eff_max_stops = max(0, int(max_stops)) if max_stops is not None else None
        eff_max_price = max(1, int(max_price_vnd)) if max_price_vnd is not None and int(max_price_vnd) > 0 else None
        eff_dep_after = _sanitize_hhmm(departure_after)
        eff_dep_before = _sanitize_hhmm(departure_before)
        eff_arr_before = _sanitize_hhmm(arrival_before)
        eff_sort = (sort_by or "price").strip().lower()
        if eff_sort not in _VALID_SORT_MODES:
            eff_sort = "price"
        eff_limit = max(1, min(10, int(limit)))
        eff_timeout = float(timeout if timeout is not None else settings.FLIGHT_API_TIMEOUT)
        clean_airline = (airline_filter or "").strip() or None

        cache = cache_service._get_active_cache()
        cache_key = cache_service.build_cache_key(
            "flight_api_search",
            orig=orig_iata,
            dest=dest_iata,
            dep=clean_dep,
            ret=clean_ret,
            curr=eff_currency,
            adults=eff_adults,
            children=eff_children,
            infants=eff_infants,
            cabin=eff_cabin,
            nonstop=nonstop,
            max_stops=eff_max_stops,
            max_price=eff_max_price,
            dep_after=eff_dep_after,
            dep_before=eff_dep_before,
            arr_before=eff_arr_before,
            sort=eff_sort,
            airline=clean_airline.lower() if clean_airline else None,
            limit=eff_limit,
            vna=include_vna_matrix,
        )
        try:
            cached = await cache.get(cache_key)
            if isinstance(cached, dict) and cached.get("available"):
                return {**cached, "cached": True}
        except Exception as exc:
            logger.debug("Flight cache read skipped: %s", exc)

        if not self.enabled or self._search_fn is None:
            return {
                "available": False,
                "source": "unavailable",
                "origin_iata": orig_iata,
                "destination_iata": dest_iata,
                "departure_date": clean_dep,
                "return_date": clean_ret,
                "adults": eff_adults,
                "children": eff_children,
                "infants": eff_infants,
                "total_passengers": total_pax,
                "flights": [],
                "note": "Dịch vụ tra cứu giá vé máy bay trực tuyến hiện không khả dụng.",
            }

        search_fn = self._search_fn

        async def _run_search() -> Any:
            kwargs: Dict[str, Any] = {
                "return_date": clean_ret,
                "currency": eff_currency,
                "adults": eff_adults,
                "children": eff_children,
                "infants": eff_infants,
                "cabin": eff_cabin,
                "nonstop": nonstop,
                "sort_by": eff_sort,
                "timeout": eff_timeout,
            }
            if eff_max_stops is not None:
                kwargs["max_stops"] = eff_max_stops
            if eff_max_price is not None:
                kwargs["max_price"] = eff_max_price
            if eff_dep_after is not None:
                kwargs["departure_after"] = eff_dep_after
            if eff_dep_before is not None:
                kwargs["departure_before"] = eff_dep_before
            if eff_arr_before is not None:
                kwargs["arrival_before"] = eff_arr_before
            if clean_airline is not None:
                kwargs["airline"] = clean_airline
            return await asyncio.to_thread(
                search_fn,
                orig_iata,
                dest_iata,
                clean_dep,
                **kwargs,
            )

        try:
            raw_res = await call_with_breaker(
                self.breaker,
                _run_search,
                timeout=eff_timeout,
            )
        except Exception as exc:
            logger.warning(
                "plane_ticket search failed (%s -> %s on %s): %s",
                orig_iata,
                dest_iata,
                clean_dep,
                exc,
            )
            return {
                "available": False,
                "source": "unavailable",
                "origin_iata": orig_iata,
                "destination_iata": dest_iata,
                "departure_date": clean_dep,
                "return_date": clean_ret,
                "adults": eff_adults,
                "children": eff_children,
                "infants": eff_infants,
                "total_passengers": total_pax,
                "flights": [],
                "error": type(exc).__name__,
                "note": (
                    "Không thể lấy giá vé máy bay trực tiếp lúc này (nhà cung cấp tạm thời phản hồi chậm "
                    "hoặc giới hạn); không tự suy đoán giá vé — hãy kiểm tra trực tiếp trên Google Flights / hãng bay."
                ),
            }

        raw_flights = list(getattr(raw_res, "flights", None) or [])
        if clean_airline:
            raw_flights = [
                f
                for f in raw_flights
                if _matches_airline_fallback(list(getattr(f, "airlines", None) or []), clean_airline)
            ]

        serialized = [_serialize_flight_option(f) for f in raw_flights[:eff_limit]]
        if eff_currency == "VND" and serialized:
            await self._convert_flights_to_vnd(serialized)

        effective_flight_currencies = {
            str(f.get("currency") or "").strip().upper()
            for f in serialized
            if str(f.get("currency") or "").strip()
        }
        if effective_flight_currencies == {"VND"}:
            resolved_currency = "VND"
        elif len(effective_flight_currencies) == 1:
            resolved_currency = next(iter(effective_flight_currencies))
        else:
            resolved_currency = str(getattr(raw_res, "currency", eff_currency) or eff_currency).strip().upper()

        priced = [f["price"] for f in serialized if isinstance(f.get("price"), (int, float)) and f["price"] > 0]
        lowest_price = min(priced) if priced else None
        per_person_prices = [
            f["price_per_person"]
            for f in serialized
            if isinstance(f.get("price_per_person"), (int, float)) and f["price_per_person"] > 0
        ]
        lowest_price_per_person = min(per_person_prices) if per_person_prices else lowest_price

        vna_exact_fare: Optional[Dict[str, Any]] = None
        if include_vna_matrix and clean_ret and self._vna_matrix_fn is not None:
            vna_fn = self._vna_matrix_fn
            try:
                vna_res = await asyncio.wait_for(
                    asyncio.to_thread(
                        vna_fn,
                        orig_iata,
                        dest_iata,
                        clean_dep,
                        clean_ret,
                        adults=min(eff_adults, 9),
                        timeout=min(eff_timeout, 6.0),
                    ),
                    timeout=min(eff_timeout, 6.0),
                )
                exact = getattr(vna_res, "exact_match", None)
                if exact is not None:
                    vna_exact_fare = {
                        "price": getattr(exact, "price", None),
                        "currency": getattr(exact, "currency", None),
                        "is_lowest": bool(getattr(exact, "is_lowest", False)),
                        "booking_link": getattr(exact, "booking_link", None),
                    }
            except Exception as exc:
                logger.debug("VNA fare-matrix enrichment skipped (%s -> %s): %s", orig_iata, dest_iata, exc)

        group_batching = _serialize_group_booking_info(getattr(raw_res, "group_info", None))
        payload: Dict[str, Any] = {
            "available": True,
            "source": "plane_ticket",
            "origin_iata": orig_iata,
            "destination_iata": dest_iata,
            "departure_date": clean_dep,
            "return_date": clean_ret,
            "currency": resolved_currency,
            "adults": eff_adults,
            "children": eff_children,
            "infants": eff_infants,
            "total_passengers": total_pax,
            "search_url": getattr(raw_res, "search_url", "") or "",
            "total": len(serialized),
            "lowest_price": lowest_price,
            "lowest_price_per_person": lowest_price_per_person,
            "flights": serialized,
            "note": (
                "Giá vé và giờ bay là ảnh chụp thời điểm hiện tại và có thể thay đổi đến khi xuất vé; "
                "cần kiểm tra lại hành lý, thuế phí và chỗ trống qua link đặt vé trước khi thanh toán."
            ),
        }
        if group_batching is not None:
            payload["group_batching"] = group_batching
        if vna_exact_fare is not None:
            payload["vna_exact_fare"] = vna_exact_fare

        if serialized:
            try:
                await cache.set(cache_key, payload, ttl=settings.FLIGHT_API_CACHE_TTL)
            except Exception as exc:
                logger.debug("Flight cache write skipped: %s", exc)
        return payload

    async def compare_flights(
        self,
        origin: str,
        destination: str,
        departure_date: str,
        *,
        return_date: Optional[str] = None,
        adults: int = 1,
        cabin: str = "economy",
        nonstop: bool = False,
        airline_filter: Optional[str] = None,
        limit: int = 5,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Cross-check flights across Google Flights and Kiwi.com with fail-open safety."""
        orig_iata = resolve_airport_iata(origin)
        dest_iata = resolve_airport_iata(destination)
        if not orig_iata or not dest_iata or not self.enabled or self._compare_fn is None:
            return {
                "available": False,
                "source": "unavailable",
                "origin_iata": orig_iata,
                "destination_iata": dest_iata,
                "rows": [],
            }

        eff_timeout = float(timeout if timeout is not None else settings.FLIGHT_API_TIMEOUT)
        compare_fn = self._compare_fn

        async def _run_compare() -> Any:
            return await asyncio.to_thread(
                compare_fn,
                orig_iata,
                dest_iata,
                departure_date,
                return_date=return_date,
                adults=max(1, min(9, int(adults))),
                cabin=cabin.strip().lower(),
                nonstop=nonstop,
                airline_filter=airline_filter,
            )

        try:
            report = await call_with_breaker(
                self.breaker,
                _run_compare,
                timeout=eff_timeout,
            )
            rows = [
                {
                    "airlines": list(r.airlines),
                    "flight_numbers": list(r.flight_numbers),
                    "departure_time": r.departure_time,
                    "arrival_time": r.arrival_time,
                    "duration_text": r.duration_text,
                    "stops": r.stops,
                    "prices": dict(r.prices),
                    "booking_links": dict(r.booking_links),
                }
                for r in (getattr(report, "rows", None) or [])[: max(1, min(10, limit))]
            ]
            return {
                "available": True,
                "source": "plane_ticket_compare",
                "origin_iata": orig_iata,
                "destination_iata": dest_iata,
                "providers_checked": list(getattr(report, "providers_checked", None) or []),
                "rows": rows,
            }
        except Exception as exc:
            logger.warning("plane_ticket compare failed (%s -> %s): %s", orig_iata, dest_iata, exc)
            return {
                "available": False,
                "source": "unavailable",
                "origin_iata": orig_iata,
                "destination_iata": dest_iata,
                "rows": [],
                "error": type(exc).__name__,
            }
