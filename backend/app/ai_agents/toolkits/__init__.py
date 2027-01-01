"""Phase-scoped native OpenAI function-calling toolkits for TripMate AI (ADR-001).

Modular package preserving full backward-compatible re-exports from `app.ai_agents.toolkits`.
"""

from __future__ import annotations

from typing import Any, Callable, List, Optional

from app.ai_agents.grounding.geo_clustering import GeoClusteringService
from app.ai_agents.grounding.map_verifier import MapVerifierService
from app.ai_agents.persistence import AgentPlanPersistenceService  # noqa: F401
from app.ai_agents.shared_helpers import (  # noqa: F401
    VN_TIMEZONE,
    db_plan_stop_to_dto as _db_plan_stop_to_dto,
    normalize_sort_dt as _normalize_sort_dt,
    parse_vn_iso_datetime as _parse_vn_iso_datetime,
    sort_stops_chronologically as _sort_stops_chronologically,
    to_decimal as _to_decimal,
    to_vn_datetime as _to_vn_local,
)
from app.ai_agents.state_machine import build_ask_user_tool
from app.ai_agents.stop_guards import (  # noqa: F401
    prepare_half_day_guard_stops as _prepare_half_day_guard_stops,
    user_requested_late_night_dining as _user_requested_late_night_dining,
    validate_stop_local_time_guards as _validate_stop_local_time_guards,
)
from app.ai_agents.toolkits.common import (  # noqa: F401
    _CACHED_POI_POOL_MAX_PER_CATEGORY,
    _CACHED_POI_POOL_MAX_TOTAL,
    _CITY_COORDS,
    _INACTIVE_STOP_STATUSES,
    _estimate_mode_aware_haversine_route,
    _hydrate_stop_from_cached_hotel,
    _load_active_db_stops,
    _lookup_city_coords,
    _match_cached_hotel_entry,
    _normalize_city_key,
    _normalize_enum_str,
    _normalize_next_stop_output_payload,
    _normalize_single_stop_dict,
    _parse_iso_dt_for_order,
    _parse_optional_backups,
    _parse_optional_candidates,
    _poi_pool_category_key,
    _queue_room_ui_broadcast,
    _sanitize_decimal_field,
    balance_poi_pool_by_category,
    build_get_room_context_tool,
)
from app.ai_agents.toolkits.macro import (  # noqa: F401
    _VALID_TRANSIT_MODES,
    _TravelFeasibilityTool,
    _evaluate_travel_feasibility,
    build_calculate_budget_matrix_tool,
    build_check_travel_feasibility_tool,
    build_commit_macro_plan_tool,
    build_macro_toolkit,
    build_update_trip_facts_tool,
    build_upsert_day_theme_option_tool,
    build_upsert_macro_proposal_tool,
)
from app.ai_agents.toolkits.stops import (  # noqa: F401
    build_adapt_finalized_stop_tool,
    build_add_stop_candidate_option_tool,
    build_commit_next_stop_tool,
    build_insert_plan_stop_tool,
    build_remove_open_stop_tool,
    build_update_open_stop_tool,
)
from app.ai_agents.toolkits.travel import (  # noqa: F401
    build_get_travel_route_tool,
    build_list_checklist_items_tool,
    build_read_only_travel_tools,
    build_search_flights_tool,
    build_upsert_checklist_items_tool,
)
from app.ai_agents.tools import BaseTool
from app.services.currency_service import CurrencyService
from app.services.external_travel_service import ExternalTravelService
from app.services.flight_service import FlightService
from app.services.places_service import GooglePlacesService
from app.services.routing_and_reviews_service import GeoMasterService
from app.services.weather_service import WeatherService

