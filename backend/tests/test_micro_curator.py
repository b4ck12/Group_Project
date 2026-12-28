"""Unit tests for TASK-308 Phase 2 MicroCuratorNode, backup pre-fetching, and budget balancing."""

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from unittest.mock import AsyncMock

import httpx
import pybreaker
import pytest

from app.ai_agents.grounding.geo_clustering import GeoClusteringService
from app.ai_agents.grounding.map_verifier import (
    MapVerifierService,
    PlaceVerificationResult,
    VerificationStatus,
)
from app.ai_agents.model_abstraction import LLMModelAbstraction, LlmResponse
from app.ai_agents.nodes.micro_curator import (
    MicroCuratorNode,
    balance_itinerary_budget,
    estimate_airport_transfer_cost,
    estimate_local_hop_cost,
    filter_pois_by_price_level,
    pre_fetch_backup_options,
)
from app.ai_agents.schemas import MicroCurationOutput, build_budget_breakdown
from app.ai_agents.state import (
    AgentState,
    DailyThemeDTO,
    PlaceStopDTO,
    TransitInfoDTO,
)
from app.ai_agents.state_machine import TwoPhaseStateMachine
from app.models.enums import (
    BudgetTier,
    EventScope,
    StopCategory,
    TimeSlot,
    TransportMode,
)
from app.schemas.consensus import BackupOption
from app.schemas.place import (
    POIItem,
    PlaceSearchResponse,
    TourActivityItem,
    TourSearchResponse,
)
from app.services.external_travel_service import ExternalTravelService
from app.services.places_service import GooglePlacesService


def _make_poi(
    place_id: str,
    name: str,
    *,
    category: str = "RESTAURANT",
    lat: float = 16.0544,
    lng: float = 108.2450,
    price_level: int | None = 2,
    rating: float = 4.5,
    address: str = "Đà Nẵng",
) -> POIItem:
    return POIItem(
        place_id=place_id,
        name=name,
        category=category,
        lat=lat,
        lng=lng,
        price_level=price_level,
        rating=rating,
        address=address,
        open_now=True,
    )


def _make_stop(
    place_ref_id: str,
    place_name: str,
    *,
    day_number: int = 1,
    order_index: int = 1,
    time_slot: TimeSlot = TimeSlot.MORNING,
    hour_start: int = 9,
    category: StopCategory = StopCategory.RESTAURANT,
    lat: float = 16.0544,
    lng: float = 108.2450,
    price_level: int = 2,
    estimated_cost: Decimal = Decimal("400000"),
    cost_per_person: Decimal = Decimal("200000"),
    backup_options: list[BackupOption] | None = None,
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
        cost_per_person=cost_per_person,
        backup_options=backup_options or [],
    )


def _make_macro_locked_state(
    *,
    scope: EventScope = EventScope.VACATION,
    group_size: int = 4,
    total_budget: Decimal = Decimal("16000000"),
    is_prebooked: bool = False,
    transit_mode: str = "FLIGHT",
    budget_tier: BudgetTier = BudgetTier.MODERATE,
) -> AgentState:
    breakdown = build_budget_breakdown(
        total_budget=total_budget,
        scope=scope,
        transit_mode=transit_mode,  # type: ignore[arg-type]
        is_transit_prebooked=is_prebooked,
    )
    return AgentState(
        event_id="evt_308",
        destination="Đà Nẵng",
        scope=scope,
        group_size=group_size,
        budget_tier=budget_tier,
        macro_locked=True,
        final_locked=False,
        start_date=date(2026, 12, 18),
        end_date=date(2026, 12, 19),
        transit_info=TransitInfoDTO(
            is_prebooked=is_prebooked or scope == EventScope.DAY_HANGOUT,
            transit_mode=transit_mode,  # type: ignore[arg-type]
            total_transit_cost=breakdown.intercity_transit_budget,
        ),
        budget_breakdown=breakdown,
        daily_themes=[
            DailyThemeDTO(day=1, theme="Biển Mỹ Khê & Ẩm thực địa phương"),
            DailyThemeDTO(day=2, theme="Sơn Trà & Cafe thư giãn"),
        ],
    )


@pytest.mark.asyncio
async def test_micro_curator_requires_macro_locked():
    state = AgentState(event_id="evt_unlocked", destination="Đà Nẵng", macro_locked=False)
    mock_model = AsyncMock(spec=LLMModelAbstraction)
    node = MicroCuratorNode(model=mock_model)

    with pytest.raises(ValueError, match="macro_locked=True"):
        await node(state, user_input="Curate stops")


