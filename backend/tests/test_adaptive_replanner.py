"""Unit tests for TASK-310 Dynamic On-The-Go single-stop AdaptiveReplannerNode."""

from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock

import pybreaker
import pytest

from app.ai_agents.grounding.map_verifier import (
    MapVerifierService,
    PlaceVerificationResult,
    VerificationStatus,
)
from app.ai_agents.model_abstraction import LLMModelAbstraction, LlmResponse
from app.ai_agents.nodes.adaptive_replanner import (
    AdaptationTrigger,
    AdaptiveReplanError,
    AdaptiveReplannerNode,
    detect_indoor_requirement,
    filter_adaptation_candidates,
    is_indoor_poi,
    select_target_stop,
)
from app.ai_agents.schemas import SingleStopAdaptationOutput
from app.ai_agents.state import AgentPhase, AgentState, PlaceStopDTO
from app.ai_agents.state_machine import TwoPhaseStateMachine
from app.models.enums import StopCategory, StopStatus, TimeSlot
from app.schemas.consensus import StopAdaptationRequest
from app.schemas.place import POIItem, PlaceSearchResponse
from app.schemas.weather import CurrentWeather, WeatherAlert, WeatherResponse
from app.services.places_service import GooglePlacesService
from app.services.weather_service import WeatherService


def _make_poi(
    place_id: str,
    name: str,
    *,
    category: str = "CAFE",
    lat: float = 16.0610,
    lng: float = 108.2450,
    price_level: int = 1,
    rating: float = 4.6,
    metadata: dict | None = None,
) -> POIItem:
    return POIItem(
        place_id=place_id,
        name=name,
        category=category,
        lat=lat,
        lng=lng,
        price_level=price_level,
        rating=rating,
        address="Đà Nẵng",
        open_now=True,
        metadata=metadata,
    )


def _make_stop(
    place_ref_id: str,
    place_name: str,
    *,
    day_number: int = 1,
    order_index: int = 1,
    time_slot: TimeSlot = TimeSlot.AFTERNOON,
    hour_start: int = 14,
    category: StopCategory = StopCategory.ATTRACTION,
    lat: float = 16.0595,
    lng: float = 108.2468,
    price_level: int = 1,
    estimated_cost: Decimal = Decimal("200000"),
    stop_status: StopStatus = StopStatus.FINALIZED_LOCKED,
) -> PlaceStopDTO:
    return PlaceStopDTO(
        day_number=day_number,
        stop_date=date(2026, 12, 18),
        time_slot=time_slot,
        order_index=order_index,
        start_time=datetime(2026, 12, 18, hour_start, 0, tzinfo=timezone.utc),
        end_time=datetime(2026, 12, 18, hour_start + 1, 30, tzinfo=timezone.utc),
        duration_minutes=90,
        place_name=place_name,
        place_ref_id=place_ref_id,
        address="Đà Nẵng",
        category=category,
        lat=lat,
        lng=lng,
        price_level=price_level,
        estimated_cost=estimated_cost,
        cost_per_person=estimated_cost / Decimal("2"),
        stop_status=stop_status,
        is_initial_stop=False,
        is_finalized_stop=True,
    )


def _make_weather(*, is_raining: bool = False, suggest_indoor: bool = False) -> WeatherResponse:
    return WeatherResponse(
        lat=16.0595,
        lng=108.2468,
        provider="open_meteo",
        current=CurrentWeather(
            temperature_c=24.0,
            condition="Rain" if is_raining else "Clear",
            description="Heavy rain" if is_raining else "Sunny",
            is_raining=is_raining,
        ),
        alert=WeatherAlert(
            rain_alert=is_raining,
            severity="HIGH" if is_raining else "NONE",
            suggest_indoor_swap=suggest_indoor,
            advisory_message="Heavy rain detected, move indoors."
            if is_raining
            else "Clear skies.",
        ),
    )