def build_next_stop_toolkit(
    *,
    session_factory: Optional[Callable[[], Any]] = None,
    places_service: Optional[GooglePlacesService] = None,
    travel_service: Optional[ExternalTravelService] = None,
    geo_service: Optional[GeoMasterService] = None,
    weather_service: Optional[WeatherService] = None,
    currency_service: Optional[CurrencyService] = None,
    flight_service: Optional[FlightService] = None,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
) -> List[BaseTool]:
    """Focused Phase 2 progressive toolkit (9 tools: live grounding + ask_user + commit_next_stop)."""
    _ = (session_factory, currency_service)
    places = places_service or GooglePlacesService()
    geo = geo_service or GeoMasterService()
    verifier = map_verifier or MapVerifierService(
        places_service=places,
        require_verified_hours=False,
    )
    clustering = geo_clustering or GeoClusteringService(
        geo_service=geo,
        category_aware=True,
    )
    read_tools = {
        t.name: t
        for t in build_read_only_travel_tools(
            places_service=places,
            travel_service=travel_service,
            geo_service=geo,
            weather_service=weather_service,
            flight_service=flight_service,
        )
    }
    return [
        read_tools["search_places"],
        read_tools["get_place_details"],
        read_tools["search_hotels"],
        read_tools["inspect_hotel"],
        read_tools["search_flights"],
        read_tools["get_weather"],
        read_tools["get_travel_route"],
        build_ask_user_tool(),
        build_commit_next_stop_tool(map_verifier=verifier, geo_clustering=clustering),
    ]


def build_chat_qa_toolkit(
    *,
    session_factory: Optional[Callable[[], Any]] = None,
    places_service: Optional[GooglePlacesService] = None,
    travel_service: Optional[ExternalTravelService] = None,
    geo_service: Optional[GeoMasterService] = None,
    weather_service: Optional[WeatherService] = None,
    currency_service: Optional[CurrencyService] = None,
    flight_service: Optional[FlightService] = None,
) -> List[BaseTool]:
    """Read-only toolkit for conversational @TripMate Q&A (zero plan mutation)."""
    read_tools = {
        t.name: t
        for t in build_read_only_travel_tools(
            places_service=places_service,
            travel_service=travel_service,
            geo_service=geo_service,
            weather_service=weather_service,
            currency_service=currency_service,
            flight_service=flight_service,
        )
    }
    return [
        build_get_room_context_tool(session_factory),
        build_list_checklist_items_tool(session_factory),
        read_tools["search_places"],
        read_tools["get_place_details"],
        read_tools["search_hotels"],
        read_tools["inspect_hotel"],
        read_tools["search_flights"],
        read_tools["get_weather"],
        read_tools["get_exchange_rate"],
        read_tools["get_travel_route"],
    ]


def build_qa_toolkit(
    *,
    stage: Optional[str] = None,
    session_factory: Optional[Callable[[], Any]] = None,
    places_service: Optional[GooglePlacesService] = None,
    travel_service: Optional[ExternalTravelService] = None,
    geo_service: Optional[GeoMasterService] = None,
    weather_service: Optional[WeatherService] = None,
    currency_service: Optional[CurrencyService] = None,
    flight_service: Optional[FlightService] = None,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
) -> List[BaseTool]:
    """Unified QA toolkit builder: read-only when `stage is None` (SSE), full QA pool when `stage == 'all'`."""
    base_read = build_chat_qa_toolkit(
        session_factory=session_factory,
        places_service=places_service,
        travel_service=travel_service,
        geo_service=geo_service,
        weather_service=weather_service,
        currency_service=currency_service,
        flight_service=flight_service,
    )
    if stage is None:
        return base_read
    verifier = map_verifier or MapVerifierService(require_verified_hours=False)
    clustering = geo_clustering or GeoClusteringService(
        geo_service=geo_service or GeoMasterService(),
        category_aware=True,
    )
    return [
        *base_read,
        build_upsert_checklist_items_tool(session_factory),
        build_update_trip_facts_tool(),
        build_upsert_macro_proposal_tool(session_factory),
        build_upsert_day_theme_option_tool(session_factory),
        build_add_stop_candidate_option_tool(session_factory),
        build_insert_plan_stop_tool(
            session_factory,
            map_verifier=verifier,
            geo_clustering=clustering,
        ),
        build_update_open_stop_tool(
            session_factory,
            map_verifier=verifier,
            geo_clustering=clustering,
        ),
        build_remove_open_stop_tool(session_factory),
        build_adapt_finalized_stop_tool(session_factory, map_verifier=verifier),
    ]
