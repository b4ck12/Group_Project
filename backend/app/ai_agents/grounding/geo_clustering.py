"""Tier-3 Haversine Geo-Clustering & Distance Guard for TripMate AI (TASK-211)."""

from __future__ import annotations

import asyncio
from datetime import timezone
from decimal import Decimal
import logging
from typing import Any, Dict, List, Literal, Optional, Protocol, Sequence, Tuple, TypeVar, runtime_checkable

import httpx
import pybreaker
from pydantic import BaseModel, ConfigDict, Field

from app.ai_agents.grounding.map_verifier import haversine_km
from app.ai_agents.state import PlaceStopDTO
from app.ai_agents.tools import FunctionTool, tool
from app.core.config import settings
from app.models.enums import StopCategory, TimeSlot, TransportMode
from app.schemas.place import RouteMatrixRequest, RouteMatrixResponse
from app.services.places_service import estimate_transit_between_coords

logger = logging.getLogger(__name__)

T = TypeVar("T")

DEFAULT_MAX_RADIUS_KM: float = 2.5
DEFAULT_MAX_TRANSIT_MINUTES: int = 20
DEFAULT_BACKUP_MAX_RADIUS_KM: float = 1.0
DEFAULT_ATTRACTION_MAX_RADIUS_KM: float = 12.0
DEFAULT_ATTRACTION_MAX_TRANSIT_MINUTES: int = 30
SIGHTSEEING_CATEGORIES = frozenset({StopCategory.ATTRACTION, StopCategory.ENTERTAINMENT})
LOCAL_DENSE_CATEGORIES = frozenset(
    {StopCategory.CAFE, StopCategory.RESTAURANT, StopCategory.SHOPPING}
)


@runtime_checkable
class RouteMatrixProvider(Protocol):
    """Pluggable road travel-time matrix abstraction (OSRM default; future Google Routes adapter)."""

    async def compute_route_matrix(self, request: RouteMatrixRequest) -> RouteMatrixResponse: ...


def _stop_chronological_key(stop: PlaceStopDTO, list_idx: int) -> Tuple[float, int, int]:
    """Sort key ordering stops chronologically by UTC start_time, then (order_index, list_idx)."""
    dt = stop.start_time
    if dt.tzinfo is not None:
        ts = dt.astimezone(timezone.utc).timestamp()
    else:
        ts = dt.replace(tzinfo=timezone.utc).timestamp()
    return (ts, int(stop.order_index), int(list_idx))


def _resolve_sightseeing_limits(
    *,
    base_max_radius_km: float,
    base_max_transit_minutes: int,
    attraction_max_radius_km: float,
    attraction_max_transit_minutes: int,
) -> Tuple[float, int]:
    return (
        max(base_max_radius_km, attraction_max_radius_km),
        max(base_max_transit_minutes, attraction_max_transit_minutes),
    )


def resolve_category_guard_limits(
    category: Optional[StopCategory],
    *,
    base_max_radius_km: float = DEFAULT_MAX_RADIUS_KM,
    base_max_transit_minutes: int = DEFAULT_MAX_TRANSIT_MINUTES,
    category_aware: bool = False,
    attraction_max_radius_km: float = DEFAULT_ATTRACTION_MAX_RADIUS_KM,
    attraction_max_transit_minutes: int = DEFAULT_ATTRACTION_MAX_TRANSIT_MINUTES,
) -> Tuple[float, int]:
    """Return effective (max_radius_km, max_transit_minutes) for a stop category (Issue 63)."""
    if category_aware and category in SIGHTSEEING_CATEGORIES:
        return (
            max(base_max_radius_km, attraction_max_radius_km),
            max(base_max_transit_minutes, attraction_max_transit_minutes),
        )
    return (base_max_radius_km, base_max_transit_minutes)

_TIME_SLOT_ORDER: Dict[TimeSlot, int] = {
    TimeSlot.MORNING: 0,
    TimeSlot.AFTERNOON: 1,
    TimeSlot.EVENING: 2,
}


def get_half_day_bucket(time_slot: TimeSlot) -> str:
    """Map a TimeSlot enum to its half-day clustering bucket."""
    if time_slot == TimeSlot.MORNING:
        return "FIRST_HALF"
    return "SECOND_HALF"


class TransitHopMetrics(BaseModel):
    """Distance, transit mode, duration, and cost for a hop between two stops."""

    model_config = ConfigDict(from_attributes=True)

    from_place_id: str
    to_place_id: str
    haversine_km: float = Field(..., ge=0.0)
    road_distance_km: float = Field(..., ge=0.0)
    duration_minutes: int = Field(..., ge=0)
    transport_mode: TransportMode
    transit_cost: Decimal = Field(default=Decimal("0"), ge=0)
    source: Literal["haversine", "osrm", "google_routes"] = "haversine"
    within_guard: bool


class HalfDayCluster(BaseModel):
    """Geo-clustering and distance-guard summary for one half-day (or slot) bucket."""

    model_config = ConfigDict(from_attributes=True)

    day_number: int = Field(..., ge=1)
    bucket: str
    centroid_lat: float = Field(..., ge=-90.0, le=90.0)
    centroid_lng: float = Field(..., ge=-180.0, le=180.0)
    max_radius_from_centroid_km: float = Field(..., ge=0.0)
    stops: List[PlaceStopDTO] = Field(default_factory=list)
    rejected_outliers: List[PlaceStopDTO] = Field(default_factory=list)
    hops: List[TransitHopMetrics] = Field(default_factory=list)
    total_distance_km: float = Field(default=0.0, ge=0.0)
    total_transit_minutes: int = Field(default=0, ge=0)
    passed_guard: bool


class DistanceGuardReport(BaseModel):
    """Aggregated Tier-3 Distance Guard report across an itinerary."""

    model_config = ConfigDict(from_attributes=True)

    passed: bool
    max_radius_km: float = Field(..., gt=0.0)
    max_transit_minutes: int = Field(..., gt=0)
    clusters: List[HalfDayCluster] = Field(default_factory=list)
    ordered_stops: List[PlaceStopDTO] = Field(default_factory=list)
    rejected_stops: List[PlaceStopDTO] = Field(default_factory=list)
    violations: List[str] = Field(default_factory=list)


