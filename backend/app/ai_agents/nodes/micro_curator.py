"""Phase 2 Micro Curation node with grounded POI selection, backups, and budget balancing (TASK-308)."""

from __future__ import annotations

import asyncio
from decimal import Decimal
import json
import logging
import math
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import httpx
import pybreaker
from pydantic import ValidationError

from app.ai_agents.grounding.geo_clustering import (
    DEFAULT_BACKUP_MAX_RADIUS_KM,
    DEFAULT_MAX_RADIUS_KM,
    DistanceGuardReport,
    GeoClusteringService,
)
from app.ai_agents.grounding.map_verifier import MapVerifierService, haversine_km
from app.ai_agents.model_abstraction import LLMModelAbstraction
from app.ai_agents.schemas import MicroCurationOutput, _round_thousand
from app.ai_agents.state import AgentMessageDTO, AgentState, PlaceStopDTO
from app.ai_agents.tools import BaseTool
from app.models.enums import (
    BudgetTier,
    EventScope,
    StopCategory,
    TransportMode,
)
from app.schemas.consensus import (
    DEFAULT_INITIAL_BACKUP_OPTIONS,
    BackupOption,
    CandidateOption,
)
from app.schemas.place import POIItem
from app.services.external_travel_service import (
    ExternalTravelService,
    estimate_lodging_nightly_vnd,
    estimate_tour_ticket_vnd,
)
from app.services.places_service import (
    GooglePlacesService,
    PlacesUpstreamError,
    estimate_transit_between_coords,
)

logger = logging.getLogger(__name__)

DEFAULT_MICRO_CURATOR_PROMPT = (
    "You are TripMate AI's Phase 2 Micro Curator. "
    "Build a concrete, grounded multi-day itinerary strictly using the verified POI pool "
    "provided in the prompt.\n"
    "Rules:\n"
    "1. Select real POIs matching each day's theme, budget tier, price_level, and group "
    "dietary preferences. Never invent fake place IDs or coordinates.\n"
    "2. Keep stops within the same half-day clustered within <= 2.5 km.\n"
    "3. Respect the budget_breakdown and reserve contingency_buffer; include realistic "
    "estimated_cost and cost_per_person in VND.\n"
    "4. Provide unique (day_number, order_index) slots with valid start_time < end_time.\n"
    "5. Include 2-4 recommended_dishes for RESTAURANT/CAFE stops when dietary preferences apply.\n"
    "6. Return ONLY valid JSON matching the requested schema."
)

BUDGET_TIER_PRICE_LEVELS: Dict[BudgetTier, Tuple[int, ...]] = {
    BudgetTier.BUDGET: (0, 1, 2),
    BudgetTier.MODERATE: (0, 1, 2, 3),
    BudgetTier.LUXURY: (0, 2, 3, 4),
}

PRICE_LEVEL_PER_PERSON_VND: Dict[int, Decimal] = {
    0: Decimal("0"),
    1: Decimal("55000"),
    2: Decimal("170000"),
    3: Decimal("430000"),
    4: Decimal("800000"),
}

_DINING_CATEGORIES = {StopCategory.RESTAURANT, StopCategory.CAFE}
_CATEGORY_ALIASES: Dict[str, StopCategory] = {
    "restaurant": StopCategory.RESTAURANT,
    "food": StopCategory.RESTAURANT,
    "dining": StopCategory.RESTAURANT,
    "cafe": StopCategory.CAFE,
    "coffee_shop": StopCategory.CAFE,
    "bakery": StopCategory.CAFE,
    "hotel": StopCategory.HOTEL,
    "lodging": StopCategory.HOTEL,
    "accommodation": StopCategory.HOTEL,
    "attraction": StopCategory.ATTRACTION,
    "tourist_attraction": StopCategory.ATTRACTION,
    "sightseeing": StopCategory.ATTRACTION,
    "entertainment": StopCategory.ENTERTAINMENT,
    "shopping": StopCategory.SHOPPING,
    "transport": StopCategory.TRANSPORT,
}