def _make_finalized_state() -> AgentState:
    return AgentState(
        event_id="evt_310",
        phase=AgentPhase.FINALIZED,
        macro_locked=True,
        final_locked=True,
        destination="Đà Nẵng",
        group_size=2,
        plan_stops=[
            _make_stop(
                "ChIJ_morning_diner",
                "Mì Quảng Bà Mua",
                order_index=1,
                time_slot=TimeSlot.MORNING,
                hour_start=9,
                category=StopCategory.RESTAURANT,
                lat=16.0530,
                lng=108.2450,
            ),
            _make_stop(
                "ChIJ_my_khe_beach",
                "Bãi biển Mỹ Khê",
                order_index=2,
                time_slot=TimeSlot.AFTERNOON,
                hour_start=14,
                category=StopCategory.ATTRACTION,
                lat=16.0595,
                lng=108.2468,
                estimated_cost=Decimal("0"),
            ),
            _make_stop(
                "ChIJ_evening_seafood",
                "Nhà hàng Hải sản Bé Mặn",
                order_index=3,
                time_slot=TimeSlot.EVENING,
                hour_start=18,
                category=StopCategory.RESTAURANT,
                lat=16.0682,
                lng=108.2435,
            ),
        ],
    )


def test_detect_indoor_requirement_from_prompt_and_weather():
    assert detect_indoor_requirement("Trời mưa to quá, tìm quán cafe trong nhà") is True
    assert detect_indoor_requirement("Sudden storm nearby") is True
    assert detect_indoor_requirement("Find another stop", weather=_make_weather(is_raining=True, suggest_indoor=True)) is True
    assert detect_indoor_requirement("Trời mưa to", explicit=False) is False
    assert detect_indoor_requirement("Sunny afternoon walk", weather=_make_weather()) is False


def test_is_indoor_poi_classification():
    assert is_indoor_poi(_make_poi("p1", "Cozy Cafe", metadata={"indoor": True})) is True
    assert is_indoor_poi(_make_poi("p2", "Beach Club", metadata={"indoor": False})) is False
    assert is_indoor_poi(_make_poi("p3", "Rain Spot", metadata={"rain_backup": True})) is True
    assert is_indoor_poi(_make_poi("p4", "Sky Rooftop Cafe", category="CAFE")) is False
    assert is_indoor_poi(_make_poi("p5", "Công viên Biển Đông", category="ATTRACTION")) is False
    assert is_indoor_poi(_make_poi("p6", "Bảo tàng Chăm", category="ATTRACTION")) is True
    assert is_indoor_poi(_make_poi("p7", "Reply 1988 Cafe", category="CAFE")) is True


def test_select_target_stop_priority_and_empty_error():
    state = _make_finalized_state()

    # Priority 1: explicit place_ref_id
    idx1, stop1 = select_target_stop(
        state.plan_stops,
        trigger=AdaptationTrigger(target_place_ref_id="ChIJ_evening_seafood"),
    )
    assert idx1 == 2 and stop1.place_ref_id == "ChIJ_evening_seafood"

    # Priority 2: (day, order_index)
    idx2, stop2 = select_target_stop(
        state.plan_stops,
        trigger=AdaptationTrigger(target_day=1, target_order_index=1),
    )
    assert idx2 == 0 and stop2.place_ref_id == "ChIJ_morning_diner"

    # Priority 3: outdoor stop preference on rain
    idx3, stop3 = select_target_stop(state.plan_stops, require_indoor=True)
    assert idx3 == 1 and stop3.place_ref_id == "ChIJ_my_khe_beach"

    # Empty stops raises AdaptiveReplanError
    with pytest.raises(AdaptiveReplanError, match="No active itinerary stops"):
        select_target_stop([])


def test_filter_adaptation_candidates_indoor_radius_and_exclusions():
    target = _make_stop("ChIJ_my_khe_beach", "Bãi biển Mỹ Khê", price_level=1)
    candidates = [
        _make_poi("ChIJ_my_khe_beach", "Bãi biển Mỹ Khê", lat=16.0595, lng=108.2468),
        _make_poi("ChIJ_active", "Already Used Cafe", lat=16.0600, lng=108.2465),
        _make_poi("ChIJ_outdoor", "Bãi biển Phạm Văn Đồng", category="ATTRACTION", lat=16.0602, lng=108.2470),
        _make_poi("ChIJ_far", "Far Cafe", lat=16.1200, lng=108.2468),
        _make_poi("ChIJ_near_good", "Reply 1988 Cafe", lat=16.0605, lng=108.2462, rating=4.8),
        _make_poi("ChIJ_near_ok", "Local Tea House", lat=16.0620, lng=108.2450, rating=4.4),
    ]

    filtered = filter_adaptation_candidates(
        target,
        anchor_lat=16.0595,
        anchor_lng=108.2468,
        candidate_pois=candidates,
        require_indoor=True,
        max_radius_km=2.5,
        exclude_place_ids={"ChIJ_active"},
    )
    assert [p.place_id for p in filtered] == ["ChIJ_near_good", "ChIJ_near_ok"]