def _derive_osrm_transit_fields(
    distance_km: float,
    duration_minutes: float,
    *,
    preferred_mode: Optional[TransportMode] = None,
    group_size: Optional[int] = None,
) -> Tuple[TransportMode, int, Decimal]:
    """Derive transport mode, rounded duration, and VND fare from OSRM driving matrix metrics (Issues 72, 110).

    Respects an explicit realistic `preferred_mode` when provided and never forces `MOTORBIKE`
    onto large groups (`group_size >= 6`).
    """
    dist = max(0.0, round(float(distance_km), 2))
    dur = max(1, round(float(duration_minutes)))
    is_large_group = group_size is not None and group_size >= 6

    if preferred_mode == TransportMode.WALKING and dist <= 2.0:
        walk_dur = max(2, round(dist * 12))
        return TransportMode.WALKING, walk_dur, Decimal("0")
    if preferred_mode in (TransportMode.TAXI_GRAB, TransportMode.CAR, TransportMode.BUS):
        raw_cost = (
            max(20000, int(round(dist * 15000, -3)))
            if preferred_mode != TransportMode.BUS
            else Decimal("10000")
        )
        return preferred_mode, dur, Decimal(str(raw_cost))
    if preferred_mode == TransportMode.MOTORBIKE:
        if is_large_group:
            raw_cost = max(25000, int(round(dist * 15000, -3)))
            return TransportMode.TAXI_GRAB, dur, Decimal(str(raw_cost))
        if dist > 0.3:
            raw_cost = max(15000, int(round(dist * 12000, -3)))
            return TransportMode.MOTORBIKE, dur, Decimal(str(raw_cost))

    if dist <= 0.8:
        # OSRM table queries use the driving profile; derive realistic ~5 km/h walking duration
        # instead of keeping a 1-2 min car driving time for pedestrian hops (Issue 72).
        walk_dur = max(2, round(dist * 12))
        return TransportMode.WALKING, walk_dur, Decimal("0")
    if dist <= 5.0:
        if is_large_group:
            raw_cost = max(25000, int(round(dist * 15000, -3)))
            return TransportMode.TAXI_GRAB, dur, Decimal(str(raw_cost))
        raw_cost = max(15000, int(round(dist * 12000, -3)))
        return TransportMode.MOTORBIKE, dur, Decimal(str(raw_cost))
    raw_cost = max(30000, int(round(dist * 15000, -3)))
    return TransportMode.TAXI_GRAB, dur, Decimal(str(raw_cost))


def estimate_hop_metrics(
    stop_a: PlaceStopDTO,
    stop_b: PlaceStopDTO,
    *,
    max_radius_km: float = DEFAULT_MAX_RADIUS_KM,
    max_transit_minutes: int = DEFAULT_MAX_TRANSIT_MINUTES,
    osrm_distance_km: Optional[float] = None,
    osrm_duration_minutes: Optional[float] = None,
    route_source: Literal["osrm", "google_routes"] = "osrm",
    preferred_mode: Optional[TransportMode] = None,
    group_size: Optional[int] = None,
) -> TransitHopMetrics:
    """Compute hop metrics using Haversine baseline or optional OSRM/Routes road metrics."""
    straight_km = round(haversine_km(stop_a.lat, stop_a.lng, stop_b.lat, stop_b.lng), 3)

    if osrm_distance_km is not None and osrm_duration_minutes is not None:
        road_km = max(0.0, round(float(osrm_distance_km), 2))
        mode, dur, cost = _derive_osrm_transit_fields(
            road_km,
            osrm_duration_minutes,
            preferred_mode=preferred_mode,
            group_size=group_size,
        )
        source: Literal["haversine", "osrm", "google_routes"] = route_source
    else:
        baseline = estimate_transit_between_coords(stop_a.lat, stop_a.lng, stop_b.lat, stop_b.lng)
        road_km = baseline.transit_distance_km
        dur = baseline.transit_duration_minutes
        mode = baseline.transport_mode
        cost = baseline.transit_cost
        if preferred_mode is not None or (group_size is not None and group_size >= 6):
            mode, dur, cost = _derive_osrm_transit_fields(
                road_km,
                dur,
                preferred_mode=preferred_mode,
                group_size=group_size,
            )
        source = "haversine"

    within_guard = straight_km <= max_radius_km and dur <= max_transit_minutes
    return TransitHopMetrics(
        from_place_id=stop_a.place_ref_id,
        to_place_id=stop_b.place_ref_id,
        haversine_km=straight_km,
        road_distance_km=road_km,
        duration_minutes=dur,
        transport_mode=mode,
        transit_cost=cost,
        source=source,
        within_guard=within_guard,
    )