class MicroCurationValidationError(RuntimeError):
    """Raised when Phase 2 Micro Curation fails validation or loses all verified stops."""

    def __init__(self, message: str, errors: Optional[List[str]] = None):
        super().__init__(message)
        self.errors = errors or []


def _normalize_stop_category(raw_category: Optional[str]) -> StopCategory:
    if not raw_category:
        return StopCategory.OTHER
    upper = raw_category.strip().upper()
    if upper in StopCategory._value2member_map_:
        return StopCategory(upper)
    return _CATEGORY_ALIASES.get(raw_category.strip().lower(), StopCategory.OTHER)


def _are_categories_compatible(target: StopCategory, candidate: StopCategory) -> bool:
    if target == candidate:
        return True
    if target in _DINING_CATEGORIES and candidate in _DINING_CATEGORIES:
        return True
    return False


def filter_pois_by_price_level(
    pois: Sequence[POIItem],
    budget_tier: BudgetTier,
    allowed_price_levels: Optional[Sequence[int]] = None,
) -> List[POIItem]:
    """Filter candidate POIs by price_level aligned to BudgetTier, keeping None values.

    Returns an empty list when zero venues match (never silently returns unfiltered POIs).
    """
    if not pois:
        return []
    allowed = set(
        allowed_price_levels
        if allowed_price_levels is not None
        else BUDGET_TIER_PRICE_LEVELS[budget_tier]
    )
    return [poi for poi in pois if poi.price_level is None or poi.price_level in allowed]


def estimate_poi_cost(
    poi: POIItem,
    group_size: int,
    category: StopCategory,
) -> Tuple[Decimal, Decimal]:
    """Estimate `(group_total_vnd, per_person_vnd)` preferring live provider prices over price_level."""
    size = max(1, int(group_size))

    # Prefer real scraped/live price from provider metadata when present.
    raw_live = (poi.metadata or {}).get("parsed_price_vnd")
    if raw_live is not None and str(raw_live).strip():
        try:
            live_vnd = Decimal(str(raw_live).strip())
            if live_vnd > Decimal("0"):
                if category == StopCategory.HOTEL:
                    rooms = max(1, math.ceil(size / 2))
                    group_total = _round_thousand(live_vnd * Decimal(rooms))
                    per_person = _round_thousand(group_total / Decimal(size))
                    return group_total, per_person
                per_person = _round_thousand(live_vnd)
                return _round_thousand(per_person * Decimal(size)), per_person
        except Exception:
            pass

    if poi.price_level is None:
        return Decimal("0"), Decimal("0")
    level = poi.price_level

    if category == StopCategory.HOTEL:
        rooms = max(1, math.ceil(size / 2))
        nightly = estimate_lodging_nightly_vnd(level)
        group_total = _round_thousand(nightly * Decimal(rooms))
        per_person = _round_thousand(group_total / Decimal(size))
        return group_total, per_person

    if category == StopCategory.ATTRACTION:
        if level == 0:
            return Decimal("0"), Decimal("0")
        per_person = _round_thousand(estimate_tour_ticket_vnd(level))
        group_total = _round_thousand(per_person * Decimal(size))
        return group_total, per_person

    per_person = _round_thousand(PRICE_LEVEL_PER_PERSON_VND.get(level, Decimal("170000")))
    group_total = _round_thousand(per_person * Decimal(size))
    return group_total, per_person


def estimate_airport_transfer_cost(state: AgentState) -> Decimal:
    """Estimate 2-way airport/station transfer cost (VND) based on scope, transit mode, and group size."""
    if state.scope == EventScope.DAY_HANGOUT or state.transit_info is None:
        return Decimal("0")

    mode = state.transit_info.transit_mode
    size = max(1, int(state.group_size))

    if mode == "FLIGHT":
        if size <= 3:
            return Decimal("600000")
        if size <= 7:
            return Decimal("800000")
        return Decimal("1000000")

    if mode in ("TRAIN", "INTERCITY_BUS"):
        vehicles = max(1, math.ceil(size / 4))
        return Decimal("300000") * Decimal(vehicles)

    return Decimal("0")