@pytest.mark.asyncio
async def test_adaptive_replanner_rainy_day_single_stop_mutation_and_state_machine():
    indoor_cafe = _make_poi(
        "ChIJ_indoor_cafe",
        "Reply 1988 Cafe",
        category="CAFE",
        lat=16.0610,
        lng=108.2455,
        price_level=1,
        metadata={"indoor": True},
    )
    mock_places = AsyncMock(spec=GooglePlacesService)
    mock_places.search_places = AsyncMock(
        return_value=PlaceSearchResponse(results=[indoor_cafe], total=1)
    )
    mock_weather = AsyncMock(spec=WeatherService)
    mock_weather.get_weather = AsyncMock(
        return_value=_make_weather(is_raining=True, suggest_indoor=True)
    )
    mock_verifier = AsyncMock(spec=MapVerifierService)
    mock_verifier.verify_stop = AsyncMock(
        return_value=PlaceVerificationResult(
            status=VerificationStatus.VERIFIED,
            is_verified=True,
            verified_place_id=indoor_cafe.place_id,
            verified_name=indoor_cafe.name,
            verified_address=indoor_cafe.address,
            verified_lat=indoor_cafe.lat,
            verified_lng=indoor_cafe.lng,
            price_level=1,
            google_match=indoor_cafe,
        )
    )

    replacement_dto = _make_stop(
        indoor_cafe.place_id,
        indoor_cafe.name,
        order_index=2,
        time_slot=TimeSlot.AFTERNOON,
        hour_start=14,
        category=StopCategory.CAFE,
        lat=indoor_cafe.lat or 16.0610,
        lng=indoor_cafe.lng or 108.2455,
        estimated_cost=Decimal("110000"),
    )
    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate_structured = AsyncMock(
        return_value=(
            SingleStopAdaptationOutput(
                target_place_ref_id="ChIJ_my_khe_beach",
                change_reason="Trời mưa lớn, chuyển sang quán cafe trong nhà.",
                is_indoor_replacement=True,
                summary="Swapped beach to Reply 1988 Cafe indoors.",
                replacement_stop=replacement_dto,
            ),
            LlmResponse(
                provider="deepseek",
                model="deepseek-chat",
                usage_metadata={"input_tokens": 180, "output_tokens": 120},
            ),
        )
    )

    node = AdaptiveReplannerNode(
        model=mock_model,
        places_service=mock_places,
        weather_service=mock_weather,
        map_verifier=mock_verifier,
    )
    sm = TwoPhaseStateMachine(model=mock_model, finalized_handler=node)
    state = _make_finalized_state()
    original_first = state.plan_stops[0].model_copy(deep=True)
    original_last = state.plan_stops[2].model_copy(deep=True)

    result = await sm.run(state, user_input="Trời đang mưa, tìm quán cafe trong nhà gần đây")

    assert result.status == "finalized"
    assert result.state.macro_locked is True
    assert result.state.final_locked is True

    stops = result.state.plan_stops
    assert len(stops) == 4  # 2 untouched + 1 SKIPPED_ON_TRIP + 1 ADAPTED_ON_TRIP
    assert stops[0] == original_first
    assert stops[3] == original_last
    assert stops[1].place_ref_id == "ChIJ_my_khe_beach"
    assert stops[1].stop_status == StopStatus.SKIPPED_ON_TRIP
    assert stops[2].place_ref_id == indoor_cafe.place_id
    assert stops[2].stop_status == StopStatus.ADAPTED_ON_TRIP
    assert stops[2].order_index == stops[1].order_index
    assert stops[2].time_slot == stops[1].time_slot
    assert stops[2].start_time == stops[1].start_time
    assert stops[2].end_time == stops[1].end_time

    assert node.last_adaptation is not None
    req = node.last_adaptation.to_stop_adaptation_request()
    assert isinstance(req, StopAdaptationRequest)
    assert req.new_place_ref_id == indoor_cafe.place_id
    assert result.state.running_cost == Decimal("200000") + Decimal("110000") + stops[2].transit_cost + Decimal("200000")