def _optimize_segment_order(
    segment: Sequence[PlaceStopDTO],
    start_anchor: Optional[Tuple[float, float]] = None,
) -> List[PlaceStopDTO]:
    """Eliminate zigzag routes inside a stop list via Nearest-Neighbor + 2-opt."""
    n = len(segment)
    if n <= 1:
        return list(segment)

    if n == 2:
        if start_anchor is not None:
            d0 = haversine_km(start_anchor[0], start_anchor[1], segment[0].lat, segment[0].lng)
            d1 = haversine_km(start_anchor[0], start_anchor[1], segment[1].lat, segment[1].lng)
            if d1 + 1e-6 < d0:
                return [segment[1], segment[0]]
        return list(segment)

    dist_matrix: List[List[float]] = [
        [
            haversine_km(segment[i].lat, segment[i].lng, segment[j].lat, segment[j].lng)
            for j in range(n)
        ]
        for i in range(n)
    ]

    def _path_cost(order: Sequence[int]) -> float:
        total = 0.0
        if start_anchor is not None:
            first = segment[order[0]]
            total += haversine_km(start_anchor[0], start_anchor[1], first.lat, first.lng)
        for idx in range(len(order) - 1):
            total += dist_matrix[order[idx]][order[idx + 1]]
        return total

    def _nearest_neighbor_from(start_idx: int) -> List[int]:
        visited = [False] * n
        visited[start_idx] = True
        order = [start_idx]
        curr = start_idx
        while len(order) < n:
            nxt = min(
                (j for j in range(n) if not visited[j]),
                key=lambda j: (dist_matrix[curr][j], j),
            )
            visited[nxt] = True
            order.append(nxt)
            curr = nxt
        return order

    if start_anchor is not None:
        anchor_dists = [
            haversine_km(start_anchor[0], start_anchor[1], stop.lat, stop.lng) for stop in segment
        ]
        first_idx = min(range(n), key=lambda idx: (anchor_dists[idx], idx))
        best_order = _nearest_neighbor_from(first_idx)
        best_cost = _path_cost(best_order)
    else:
        best_order = list(range(n))
        best_cost = _path_cost(best_order)
        for candidate_start in range(n):
            nn_order = _nearest_neighbor_from(candidate_start)
            nn_cost = _path_cost(nn_order)
            if nn_cost + 1e-6 < best_cost:
                best_order = nn_order
                best_cost = nn_cost

    improved = True
    while improved:
        improved = False
        for i in range(n - 1):
            for j in range(i + 1, n):
                candidate = (
                    best_order[:i] + list(reversed(best_order[i : j + 1])) + best_order[j + 1 :]
                )
                cand_cost = _path_cost(candidate)
                if cand_cost + 1e-6 < best_cost:
                    best_order = candidate
                    best_cost = cand_cost
                    improved = True

    return [segment[idx] for idx in best_order]


def optimize_route_order(
    stops: Sequence[PlaceStopDTO],
    *,
    start_anchor: Optional[Tuple[float, float]] = None,
    preserve_time_slot_order: bool = True,
) -> List[PlaceStopDTO]:
    """Reorder stops to avoid zigzag routes, optionally preserving TimeSlot order."""
    if len(stops) <= 1:
        return list(stops)

    if not preserve_time_slot_order:
        return _optimize_segment_order(stops, start_anchor=start_anchor)

    buckets: Dict[TimeSlot, List[PlaceStopDTO]] = {
        TimeSlot.MORNING: [],
        TimeSlot.AFTERNOON: [],
        TimeSlot.EVENING: [],
    }
    for stop in stops:
        buckets[stop.time_slot].append(stop)

    ordered: List[PlaceStopDTO] = []
    current_anchor = start_anchor
    for slot in (TimeSlot.MORNING, TimeSlot.AFTERNOON, TimeSlot.EVENING):
        slot_stops = buckets[slot]
        if not slot_stops:
            continue
        optimized_slot = _optimize_segment_order(slot_stops, start_anchor=current_anchor)
        ordered.extend(optimized_slot)
        current_anchor = (optimized_slot[-1].lat, optimized_slot[-1].lng)
    return ordered


def _extract_lat_lng(item: Any) -> Optional[Tuple[float, float]]:
    """Extract float (lat, lng) from a Pydantic model, object, or dict if valid."""
    if isinstance(item, dict):
        lat = item.get("lat")
        lng = item.get("lng")
    else:
        lat = getattr(item, "lat", None)
        lng = getattr(item, "lng", None)

    if lat is None or lng is None:
        return None
    try:
        lat_f = float(lat)
        lng_f = float(lng)
    except (TypeError, ValueError):
        return None
    if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lng_f <= 180.0):
        return None
    return lat_f, lng_f


def filter_candidates_within_radius(
    anchor_lat: float,
    anchor_lng: float,
    candidates: Sequence[T],
    *,
    max_radius_km: float = DEFAULT_MAX_RADIUS_KM,
    max_transit_minutes: int = DEFAULT_MAX_TRANSIT_MINUTES,
) -> List[T]:
    """Filter candidate POIs/stops within `max_radius_km` & `max_transit_minutes`, sorted nearest-first."""
    scored: List[Tuple[float, int, T]] = []
    for idx, item in enumerate(candidates):
        coords = _extract_lat_lng(item)
        if coords is None:
            continue
        c_lat, c_lng = coords
        dist_km = haversine_km(anchor_lat, anchor_lng, c_lat, c_lng)
        if dist_km > max_radius_km:
            continue
        estimate = estimate_transit_between_coords(anchor_lat, anchor_lng, c_lat, c_lng)
        if estimate.transit_duration_minutes > max_transit_minutes:
            continue
        scored.append((dist_km, idx, item))

    scored.sort(key=lambda entry: (entry[0], entry[1]))
    return [entry[2] for entry in scored]


def filter_backup_options_within_radius(
    primary_lat: float,
    primary_lng: float,
    candidates: Sequence[T],
    *,
    max_radius_km: float = DEFAULT_BACKUP_MAX_RADIUS_KM,
    max_transit_minutes: int = DEFAULT_MAX_TRANSIT_MINUTES,
) -> List[T]:
    """Filter backup options within 1.0 km of the primary stop for 1-Click Swap parity."""
    return filter_candidates_within_radius(
        primary_lat,
        primary_lng,
        candidates,
        max_radius_km=max_radius_km,
        max_transit_minutes=max_transit_minutes,
    )