def estimate_local_hop_cost(
    distance_km: float,
    group_size: int,
    prefer_motorbike: bool = False,
) -> Tuple[TransportMode, int, Decimal]:
    """Estimate `(transport_mode, duration_minutes, total_group_cost_vnd)` for a local hop."""
    dist = max(0.0, float(distance_km))
    if dist <= 0.8:
        duration = max(1, round((dist / 4.5) * 60))
        return TransportMode.WALKING, duration, Decimal("0")

    road_km = dist * 1.25
    size = max(1, int(group_size))

    if size >= 4:
        vehicles = max(1, math.ceil(size / 6))
        duration = max(3, round((road_km / 28.0) * 60))
        fare_per_vehicle = max(
            Decimal("30000"),
            _round_thousand(Decimal("30000") + Decimal(str(road_km)) * Decimal("15000")),
        )
        return TransportMode.TAXI_GRAB, duration, fare_per_vehicle * Decimal(vehicles)

    if prefer_motorbike and dist <= 5.0:
        bikes = max(1, math.ceil(size / 2))
        duration = max(3, round((road_km / 25.0) * 60))
        fare_per_bike = max(
            Decimal("15000"),
            _round_thousand(Decimal(str(road_km)) * Decimal("12000")),
        )
        return TransportMode.MOTORBIKE, duration, fare_per_bike * Decimal(bikes)

    # Delegate baseline to shared Haversine estimator for small groups without motorbike preference.
    est = estimate_transit_between_coords(0.0, 0.0, 0.0, dist / 111.32)
    return est.transport_mode, est.transit_duration_minutes, est.transit_cost


def pre_fetch_backup_options(
    stop: PlaceStopDTO,
    candidate_pois: Sequence[POIItem],
    group_size: int,
    *,
    max_backups: int = DEFAULT_INITIAL_BACKUP_OPTIONS,
    preferred_radius_km: float = DEFAULT_BACKUP_MAX_RADIUS_KM,
    fallback_radius_km: float = DEFAULT_MAX_RADIUS_KM,
    exclude_place_ids: Optional[Set[str]] = None,
) -> List[BackupOption]:
    """Select up to `max_backups` price-parity BackupOption items for 1-Click Swap.

    Prefers exact category and price_level match within `preferred_radius_km` (<= 1.0 km),
    expanding to `fallback_radius_km` (<= 2.5 km) and compatible dining categories when needed.
    """
    if max_backups <= 0 or not candidate_pois:
        return []

    excluded = set(exclude_place_ids or ())
    excluded.add(stop.place_ref_id)

    ranked_exact: List[Tuple[int, int, float, float, POIItem, StopCategory, float]] = []
    ranked_compat: List[Tuple[int, int, float, float, POIItem, StopCategory, float]] = []

    for poi in candidate_pois:
        if poi.place_id in excluded or poi.lat is None or poi.lng is None:
            continue
        poi_cat = _normalize_stop_category(poi.category)
        if not _are_categories_compatible(stop.category, poi_cat):
            continue

        dist = haversine_km(stop.lat, stop.lng, poi.lat, poi.lng)
        if dist > fallback_radius_km:
            continue

        poi_price = poi.price_level if poi.price_level is not None else stop.price_level
        price_diff = abs(poi_price - stop.price_level)
        if price_diff > 1:
            continue

        dist_band = 0 if dist <= preferred_radius_km else 1
        sort_key = (dist_band, price_diff, round(dist, 4), -(poi.rating or 0.0))
        entry = (*sort_key, poi, poi_cat, round(dist, 2))
        if poi_cat == stop.category:
            ranked_exact.append(entry)
        else:
            ranked_compat.append(entry)

    ranked_exact.sort(key=lambda item: item[:4])
    ranked_compat.sort(key=lambda item: item[:4])

    chosen: List[Tuple[POIItem, StopCategory, float]] = []
    seen_ids: Set[str] = set()
    for bucket in (ranked_exact, ranked_compat):
        for _band, _pdiff, _dist_raw, _neg_rating, poi, poi_cat, dist_km in bucket:
            if poi.place_id in seen_ids:
                continue
            seen_ids.add(poi.place_id)
            chosen.append((poi, poi_cat, dist_km))
            if len(chosen) >= max_backups:
                break
        if len(chosen) >= max_backups:
            break

    backups: List[BackupOption] = []
    for idx, (poi, poi_cat, dist_km) in enumerate(chosen, start=2):
        group_cost, _per_person = estimate_poi_cost(poi, group_size, poi_cat)
        backups.append(
            BackupOption(
                option_index=idx,
                place_name=poi.name,
                place_ref_id=poi.place_id,
                category=poi_cat,
                estimated_cost=float(group_cost),
                distance_km=dist_km,
            )
        )
    return backups