@pytest.mark.asyncio
async def test_adaptive_replanner_rejects_hallucinated_llm_and_falls_back_to_verified_indoor():
    verified_cafe = _make_poi(
        "ChIJ_real_indoor",
        "Nhà Cổ Trà Đạo",
        category="CAFE",
        lat=16.0608,
        lng=108.2458,
        metadata={"indoor": True},
    )
    mock_places = AsyncMock(spec=GooglePlacesService)
    mock_places.search_places = AsyncMock(
        return_value=PlaceSearchResponse(results=[verified_cafe], total=1)
    )
    mock_weather = AsyncMock(spec=WeatherService)
    mock_weather.get_weather = AsyncMock(
        return_value=_make_weather(is_raining=True, suggest_indoor=True)
    )

    mock_verifier = AsyncMock(spec=MapVerifierService)

    async def fake_verify(stop, destination=None):
        if stop.place_ref_id == "ChIJ_fake_cafe":
            return PlaceVerificationResult(
                status=VerificationStatus.NOT_FOUND,
                is_verified=False,
                rejection_reasons=["Hallucinated place"],
            )
        return PlaceVerificationResult(
            status=VerificationStatus.VERIFIED,
            is_verified=True,
            verified_place_id=verified_cafe.place_id,
            verified_name=verified_cafe.name,
            verified_address=verified_cafe.address,
            verified_lat=verified_cafe.lat,
            verified_lng=verified_cafe.lng,
            price_level=1,
            google_match=verified_cafe,
        )

    mock_verifier.verify_stop = AsyncMock(side_effect=fake_verify)

    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate_structured = AsyncMock(
        side_effect=[
            (
                SingleStopAdaptationOutput(
                    target_place_ref_id="ChIJ_my_khe_beach",
                    change_reason="Rainy weather",
                    is_indoor_replacement=True,
                    summary="Fake cafe suggestion.",
                    replacement_stop=_make_stop("ChIJ_fake_cafe", "Ghost Cafe", category=StopCategory.CAFE),
                ),
                LlmResponse(provider="deepseek", model="deepseek-chat"),
            ),
            (
                SingleStopAdaptationOutput(
                    target_place_ref_id="ChIJ_my_khe_beach",
                    change_reason="Rainy weather",
                    is_indoor_replacement=True,
                    summary="Đã chọn Nhà Cổ Trà Đạo trong nhà.",
                    replacement_stop=_make_stop(
                        verified_cafe.place_id, verified_cafe.name, category=StopCategory.CAFE
                    ),
                ),
                LlmResponse(provider="deepseek", model="deepseek-chat"),
            ),
        ]
    )

    node = AdaptiveReplannerNode(
        model=mock_model,
        places_service=mock_places,
        weather_service=mock_weather,
        map_verifier=mock_verifier,
    )
    updated, adaptation = await node.adapt_single_stop(
        _make_finalized_state(), user_input="Trời mưa rồi"
    )
    assert mock_model.generate_structured.await_count == 2
    assert adaptation.replacement_stop.place_ref_id == verified_cafe.place_id
    assert updated.plan_stops[2].stop_status == StopStatus.ADAPTED_ON_TRIP