class GeoClusteringService:
    """Tier-3 Haversine / OSRM Geo-Clustering & Category-Aware Distance Guard service."""

    def __init__(
        self,
        max_radius_km: float = DEFAULT_MAX_RADIUS_KM,
        max_transit_minutes: int = DEFAULT_MAX_TRANSIT_MINUTES,
        group_by: Literal["half_day", "time_slot"] = "half_day",
        preserve_time_slot_order: bool = True,
        geo_service: Optional[RouteMatrixProvider] = None,
        category_aware: bool = False,
        attraction_max_radius_km: float = DEFAULT_ATTRACTION_MAX_RADIUS_KM,
        attraction_max_transit_minutes: int = DEFAULT_ATTRACTION_MAX_TRANSIT_MINUTES,
        osrm_timeout_seconds: Optional[float] = None,
    ) -> None:
        if max_radius_km <= 0:
            raise ValueError("max_radius_km must be positive.")
        if max_transit_minutes <= 0:
            raise ValueError("max_transit_minutes must be positive.")
        if attraction_max_radius_km <= 0:
            raise ValueError("attraction_max_radius_km must be positive.")
        if attraction_max_transit_minutes <= 0:
            raise ValueError("attraction_max_transit_minutes must be positive.")
        self.max_radius_km = max_radius_km
        self.max_transit_minutes = max_transit_minutes
        self.group_by = group_by
        self.preserve_time_slot_order = preserve_time_slot_order
        self.geo_service = geo_service
        self.category_aware = category_aware
        self.attraction_max_radius_km = attraction_max_radius_km
        self.attraction_max_transit_minutes = attraction_max_transit_minutes
        self.osrm_timeout_seconds = (
            float(osrm_timeout_seconds)
            if osrm_timeout_seconds is not None
            else float(settings.ROUTE_MATRIX_TIMEOUT)
        )
        self._last_matrix_source: Literal["osrm", "google_routes"] = "osrm"

    def _resolve_limits_for_stop(self, stop: PlaceStopDTO) -> Tuple[float, int]:
        return resolve_category_guard_limits(
            stop.category,
            base_max_radius_km=self.max_radius_km,
            base_max_transit_minutes=self.max_transit_minutes,
            category_aware=self.category_aware,
            attraction_max_radius_km=self.attraction_max_radius_km,
            attraction_max_transit_minutes=self.attraction_max_transit_minutes,
        )

    def _resolve_limits_for_hop(
        self,
        prev_stop: PlaceStopDTO,
        next_stop: PlaceStopDTO,
        *,
        earlier_stops: Sequence[PlaceStopDTO] = (),
    ) -> Tuple[float, int]:
        """Resolve directional limits for a chronological hop `prev_stop -> next_stop` (Issue 113).

        When `category_aware=True`:
        - Traveling TO a sightseeing venue (`ATTRACTION`/`ENTERTAINMENT`) uses sightseeing limits.
        - Returning FROM a sightseeing venue uses sightseeing transit limits if EITHER:
          (a) `next_stop` returns within `self.max_radius_km` of an earlier stop in the cluster, OR
          (b) `prev_stop` is `AFTERNOON` and `next_stop` is `EVENING` (returning to town for evening).
        - Same-slot non-returning hops (e.g., `MORNING ATTRACTION -> MORNING CAFE` 6 km away with no
          earlier base stop) stay strictly rejected under dense limits (`2.5 km / 20 min`).
        """
        if not self.category_aware:
            return (self.max_radius_km, self.max_transit_minutes)
        if next_stop.category in SIGHTSEEING_CATEGORIES:
            return self._resolve_limits_for_stop(next_stop)
        if prev_stop.category in SIGHTSEEING_CATEGORIES:
            is_afternoon_to_evening = (
                prev_stop.time_slot == TimeSlot.AFTERNOON
                and next_stop.time_slot == TimeSlot.EVENING
            )
            returns_near_earlier = any(
                haversine_km(earlier.lat, earlier.lng, next_stop.lat, next_stop.lng)
                <= self.max_radius_km
                for earlier in earlier_stops
                if earlier is not prev_stop and earlier is not next_stop
            )
            if is_afternoon_to_evening or returns_near_earlier:
                return _resolve_sightseeing_limits(
                    base_max_radius_km=self.max_radius_km,
                    base_max_transit_minutes=self.max_transit_minutes,
                    attraction_max_radius_km=self.attraction_max_radius_km,
                    attraction_max_transit_minutes=self.attraction_max_transit_minutes,
                )
        return self._resolve_limits_for_stop(next_stop)

    def _resolve_limits_for_pair(
        self,
        center_idx: int,
        center: PlaceStopDTO,
        cand_idx: int,
        cand: PlaceStopDTO,
        *,
        all_stops: Sequence[PlaceStopDTO] = (),
    ) -> Tuple[float, int]:
        """Resolve directional pair limits based on chronological start_time order (Issue 113)."""
        if not self.category_aware:
            return (self.max_radius_km, self.max_transit_minutes)
        if cand_idx == center_idx:
            return self._resolve_limits_for_stop(cand)
        cand_key = _stop_chronological_key(cand, cand_idx)
        center_key = _stop_chronological_key(center, center_idx)
        earlier_stop, later_stop, earlier_key = (
            (center, cand, center_key) if cand_key > center_key else (cand, center, cand_key)
        )
        prior_stops = [
            s
            for idx, s in enumerate(all_stops)
            if _stop_chronological_key(s, idx) < earlier_key
        ]
        return self._resolve_limits_for_hop(
            earlier_stop,
            later_stop,
            earlier_stops=prior_stops,
        )

    def _bucket_key(self, stop: PlaceStopDTO) -> Tuple[int, int, str]:
        if self.group_by == "time_slot":
            return (stop.day_number, _TIME_SLOT_ORDER[stop.time_slot], stop.time_slot.value)
        bucket = get_half_day_bucket(stop.time_slot)
        bucket_rank = 0 if bucket == "FIRST_HALF" else 1
        return (stop.day_number, bucket_rank, bucket)

    def _group_stops(
        self, stops: Sequence[PlaceStopDTO]
    ) -> List[Tuple[int, str, List[PlaceStopDTO]]]:
        grouped: Dict[Tuple[int, int, str], List[PlaceStopDTO]] = {}
        for stop in stops:
            key = self._bucket_key(stop)
            grouped.setdefault(key, []).append(stop)

        return [
            (day_num, bucket_label, grouped[(day_num, rank, bucket_label)])
            for (day_num, rank, bucket_label) in sorted(grouped.keys())
        ]

    def _select_cluster_members(
        self,
        stops: Sequence[PlaceStopDTO],
        anchor: Optional[Tuple[float, float]] = None,
        *,
        defer_duration_to_osrm: bool = False,
    ) -> Tuple[List[PlaceStopDTO], List[PlaceStopDTO], Tuple[float, float], float]:
        """Select the densest valid ball cluster within effective radius and transit limits."""
        if not stops:
            return [], [], (0.0, 0.0), 0.0
        if len(stops) == 1:
            only = stops[0]
            return [only], [], (only.lat, only.lng), 0.0

        best_score: Optional[Tuple[int, float, float, int]] = None
        best_indices: List[int] = [0]

        for center_idx, center in enumerate(stops):
            members: List[int] = []
            dist_sum = 0.0
            for cand_idx, cand in enumerate(stops):
                if cand_idx == center_idx:
                    members.append(cand_idx)
                    continue
                eff_radius, eff_minutes = self._resolve_limits_for_pair(
                    center_idx, center, cand_idx, cand, all_stops=stops
                )
                dist_km = haversine_km(center.lat, center.lng, cand.lat, cand.lng)
                if dist_km > eff_radius:
                    continue
                if not defer_duration_to_osrm:
                    est = estimate_transit_between_coords(
                        center.lat, center.lng, cand.lat, cand.lng
                    )
                    if est.transit_duration_minutes > eff_minutes:
                        continue
                members.append(cand_idx)
                dist_sum += dist_km

            anchor_penalty = 0.0
            if anchor is not None:
                anchor_penalty = haversine_km(anchor[0], anchor[1], center.lat, center.lng)

            score = (
                len(members),
                -round(dist_sum, 6),
                -round(anchor_penalty, 6),
                -center_idx,
            )
            if best_score is None or score > best_score:
                best_score = score
                best_indices = members

        kept_set = set(best_indices)
        kept = [stop for idx, stop in enumerate(stops) if idx in kept_set]
        outliers = [stop for idx, stop in enumerate(stops) if idx not in kept_set]

        centroid_lat = sum(s.lat for s in kept) / len(kept)
        centroid_lng = sum(s.lng for s in kept) / len(kept)
        max_radius = max(
            round(haversine_km(centroid_lat, centroid_lng, s.lat, s.lng), 3) for s in kept
        )
        return kept, outliers, (centroid_lat, centroid_lng), max_radius

    def _build_cluster_from_ordered(
        self,
        *,
        day_number: int,
        bucket: str,
        ordered_kept: List[PlaceStopDTO],
        outliers: List[PlaceStopDTO],
        centroid: Tuple[float, float],
        max_radius: float,
        day_order_counter: int,
        osrm_cells: Optional[Dict[Tuple[int, int], Tuple[Optional[float], Optional[float]]]] = None,
        group_size: Optional[int] = None,
    ) -> Tuple[HalfDayCluster, List[str], int]:
        """Compute hop metrics, update transit/order fields on kept stops, and check guard rules."""
        violations: List[str] = []
        hops: List[TransitHopMetrics] = []
        updated_stops: List[PlaceStopDTO] = []
        total_dist_km = 0.0
        total_minutes = 0

        for idx, stop in enumerate(ordered_kept):
            next_order = day_order_counter
            day_order_counter += 1
            if idx == 0:
                updated_stops.append(stop.model_copy(update={"order_index": next_order}))
                continue

            prev_stop = updated_stops[idx - 1]
            osrm_dist: Optional[float] = None
            osrm_dur: Optional[float] = None
            if osrm_cells and (idx - 1, idx) in osrm_cells:
                osrm_dist, osrm_dur = osrm_cells[(idx - 1, idx)]

            eff_radius, eff_minutes = self._resolve_limits_for_hop(
                prev_stop,
                stop,
                earlier_stops=updated_stops[: idx - 1],
            )
            hop = estimate_hop_metrics(
                prev_stop,
                stop,
                max_radius_km=eff_radius,
                max_transit_minutes=eff_minutes,
                osrm_distance_km=osrm_dist,
                osrm_duration_minutes=osrm_dur,
                route_source=self._last_matrix_source,
                group_size=group_size,
            )
            hops.append(hop)
            total_dist_km = round(total_dist_km + hop.road_distance_km, 2)
            total_minutes += hop.duration_minutes

            if not hop.within_guard:
                violations.append(
                    f"Day {day_number} ({bucket}) hop '{prev_stop.place_name}' -> '{stop.place_name}' "
                    f"[{stop.category.value}] violated Distance Guard "
                    f"(haversine={hop.haversine_km:.2f} km <= {eff_radius:.1f} km, "
                    f"duration={hop.duration_minutes} min <= {eff_minutes} min, source={hop.source})."
                )

            updated_stops.append(
                stop.model_copy(
                    update={
                        "order_index": next_order,
                        "transport_mode": hop.transport_mode,
                        "transit_distance_km": hop.road_distance_km,
                        "transit_duration_minutes": hop.duration_minutes,
                        "transit_cost": hop.transit_cost,
                    }
                )
            )

        for outlier in outliers:
            dist_km = haversine_km(centroid[0], centroid[1], outlier.lat, outlier.lng)
            eff_radius, _eff_minutes = self._resolve_limits_for_stop(outlier)
            violations.append(
                f"Day {day_number} ({bucket}) rejected outlier '{outlier.place_name}' "
                f"[{outlier.category.value}] ({dist_km:.2f} km from cluster centroid > {eff_radius:.2f} km)."
            )

        passed_guard = len(outliers) == 0 and all(hop.within_guard for hop in hops)
        cluster = HalfDayCluster(
            day_number=day_number,
            bucket=bucket,
            centroid_lat=round(centroid[0], 6),
            centroid_lng=round(centroid[1], 6),
            max_radius_from_centroid_km=max_radius,
            stops=updated_stops,
            rejected_outliers=outliers,
            hops=hops,
            total_distance_km=total_dist_km,
            total_transit_minutes=total_minutes,
            passed_guard=passed_guard,
        )
        return cluster, violations, day_order_counter

    async def _fetch_osrm_cells(
        self,
        stops: Sequence[PlaceStopDTO],
        centroid: Tuple[float, float],
    ) -> Dict[Tuple[int, int], Tuple[Optional[float], Optional[float]]]:
        """Query RouteMatrixProvider (OSRM default) with fast timeout and graceful Haversine fallback."""
        if self.geo_service is None or len(stops) < 2:
            return {}

        coords = [f"{s.lat},{s.lng}" for s in stops]
        req = RouteMatrixRequest(
            origins=coords,
            destinations=coords,
            mode="driving",
            near_lat=centroid[0],
            near_lng=centroid[1],
        )
        try:
            resp = await asyncio.wait_for(
                self.geo_service.compute_route_matrix(req),
                timeout=self.osrm_timeout_seconds,
            )
        except (
            pybreaker.CircuitBreakerError,
            httpx.HTTPError,
            asyncio.TimeoutError,
            Exception,
        ) as exc:
            logger.warning("Route matrix lookup failed (%s); falling back to Haversine.", exc)
            return {}

        raw_provider = str(getattr(resp, "provider", "osrm") or "osrm").strip().lower()
        self._last_matrix_source = (
            "google_routes" if raw_provider == "google_routes" else "osrm"
        )
        return {
            (cell.origin_index, cell.destination_index): (cell.distance_km, cell.duration_minutes)
            for cell in resp.cells
        }

    async def estimate_hop_metrics_async(
        self,
        stop_a: PlaceStopDTO,
        stop_b: PlaceStopDTO,
        *,
        use_osrm: bool = True,
        preferred_mode: Optional[TransportMode] = None,
        group_size: Optional[int] = None,
    ) -> TransitHopMetrics:
        """Compute hop metrics between two stops using OSRM/Routes matrix with Haversine fallback."""
        osrm_dist: Optional[float] = None
        osrm_dur: Optional[float] = None
        if use_osrm and self.geo_service is not None:
            mid = ((stop_a.lat + stop_b.lat) / 2.0, (stop_a.lng + stop_b.lng) / 2.0)
            cells = await self._fetch_osrm_cells([stop_a, stop_b], mid)
            if (0, 1) in cells:
                osrm_dist, osrm_dur = cells[(0, 1)]
        eff_radius, eff_minutes = self._resolve_limits_for_stop(stop_b)
        return estimate_hop_metrics(
            stop_a,
            stop_b,
            max_radius_km=eff_radius,
            max_transit_minutes=eff_minutes,
            osrm_distance_km=osrm_dist,
            osrm_duration_minutes=osrm_dur,
            route_source=self._last_matrix_source,
            preferred_mode=preferred_mode,
            group_size=group_size,
        )

    def enforce_distance_guard(
        self,
        stops: Sequence[PlaceStopDTO],
        *,
        anchor_coords: Optional[Tuple[float, float]] = None,
        preserve_chronological_order: bool = False,
    ) -> DistanceGuardReport:
        """Cluster stops per half-day, reject radius outliers, and uncross zigzag routes."""
        if not stops:
            return DistanceGuardReport(
                passed=True,
                max_radius_km=self.max_radius_km,
                max_transit_minutes=self.max_transit_minutes,
            )

        clusters: List[HalfDayCluster] = []
        ordered_stops: List[PlaceStopDTO] = []
        rejected_stops: List[PlaceStopDTO] = []
        violations: List[str] = []

        day_counters: Dict[int, int] = {}
        current_anchor = anchor_coords

        for day_number, bucket, group in self._group_stops(stops):
            kept, outliers, centroid, max_radius = self._select_cluster_members(
                group,
                anchor=current_anchor,
            )
            if preserve_chronological_order:
                optimized_kept = [
                    s
                    for _, s in sorted(
                        enumerate(kept),
                        key=lambda pair: _stop_chronological_key(pair[1], pair[0]),
                    )
                ]
            else:
                optimized_kept = optimize_route_order(
                    kept,
                    start_anchor=current_anchor,
                    preserve_time_slot_order=self.preserve_time_slot_order,
                )
            day_start_order = day_counters.get(day_number, 1)
            cluster, cluster_violations, next_order = self._build_cluster_from_ordered(
                day_number=day_number,
                bucket=bucket,
                ordered_kept=optimized_kept,
                outliers=outliers,
                centroid=centroid,
                max_radius=max_radius,
                day_order_counter=day_start_order,
            )
            day_counters[day_number] = next_order
            clusters.append(cluster)
            ordered_stops.extend(cluster.stops)
            rejected_stops.extend(cluster.rejected_outliers)
            violations.extend(cluster_violations)
            if cluster.stops:
                current_anchor = (cluster.stops[-1].lat, cluster.stops[-1].lng)

        return DistanceGuardReport(
            passed=len(violations) == 0 and len(rejected_stops) == 0,
            max_radius_km=self.max_radius_km,
            max_transit_minutes=self.max_transit_minutes,
            clusters=clusters,
            ordered_stops=ordered_stops,
            rejected_stops=rejected_stops,
            violations=violations,
        )

    async def enforce_distance_guard_async(
        self,
        stops: Sequence[PlaceStopDTO],
        *,
        anchor_coords: Optional[Tuple[float, float]] = None,
        use_osrm: bool = True,
        group_size: Optional[int] = None,
        preserve_chronological_order: bool = False,
    ) -> DistanceGuardReport:
        """Async Distance Guard optionally enriching hop metrics via GeoMasterService OSRM matrix."""
        if not stops:
            return DistanceGuardReport(
                passed=True,
                max_radius_km=self.max_radius_km,
                max_transit_minutes=self.max_transit_minutes,
            )

        clusters: List[HalfDayCluster] = []
        ordered_stops: List[PlaceStopDTO] = []
        rejected_stops: List[PlaceStopDTO] = []
        violations: List[str] = []

        day_counters: Dict[int, int] = {}
        current_anchor = anchor_coords

        for day_number, bucket, group in self._group_stops(stops):
            kept, outliers, centroid, max_radius = self._select_cluster_members(
                group,
                anchor=current_anchor,
                defer_duration_to_osrm=(
                    use_osrm and self.geo_service is not None and self.category_aware
                ),
            )
            if preserve_chronological_order:
                optimized_kept = [
                    s
                    for _, s in sorted(
                        enumerate(kept),
                        key=lambda pair: _stop_chronological_key(pair[1], pair[0]),
                    )
                ]
            else:
                optimized_kept = optimize_route_order(
                    kept,
                    start_anchor=current_anchor,
                    preserve_time_slot_order=self.preserve_time_slot_order,
                )
            osrm_cells: Dict[Tuple[int, int], Tuple[Optional[float], Optional[float]]] = {}
            if use_osrm and self.geo_service is not None and len(optimized_kept) >= 2:
                osrm_cells = await self._fetch_osrm_cells(optimized_kept, centroid)

            day_start_order = day_counters.get(day_number, 1)
            cluster, cluster_violations, next_order = self._build_cluster_from_ordered(
                day_number=day_number,
                bucket=bucket,
                ordered_kept=optimized_kept,
                outliers=outliers,
                centroid=centroid,
                max_radius=max_radius,
                day_order_counter=day_start_order,
                osrm_cells=osrm_cells,
                group_size=group_size,
            )
            day_counters[day_number] = next_order
            clusters.append(cluster)
            ordered_stops.extend(cluster.stops)
            rejected_stops.extend(cluster.rejected_outliers)
            violations.extend(cluster_violations)
            if cluster.stops:
                current_anchor = (cluster.stops[-1].lat, cluster.stops[-1].lng)

        return DistanceGuardReport(
            passed=len(violations) == 0 and len(rejected_stops) == 0,
            max_radius_km=self.max_radius_km,
            max_transit_minutes=self.max_transit_minutes,
            clusters=clusters,
            ordered_stops=ordered_stops,
            rejected_stops=rejected_stops,
            violations=violations,
        )

    def validate_itinerary_distances(
        self,
        stops: Sequence[PlaceStopDTO],
    ) -> DistanceGuardReport:
        """Read-only Distance Guard check preserving exact stop order (no drops or reordering)."""
        if not stops:
            return DistanceGuardReport(
                passed=True,
                max_radius_km=self.max_radius_km,
                max_transit_minutes=self.max_transit_minutes,
            )

        clusters: List[HalfDayCluster] = []
        violations: List[str] = []

        for day_number, bucket, group in self._group_stops(stops):
            centroid_lat = sum(s.lat for s in group) / len(group)
            centroid_lng = sum(s.lng for s in group) / len(group)
            max_radius = max(
                round(haversine_km(centroid_lat, centroid_lng, s.lat, s.lng), 3) for s in group
            )

            hops: List[TransitHopMetrics] = []
            total_dist_km = 0.0
            total_minutes = 0
            group_violations: List[str] = []

            for idx, stop in enumerate(group):
                dist_centroid = haversine_km(centroid_lat, centroid_lng, stop.lat, stop.lng)
                eff_radius, _eff_minutes = (
                    self._resolve_limits_for_hop(
                        group[idx - 1],
                        stop,
                        earlier_stops=group[: idx - 1],
                    )
                    if idx > 0
                    else self._resolve_limits_for_stop(stop)
                )
                if dist_centroid > eff_radius:
                    group_violations.append(
                        f"Day {day_number} ({bucket}) stop '{stop.place_name}' is {dist_centroid:.2f} km "
                        f"from half-day centroid (> {eff_radius:.2f} km)."
                    )

            for idx in range(1, len(group)):
                eff_radius, eff_minutes = self._resolve_limits_for_hop(
                    group[idx - 1],
                    group[idx],
                    earlier_stops=group[: idx - 1],
                )
                hop = estimate_hop_metrics(
                    group[idx - 1],
                    group[idx],
                    max_radius_km=eff_radius,
                    max_transit_minutes=eff_minutes,
                )
                hops.append(hop)
                total_dist_km = round(total_dist_km + hop.road_distance_km, 2)
                total_minutes += hop.duration_minutes
                if not hop.within_guard:
                    group_violations.append(
                        f"Day {day_number} ({bucket}) hop '{group[idx - 1].place_name}' -> "
                        f"'{group[idx].place_name}' exceeded Distance Guard "
                        f"(haversine={hop.haversine_km:.2f} km, duration={hop.duration_minutes} min)."
                    )

            passed_guard = len(group_violations) == 0
            violations.extend(group_violations)
            clusters.append(
                HalfDayCluster(
                    day_number=day_number,
                    bucket=bucket,
                    centroid_lat=round(centroid_lat, 6),
                    centroid_lng=round(centroid_lng, 6),
                    max_radius_from_centroid_km=max_radius,
                    stops=list(group),
                    rejected_outliers=[],
                    hops=hops,
                    total_distance_km=total_dist_km,
                    total_transit_minutes=total_minutes,
                    passed_guard=passed_guard,
                )
            )

        return DistanceGuardReport(
            passed=len(violations) == 0,
            max_radius_km=self.max_radius_km,
            max_transit_minutes=self.max_transit_minutes,
            clusters=clusters,
            ordered_stops=list(stops),
            rejected_stops=[],
            violations=violations,
        )


