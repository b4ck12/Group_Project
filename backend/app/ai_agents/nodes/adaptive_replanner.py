"""Dynamic on-the-go single-stop adaptation node for urgent trip changes (TASK-310)."""

from __future__ import annotations

import asyncio
from decimal import Decimal
import json
import logging
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import httpx
import pybreaker
from pydantic import BaseModel, Field, ValidationError

from app.ai_agents.grounding.geo_clustering import DEFAULT_MAX_RADIUS_KM
from app.ai_agents.grounding.map_verifier import MapVerifierService, haversine_km
from app.ai_agents.model_abstraction import LLMModelAbstraction
from app.ai_agents.schemas import SingleStopAdaptationOutput
from app.ai_agents.state import AgentMessageDTO, AgentState, PlaceStopDTO
from app.ai_agents.tools import BaseTool
from app.models.enums import StopCategory, StopStatus
from app.schemas.place import POIItem
from app.schemas.weather import WeatherResponse
from app.services.places_service import (
    GooglePlacesService,
    PlacesUpstreamError,
    estimate_transit_between_coords,
)
from app.services.weather_service import WeatherService

logger = logging.getLogger(__name__)

DEFAULT_ADAPTIVE_REPLANNER_PROMPT = (
    "You are TripMate AI's On-The-Go Adaptive Replanner. "
    "Handle urgent in-trip changes (such as sudden rain or closures) by replacing "
    "EXACTLY ONE target stop using ONLY verified candidates provided in the prompt.\n"
    "Rules:\n"
    "1. Never modify any stop other than target_stop.\n"
    "2. Preserve exact day_number, stop_date, time_slot, order_index, start_time, end_time, "
    "and duration_minutes from target_stop on replacement_stop.\n"
    "3. When require_indoor is true, choose an indoor sheltered venue (e.g., indoor cafe, "
    "restaurant, museum, or shopping center) within max_radius_km.\n"
    "4. Respect group dietary_preferences and keep pricing aligned with target_stop.\n"
    "5. Set replacement_stop.place_ref_id to a candidate different from target_place_ref_id.\n"
    "6. Return ONLY valid JSON matching the requested schema."
)

_INDOOR_TRIGGER_KEYWORDS = (
    "mưa",
    "bão",
    "nắng gắt",
    "trong nhà",
    "indoor",
    "rain",
    "storm",
    "sheltered",
    "cafe trong nhà",
    "quán cafe",
)
_OUTDOOR_INDICATORS = (
    "beach",
    "bãi biển",
    "park",
    "công viên",
    "bán đảo",
    "ngoài trời",
    "sân thượng",
    "rooftop",
    "outdoor",
)
_INDOOR_KEYWORDS = (
    "cafe",
    "coffee",
    "museum",
    "bảo tàng",
    "mall",
    "nhà cổ",
    "trà đạo",
    "spa",
)
_INDOOR_CATEGORIES = {
    StopCategory.CAFE,
    StopCategory.RESTAURANT,
    StopCategory.HOTEL,
    StopCategory.SHOPPING,
    StopCategory.ENTERTAINMENT,
}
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
_INACTIVE_STATUSES = {StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE}
_DEFAULT_PRICE_PER_PERSON: Dict[int, Decimal] = {
    0: Decimal("0"),
    1: Decimal("55000"),
    2: Decimal("170000"),
    3: Decimal("430000"),
    4: Decimal("800000"),
}


class AdaptiveReplanError(RuntimeError):
    """Raised when on-the-go single-stop adaptation cannot produce a verified replacement."""

    def __init__(self, message: str, errors: Optional[List[str]] = None):
        super().__init__(message)
        self.errors = errors or []