def test_estimate_airport_transfer_cost():
    # DAY_HANGOUT always 0
    day_state = _make_macro_locked_state(
        scope=EventScope.DAY_HANGOUT,
        transit_mode="NONE",
        is_prebooked=True,
    )
    assert estimate_airport_transfer_cost(day_state) == Decimal("0")

    # FLIGHT scales with group size (2, 5, 9)
    assert (
        estimate_airport_transfer_cost(
            _make_macro_locked_state(group_size=2, transit_mode="FLIGHT")
        )
        == Decimal("600000")
    )
    assert (
        estimate_airport_transfer_cost(
            _make_macro_locked_state(group_size=5, transit_mode="FLIGHT")
        )
        == Decimal("800000")
    )
    assert (
        estimate_airport_transfer_cost(
            _make_macro_locked_state(group_size=9, transit_mode="FLIGHT")
        )
        == Decimal("1000000")
    )

    # TRAIN & NONE
    assert (
        estimate_airport_transfer_cost(
            _make_macro_locked_state(group_size=5, transit_mode="TRAIN")
        )
        == Decimal("600000")
    )
    assert (
        estimate_airport_transfer_cost(
            _make_macro_locked_state(group_size=2, transit_mode="NONE")
        )
        == Decimal("0")
    )


def test_estimate_local_hop_cost():
    # Short walking hop (<= 0.8 km)
    mode_walk, dur_walk, cost_walk = estimate_local_hop_cost(0.5, group_size=2)
    assert mode_walk == TransportMode.WALKING
    assert dur_walk >= 1
    assert cost_walk == Decimal("0")

    # Small group preferring motorbike (<= 5.0 km)
    mode_bike, dur_bike, cost_bike = estimate_local_hop_cost(
        2.0, group_size=2, prefer_motorbike=True
    )
    assert mode_bike == TransportMode.MOTORBIKE
    assert dur_bike >= 3
    assert cost_bike >= Decimal("15000")

    # Large group (>= 4) uses shared Taxi/Grab
    mode_car, dur_car, cost_car = estimate_local_hop_cost(
        2.0, group_size=5, prefer_motorbike=True
    )
    assert mode_car == TransportMode.TAXI_GRAB
    assert dur_car >= 3
    assert cost_car >= Decimal("30000")

    # Long hop (> 5.0 km) small group uses Taxi/Grab via Haversine baseline
    mode_long, dur_long, cost_long = estimate_local_hop_cost(6.0, group_size=2)
    assert mode_long == TransportMode.TAXI_GRAB
    assert dur_long >= 10
    assert cost_long >= Decimal("30000")


def test_filter_pois_by_price_level():
    pois = [
        _make_poi("ChIJ_p0", "Free Beach", price_level=0),
        _make_poi("ChIJ_p1", "Street Food", price_level=1),
        _make_poi("ChIJ_p2", "Family Diner", price_level=2),
        _make_poi("ChIJ_p3", "Seafood House", price_level=3),
        _make_poi("ChIJ_p4", "Fine Dining", price_level=4),
        _make_poi("ChIJ_pn", "Unknown Price", price_level=None),
    ]

    budget = filter_pois_by_price_level(pois, BudgetTier.BUDGET)
    assert {p.place_id for p in budget} == {"ChIJ_p0", "ChIJ_p1", "ChIJ_p2", "ChIJ_pn"}

    moderate = filter_pois_by_price_level(pois, BudgetTier.MODERATE)
    assert {p.place_id for p in moderate} == {
        "ChIJ_p0",
        "ChIJ_p1",
        "ChIJ_p2",
        "ChIJ_p3",
        "ChIJ_pn",
    }

    luxury = filter_pois_by_price_level(pois, BudgetTier.LUXURY)
    assert {p.place_id for p in luxury} == {"ChIJ_p0", "ChIJ_p2", "ChIJ_p3", "ChIJ_p4", "ChIJ_pn"}

    # Returns [] when all candidates fall outside allowed levels (zero silent unfiltered fallback)
    expensive_only = [_make_poi("ChIJ_p4", "Fine Dining", price_level=4)]
    assert filter_pois_by_price_level(expensive_only, BudgetTier.BUDGET) == []