def _compute_total_running_cost(
    stops: Sequence[PlaceStopDTO],
    state: AgentState,
    airport_transfer_cost: Decimal,
) -> Decimal:
    unbooked_intercity = (
        state.transit_info.total_transit_cost
        if (state.transit_info and not state.transit_info.is_prebooked)
        else Decimal("0")
    )
    stops_total = sum(
        (stop.estimated_cost + stop.transit_cost for stop in stops),
        Decimal("0"),
    )
    return unbooked_intercity + airport_transfer_cost + stops_total


def _seed_candidate_options(stop: PlaceStopDTO) -> List[CandidateOption]:
    """Seed Tier-4 voting candidates with primary stop + backup options when absent."""
    if stop.candidate_options:
        return list(stop.candidate_options)

    candidates: List[CandidateOption] = [
        CandidateOption(
            candidate_id=f"cand_{stop.place_ref_id}",
            place_name=stop.place_name,
            place_ref_id=stop.place_ref_id,
            category=stop.category,
            address=stop.address,
            lat=stop.lat,
            lng=stop.lng,
            estimated_cost=float(stop.estimated_cost),
            distance_km=0.0,
        )
    ]
    for backup in stop.backup_options:
        candidates.append(
            CandidateOption(
                candidate_id=f"cand_{backup.place_ref_id}",
                place_name=backup.place_name,
                place_ref_id=backup.place_ref_id,
                category=backup.category,
                estimated_cost=float(backup.estimated_cost),
                distance_km=float(backup.distance_km),
            )
        )
    return candidates