@pytest.mark.asyncio
async def test_adaptive_replanner_rejects_outlier_and_degrades_on_weather_breaker():
    near_cafe = _make_poi(
        "ChIJ_near_cafe",
        "Safe Indoor Cafe",
        category="CAFE",
        lat=16.0605,
        lng=108.2460,
        metadata={"indoor": True},
    )
    outlier_stop = _make_stop(
        "ChIJ_outlier_cafe",
        "Far Away Cafe",
        category=StopCategory.CAFE,
        lat=16.1500,
        lng=108.2468,
    )
    mock_places = AsyncMock(spec=GooglePlacesService)
    mock_places.search_places = AsyncMock(
        return_value=PlaceSearchResponse(results=[near_cafe], total=1)
    )
    mock_weather = AsyncMock(spec=WeatherService)
    mock_weather.get_weather = AsyncMock(side_effect=pybreaker.CircuitBreakerError("Weather open"))

    mock_verifier = AsyncMock(spec=MapVerifierService)

    async def fake_verify(stop, destination=None):
        return PlaceVerificationResult(
            status=VerificationStatus.VERIFIED,
            is_verified=True,
            verified_place_id=stop.place_ref_id,
            verified_name=stop.place_name,
            verified_address=stop.address,
            verified_lat=stop.lat,
            verified_lng=stop.lng,
            price_level=1,
            google_match=near_cafe if stop.place_ref_id == near_cafe.place_id else None,
        )

    mock_verifier.verify_stop = AsyncMock(side_effect=fake_verify)
    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate_structured = AsyncMock(
        side_effect=[
            (
                SingleStopAdaptationOutput(
                    target_place_ref_id="ChIJ_my_khe_beach",
                    change_reason="Rainy day",
                    is_indoor_replacement=True,
                    summary="Outlier cafe.",
                    replacement_stop=outlier_stop,
                ),
                LlmResponse(provider="deepseek", model="deepseek-chat"),
            ),
            (
                SingleStopAdaptationOutput(
                    target_place_ref_id="ChIJ_my_khe_beach",
                    change_reason="Rainy day",
                    is_indoor_replacement=True,
                    summary="Swapped to Safe Indoor Cafe.",
                    replacement_stop=_make_stop(
                        near_cafe.place_id,
                        near_cafe.name,
                        category=StopCategory.CAFE,
                        lat=near_cafe.lat,
                        lng=near_cafe.lng,
                    ),
                ),
                LlmResponse(provider="deepseek", model="deepseek-chat"),
            ),
        ]
    )

    node = AdaptiveReplannerNode(
        model=mock_model,
        places_service=mock_places,
        weather_service=mock_weather,
        map_verifier=mock_verifier,
    )
    _updated, adaptation = await node.adapt_single_stop(
        _make_finalized_state(), user_input="Trời mưa, tìm quán cafe trong nhà"
    )
    assert node.last_weather is None
    assert mock_model.generate_structured.await_count == 2
    assert adaptation.replacement_stop.place_ref_id == near_cafe.place_id


@pytest.mark.asyncio
async def test_adaptive_replanner_raises_when_no_verified_candidate_passes():
    mock_places = AsyncMock(spec=GooglePlacesService)
    mock_places.search_places = AsyncMock(return_value=PlaceSearchResponse(results=[], total=0))
    mock_weather = AsyncMock(spec=WeatherService)
    mock_weather.get_weather = AsyncMock(
        return_value=_make_weather(is_raining=True, suggest_indoor=True)
    )
    mock_verifier = AsyncMock(spec=MapVerifierService)
    mock_verifier.verify_stop = AsyncMock(
        return_value=PlaceVerificationResult(
            status=VerificationStatus.NOT_FOUND,
            is_verified=False,
            rejection_reasons=["Not found"],
        )
    )
    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate_structured = AsyncMock(
        return_value=(
            SingleStopAdaptationOutput(
                target_place_ref_id="ChIJ_my_khe_beach",
                change_reason="Rain",
                is_indoor_replacement=True,
                summary="No real venue.",
                replacement_stop=_make_stop("ChIJ_ghost", "Ghost"),
            ),
            LlmResponse(provider="deepseek", model="deepseek-chat"),
        )
    )

    node = AdaptiveReplannerNode(
        model=mock_model,
        places_service=mock_places,
        weather_service=mock_weather,
        map_verifier=mock_verifier,
    )
    with pytest.raises(AdaptiveReplanError, match="No verified replacement stop"):
        await node.adapt_single_stop(_make_finalized_state(), user_input="Mưa quá")