def build_geo_cluster_tool(service: Optional[GeoClusteringService] = None) -> FunctionTool:
    """Create a Phase-2 FunctionTool checking Distance Guard compliance between two coordinates."""
    cluster_service = service or GeoClusteringService()

    @tool(
        name="evaluate_distance_guard",
        description=(
            "Check whether a candidate venue lies within the Tier-3 Distance Guard "
            "(dining/cafe/shopping <= 2.5 km & <= 20 min; sightseeing ATTRACTION/ENTERTAINMENT "
            "<= 30 min road time & <= 12 km soft cap when category-aware) from an anchor coordinate, "
            "returning road distance, estimated/OSRM/mode-specific duration, transport mode, and VND fare. "
            "Pass `travel_mode` ('two_wheeler' or 'walking') when you need mode-specific live directions."
        ),
    )
    async def evaluate_distance_guard(
        anchor_lat: float,
        anchor_lng: float,
        target_lat: float,
        target_lng: float,
        target_category: Optional[str] = None,
        max_radius_km: Optional[float] = None,
        max_transit_minutes: Optional[int] = None,
        travel_mode: Optional[Literal["driving", "two_wheeler", "walking"]] = None,
    ) -> Dict[str, Any]:
        parsed_cat: Optional[StopCategory] = None
        if isinstance(target_category, str) and target_category.strip():
            upper = target_category.strip().upper()
            if upper in StopCategory._value2member_map_:
                parsed_cat = StopCategory(upper)
        default_radius, default_minutes = resolve_category_guard_limits(
            parsed_cat,
            base_max_radius_km=cluster_service.max_radius_km,
            base_max_transit_minutes=cluster_service.max_transit_minutes,
            category_aware=cluster_service.category_aware,
            attraction_max_radius_km=cluster_service.attraction_max_radius_km,
            attraction_max_transit_minutes=cluster_service.attraction_max_transit_minutes,
        )
        radius_limit = max_radius_km if max_radius_km is not None else default_radius
        duration_limit = (
            max_transit_minutes if max_transit_minutes is not None else default_minutes
        )
        straight_km = round(haversine_km(anchor_lat, anchor_lng, target_lat, target_lng), 3)

        source = "haversine"
        road_km: float
        duration_min: int
        transport_mode: str
        transit_cost: Decimal

        resolved_live = False
        normalized_travel_mode = (
            travel_mode.strip().lower()
            if isinstance(travel_mode, str) and travel_mode.strip()
            else None
        )
        if (
            normalized_travel_mode in ("two_wheeler", "walking")
            and cluster_service.geo_service is not None
            and hasattr(cluster_service.geo_service, "compute_route")
        ):
            try:
                route_resp = await asyncio.wait_for(
                    cluster_service.geo_service.compute_route(
                        f"{anchor_lat},{anchor_lng}",
                        f"{target_lat},{target_lng}",
                        mode=normalized_travel_mode,
                        near_lat=(anchor_lat + target_lat) / 2.0,
                        near_lng=(anchor_lng + target_lng) / 2.0,
                    ),
                    timeout=4.0,
                )
                if (
                    getattr(route_resp, "distance_km", None) is not None
                    and getattr(route_resp, "duration_minutes", None) is not None
                ):
                    road_km = max(0.0, round(float(route_resp.distance_km), 2))
                    duration_min = max(1, round(float(route_resp.duration_minutes)))
                    transit_est = getattr(route_resp, "transit_estimate", None)
                    if transit_est is not None:
                        transport_mode = transit_est.transport_mode.value
                        transit_cost = transit_est.transit_cost
                    elif normalized_travel_mode == "walking":
                        transport_mode = TransportMode.WALKING.value
                        transit_cost = Decimal("0")
                    else:
                        transport_mode = TransportMode.MOTORBIKE.value
                        transit_cost = Decimal(
                            str(max(15000, int(round(road_km * 12000, -3))))
                        )
                    source = "gmaps_directions"
                    resolved_live = True
            except Exception as exc:
                logger.warning(
                    "evaluate_distance_guard mode-specific compute_route(%s) failed (%s); falling back to OSRM/Haversine.",
                    normalized_travel_mode,
                    exc,
                )

        if not resolved_live and cluster_service.geo_service is not None:
            coords = [f"{anchor_lat},{anchor_lng}", f"{target_lat},{target_lng}"]
            req = RouteMatrixRequest(
                origins=[coords[0]],
                destinations=[coords[1]],
                mode="driving",
                near_lat=(anchor_lat + target_lat) / 2.0,
                near_lng=(anchor_lng + target_lng) / 2.0,
            )
            try:
                resp = await asyncio.wait_for(
                    cluster_service.geo_service.compute_route_matrix(req),
                    timeout=cluster_service.osrm_timeout_seconds,
                )
                cell = next(
                    (
                        c
                        for c in resp.cells
                        if c.origin_index == 0
                        and c.destination_index == 0
                        and c.distance_km is not None
                        and c.duration_minutes is not None
                    ),
                    None,
                )
                if cell is not None:
                    road_km = max(0.0, round(float(cell.distance_km), 2))
                    mode_enum, duration_min, transit_cost = _derive_osrm_transit_fields(
                        road_km, float(cell.duration_minutes)
                    )
                    transport_mode = mode_enum.value
                    raw_prov = str(getattr(resp, "provider", "osrm") or "osrm").strip().lower()
                    source = "google_routes" if raw_prov == "google_routes" else "osrm"
                    resolved_live = True
            except Exception as exc:
                logger.warning("evaluate_distance_guard OSRM lookup failed (%s); using Haversine.", exc)

        if not resolved_live:
            est = estimate_transit_between_coords(anchor_lat, anchor_lng, target_lat, target_lng)
            road_km = est.transit_distance_km
            if normalized_travel_mode == "walking":
                duration_min = max(2, round(road_km * 12))
                transport_mode = TransportMode.WALKING.value
                transit_cost = Decimal("0")
            elif normalized_travel_mode == "two_wheeler":
                duration_min = max(4, round((road_km / 28.0) * 60) + 2)
                transport_mode = TransportMode.MOTORBIKE.value
                transit_cost = Decimal(str(max(15000, int(round(road_km * 12000, -3)))))
            else:
                duration_min = est.transit_duration_minutes
                transport_mode = est.transport_mode.value
                transit_cost = est.transit_cost

        within_guard = straight_km <= radius_limit and duration_min <= duration_limit
        return {
            "haversine_km": straight_km,
            "road_distance_km": road_km,
            "duration_minutes": duration_min,
            "transport_mode": transport_mode,
            "transit_cost": str(transit_cost),
            "source": source,
            "within_guard": within_guard,
            "max_radius_km": radius_limit,
            "max_transit_minutes": duration_limit,
        }

    return evaluate_distance_guard