def test_pre_fetch_backup_options_price_parity_and_radius():
    primary = _make_stop("ChIJ_primary", "Main Restaurant", lat=16.0544, lng=108.2450, price_level=2)
    candidates = [
        _make_poi("ChIJ_primary", "Main Restaurant", lat=16.0544, lng=108.2450, price_level=2),
        _make_poi("ChIJ_used", "Used Stop", lat=16.0546, lng=108.2452, price_level=2),
        # Close (<= 1 km), exact price_level=2 -> should rank #1 (option_index=2)
        _make_poi("ChIJ_close_exact", "Close Exact", lat=16.0560, lng=108.2460, price_level=2),
        # Within 2.5 km fallback, price_level=3 (diff 1) -> should rank #2 (option_index=3)
        _make_poi("ChIJ_mid_near", "Mid Price", lat=16.0680, lng=108.2450, price_level=3),
        # Too expensive (price_level=4, diff 2) -> rejected
        _make_poi("ChIJ_too_pricey", "Too Pricey", lat=16.0550, lng=108.2451, price_level=4),
        # Outlier (> 2.5 km) -> rejected
        _make_poi("ChIJ_outlier", "Far Away", lat=16.1200, lng=108.2450, price_level=2),
    ]

    backups = pre_fetch_backup_options(
        primary,
        candidates,
        group_size=4,
        exclude_place_ids={"ChIJ_used"},
    )
    assert len(backups) == 2
    assert [b.option_index for b in backups] == [2, 3]
    assert [b.place_ref_id for b in backups] == ["ChIJ_close_exact", "ChIJ_mid_near"]
    assert all(b.distance_km <= 2.5 for b in backups)


def test_balance_itinerary_budget_within_and_tradeoff_and_warning():
    # 1. Within budget: preserves stops & sums unbooked flight + airport transfer + stops + hops
    state_ok = _make_macro_locked_state(
        group_size=2, total_budget=Decimal("10000000"), is_prebooked=False, transit_mode="FLIGHT"
    )
    stop_ok = _make_stop("ChIJ_ok", "Ok Stop", estimated_cost=Decimal("500000"))
    balanced, running, notes, warning = balance_itinerary_budget(
        [stop_ok], state_ok, Decimal("600000"), []
    )
    assert balanced[0].place_ref_id == "ChIJ_ok"
    assert running == Decimal("3000000") + Decimal("600000") + Decimal("500000")
    assert notes == []
    assert warning is None

    # 2. Exceeds safe ceiling -> swaps highest-cost stop to cheaper verified backup
    state_tight = _make_macro_locked_state(
        group_size=2, total_budget=Decimal("2000000"), is_prebooked=True, transit_mode="NONE"
    )
    expensive_stop = _make_stop(
        "ChIJ_exp",
        "Luxury Dinner",
        estimated_cost=Decimal("1900000"),
        price_level=4,
        backup_options=[
            BackupOption(
                option_index=2,
                place_name="Bếp Cuốn Bình Dân",
                place_ref_id="ChIJ_cheap",
                category=StopCategory.RESTAURANT,
                estimated_cost=300000.0,
                distance_km=0.5,
            )
        ],
    )
    cheap_poi = _make_poi(
        "ChIJ_cheap", "Bếp Cuốn Bình Dân", lat=16.0550, lng=108.2455, price_level=1
    )
    balanced_t, running_t, notes_t, warning_t = balance_itinerary_budget(
        [expensive_stop], state_tight, Decimal("0"), [cheap_poi]
    )
    assert balanced_t[0].place_ref_id == "ChIJ_cheap"
    assert running_t == Decimal("300000")
    assert len(notes_t) == 1
    assert "Luxury Dinner" in notes_t[0]
    assert warning_t is None

    # 3. Over 105% hard ceiling with no cheaper swap -> emits over_budget_warning
    no_backup_stop = _make_stop("ChIJ_only", "Only Option", estimated_cost=Decimal("2500000"))
    _, running_w, _, warning_w = balance_itinerary_budget(
        [no_backup_stop], state_tight, Decimal("0"), []
    )
    assert running_w == Decimal("2500000")
    assert warning_w is not None
    assert ">5%" in warning_w