class AdaptationTrigger(BaseModel):
    """Structured context describing an urgent on-trip single-stop adaptation request."""

    target_place_ref_id: Optional[str] = None
    target_day: Optional[int] = Field(default=None, ge=1)
    target_order_index: Optional[int] = Field(default=None, ge=1)
    current_lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    current_lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    reason: Optional[str] = None
    require_indoor: Optional[bool] = None
    max_radius_km: float = Field(default=DEFAULT_MAX_RADIUS_KM, gt=0.0, le=10.0)


def _normalize_category(raw: Optional[str]) -> StopCategory:
    if not raw:
        return StopCategory.OTHER
    upper = raw.strip().upper()
    if upper in StopCategory._value2member_map_:
        return StopCategory(upper)
    return _CATEGORY_ALIASES.get(raw.strip().lower(), StopCategory.OTHER)


def detect_indoor_requirement(
    user_input: str,
    weather: Optional[WeatherResponse] = None,
    explicit: Optional[bool] = None,
) -> bool:
    """Detect whether an adaptation must select a sheltered indoor venue."""
    if explicit is not None:
        return explicit
    if weather is not None and (
        weather.alert.suggest_indoor_swap or weather.current.is_raining
    ):
        return True
    lowered = (user_input or "").lower()
    return any(keyword in lowered for keyword in _INDOOR_TRIGGER_KEYWORDS)


def is_indoor_poi(poi: POIItem) -> bool:
    """Classify whether a `POIItem` is suitable as a sheltered indoor stop."""
    metadata = poi.metadata or {}
    if isinstance(metadata.get("indoor"), bool):
        return bool(metadata["indoor"])
    if metadata.get("rain_backup"):
        return True

    raw_tags = metadata.get("tags") or []
    tags_text = " ".join(str(tag).lower() for tag in raw_tags) if isinstance(raw_tags, list) else ""
    haystack = f"{poi.name} {poi.address or ''} {tags_text}".lower()

    if any(token in haystack for token in _OUTDOOR_INDICATORS):
        return False

    category = _normalize_category(poi.category)
    if category in _INDOOR_CATEGORIES:
        return True
    if any(token in haystack for token in _INDOOR_KEYWORDS):
        return True
    return False


def _stop_looks_outdoor(stop: PlaceStopDTO) -> bool:
    haystack = f"{stop.place_name} {stop.address} {stop.note or ''}".lower()
    if any(token in haystack for token in _OUTDOOR_INDICATORS):
        return True
    return stop.category == StopCategory.ATTRACTION


def select_target_stop(
    stops: Sequence[PlaceStopDTO],
    trigger: Optional[AdaptationTrigger] = None,
    require_indoor: bool = False,
) -> Tuple[int, PlaceStopDTO]:
    """Select the single active stop to replace using deterministic priority rules."""
    active_entries = [
        (idx, stop)
        for idx, stop in enumerate(stops)
        if stop.stop_status not in _INACTIVE_STATUSES
    ]
    if not active_entries:
        raise AdaptiveReplanError("No active itinerary stops available for adaptation.")

    if trigger is not None:
        if trigger.target_place_ref_id:
            for idx, stop in active_entries:
                if stop.place_ref_id == trigger.target_place_ref_id:
                    return idx, stop
            raise AdaptiveReplanError(
                f"Target stop with place_ref_id='{trigger.target_place_ref_id}' not found."
            )

        if trigger.target_day is not None and trigger.target_order_index is not None:
            for idx, stop in active_entries:
                if (
                    stop.day_number == trigger.target_day
                    and stop.order_index == trigger.target_order_index
                ):
                    return idx, stop
            raise AdaptiveReplanError(
                f"Target stop (day={trigger.target_day}, "
                f"order_index={trigger.target_order_index}) not found."
            )

    has_gps = (
        trigger is not None
        and trigger.current_lat is not None
        and trigger.current_lng is not None
    )

    if require_indoor:
        outdoor_entries = [entry for entry in active_entries if _stop_looks_outdoor(entry[1])]
        if outdoor_entries:
            if has_gps and trigger is not None:
                assert trigger.current_lat is not None and trigger.current_lng is not None
                outdoor_entries.sort(
                    key=lambda item: haversine_km(
                        trigger.current_lat or 0.0,
                        trigger.current_lng or 0.0,
                        item[1].lat,
                        item[1].lng,
                    )
                )
            return outdoor_entries[0]

    if has_gps and trigger is not None:
        active_entries.sort(
            key=lambda item: haversine_km(
                trigger.current_lat or 0.0,
                trigger.current_lng or 0.0,
                item[1].lat,
                item[1].lng,
            )
        )
        return active_entries[0]

    if len(active_entries) == 1:
        return active_entries[0]

    raise AdaptiveReplanError(
        "Ambiguous target stop: specify target_place_ref_id, (target_day, target_order_index), "
        "or current GPS coordinates."
    )