def _find_cheaper_replacement(
    stop: PlaceStopDTO,
    candidate_pois: Sequence[POIItem],
    used_place_ids: Set[str],
    group_size: int,
) -> Optional[Tuple[str, str, StopCategory, float, float, str, int, Decimal, Decimal]]:
    """Find the cheapest verified replacement strictly cheaper than `stop.estimated_cost`."""
    poi_by_id = {p.place_id: p for p in candidate_pois}
    options: List[
        Tuple[Decimal, str, str, StopCategory, float, float, str, int, Decimal]
    ] = []
    seen_backup_ids: Set[str] = set()

    for backup in stop.backup_options:
        if backup.place_ref_id in used_place_ids:
            continue
        seen_backup_ids.add(backup.place_ref_id)
        b_cost = _round_thousand(Decimal(str(backup.estimated_cost)))
        if b_cost >= stop.estimated_cost:
            continue
        poi = poi_by_id.get(backup.place_ref_id)
        lat = poi.lat if (poi and poi.lat is not None) else stop.lat
        lng = poi.lng if (poi and poi.lng is not None) else stop.lng
        address = (poi.address if (poi and poi.address) else stop.address)[:500]
        price_level = (
            poi.price_level
            if (poi and poi.price_level is not None)
            else max(0, stop.price_level - 1)
        )
        per_person = _round_thousand(b_cost / Decimal(max(1, group_size)))
        options.append(
            (b_cost, backup.place_ref_id, backup.place_name, backup.category, lat, lng, address, price_level, per_person)
        )

    for poi in candidate_pois:
        if (
            poi.place_id in used_place_ids
            or poi.place_id in seen_backup_ids
            or poi.lat is None
            or poi.lng is None
        ):
            continue
        poi_cat = _normalize_stop_category(poi.category)
        same_cat = _are_categories_compatible(stop.category, poi_cat)
        is_free_attraction = poi_cat == StopCategory.ATTRACTION and (poi.price_level or 0) == 0
        if not same_cat and not (is_free_attraction and stop.category == StopCategory.ATTRACTION):
            continue
        if haversine_km(stop.lat, stop.lng, poi.lat, poi.lng) > DEFAULT_MAX_RADIUS_KM:
            continue
        group_cost, per_person = estimate_poi_cost(poi, group_size, poi_cat)
        if group_cost >= stop.estimated_cost:
            continue
        options.append(
            (
                group_cost,
                poi.place_id,
                poi.name,
                poi_cat,
                poi.lat,
                poi.lng,
                (poi.address or stop.address)[:500],
                poi.price_level if poi.price_level is not None else 0,
                per_person,
            )
        )

    if not options:
        return None

    options.sort(key=lambda item: item[0])
    cost, pid, name, cat, lat, lng, addr, plevel, pp = options[0]
    return pid, name, cat, lat, lng, addr, plevel, cost, pp


def balance_itinerary_budget(
    stops: Sequence[PlaceStopDTO],
    state: AgentState,
    airport_transfer_cost: Decimal,
    candidate_pois: Sequence[POIItem],
) -> Tuple[List[PlaceStopDTO], Decimal, List[str], Optional[str]]:
    """Monitor running_cost and execute cheaper swaps when exceeding safe budget ceiling."""
    balanced = list(stops)
    tradeoff_notes: List[str] = []
    over_budget_warning: Optional[str] = None

    running_cost = _compute_total_running_cost(balanced, state, airport_transfer_cost)
    if state.budget_breakdown is None or state.budget_breakdown.total_budget <= Decimal("0"):
        return balanced, running_cost, tradeoff_notes, over_budget_warning

    total_budget = state.budget_breakdown.total_budget
    safe_ceiling = max(Decimal("0"), total_budget - state.budget_breakdown.contingency_buffer)
    hard_warning_ceiling = total_budget * Decimal("1.05")

    while running_cost > safe_ceiling and balanced:
        used_ids = {s.place_ref_id for s in balanced}
        # Consider highest-cost non-free stops first for maximum budget relief.
        ranked_indices = sorted(
            (idx for idx, s in enumerate(balanced) if s.estimated_cost > Decimal("0")),
            key=lambda idx: balanced[idx].estimated_cost,
            reverse=True,
        )
        swapped = False
        for idx in ranked_indices:
            target = balanced[idx]
            replacement = _find_cheaper_replacement(
                target, candidate_pois, used_ids, state.group_size
            )
            if replacement is None:
                continue
            (
                new_id,
                new_name,
                new_cat,
                new_lat,
                new_lng,
                new_addr,
                new_plevel,
                new_cost,
                new_pp,
            ) = replacement
            old_name = target.place_name
            old_cost = target.estimated_cost

            next_used = (used_ids - {target.place_ref_id}) | {new_id}
            updated = target.model_copy(
                update={
                    "place_ref_id": new_id[:255],
                    "place_name": new_name[:255],
                    "category": new_cat,
                    "lat": new_lat,
                    "lng": new_lng,
                    "address": new_addr,
                    "price_level": new_plevel,
                    "estimated_cost": new_cost,
                    "cost_per_person": new_pp,
                    "candidate_options": [],
                }
            )
            refreshed_backups = pre_fetch_backup_options(
                updated,
                candidate_pois,
                state.group_size,
                exclude_place_ids=next_used,
            )
            updated = updated.model_copy(update={"backup_options": refreshed_backups})
            updated = updated.model_copy(
                update={"candidate_options": _seed_candidate_options(updated)}
            )
            balanced[idx] = updated
            saved = old_cost - new_cost
            tradeoff_notes.append(
                f"Swapped '{old_name}' ({int(old_cost):,} VND) -> "
                f"'{new_name}' ({int(new_cost):,} VND) to save {int(saved):,} VND."
            )
            running_cost = _compute_total_running_cost(balanced, state, airport_transfer_cost)
            swapped = True
            break

        if not swapped:
            break

    if running_cost > hard_warning_ceiling:
        overrun = running_cost - total_budget
        over_budget_warning = (
            f"Estimated total ({int(running_cost):,} VND) exceeds budget "
            f"({int(total_budget):,} VND) by {int(overrun):,} VND (>5%). "
            "Use 1-Click Swap to pick lower-tier alternatives."
        )

    return balanced, running_cost, tradeoff_notes, over_budget_warning