@pytest.mark.asyncio
async def test_micro_curator_end_to_end_grounding_retry_and_state_machine():
    pool = [
        _make_poi("ChIJ_dn_my_khe_beach", "Bãi biển Mỹ Khê", category="ATTRACTION", lat=16.0595, lng=108.2468, price_level=0),
        _make_poi("ChIJ_dn_bep_cuon", "Bếp Cuốn Đà Nẵng", category="RESTAURANT", lat=16.0518, lng=108.2452, price_level=2),
        _make_poi("ChIJ_dn_seafood_be_man", "Nhà hàng Hải sản Bé Mặn", category="RESTAURANT", lat=16.0682, lng=108.2435, price_level=2),
        _make_poi("ChIJ_dn_alt_diner_1", "Cơm Niêu Nhà Đỏ", category="RESTAURANT", lat=16.0530, lng=108.2460, price_level=2),
        _make_poi("ChIJ_dn_alt_diner_2", "Bánh Xèo Bà Dưỡng", category="RESTAURANT", lat=16.0560, lng=108.2440, price_level=1),
        _make_poi("ChIJ_dn_alt_beach_1", "Công viên Biển Đông", category="ATTRACTION", lat=16.0620, lng=108.2465, price_level=0),
        _make_poi("ChIJ_dn_alt_beach_2", "Cầu Rồng Đà Nẵng", category="ATTRACTION", lat=16.0611, lng=108.2277, price_level=0),
    ]

    mock_places = AsyncMock(spec=GooglePlacesService)
    mock_places.search_places = AsyncMock(
        return_value=PlaceSearchResponse(results=pool, total=len(pool))
    )
    mock_travel = AsyncMock(spec=ExternalTravelService)
    mock_travel.search_tours_and_activities = AsyncMock(
        return_value=TourSearchResponse(results=[], total=0)
    )

    mock_verifier = AsyncMock(spec=MapVerifierService)

    async def fake_verify_batch(stops, destination=None, max_concurrency=5):
        results = []
        for stop in stops:
            if stop.place_ref_id == "ChIJ_fake_hallucinated":
                results.append(
                    PlaceVerificationResult(
                        status=VerificationStatus.NOT_FOUND,
                        is_verified=False,
                        rejection_reasons=["Place does not exist"],
                    )
                )
            else:
                results.append(
                    PlaceVerificationResult(
                        status=VerificationStatus.VERIFIED,
                        is_verified=True,
                        verified_place_id=stop.place_ref_id,
                        verified_name=stop.place_name,
                        verified_address=stop.address,
                        verified_lat=stop.lat,
                        verified_lng=stop.lng,
                        price_level=stop.price_level,
                    )
                )
        return results

    mock_verifier.verify_stops_batch = AsyncMock(side_effect=fake_verify_batch)

    draft = MicroCurationOutput(
        summary="Curated Day 1 coastal itinerary.",
        stops=[
            _make_stop(
                "ChIJ_dn_my_khe_beach",
                "Bãi biển Mỹ Khê",
                order_index=1,
                hour_start=8,
                category=StopCategory.ATTRACTION,
                lat=16.0595,
                lng=108.2468,
                price_level=0,
                estimated_cost=Decimal("0"),
                cost_per_person=Decimal("0"),
            ),
            _make_stop(
                "ChIJ_dn_bep_cuon",
                "Bếp Cuốn Đà Nẵng",
                order_index=2,
                hour_start=10,
                category=StopCategory.RESTAURANT,
                lat=16.0518,
                lng=108.2452,
                price_level=2,
                estimated_cost=Decimal("680000"),
                cost_per_person=Decimal("170000"),
            ),
            _make_stop(
                "ChIJ_dn_seafood_be_man",
                "Nhà hàng Hải sản Bé Mặn",
                order_index=3,
                time_slot=TimeSlot.AFTERNOON,
                hour_start=13,
                category=StopCategory.RESTAURANT,
                lat=16.0682,
                lng=108.2435,
                price_level=2,
                estimated_cost=Decimal("800000"),
                cost_per_person=Decimal("200000"),
            ),
            _make_stop(
                "ChIJ_fake_hallucinated",
                "Fake Atlantis Cafe",
                order_index=4,
                time_slot=TimeSlot.AFTERNOON,
                hour_start=15,
                category=StopCategory.CAFE,
                lat=16.0600,
                lng=108.2460,
                price_level=2,
            ),
        ],
    )

    attempts = 0
    mock_model = AsyncMock(spec=LLMModelAbstraction)

    async def fake_generate_structured(prompt, response_model, system_instruction=None):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise json.JSONDecodeError("Expecting value", "bad", 0)
        return draft, LlmResponse(
            provider="deepseek",
            model="deepseek-chat",
            usage_metadata={"input_tokens": 250, "output_tokens": 400},
        )

    mock_model.generate_structured = AsyncMock(side_effect=fake_generate_structured)

    node = MicroCuratorNode(
        model=mock_model,
        places_service=mock_places,
        travel_service=mock_travel,
        map_verifier=mock_verifier,
        geo_clustering=GeoClusteringService(),
        max_retries=2,
    )
    sm = TwoPhaseStateMachine(model=mock_model, micro_handler=node)
    state = _make_macro_locked_state(group_size=4, total_budget=Decimal("16000000"))

    result = await sm.run(state, user_input="Chọn địa điểm chi tiết ngày 1")

    assert attempts == 2
    assert result.status == "awaiting_final_lock"
    assert result.state.macro_locked is True
    assert result.state.final_locked is False

    # Fake POI was stripped by Tier-2 verification; 3 real POIs survive
    stop_ids = {s.place_ref_id for s in result.state.plan_stops}
    assert "ChIJ_fake_hallucinated" not in stop_ids
    assert stop_ids == {
        "ChIJ_dn_my_khe_beach",
        "ChIJ_dn_bep_cuon",
        "ChIJ_dn_seafood_be_man",
    }
    assert node.last_distance_report is not None
    assert node.last_distance_report.passed is True
    assert all(len(s.backup_options) == 2 for s in result.state.plan_stops)
    assert all(len(s.candidate_options) >= 2 for s in result.state.plan_stops)
    assert result.state.running_cost > Decimal("0")
    assert len(node.last_usage_records) == 1