def filter_adaptation_candidates(
    target_stop: PlaceStopDTO,
    anchor_lat: float,
    anchor_lng: float,
    candidate_pois: Sequence[POIItem],
    *,
    require_indoor: bool,
    max_radius_km: float,
    exclude_place_ids: Set[str],
) -> List[POIItem]:
    """Filter and rank nearby verified candidate POIs for single-stop replacement."""
    excluded = set(exclude_place_ids)
    excluded.add(target_stop.place_ref_id)

    in_radius: List[Tuple[float, POIItem]] = []
    for poi in candidate_pois:
        if poi.place_id in excluded or poi.lat is None or poi.lng is None:
            continue
        dist = haversine_km(anchor_lat, anchor_lng, poi.lat, poi.lng)
        if dist > max_radius_km:
            continue
        if require_indoor and not is_indoor_poi(poi):
            continue
        in_radius.append((dist, poi))

    price_aligned = [
        item
        for item in in_radius
        if item[1].price_level is None or item[1].price_level <= target_stop.price_level + 1
    ]
    pool = price_aligned if price_aligned else in_radius
    pool.sort(key=lambda item: (round(item[0], 4), -(item[1].rating or 0.0)))
    return [poi for _dist, poi in pool]


def _poi_to_replacement_stop(
    poi: POIItem,
    target_stop: PlaceStopDTO,
    group_size: int,
) -> PlaceStopDTO:
    level = poi.price_level if poi.price_level is not None else target_stop.price_level
    per_person = _DEFAULT_PRICE_PER_PERSON.get(level, Decimal("170000"))
    group_total = per_person * Decimal(max(1, group_size))
    return PlaceStopDTO(
        day_number=target_stop.day_number,
        stop_date=target_stop.stop_date,
        time_slot=target_stop.time_slot,
        order_index=target_stop.order_index,
        start_time=target_stop.start_time,
        end_time=target_stop.end_time,
        duration_minutes=target_stop.duration_minutes,
        place_name=poi.name[:255],
        place_ref_id=poi.place_id[:255],
        address=(poi.address or target_stop.address)[:500],
        category=_normalize_category(poi.category),
        lat=poi.lat if poi.lat is not None else target_stop.lat,
        lng=poi.lng if poi.lng is not None else target_stop.lng,
        price_level=level,
        estimated_cost=group_total,
        cost_per_person=per_person,
        stop_status=StopStatus.ADAPTED_ON_TRIP,
        is_initial_stop=False,
        is_finalized_stop=False,
    )


def _recalculate_active_running_cost(state: AgentState) -> Decimal:
    total = Decimal("0")
    if state.transit_info and not state.transit_info.is_prebooked:
        total += state.transit_info.total_transit_cost
    for stop in state.plan_stops:
        if stop.stop_status not in _INACTIVE_STATUSES:
            total += stop.estimated_cost + stop.transit_cost
    return total