class MicroCuratorNode:
    """Phase 2 Micro Curation handler compatible with TwoPhaseStateMachine `micro_handler`."""

    def __init__(
        self,
        model: LLMModelAbstraction,
        places_service: Optional[GooglePlacesService] = None,
        travel_service: Optional[ExternalTravelService] = None,
        map_verifier: Optional[MapVerifierService] = None,
        geo_clustering: Optional[GeoClusteringService] = None,
        max_retries: int = 2,
        max_backups_per_stop: int = DEFAULT_INITIAL_BACKUP_OPTIONS,
        system_prompt: str = DEFAULT_MICRO_CURATOR_PROMPT,
    ):
        self.model = model
        self.places_service = places_service or GooglePlacesService()
        self.travel_service = travel_service or ExternalTravelService(
            places_service=self.places_service
        )
        self.map_verifier = map_verifier or MapVerifierService(places_service=self.places_service)
        self.geo_clustering = geo_clustering or GeoClusteringService()
        self.max_retries = max(0, max_retries)
        self.max_backups_per_stop = max(0, max_backups_per_stop)
        self.system_prompt = system_prompt

        self.last_usage_records: List[Dict[str, Any]] = []
        self.last_distance_report: Optional[DistanceGuardReport] = None
        self.last_airport_transfer_cost: Decimal = Decimal("0")
        self.last_tradeoff_notes: List[str] = []
        self.last_over_budget_warning: Optional[str] = None
        self.last_provider_errors: List[str] = []

    async def _fetch_grounded_poi_pool(self, state: AgentState) -> List[POIItem]:
        """Query Google Places and tour providers with per-call fault isolation and error tracking."""
        if not state.destination:
            raise MicroCurationValidationError(
                "Cannot fetch grounded POIs without a user-specified destination.",
                errors=["destination is missing"],
            )
        categories = ["restaurant", "cafe", "attraction"]
        if state.scope == EventScope.VACATION:
            categories.append("hotel")

        pool: Dict[str, POIItem] = {}
        self.last_provider_errors = []

        async def _safe_search(category: str) -> List[POIItem]:
            try:
                resp = await self.places_service.search_places(
                    keyword=state.destination or "",
                    category=category,
                )
                return list(resp.results)
            except (
                pybreaker.CircuitBreakerError,
                httpx.HTTPError,
                asyncio.TimeoutError,
                PlacesUpstreamError,
                Exception,
            ) as exc:
                err_msg = f"places_search({category}): {exc}"
                self.last_provider_errors.append(err_msg)
                logger.warning(
                    "Places search failed for destination=%s category=%s: %s",
                    state.destination,
                    category,
                    exc,
                )
                return []

        async def _safe_tours() -> List[POIItem]:
            try:
                resp = await self.travel_service.search_tours_and_activities(
                    destination=state.destination,
                )
                return [item.place for item in resp.results]
            except (
                pybreaker.CircuitBreakerError,
                httpx.HTTPError,
                asyncio.TimeoutError,
                PlacesUpstreamError,
                Exception,
            ) as exc:
                err_msg = f"tours_search: {exc}"
                self.last_provider_errors.append(err_msg)
                logger.warning(
                    "Tours search failed for destination=%s: %s",
                    state.destination,
                    exc,
                )
                return []

        results = await asyncio.gather(
            *(_safe_search(cat) for cat in categories),
            _safe_tours(),
        )
        for batch in results:
            for poi in batch:
                if poi.place_id and poi.place_id not in pool:
                    pool[poi.place_id] = poi
        if not pool and self.last_provider_errors:
            raise MicroCurationValidationError(
                f"All venue/tour provider lookups failed: {'; '.join(self.last_provider_errors)}",
                errors=list(self.last_provider_errors),
            )
        return list(pool.values())

    def _apply_group_hop_metrics(
        self,
        ordered_stops: Sequence[PlaceStopDTO],
        group_size: int,
        prefer_motorbike: bool,
    ) -> List[PlaceStopDTO]:
        """Recompute group-aware local hop mode, duration, distance, and cost per day."""
        result: List[PlaceStopDTO] = []
        prev_by_day: Dict[int, PlaceStopDTO] = {}

        for stop in ordered_stops:
            prev = prev_by_day.get(stop.day_number)
            if prev is None:
                result.append(
                    stop.model_copy(
                        update={
                            "transit_distance_km": 0.0,
                            "transit_duration_minutes": 0,
                            "transit_cost": Decimal("0"),
                        }
                    )
                )
            else:
                straight_km = haversine_km(prev.lat, prev.lng, stop.lat, stop.lng)
                mode, duration, cost = estimate_local_hop_cost(
                    distance_km=straight_km,
                    group_size=group_size,
                    prefer_motorbike=prefer_motorbike,
                )
                result.append(
                    stop.model_copy(
                        update={
                            "transport_mode": mode,
                            "transit_duration_minutes": duration,
                            "transit_distance_km": round(straight_km * 1.25, 2),
                            "transit_cost": cost,
                        }
                    )
                )
            prev_by_day[stop.day_number] = result[-1]
        return result

    async def __call__(
        self,
        state: AgentState,
        user_input: str = "",
        tools: Optional[List[BaseTool]] = None,
    ) -> AgentState:
        """Curate grounded stops, backups, hop costs, and balanced budget after Macro Lock."""
        del tools  # Phase 2 curation orchestrates services directly with explicit guards.
        if not state.macro_locked:
            raise ValueError(
                "Phase 2 MicroCuratorNode requires macro_locked=True before running."
            )

        self.last_usage_records = []
        self.last_distance_report = None
        self.last_tradeoff_notes = []
        self.last_over_budget_warning = None

        raw_pool = await self._fetch_grounded_poi_pool(state)
        filtered_pool = filter_pois_by_price_level(raw_pool, state.budget_tier)
        airport_transfer_cost = estimate_airport_transfer_cost(state)
        self.last_airport_transfer_cost = airport_transfer_cost

        compact_pois = [poi.to_llm_compact_dict() for poi in filtered_pool[:30]]
        context_payload = {
            "destination": state.destination,
            "scope": state.scope.value,
            "group_size": state.group_size,
            "budget_tier": state.budget_tier.value,
            "start_date": state.start_date.isoformat() if state.start_date else None,
            "end_date": state.end_date.isoformat() if state.end_date else None,
            "airport_transfer_cost_vnd": str(airport_transfer_cost),
            "budget_breakdown": (
                state.budget_breakdown.model_dump(mode="json")
                if state.budget_breakdown is not None
                else None
            ),
            "daily_themes": [theme.model_dump(mode="json") for theme in state.daily_themes],
            "dietary_preferences": state.dietary_preferences,
            "user_desires": state.user_desires,
            "grounded_pois": compact_pois,
        }

        base_prompt = (
            f"User request: {user_input or 'Curate detailed stops from the grounded POI pool.'}\n\n"
            f"Curation context:\n{json.dumps(context_payload, ensure_ascii=False)}"
        )

        prompt = base_prompt
        validation_errors: List[str] = []
        draft: Optional[MicroCurationOutput] = None

        for attempt in range(self.max_retries + 1):
            try:
                draft, llm_response = await self.model.generate_structured(
                    prompt=prompt,
                    response_model=MicroCurationOutput,
                    system_instruction=self.system_prompt,
                )
                if llm_response.usage_metadata:
                    self.last_usage_records.append(llm_response.usage_metadata)
                break
            except (ValidationError, json.JSONDecodeError, ValueError) as exc:
                validation_errors.append(f"Attempt {attempt + 1}: {exc}")
                prompt = (
                    f"{base_prompt}\n\n"
                    "Your previous JSON output failed strict schema validation:\n"
                    f"{exc}\n\n"
                    "Fix every validation error and return ONLY valid JSON."
                )

        if draft is None:
            raise MicroCurationValidationError(
                f"MicroCurationOutput validation failed after {self.max_retries + 1} attempts: "
                f"{'; '.join(validation_errors)}",
                errors=validation_errors,
            )

        # Tier-2 Live Map Verification: discard unverified / hallucinated / closed POIs.
        verifications = await self.map_verifier.verify_stops_batch(
            draft.stops,
            destination=state.destination,
        )
        verified_stops: List[PlaceStopDTO] = []
        for stop, result in zip(draft.stops, verifications):
            if result.is_verified:
                verified_stops.append(result.apply_to_stop(stop))
            else:
                logger.info(
                    "Tier-2 rejected stop '%s' (%s): %s",
                    stop.place_name,
                    result.status.value,
                    "; ".join(result.rejection_reasons),
                )

        if not verified_stops:
            raise MicroCurationValidationError(
                "Zero stops passed Tier-2 live map verification.",
                errors=["All curated stops failed MapVerifierService verification."],
            )

        # Tier-3 Haversine Geo-Clustering & Distance Guard + group-aware hop costing.
        distance_report = await self.geo_clustering.enforce_distance_guard_async(verified_stops)
        self.last_distance_report = distance_report

        prefer_motorbike = bool(state.user_desires.get("prefer_motorbike", False))
        clustered_stops = self._apply_group_hop_metrics(
            distance_report.ordered_stops,
            group_size=state.group_size,
            prefer_motorbike=prefer_motorbike,
        )

        # Pre-fetch price-parity backup options and seed Tier-4 voting candidates.
        primary_ids = {stop.place_ref_id for stop in clustered_stops}
        enriched_stops: List[PlaceStopDTO] = []
        for stop in clustered_stops:
            backups = pre_fetch_backup_options(
                stop,
                raw_pool,
                state.group_size,
                max_backups=self.max_backups_per_stop,
                exclude_place_ids=primary_ids,
            )
            updated = stop.model_copy(update={"backup_options": backups})
            updated = updated.model_copy(
                update={"candidate_options": _seed_candidate_options(updated)}
            )
            enriched_stops.append(updated)

        # Dynamic budget balancing & trade-off compensation.
        balanced_stops, running_cost, tradeoff_notes, over_budget_warning = (
            balance_itinerary_budget(
                stops=enriched_stops,
                state=state,
                airport_transfer_cost=airport_transfer_cost,
                candidate_pois=raw_pool,
            )
        )
        self.last_tradeoff_notes = tradeoff_notes
        self.last_over_budget_warning = over_budget_warning

        state.plan_stops = balanced_stops
        state.running_cost = running_cost

        summary_parts = [draft.summary]
        if tradeoff_notes:
            summary_parts.append("Budget adjustments: " + " ".join(tradeoff_notes))
        if over_budget_warning:
            summary_parts.append(f"Warning: {over_budget_warning}")
        state.messages.append(
            AgentMessageDTO(role="assistant", content="\n".join(summary_parts))
        )
        return state