@pytest.mark.asyncio
async def test_micro_curator_degrades_gracefully_on_pybreaker_open():
    surviving_poi = _make_poi(
        "ChIJ_dn_reply_1988_cafe",
        "Reply 1988 Cafe",
        category="CAFE",
        lat=16.0677,
        lng=108.2216,
        price_level=1,
    )
    mock_places = AsyncMock(spec=GooglePlacesService)

    async def fake_search_places(keyword=None, category=None, **kwargs):
        if category == "restaurant":
            raise pybreaker.CircuitBreakerError("Breaker open")
        if category == "cafe":
            return PlaceSearchResponse(results=[surviving_poi], total=1)
        return PlaceSearchResponse(results=[], total=0)

    mock_places.search_places = AsyncMock(side_effect=fake_search_places)
    mock_travel = AsyncMock(spec=ExternalTravelService)
    mock_travel.search_tours_and_activities = AsyncMock(
        side_effect=httpx.TimeoutException("Tours timeout")
    )

    mock_verifier = AsyncMock(spec=MapVerifierService)
    mock_verifier.verify_stops_batch = AsyncMock(
        return_value=[
            PlaceVerificationResult(
                status=VerificationStatus.VERIFIED,
                is_verified=True,
                verified_place_id=surviving_poi.place_id,
                verified_name=surviving_poi.name,
                verified_address=surviving_poi.address,
                verified_lat=surviving_poi.lat,
                verified_lng=surviving_poi.lng,
                price_level=1,
            )
        ]
    )

    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate_structured = AsyncMock(
        return_value=(
            MicroCurationOutput(
                summary="Degraded gracefully to cafe pool.",
                stops=[
                    _make_stop(
                        surviving_poi.place_id,
                        surviving_poi.name,
                        category=StopCategory.CAFE,
                        lat=surviving_poi.lat or 16.0677,
                        lng=surviving_poi.lng or 108.2216,
                        price_level=1,
                        estimated_cost=Decimal("110000"),
                        cost_per_person=Decimal("55000"),
                    )
                ],
            ),
            LlmResponse(provider="deepseek", model="deepseek-chat"),
        )
    )

    # Exercise TourActivityItem import cleanly in case tours service returns empty
    _ = TourActivityItem

    node = MicroCuratorNode(
        model=mock_model,
        places_service=mock_places,
        travel_service=mock_travel,
        map_verifier=mock_verifier,
    )
    state = _make_macro_locked_state(group_size=2, total_budget=Decimal("5000000"))

    updated = await node(state, user_input="Curate coffee stop")
    assert len(updated.plan_stops) == 1
    assert updated.plan_stops[0].place_ref_id == surviving_poi.place_id
    assert updated.macro_locked is True
    assert updated.final_locked is False