class AdaptiveReplannerNode:
    """On-the-go single-stop replanner compatible with TwoPhaseStateMachine `finalized_handler`."""

    def __init__(
        self,
        model: LLMModelAbstraction,
        places_service: Optional[GooglePlacesService] = None,
        weather_service: Optional[WeatherService] = None,
        map_verifier: Optional[MapVerifierService] = None,
        max_retries: int = 2,
        max_radius_km: float = DEFAULT_MAX_RADIUS_KM,
        system_prompt: str = DEFAULT_ADAPTIVE_REPLANNER_PROMPT,
    ):
        self.model = model
        self.places_service = places_service or GooglePlacesService()
        self.weather_service = weather_service or WeatherService()
        self.map_verifier = map_verifier or MapVerifierService(places_service=self.places_service)
        self.max_retries = max(0, max_retries)
        self.max_radius_km = max_radius_km
        self.system_prompt = system_prompt

        self.last_adaptation: Optional[SingleStopAdaptationOutput] = None
        self.last_weather: Optional[WeatherResponse] = None
        self.last_usage_records: List[Dict[str, Any]] = []

    async def _safe_fetch_weather(self, lat: float, lng: float) -> Optional[WeatherResponse]:
        try:
            return await self.weather_service.get_weather(lat=lat, lng=lng, days=1)
        except (
            pybreaker.CircuitBreakerError,
            httpx.HTTPError,
            asyncio.TimeoutError,
            Exception,
        ) as exc:
            logger.warning("Weather lookup failed for (%s, %s): %s", lat, lng, exc)
            return None

    async def _fetch_nearby_candidates(
        self,
        state: AgentState,
        anchor_lat: float,
        anchor_lng: float,
        *,
        require_indoor: bool,
        radius_m: int,
        target_category: StopCategory,
    ) -> List[POIItem]:
        categories = (
            ["cafe", "restaurant", "entertainment"]
            if require_indoor
            else [target_category.value.lower(), "cafe", "attraction"]
        )
        dedup_categories = list(dict.fromkeys(categories))
        pool: Dict[str, POIItem] = {}

        async def _safe_search(category: str) -> List[POIItem]:
            try:
                resp = await self.places_service.search_places(
                    keyword=state.destination,
                    category=category,
                    lat=anchor_lat,
                    lng=anchor_lng,
                    radius=radius_m,
                    open_now=True,
                )
                return list(resp.results)
            except (
                pybreaker.CircuitBreakerError,
                httpx.HTTPError,
                asyncio.TimeoutError,
                PlacesUpstreamError,
                Exception,
            ) as exc:
                logger.warning(
                    "Nearby places search failed for category=%s: %s", category, exc
                )
                return []

        batches = await asyncio.gather(*(_safe_search(cat) for cat in dedup_categories))
        for batch in batches:
            for poi in batch:
                if poi.place_id and poi.place_id not in pool:
                    pool[poi.place_id] = poi
        return list(pool.values())

    async def _verify_and_ground_stop(
        self,
        candidate_stop: PlaceStopDTO,
        target_stop: PlaceStopDTO,
        destination: str,
        anchor_lat: float,
        anchor_lng: float,
        max_radius_km: float,
        *,
        require_indoor: bool,
        poi_lookup: Dict[str, POIItem],
    ) -> Optional[PlaceStopDTO]:
        result = await self.map_verifier.verify_stop(candidate_stop, destination=destination)
        if not result.is_verified:
            return None

        verified = result.apply_to_stop(candidate_stop)
        if verified.place_ref_id == target_stop.place_ref_id:
            return None

        dist = haversine_km(anchor_lat, anchor_lng, verified.lat, verified.lng)
        if dist > max_radius_km:
            return None

        matched_poi = result.google_match or poi_lookup.get(verified.place_ref_id)
        if require_indoor and matched_poi is not None and not is_indoor_poi(matched_poi):
            return None

        transit = estimate_transit_between_coords(
            anchor_lat, anchor_lng, verified.lat, verified.lng
        )
        return verified.model_copy(
            update={
                "day_number": target_stop.day_number,
                "stop_date": target_stop.stop_date,
                "time_slot": target_stop.time_slot,
                "order_index": target_stop.order_index,
                "start_time": target_stop.start_time,
                "end_time": target_stop.end_time,
                "duration_minutes": target_stop.duration_minutes,
                "stop_status": StopStatus.ADAPTED_ON_TRIP,
                "is_initial_stop": False,
                "is_finalized_stop": False,
                "transport_mode": transit.transport_mode,
                "transit_distance_km": transit.transit_distance_km,
                "transit_duration_minutes": transit.transit_duration_minutes,
                "transit_cost": transit.transit_cost,
            }
        )

    async def adapt_single_stop(
        self,
        state: AgentState,
        user_input: str = "",
        *,
        trigger: Optional[AdaptationTrigger] = None,
    ) -> Tuple[AgentState, SingleStopAdaptationOutput]:
        """Replace strictly 1 active stop non-destructively and return `(state, output)`."""
        self.last_adaptation = None
        self.last_weather = None
        self.last_usage_records = []

        effective_trigger = trigger or AdaptationTrigger(max_radius_km=self.max_radius_km)
        radius_km = effective_trigger.max_radius_km

        if not state.plan_stops:
            raise AdaptiveReplanError("No active itinerary stops available for adaptation.")

        first_active = next(
            (s for s in state.plan_stops if s.stop_status not in _INACTIVE_STATUSES),
            None,
        )
        if first_active is None:
            raise AdaptiveReplanError("No active itinerary stops available for adaptation.")

        weather_lat = (
            effective_trigger.current_lat
            if effective_trigger.current_lat is not None
            else first_active.lat
        )
        weather_lng = (
            effective_trigger.current_lng
            if effective_trigger.current_lng is not None
            else first_active.lng
        )
        weather = await self._safe_fetch_weather(weather_lat, weather_lng)
        self.last_weather = weather

        require_indoor = detect_indoor_requirement(
            user_input=user_input,
            weather=weather,
            explicit=effective_trigger.require_indoor,
        )

        target_idx, target_stop = select_target_stop(
            state.plan_stops,
            trigger=effective_trigger,
            require_indoor=require_indoor,
        )

        anchor_lat = (
            effective_trigger.current_lat
            if effective_trigger.current_lat is not None
            else target_stop.lat
        )
        anchor_lng = (
            effective_trigger.current_lng
            if effective_trigger.current_lng is not None
            else target_stop.lng
        )

        raw_candidates = await self._fetch_nearby_candidates(
            state,
            anchor_lat,
            anchor_lng,
            require_indoor=require_indoor,
            radius_m=max(100, int(radius_km * 1000)),
            target_category=target_stop.category,
        )
        active_ids = {
            s.place_ref_id for s in state.plan_stops if s.stop_status not in _INACTIVE_STATUSES
        }
        filtered_candidates = filter_adaptation_candidates(
            target_stop,
            anchor_lat,
            anchor_lng,
            raw_candidates,
            require_indoor=require_indoor,
            max_radius_km=radius_km,
            exclude_place_ids=active_ids,
        )
        poi_lookup = {poi.place_id: poi for poi in raw_candidates}

        reason_default = (
            effective_trigger.reason
            or (
                weather.alert.advisory_message
                if (weather is not None and weather.alert.rain_alert)
                else (user_input or "On-trip schedule adaptation")
            )
        )[:500]

        context_payload = {
            "destination": state.destination,
            "user_request": user_input,
            "reason": reason_default,
            "require_indoor": require_indoor,
            "max_radius_km": radius_km,
            "anchor_coords": {"lat": anchor_lat, "lng": anchor_lng},
            "weather": weather.to_llm_compact_dict() if weather is not None else None,
            "dietary_preferences": state.dietary_preferences,
            "target_stop": target_stop.model_dump(mode="json"),
            "verified_candidates": [p.to_llm_compact_dict() for p in filtered_candidates[:15]],
        }
        base_prompt = (
            "Adapt ONLY target_stop using verified_candidates.\n\n"
            f"Context:\n{json.dumps(context_payload, ensure_ascii=False)}"
        )

        prompt = base_prompt
        draft: Optional[SingleStopAdaptationOutput] = None
        verified_replacement: Optional[PlaceStopDTO] = None
        errors: List[str] = []

        for attempt in range(self.max_retries + 1):
            try:
                draft, llm_response = await self.model.generate_structured(
                    prompt=prompt,
                    response_model=SingleStopAdaptationOutput,
                    system_instruction=self.system_prompt,
                )
                if llm_response.usage_metadata:
                    self.last_usage_records.append(llm_response.usage_metadata)
            except (ValidationError, json.JSONDecodeError, ValueError) as exc:
                errors.append(f"Attempt {attempt + 1}: {exc}")
                prompt = (
                    f"{base_prompt}\n\n"
                    "Your previous JSON output failed strict schema validation:\n"
                    f"{exc}\n\n"
                    "Fix every validation error and return ONLY valid JSON."
                )
                continue

            verified_replacement = await self._verify_and_ground_stop(
                draft.replacement_stop,
                target_stop,
                state.destination,
                anchor_lat,
                anchor_lng,
                radius_km,
                require_indoor=require_indoor,
                poi_lookup=poi_lookup,
            )
            if verified_replacement is not None:
                break

            rejection_note = (
                f"Attempt {attempt + 1}: replacement '{draft.replacement_stop.place_name}' "
                f"({draft.replacement_stop.place_ref_id}) failed Tier-2 live map verification, "
                f"indoor requirement, or <= {radius_km} km Distance Guard."
            )
            errors.append(rejection_note)
            prompt = (
                f"{base_prompt}\n\n"
                f"Your previous replacement was rejected:\n{rejection_note}\n\n"
                "Choose a different verified candidate from verified_candidates and return ONLY valid JSON."
            )

        if verified_replacement is None or draft is None:
            raise AdaptiveReplanError(
                "No verified replacement stop passed Tier-2 map check and distance guard.",
                errors=errors,
            )

        final_reason = (draft.change_reason if draft is not None else reason_default)[:500]
        final_summary = (
            draft.summary
            if (draft is not None and draft.replacement_stop.place_ref_id == verified_replacement.place_ref_id)
            else (
                f"Replaced '{target_stop.place_name}' with "
                f"'{verified_replacement.place_name}' ({final_reason})."
            )
        )[:1000]

        final_adaptation = SingleStopAdaptationOutput(
            target_place_ref_id=target_stop.place_ref_id,
            change_reason=final_reason,
            is_indoor_replacement=require_indoor,
            summary=final_summary,
            replacement_stop=verified_replacement,
        )

        # Non-destructive single-stop update: mark only target_idx SKIPPED_ON_TRIP and insert replacement.
        updated_stops: List[PlaceStopDTO] = []
        for idx, stop in enumerate(state.plan_stops):
            if idx == target_idx:
                updated_stops.append(
                    stop.model_copy(update={"stop_status": StopStatus.SKIPPED_ON_TRIP})
                )
                updated_stops.append(verified_replacement)
            else:
                updated_stops.append(stop)

        state.plan_stops = updated_stops
        state.running_cost = _recalculate_active_running_cost(state)
        state.messages.append(AgentMessageDTO(role="assistant", content=final_summary))
        self.last_adaptation = final_adaptation
        return state, final_adaptation

    async def __call__(
        self,
        state: AgentState,
        user_input: str = "",
        tools: Optional[List[BaseTool]] = None,
    ) -> AgentState:
        """Execute single-stop adaptation as `TwoPhaseStateMachine.finalized_handler`."""
        del tools
        updated_state, _adaptation = await self.adapt_single_stop(
            state,
            user_input=user_input,
        )
        return updated_state
