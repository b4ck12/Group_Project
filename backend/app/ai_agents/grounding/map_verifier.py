"""Tier-2 Live Map Check & Opening Hours Verification Service (TASK-210)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import difflib
from enum import Enum
import logging
import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
import unicodedata

import httpx
import pybreaker
from pydantic import BaseModel, ConfigDict, Field

from app.ai_agents.state import PlaceStopDTO
from app.ai_agents.tools import FunctionTool, tool
from app.core.config import settings
from app.core.http_client import get_http_client
from app.schemas.place import POIItem
from app.services.places_service import (
    GooglePlacesService,
    PlaceNotFoundError,
    PlacesUpstreamError,
    call_with_breaker,
)

logger = logging.getLogger(__name__)

_EARTH_RADIUS_KM = 6371.0
_OSM_ID_RE = re.compile(r"^osm:(node|way|relation):\d+$")
_GMAPS_FEATURE_ID_RE = re.compile(r"^0x[0-9a-fA-F]+:0x[0-9a-fA-F]+$")
_GOOGLE_PLACE_ID_RE = re.compile(r"^(?:ChIJ|Eh|Ej|Ek|GhIJ)[A-Za-z0-9_-]{6,}$")
_TIME_RANGE_RE = re.compile(
    r"(\d{1,2})(?::(\d{2}))?\s*(AM|PM)?\s*(?:[-–—−]|to|đến)\s*(\d{1,2})(?::(\d{2}))?\s*(AM|PM)?",
    re.IGNORECASE,
)

_WEEKDAY_ALIASES: Dict[str, int] = {
    "monday": 0,
    "mon": 0,
    "mo": 0,
    "thu hai": 0,
    "thu 2": 0,
    "t2": 0,
    "tuesday": 1,
    "tue": 1,
    "tues": 1,
    "tu": 1,
    "thu ba": 1,
    "thu 3": 1,
    "t3": 1,
    "wednesday": 2,
    "wed": 2,
    "we": 2,
    "thu tu": 2,
    "thu 4": 2,
    "t4": 2,
    "thursday": 3,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "th": 3,
    "thu nam": 3,
    "thu 5": 3,
    "t5": 3,
    "friday": 4,
    "fri": 4,
    "fr": 4,
    "thu sau": 4,
    "thu 6": 4,
    "t6": 4,
    "saturday": 5,
    "sat": 5,
    "sa": 5,
    "thu bay": 5,
    "thu 7": 5,
    "t7": 5,
    "sunday": 6,
    "sun": 6,
    "su": 6,
    "chu nhat": 6,
    "cn": 6,
}

_OSM_DAY_TOKEN_RE = re.compile(r"\b(Mo|Tu|We|Th|Fr|Sa|Su)\b", re.IGNORECASE)


class VerificationStatus(str, Enum):
    """Outcome status for Tier-2 live map verification."""

    VERIFIED = "VERIFIED"
    CLOSED_AT_TIME = "CLOSED_AT_TIME"
    UNVERIFIED_HOURS = "UNVERIFIED_HOURS"
    NOT_FOUND = "NOT_FOUND"
    PROVIDER_ERROR = "PROVIDER_ERROR"


class PlaceCandidateInput(BaseModel):
    """Input payload describing a candidate POI or itinerary stop to verify."""

    model_config = ConfigDict(from_attributes=True)

    place_name: str = Field(..., min_length=1, max_length=255)
    place_ref_id: Optional[str] = None
    address: Optional[str] = None
    destination: Optional[str] = None
    category: Optional[str] = None
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    visit_start: Optional[datetime] = None
    visit_end: Optional[datetime] = None

    @classmethod
    def from_stop(
        cls,
        stop: PlaceStopDTO,
        destination: Optional[str] = None,
    ) -> PlaceCandidateInput:
        """Build a verification candidate directly from a PlaceStopDTO."""
        return cls(
            place_name=stop.place_name,
            place_ref_id=stop.place_ref_id,
            address=stop.address,
            destination=destination,
            category=stop.category.value,
            lat=stop.lat,
            lng=stop.lng,
            visit_start=stop.start_time,
            visit_end=stop.end_time,
        )


class OSMPlaceMatch(BaseModel):
    """Normalized OpenStreetMap Nominatim match with optional opening_hours extratag."""

    model_config = ConfigDict(from_attributes=True)

    osm_id: str = Field(..., min_length=1)
    name: str
    display_name: str
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)
    opening_hours: Optional[str] = None
    category: Optional[str] = None
    place_type: Optional[str] = None


class PlaceVerificationResult(BaseModel):
    """Structured result from Tier-2 Google Places + OSM cross-verification."""

    model_config = ConfigDict(from_attributes=True)

    status: VerificationStatus
    is_verified: bool
    verified_place_id: Optional[str] = None
    verified_name: Optional[str] = None
    verified_address: Optional[str] = None
    verified_lat: Optional[float] = None
    verified_lng: Optional[float] = None
    price_level: Optional[int] = None
    rating: Optional[float] = None
    sources_checked: List[str] = Field(default_factory=list)
    google_match: Optional[POIItem] = None
    osm_match: Optional[OSMPlaceMatch] = None
    gps_drift_km: Optional[float] = None
    opening_hours_open: Optional[bool] = None
    opening_hours_source: Optional[str] = None
    opening_hours_raw: List[str] = Field(default_factory=list)
    rejection_reasons: List[str] = Field(default_factory=list)

    def apply_to_stop(self, stop: PlaceStopDTO) -> PlaceStopDTO:
        """Return a grounded copy of `stop` updated with verified place metadata."""
        if not self.is_verified:
            raise ValueError(
                f"Cannot apply unverified result (status={self.status.value}) to PlaceStopDTO."
            )
        if not self.verified_place_id or self.verified_lat is None or self.verified_lng is None:
            raise ValueError("Verified result is missing canonical place_id or GPS coordinates.")

        return stop.model_copy(
            update={
                "place_ref_id": self.verified_place_id[:255],
                "place_name": (self.verified_name or stop.place_name)[:255],
                "address": (self.verified_address or stop.address)[:500],
                "lat": self.verified_lat,
                "lng": self.verified_lng,
                "price_level": (
                    self.price_level if self.price_level is not None else stop.price_level
                ),
            }
        )


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute straight-line Haversine distance in kilometers between two GPS coordinates."""
    d_lat = math.radians(lat2 - lat1)
    d_lng = math.radians(lng2 - lng1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lng / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return _EARTH_RADIUS_KM * c


def is_valid_place_id(
    place_id: Optional[str],
    metadata: Optional[Dict[str, Any]] = None,
) -> bool:
    """Validate that `place_id` is a real provider identifier, rejecting synthetic fallbacks."""
    if metadata and metadata.get("is_fallback") is True:
        return False
    if not place_id:
        return False
    cleaned = place_id.strip()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        return False
    if cleaned.lower() in {"unknown", "gmaps_place", "none", "null"}:
        return False

    return bool(
        _OSM_ID_RE.match(cleaned)
        or _GMAPS_FEATURE_ID_RE.match(cleaned)
        or _GOOGLE_PLACE_ID_RE.match(cleaned)
    )


def normalize_place_text(text: str) -> str:
    """Normalize Vietnamese/Latin place names for diacritic-insensitive matching."""
    if not text:
        return ""
    replaced = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", replaced)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    lowered = stripped.lower()
    alnum = re.sub(r"[^a-z0-9]+", " ", lowered)
    return re.sub(r"\s+", " ", alnum).strip()


def compute_name_similarity(name_a: str, name_b: str) -> float:
    """Return a [0.0, 1.0] similarity score combining token containment and sequence ratio."""
    norm_a = normalize_place_text(name_a)
    norm_b = normalize_place_text(name_b)
    if not norm_a or not norm_b:
        return 0.0
    if norm_a == norm_b:
        return 1.0

    tokens_a = set(norm_a.split())
    tokens_b = set(norm_b.split())
    seq_ratio = difflib.SequenceMatcher(None, norm_a, norm_b).ratio()

    if not tokens_a or not tokens_b:
        return seq_ratio

    intersection = len(tokens_a & tokens_b)
    min_len = min(len(tokens_a), len(tokens_b))
    union_len = len(tokens_a | tokens_b)
    containment = intersection / min_len
    jaccard = intersection / union_len

    if containment == 1.0 and min_len >= 2:
        return max(0.85, seq_ratio, jaccard)
    if norm_a in norm_b or norm_b in norm_a:
        return max(0.82, seq_ratio)
    return max(seq_ratio, (0.6 * containment + 0.4 * jaccard))


def _to_minutes_24h(
    hour: int,
    minute: int,
    meridiem: Optional[str],
    fallback_meridiem: Optional[str] = None,
    other_hour_12: Optional[int] = None,
) -> Optional[int]:
    """Convert parsed hour/minute and optional AM/PM meridiem into minutes from midnight."""
    if minute < 0 or minute > 59:
        return None
    eff_meridiem = meridiem.upper() if meridiem else None
    if eff_meridiem is None and fallback_meridiem is not None and hour <= 12:
        fb = fallback_meridiem.upper()
        if fb == "PM" and other_hour_12 is not None and hour > other_hour_12:
            eff_meridiem = "AM"
        else:
            eff_meridiem = fb

    if eff_meridiem == "AM":
        if hour < 1 or hour > 12:
            return None
        resolved_hour = 0 if hour == 12 else hour
        return resolved_hour * 60 + minute
    if eff_meridiem == "PM":
        if hour < 1 or hour > 12:
            return None
        resolved_hour = 12 if hour == 12 else hour + 12
        return resolved_hour * 60 + minute

    if hour == 24 and minute == 0:
        return 1440
    if hour < 0 or hour > 23:
        return None
    return hour * 60 + minute


def _parse_time_intervals(text: str) -> List[Tuple[int, int]]:
    """Extract all (start_min, end_min) open intervals from a single day/rule text."""
    intervals: List[Tuple[int, int]] = []
    for match in _TIME_RANGE_RE.finditer(text):
        sh = int(match.group(1))
        sm = int(match.group(2) or 0)
        s_mer = match.group(3)
        eh = int(match.group(4))
        em = int(match.group(5) or 0)
        e_mer = match.group(6)

        end_min = _to_minutes_24h(eh, em, e_mer)
        start_min = _to_minutes_24h(
            sh,
            sm,
            s_mer,
            fallback_meridiem=e_mer if s_mer is None else None,
            other_hour_12=(eh % 12) if eh <= 12 else None,
        )
        if start_min is None or end_min is None:
            continue

        if end_min <= start_min:
            # Handles overnight intervals (e.g. 18:00-02:00) and 00:00-00:00 / 12:00 AM-12:00 AM.
            end_min += 1440
        intervals.append((start_min, end_min))
    return intervals


def _parse_google_weekday_hours(
    weekday_hours: Sequence[str],
) -> Dict[int, List[Tuple[int, int]]]:
    """Parse Google Places weekdayDescriptions into a weekday (0..6) -> intervals map."""
    schedule: Dict[int, List[Tuple[int, int]]] = {}
    for line in weekday_hours:
        if not line or ":" not in line:
            continue
        day_raw, hours_raw = line.split(":", 1)
        day_norm = normalize_place_text(day_raw)
        day_idx = _WEEKDAY_ALIASES.get(day_norm)
        if day_idx is None:
            continue

        hours_norm = normalize_place_text(hours_raw)
        if "24 hours" in hours_norm or "24 gio" in hours_norm or "ca ngay" in hours_norm:
            schedule[day_idx] = [(0, 1440)]
        elif "closed" in hours_norm or "dong cua" in hours_norm or hours_norm == "off":
            schedule[day_idx] = []
        else:
            intervals = _parse_time_intervals(hours_raw)
            if intervals:
                schedule[day_idx] = intervals
    return schedule


def _expand_osm_day_selector(selector: str) -> Optional[List[int]]:
    """Expand an OSM day selector (e.g. 'Mo-Fr', 'Sa,Su', 'Fr-Su') into weekday ints."""
    cleaned = selector.strip()
    if not cleaned:
        return list(range(7))

    days: List[int] = []
    for part in cleaned.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            bounds = [b.strip().lower() for b in token.split("-", 1)]
            if len(bounds) != 2:
                return None
            start_day = _WEEKDAY_ALIASES.get(bounds[0])
            end_day = _WEEKDAY_ALIASES.get(bounds[1])
            if start_day is None or end_day is None:
                return None
            idx = start_day
            while True:
                days.append(idx)
                if idx == end_day:
                    break
                idx = (idx + 1) % 7
        else:
            day_idx = _WEEKDAY_ALIASES.get(token.lower())
            if day_idx is None:
                return None
            days.append(day_idx)
    return days if days else None


def _parse_osm_opening_hours(raw_hours: str) -> Dict[int, List[Tuple[int, int]]]:
    """Parse common OpenStreetMap opening_hours expressions into weekday -> intervals."""
    cleaned = (raw_hours or "").strip()
    if not cleaned:
        return {}
    if cleaned == "24/7":
        return {day: [(0, 1440)] for day in range(7)}

    schedule: Dict[int, List[Tuple[int, int]]] = {}
    for rule in cleaned.split(";"):
        part = rule.strip()
        if not part:
            continue
        lower = part.lower()
        if lower == "24/7":
            for day in range(7):
                schedule[day] = [(0, 1440)]
            continue

        time_match = _TIME_RANGE_RE.search(part)
        is_off = lower.endswith(" off") or lower.endswith(" closed") or lower in {"off", "closed"}

        if is_off and not time_match:
            selector = re.sub(r"\b(off|closed)\b\s*$", "", part, flags=re.IGNORECASE).strip()
            days = _expand_osm_day_selector(selector)
            if days is not None:
                for day in days:
                    schedule[day] = []
            continue

        if not time_match:
            continue

        prefix = part[: time_match.start()].strip()
        time_portion = part[time_match.start() :].strip()
        intervals = _parse_time_intervals(time_portion)
        if not intervals:
            continue

        if not prefix:
            days: Optional[List[int]] = list(range(7))
        elif _OSM_DAY_TOKEN_RE.search(prefix):
            days = _expand_osm_day_selector(prefix)
        else:
            days = None

        if days is not None:
            for day in days:
                schedule[day] = intervals

    return schedule


def _is_window_inside_schedule(
    schedule: Dict[int, List[Tuple[int, int]]],
    visit_start: datetime,
    visit_end: Optional[datetime],
) -> Optional[bool]:
    """Check whether `[visit_start, visit_end]` fits inside an open interval in `schedule`."""
    weekday = visit_start.weekday()
    prev_weekday = (weekday - 1) % 7
    if weekday not in schedule and prev_weekday not in schedule:
        return None

    effective_end = visit_end if visit_end is not None else visit_start
    if effective_end < visit_start:
        return False

    start_min = visit_start.hour * 60 + visit_start.minute
    delta_days = (effective_end.date() - visit_start.date()).days
    end_min = delta_days * 1440 + effective_end.hour * 60 + effective_end.minute

    day_intervals = list(schedule.get(weekday, []))
    # Include overnight tail carried over from previous day (e.g. Friday 18:00-02:00 on Sat 01:00).
    for prev_start, prev_end in schedule.get(prev_weekday, []):
        if prev_end > 1440:
            day_intervals.append((max(0, prev_start - 1440), prev_end - 1440))

    for iv_start, iv_end in day_intervals:
        if iv_start <= start_min and end_min <= iv_end:
            return True
    return False


def evaluate_opening_hours(
    google_match: Optional[POIItem],
    osm_match: Optional[OSMPlaceMatch],
    visit_start: Optional[datetime],
    visit_end: Optional[datetime],
) -> Tuple[Optional[bool], Optional[str], List[str]]:
    """Evaluate venue opening hours across Google weekday_hours, OSM tags, and open_now."""
    raw_hours: List[str] = []
    if google_match and google_match.metadata:
        weekday_hours = google_match.metadata.get("weekday_hours") or []
        if isinstance(weekday_hours, list):
            raw_hours.extend(str(item) for item in weekday_hours if item)

    if google_match and google_match.metadata and visit_start is not None:
        google_weekday_list = google_match.metadata.get("weekday_hours") or []
        if isinstance(google_weekday_list, list) and google_weekday_list:
            g_schedule = _parse_google_weekday_hours(
                [str(item) for item in google_weekday_list if item]
            )
            g_check = _is_window_inside_schedule(g_schedule, visit_start, visit_end)
            if g_check is not None:
                return g_check, "google_weekday_hours", raw_hours

    if osm_match and osm_match.opening_hours:
        raw_hours.append(f"OSM: {osm_match.opening_hours}")
        osm_schedule = _parse_osm_opening_hours(osm_match.opening_hours)
        if visit_start is not None and osm_schedule:
            osm_check = _is_window_inside_schedule(osm_schedule, visit_start, visit_end)
            if osm_check is not None:
                return osm_check, "osm", raw_hours
        elif osm_match.opening_hours.strip() == "24/7":
            return True, "osm", raw_hours

    if google_match and google_match.open_now is not None:
        return google_match.open_now, "google_open_now", raw_hours

    return None, None, raw_hours


def create_osm_breaker(
    fail_max: int = settings.CIRCUIT_BREAKER_FAIL_MAX,
    reset_timeout: int = settings.CIRCUIT_BREAKER_RESET_TIMEOUT,
) -> pybreaker.CircuitBreaker:
    """Factory creating an isolated PyBreaker instance for OSM Nominatim lookups."""
    return pybreaker.CircuitBreaker(
        fail_max=fail_max,
        reset_timeout=reset_timeout,
        name="osm_nominatim_breaker",
    )


osm_nominatim_breaker = create_osm_breaker()


class OSMNominatimClient:
    """Async OpenStreetMap Nominatim client with PyBreaker protection."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        user_agent: Optional[str] = None,
        breaker: Optional[pybreaker.CircuitBreaker] = None,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.base_url = (base_url or settings.OSM_NOMINATIM_BASE_URL).rstrip("/")
        self.timeout = timeout if timeout is not None else settings.OSM_API_TIMEOUT
        self.user_agent = user_agent or settings.OSM_USER_AGENT
        self.breaker = breaker or osm_nominatim_breaker
        self._http_client = http_client

    async def search_place(
        self,
        query: str,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        radius_km: float = 5.0,
        limit: int = 5,
    ) -> List[OSMPlaceMatch]:
        """Query Nominatim `/search` with `extratags=1` to resolve coordinates and opening hours."""
        cleaned_query = (query or "").strip()
        if not cleaned_query:
            return []

        params: Dict[str, Any] = {
            "q": cleaned_query,
            "format": "jsonv2",
            "extratags": 1,
            "addressdetails": 1,
            "limit": limit,
        }
        if lat is not None and lng is not None:
            lat_delta = max(0.01, radius_km / 111.0)
            cos_lat = max(0.2, abs(math.cos(math.radians(lat))))
            lng_delta = max(0.01, radius_km / (111.0 * cos_lat))
            left = max(-180.0, lng - lng_delta)
            right = min(180.0, lng + lng_delta)
            top = min(90.0, lat + lat_delta)
            bottom = max(-90.0, lat - lat_delta)
            params["viewbox"] = f"{left:.6f},{top:.6f},{right:.6f},{bottom:.6f}"

        client = self._http_client or get_http_client()
        headers = {
            "User-Agent": self.user_agent,
            "Accept-Language": "vi,en",
        }
        url = f"{self.base_url}/search"

        resp = await call_with_breaker(
            self.breaker,
            client.get,
            url,
            params=params,
            headers=headers,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, list):
            return []

        matches: List[OSMPlaceMatch] = []
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            osm_type = str(raw.get("osm_type") or "").strip().lower()
            osm_num_id = raw.get("osm_id")
            if osm_type not in {"node", "way", "relation"} or osm_num_id is None:
                continue
            try:
                lat_val = float(raw["lat"])
                lng_val = float(raw["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if not (-90.0 <= lat_val <= 90.0 and -180.0 <= lng_val <= 180.0):
                continue

            display_name = str(raw.get("display_name") or "").strip()
            raw_name = str(raw.get("name") or "").strip()
            if not raw_name and display_name:
                raw_name = display_name.split(",", 1)[0].strip()
            if not raw_name:
                raw_name = cleaned_query

            extratags = raw.get("extratags")
            opening_hours = (
                str(extratags.get("opening_hours")).strip()
                if isinstance(extratags, dict) and extratags.get("opening_hours")
                else None
            )
            matches.append(
                OSMPlaceMatch(
                    osm_id=f"osm:{osm_type}:{osm_num_id}",
                    name=raw_name,
                    display_name=display_name or raw_name,
                    lat=lat_val,
                    lng=lng_val,
                    opening_hours=opening_hours,
                    category=raw.get("category"),
                    place_type=raw.get("type"),
                )
            )
        return matches


class MapVerifierService:
    """Tier-2 verification service cross-checking POIs via Google Places and OpenStreetMap."""

    def __init__(
        self,
        places_service: Optional[GooglePlacesService] = None,
        osm_client: Optional[OSMNominatimClient] = None,
        max_distance_km: float = 1.5,
        min_name_similarity: float = 0.55,
        require_verified_hours: bool = True,
    ) -> None:
        self.places_service = places_service or GooglePlacesService()
        self.osm_client = osm_client or OSMNominatimClient()
        self.max_distance_km = max_distance_km
        self.min_name_similarity = min_name_similarity
        self.require_verified_hours = require_verified_hours

    def _validate_google_poi(
        self,
        candidate: PlaceCandidateInput,
        poi: POIItem,
        rejection_reasons: List[str],
    ) -> Optional[float]:
        """Validate a Google POI against real place_id, name similarity, and GPS bounds."""
        if not is_valid_place_id(poi.place_id, poi.metadata):
            rejection_reasons.append(
                f"Rejected synthetic or invalid Google place_id '{poi.place_id}'."
            )
            return None

        similarity = compute_name_similarity(candidate.place_name, poi.name)
        if similarity < self.min_name_similarity:
            rejection_reasons.append(
                f"Google POI '{poi.name}' did not match candidate '{candidate.place_name}' "
                f"(similarity={similarity:.2f})."
            )
            return None

        distance_km = 0.0
        if (
            candidate.lat is not None
            and candidate.lng is not None
            and poi.lat is not None
            and poi.lng is not None
        ):
            distance_km = haversine_km(candidate.lat, candidate.lng, poi.lat, poi.lng)
            if distance_km > self.max_distance_km:
                rejection_reasons.append(
                    f"Google POI '{poi.name}' exceeded GPS tolerance "
                    f"({distance_km:.2f} km > {self.max_distance_km:.2f} km)."
                )
                return None

        return similarity - (distance_km * 0.05)

    def _select_best_osm_match(
        self,
        target_name: str,
        matches: Sequence[OSMPlaceMatch],
        anchor_lat: Optional[float],
        anchor_lng: Optional[float],
        rejection_reasons: List[str],
    ) -> Optional[OSMPlaceMatch]:
        """Select the highest-scoring OSM match satisfying name and GPS bounds."""
        best_match: Optional[OSMPlaceMatch] = None
        best_score = -1.0

        for match in matches:
            short_display = match.display_name.split(",", 1)[0].strip()
            similarity = max(
                compute_name_similarity(target_name, match.name),
                compute_name_similarity(target_name, short_display),
            )
            if similarity < self.min_name_similarity:
                continue

            distance_km = 0.0
            if anchor_lat is not None and anchor_lng is not None:
                distance_km = haversine_km(anchor_lat, anchor_lng, match.lat, match.lng)
                if distance_km > self.max_distance_km:
                    rejection_reasons.append(
                        f"OSM match '{match.name}' exceeded GPS tolerance "
                        f"({distance_km:.2f} km > {self.max_distance_km:.2f} km)."
                    )
                    continue

            score = similarity - (distance_km * 0.05) + (0.05 if match.opening_hours else 0.0)
            if score > best_score:
                best_score = score
                best_match = match

        return best_match

    async def _lookup_google(
        self,
        candidate: PlaceCandidateInput,
        sources_checked: List[str],
        rejection_reasons: List[str],
    ) -> Tuple[Optional[POIItem], bool]:
        """Resolve and validate a POI via Google Places details/search."""
        sources_checked.append("google_places")
        upstream_errored = False

        if candidate.place_ref_id and is_valid_place_id(candidate.place_ref_id):
            if not candidate.place_ref_id.startswith("osm:"):
                try:
                    detail = await self.places_service.get_place_details(candidate.place_ref_id)
                    if (
                        self._validate_google_poi(candidate, detail.place, rejection_reasons)
                        is not None
                    ):
                        return detail.place, False
                except PlaceNotFoundError:
                    rejection_reasons.append(
                        f"Google Places details did not find '{candidate.place_ref_id}'."
                    )
                except (
                    pybreaker.CircuitBreakerError,
                    PlacesUpstreamError,
                    httpx.HTTPError,
                    asyncio.TimeoutError,
                ) as exc:
                    logger.warning(
                        "Google Places details lookup failed for '%s': %s",
                        candidate.place_ref_id,
                        exc,
                    )
                    upstream_errored = True
                    return None, upstream_errored

        keyword = candidate.place_name
        if (
            candidate.destination
            and (candidate.lat is None or candidate.lng is None)
            and normalize_place_text(candidate.destination)
            not in normalize_place_text(candidate.place_name)
        ):
            keyword = f"{candidate.place_name} {candidate.destination}"

        try:
            search_resp = await self.places_service.search_places(
                keyword=keyword,
                category=candidate.category,
                lat=candidate.lat,
                lng=candidate.lng,
                radius=max(1000, int(self.max_distance_km * 2000)),
            )
        except (
            pybreaker.CircuitBreakerError,
            PlacesUpstreamError,
            httpx.HTTPError,
            asyncio.TimeoutError,
        ) as exc:
            logger.warning("Google Places search failed for '%s': %s", candidate.place_name, exc)
            return None, True

        best_poi: Optional[POIItem] = None
        best_score = -1.0
        for item in search_resp.results:
            score = self._validate_google_poi(candidate, item, rejection_reasons)
            if score is not None and score > best_score:
                best_score = score
                best_poi = item
        return best_poi, upstream_errored

    async def _lookup_osm(
        self,
        candidate: PlaceCandidateInput,
        google_match: Optional[POIItem],
        sources_checked: List[str],
        rejection_reasons: List[str],
    ) -> Tuple[Optional[OSMPlaceMatch], bool]:
        """Cross-check candidate against OpenStreetMap Nominatim."""
        sources_checked.append("osm")
        target_name = google_match.name if google_match else candidate.place_name
        query = target_name
        if candidate.destination and normalize_place_text(
            candidate.destination
        ) not in normalize_place_text(target_name):
            query = f"{target_name} {candidate.destination}"

        anchor_lat = (
            google_match.lat
            if (google_match is not None and google_match.lat is not None)
            else candidate.lat
        )
        anchor_lng = (
            google_match.lng
            if (google_match is not None and google_match.lng is not None)
            else candidate.lng
        )

        try:
            osm_results = await self.osm_client.search_place(
                query=query,
                lat=anchor_lat,
                lng=anchor_lng,
                radius_km=max(2.0, self.max_distance_km * 2.0),
            )
        except (
            pybreaker.CircuitBreakerError,
            httpx.HTTPError,
            asyncio.TimeoutError,
            ValueError,
        ) as exc:
            logger.warning("OSM Nominatim lookup failed for '%s': %s", target_name, exc)
            return None, True

        best_match = self._select_best_osm_match(
            target_name=target_name,
            matches=osm_results,
            anchor_lat=anchor_lat,
            anchor_lng=anchor_lng,
            rejection_reasons=rejection_reasons,
        )
        return best_match, False

    async def verify_place(self, candidate: PlaceCandidateInput) -> PlaceVerificationResult:
        """Verify place existence, real place_id, GPS sanity, and opening hours."""
        sources_checked: List[str] = []
        rejection_reasons: List[str] = []

        google_match, google_errored = await self._lookup_google(
            candidate=candidate,
            sources_checked=sources_checked,
            rejection_reasons=rejection_reasons,
        )
        osm_match, osm_errored = await self._lookup_osm(
            candidate=candidate,
            google_match=google_match,
            sources_checked=sources_checked,
            rejection_reasons=rejection_reasons,
        )

        if google_match is None and osm_match is None:
            if google_errored and osm_errored:
                rejection_reasons.append("Both Google Places and OSM Nominatim providers failed.")
                return PlaceVerificationResult(
                    status=VerificationStatus.PROVIDER_ERROR,
                    is_verified=False,
                    sources_checked=sources_checked,
                    rejection_reasons=rejection_reasons,
                )
            if not rejection_reasons:
                rejection_reasons.append(
                    f"No valid match found for '{candidate.place_name}' on Google Places or OSM."
                )
            return PlaceVerificationResult(
                status=VerificationStatus.NOT_FOUND,
                is_verified=False,
                sources_checked=sources_checked,
                rejection_reasons=rejection_reasons,
            )

        if google_match is not None:
            verified_place_id = google_match.place_id
            verified_name = google_match.name
            verified_address = google_match.address or (
                osm_match.display_name if osm_match else candidate.address
            )
            verified_lat = (
                google_match.lat
                if google_match.lat is not None
                else (osm_match.lat if osm_match else None)
            )
            verified_lng = (
                google_match.lng
                if google_match.lng is not None
                else (osm_match.lng if osm_match else None)
            )
            price_level = google_match.price_level
            rating = google_match.rating
        else:
            assert osm_match is not None
            verified_place_id = osm_match.osm_id
            verified_name = osm_match.name
            verified_address = osm_match.display_name
            verified_lat = osm_match.lat
            verified_lng = osm_match.lng
            price_level = None
            rating = None

        gps_drift_km: Optional[float] = None
        if (
            google_match is not None
            and google_match.lat is not None
            and google_match.lng is not None
            and osm_match is not None
        ):
            gps_drift_km = round(
                haversine_km(google_match.lat, google_match.lng, osm_match.lat, osm_match.lng),
                3,
            )
        elif (
            candidate.lat is not None
            and candidate.lng is not None
            and verified_lat is not None
            and verified_lng is not None
        ):
            gps_drift_km = round(
                haversine_km(candidate.lat, candidate.lng, verified_lat, verified_lng),
                3,
            )

        hours_open, hours_source, raw_hours = evaluate_opening_hours(
            google_match=google_match,
            osm_match=osm_match,
            visit_start=candidate.visit_start,
            visit_end=candidate.visit_end,
        )

        if hours_open is False:
            rejection_reasons.append(
                f"Venue '{verified_name}' is closed during the planned visit window."
            )
            return PlaceVerificationResult(
                status=VerificationStatus.CLOSED_AT_TIME,
                is_verified=False,
                verified_place_id=verified_place_id,
                verified_name=verified_name,
                verified_address=verified_address,
                verified_lat=verified_lat,
                verified_lng=verified_lng,
                price_level=price_level,
                rating=rating,
                sources_checked=sources_checked,
                google_match=google_match,
                osm_match=osm_match,
                gps_drift_km=gps_drift_km,
                opening_hours_open=False,
                opening_hours_source=hours_source,
                opening_hours_raw=raw_hours,
                rejection_reasons=rejection_reasons,
            )

        if hours_open is None:
            if self.require_verified_hours:
                rejection_reasons.append(
                    f"Opening hours for '{verified_name}' could not be verified from Google Places or OSM."
                )
            return PlaceVerificationResult(
                status=VerificationStatus.UNVERIFIED_HOURS,
                is_verified=not self.require_verified_hours,
                verified_place_id=verified_place_id,
                verified_name=verified_name,
                verified_address=verified_address,
                verified_lat=verified_lat,
                verified_lng=verified_lng,
                price_level=price_level,
                rating=rating,
                sources_checked=sources_checked,
                google_match=google_match,
                osm_match=osm_match,
                gps_drift_km=gps_drift_km,
                opening_hours_open=None,
                opening_hours_source=hours_source,
                opening_hours_raw=raw_hours,
                rejection_reasons=rejection_reasons,
            )

        return PlaceVerificationResult(
            status=VerificationStatus.VERIFIED,
            is_verified=True,
            verified_place_id=verified_place_id,
            verified_name=verified_name,
            verified_address=verified_address,
            verified_lat=verified_lat,
            verified_lng=verified_lng,
            price_level=price_level,
            rating=rating,
            sources_checked=sources_checked,
            google_match=google_match,
            osm_match=osm_match,
            gps_drift_km=gps_drift_km,
            opening_hours_open=True,
            opening_hours_source=hours_source,
            opening_hours_raw=raw_hours,
            rejection_reasons=rejection_reasons,
        )

    async def verify_stop(
        self,
        stop: PlaceStopDTO,
        destination: Optional[str] = None,
    ) -> PlaceVerificationResult:
        """Verify a single PlaceStopDTO against Google Places and OSM."""
        candidate = PlaceCandidateInput.from_stop(stop, destination=destination)
        return await self.verify_place(candidate)

    async def verify_stops_batch(
        self,
        stops: Sequence[PlaceStopDTO],
        destination: Optional[str] = None,
        max_concurrency: int = 5,
    ) -> List[PlaceVerificationResult]:
        """Verify a sequence of stops with bounded concurrency while preserving input order."""
        if not stops:
            return []
        semaphore = asyncio.Semaphore(max(1, max_concurrency))

        async def _verify_one(stop: PlaceStopDTO) -> PlaceVerificationResult:
            async with semaphore:
                return await self.verify_stop(stop, destination=destination)

        return list(await asyncio.gather(*(_verify_one(stop) for stop in stops)))


def build_verify_place_tool(verifier: Optional[MapVerifierService] = None) -> FunctionTool:
    """Create a Phase-2 FunctionTool wrapping `MapVerifierService.verify_place`."""
    service = verifier or MapVerifierService()

    @tool(
        name="verify_place_on_map",
        description=(
            "Verify a candidate POI or venue against Google Places and OpenStreetMap (OSM) "
            "to confirm its real place_id, GPS coordinates, and opening hours for the planned visit window."
        ),
    )
    async def verify_place_on_map(
        place_name: str,
        place_ref_id: Optional[str] = None,
        destination: Optional[str] = None,
        category: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        visit_start_iso: Optional[str] = None,
        visit_end_iso: Optional[str] = None,
    ) -> Dict[str, Any]:
        visit_start = datetime.fromisoformat(visit_start_iso) if visit_start_iso else None
        visit_end = datetime.fromisoformat(visit_end_iso) if visit_end_iso else None
        if visit_start is not None and visit_end is None:
            visit_end = visit_start + timedelta(minutes=60)

        candidate = PlaceCandidateInput(
            place_name=place_name,
            place_ref_id=place_ref_id,
            destination=destination,
            category=category,
            lat=lat,
            lng=lng,
            visit_start=visit_start,
            visit_end=visit_end,
        )
        result = await service.verify_place(candidate)
        return result.model_dump(mode="json")

    return verify_place_on_map
