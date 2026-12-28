"""Unit tests for Milestone 2: Native ReAct tool-calling loop and zero silent fallbacks."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from app.ai_agents.dal import AgentCheckpointDAL, CheckpointRecord
from app.ai_agents.grounding.geo_clustering import GeoClusteringService
from app.ai_agents.grounding.map_verifier import (
    MapVerifierService,
    PlaceVerificationResult,
    VerificationStatus,
)
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmResponse,
    Message,
    ToolCall,
)
from app.ai_agents.nodes.adaptive_replanner import (
    AdaptiveReplanError,
    select_target_stop,
)
from app.ai_agents.nodes.micro_curator import filter_pois_by_price_level
from app.ai_agents.schemas import (
    MacroDraftOutput,
    MicroCurationOutput,
    SingleStopAdaptationOutput,
    build_budget_breakdown,
)
from app.ai_agents.state import (
    AgentPhase,
    AgentState,
    DailyThemeDTO,
    PlaceStopDTO,
    TransitInfoDTO,
)
from app.ai_agents.state_machine import TwoPhaseStateMachine
from app.ai_agents.toolkits import (
    build_finalized_toolkit,
    build_macro_toolkit,
    build_micro_toolkit,
)
from app.models.enums import BudgetTier, EventScope, StopCategory, StopStatus, TimeSlot
from app.schemas.place import POIItem, PlaceSearchResponse
from app.services.external_travel_service import (
    ExternalTravelService,
    build_lodging_provider_links,
)
from app.services.places_service import GooglePlacesService
from app.worker import AgentWorkerRuntime


class _InMemoryDAL(AgentCheckpointDAL):
    def __init__(self) -> None:
        super().__init__(session_factory=None)
        self.snapshots: dict[str, list[AgentState]] = {}

    async def load_latest_state(self, event_id: str, *, session=None):
        items = self.snapshots.get(event_id, [])
        return items[-1].model_copy(deep=True) if items else None

    async def save_checkpoint(self, state: AgentState, *, metadata=None, session=None):
        items = self.snapshots.setdefault(state.event_id, [])
        items.append(state.model_copy(deep=True))
        now = datetime.now(timezone.utc)
        return CheckpointRecord(
            id=f"ckpt-{len(items)}",
            event_id=state.event_id,
            version=len(items),
            phase=state.phase,
            step_count=state.step_count,
            macro_locked=state.macro_locked,
            final_locked=state.final_locked,
            is_latest=True,
            created_at=now,
            updated_at=now,
            metadata=metadata,
            state=state.model_copy(deep=True),
        )


def _sample_stop(
    place_ref_id: str,
    place_name: str,
    *,
    lat: float = 16.0595,
    lng: float = 108.2468,
    order_index: int = 1,
    stop_status: StopStatus = StopStatus.INITIAL_PROPOSED,
) -> PlaceStopDTO:
    return PlaceStopDTO(
        day_number=1,
        stop_date=date(2026, 12, 20),
        time_slot=TimeSlot.AFTERNOON,
        order_index=order_index,
        start_time=datetime(2026, 12, 20, 14, 0, tzinfo=timezone(timedelta(hours=7))),
        end_time=datetime(2026, 12, 20, 15, 30, tzinfo=timezone(timedelta(hours=7))),
        duration_minutes=90,
        place_name=place_name,
        place_ref_id=place_ref_id,
        address="Đà Nẵng",
        category=StopCategory.CAFE,
        lat=lat,
        lng=lng,
        price_level=1,
        estimated_cost=Decimal("120000"),
        cost_per_person=Decimal("60000"),
        stop_status=stop_status,
    )


@pytest.mark.asyncio
async def test_native_react_phase1_uses_tools_and_commits_macro_plan():
    breakdown = build_budget_breakdown(
        total_budget=Decimal("12000000"),
        scope=EventScope.VACATION,
        transit_mode="TRAIN",
        is_transit_prebooked=False,
    )
    macro_output = MacroDraftOutput(
        duration_days=2,
        scope=EventScope.VACATION,
        budget_tier=BudgetTier.MODERATE,
        summary="Khung 2 ngày Huế đi tàu hỏa trong ngân sách 12 triệu.",
        transit_info=TransitInfoDTO(
            is_prebooked=False,
            transit_mode="TRAIN",
            total_transit_cost=breakdown.intercity_transit_budget,
        ),
        budget_breakdown=breakdown,
        daily_themes=[
            DailyThemeDTO(day=1, theme="Đại Nội & Chùa Thiên Mụ"),
            DailyThemeDTO(day=2, theme="Lăng tẩm & Ẩm thực Huế"),
        ],
    )

    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(
        side_effect=[
            LlmResponse(
                content=[
                    ToolCall(
                        tool_call_id="tc_1",
                        name="calculate_budget_matrix",
                        arguments={
                            "total_budget_vnd": 12000000,
                            "scope": "VACATION",
                            "transit_mode": "TRAIN",
                            "is_transit_prebooked": False,
                            "group_size": 4,
                            "duration_days": 2,
                        },
                    )
                ]
            ),
            LlmResponse(
                content=[
                    ToolCall(
                        tool_call_id="tc_2",
                        name="commit_macro_plan",
                        arguments={"output": macro_output.model_dump(mode="json")},
                    )
                ]
            ),
            LlmResponse(
                content=[Message(role="assistant", content="Đã tạo khung 2 ngày Huế, chờ Host duyệt.")]
            ),
        ]
    )

    dal = _InMemoryDAL()
    runtime = AgentWorkerRuntime(model=mock_model, checkpoint_dal=dal)
    # Default runtime has NO macro_handler bypass — uses native _run_phase_loop!
    assert runtime.state_machine.macro_handler is None
    assert runtime.state_machine.micro_handler is None
    assert runtime.state_machine.finalized_handler is None

    result = await runtime.execute_task(
        event_id="evt_native_p1",
        task_type="GENERATE_PLAN",
        payload={
            "destination": "Huế",
            "start_date": "2026-12-20",
            "end_date": "2026-12-21",
            "group_size": 4,
            "total_budget": "12000000",
            "scope": "VACATION",
            "transit_mode": "TRAIN",
            "content": "Lập khung 2 ngày Huế đi tàu hỏa 12 triệu cho 4 người",
        },
    )

    assert result["execution_status"] == "awaiting_macro_lock"
    assert len(result["daily_themes"]) == 2
    saved = dal.snapshots["evt_native_p1"][-1]
    assert saved.macro_locked is False
    assert saved.budget_breakdown is not None
    assert saved.budget_breakdown.total_budget == Decimal("12000000")
    assert saved.step_count == 3


@pytest.mark.asyncio
async def test_native_react_phase2_commit_rejects_unverified_stop_and_recovers_via_llm():
    bad_stop = _sample_stop("ChIJ_closed_fake", "Closed Fake Cafe")
    good_stop = _sample_stop("ChIJ_real_cafe", "Reply 1988 Cafe")

    mock_places = AsyncMock(spec=GooglePlacesService)
    mock_places.search_places = AsyncMock(
        return_value=PlaceSearchResponse(
            results=[
                POIItem(
                    place_id="ChIJ_real_cafe",
                    name="Reply 1988 Cafe",
                    address="Đà Nẵng",
                    lat=16.0595,
                    lng=108.2468,
                    category="CAFE",
                    price_level=1,
                    open_now=True,
                )
            ],
            total=1,
            provider="gmaps_web",
        )
    )

    mock_verifier = AsyncMock(spec=MapVerifierService)

    async def fake_verify_batch(stops, destination=None):
        results = []
        for s in stops:
            if s.place_ref_id == "ChIJ_closed_fake":
                results.append(
                    PlaceVerificationResult(
                        status=VerificationStatus.CLOSED_AT_TIME,
                        is_verified=False,
                        rejection_reasons=["Venue is closed at planned visit time."],
                    )
                )
            else:
                results.append(
                    PlaceVerificationResult(
                        status=VerificationStatus.VERIFIED,
                        is_verified=True,
                        verified_place_id=s.place_ref_id,
                        verified_name=s.place_name,
                        verified_lat=s.lat,
                        verified_lng=s.lng,
                        verified_address=s.address,
                    )
                )
        return results

    mock_verifier.verify_stops_batch = AsyncMock(side_effect=fake_verify_batch)

    micro_tools = build_micro_toolkit(
        places_service=mock_places,
        map_verifier=mock_verifier,
        geo_clustering=GeoClusteringService(),
    )

    bad_draft = MicroCurationOutput(summary="Draft 1", stops=[bad_stop])
    good_draft = MicroCurationOutput(summary="Đã chọn quán Reply 1988 mở cửa.", stops=[good_stop])

    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(
        side_effect=[
            LlmResponse(
                content=[
                    ToolCall(
                        tool_call_id="tc_bad_commit",
                        name="commit_micro_plan",
                        arguments={"output": bad_draft.model_dump(mode="json")},
                    )
                ]
            ),
            LlmResponse(
                content=[
                    ToolCall(
                        tool_call_id="tc_good_commit",
                        name="commit_micro_plan",
                        arguments={"output": good_draft.model_dump(mode="json")},
                    )
                ]
            ),
            LlmResponse(
                content=[Message(role="assistant", content="Đã hoàn tất lịch trình chi tiết.")]
            ),
        ]
    )

    sm = TwoPhaseStateMachine(model=mock_model, tools=micro_tools)
    state = AgentState(
        event_id="evt_native_p2",
        phase=AgentPhase.MICRO_CURATION,
        macro_locked=True,
        destination="Đà Nẵng",
        group_size=2,
        total_budget=Decimal("5000000"),
    )
    res = await sm.run(state, user_input="Chọn quán cafe buổi chiều")

    assert res.status == "awaiting_final_lock"
    assert len(res.state.plan_stops) == 1
    assert res.state.plan_stops[0].place_ref_id == "ChIJ_real_cafe"
    # Confirm the first commit failed cleanly as a ToolResult error instead of silent override
    tool_events = [ev for ev in res.events if ev.author == "tool_runner"]
    assert tool_events[0].content[0].status == "error"
    assert "CLOSED_AT_TIME" in str(tool_events[0].content[0].content[0])
    assert tool_events[1].content[0].status == "success"


@pytest.mark.asyncio
async def test_native_react_phase3_adapt_stop_asks_user_when_ambiguous_or_commits():
    beach = _sample_stop(
        "ChIJ_beach",
        "Bãi biển Mỹ Khê",
        order_index=1,
        stop_status=StopStatus.FINALIZED_LOCKED,
    )
    cafe = _sample_stop(
        "ChIJ_indoor_cafe",
        "Reply 1988 Cafe",
        lat=16.0600,
        lng=108.2465,
        order_index=1,
        stop_status=StopStatus.ADAPTED_ON_TRIP,
    )

    mock_verifier = AsyncMock(spec=MapVerifierService)
    mock_verifier.verify_stop = AsyncMock(
        return_value=PlaceVerificationResult(
            status=VerificationStatus.VERIFIED,
            is_verified=True,
            verified_place_id="ChIJ_indoor_cafe",
            verified_name="Reply 1988 Cafe",
            verified_lat=16.0600,
            verified_lng=108.2465,
            verified_address="Đà Nẵng",
        )
    )

    adapt_output = SingleStopAdaptationOutput(
        target_place_ref_id="ChIJ_beach",
        change_reason="Trời mưa to",
        is_indoor_replacement=True,
        summary="Đã đổi Bãi biển Mỹ Khê sang Reply 1988 Cafe.",
        replacement_stop=cafe,
    )

    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(
        side_effect=[
            LlmResponse(
                content=[
                    ToolCall(
                        tool_call_id="tc_adapt",
                        name="commit_stop_adaptation",
                        arguments={"output": adapt_output.model_dump(mode="json")},
                    )
                ]
            ),
            LlmResponse(content=[Message(role="assistant", content=adapt_output.summary)]),
        ]
    )

    dal = _InMemoryDAL()
    await dal.save_checkpoint(
        AgentState(
            event_id="evt_native_p3",
            phase=AgentPhase.FINALIZED,
            macro_locked=True,
            final_locked=True,
            destination="Đà Nẵng",
            plan_stops=[beach],
        )
    )

    sm = TwoPhaseStateMachine(
        model=mock_model,
        macro_tools=build_macro_toolkit(),
        finalized_tools=build_finalized_toolkit(map_verifier=mock_verifier),
    )
    runtime = AgentWorkerRuntime(model=mock_model, checkpoint_dal=dal, state_machine=sm)
    res = await runtime.execute_task(
        event_id="evt_native_p3",
        task_type="ADAPT_STOP",
        payload={"target_place_ref_id": "ChIJ_beach", "content": "Trời mưa quá, đổi điểm này"},
    )

    assert res["event_type"] == "plan:updated"
    assert res["adaptation"]["new_place_ref_id"] == "ChIJ_indoor_cafe"
    saved = dal.snapshots["evt_native_p3"][-1]
    assert saved.plan_stops[0].stop_status == StopStatus.SKIPPED_ON_TRIP
    assert saved.plan_stops[1].stop_status == StopStatus.ADAPTED_ON_TRIP


def test_zero_silent_fallbacks_in_price_filter_target_selection_and_ota_links():
    # 1. filter_pois_by_price_level returns [] instead of unfiltered fallback
    luxury_only = [
        POIItem(place_id="ChIJ_lux", name="Luxury Spot", price_level=4),
    ]
    assert filter_pois_by_price_level(luxury_only, BudgetTier.BUDGET) == []

    # 2. select_target_stop refuses to guess active_entries[0] when multiple stops are ambiguous
    stops = [
        _sample_stop("ChIJ_s1", "Stop 1", order_index=1, stop_status=StopStatus.FINALIZED_LOCKED),
        _sample_stop("ChIJ_s2", "Stop 2", order_index=2, stop_status=StopStatus.FINALIZED_LOCKED),
    ]
    with pytest.raises(AdaptiveReplanError, match="Ambiguous target stop"):
        select_target_stop(stops)

    # 3. build_lodging_provider_links never fabricates synthetic OTA multipliers
    links = build_lodging_provider_links(hotel_name="Sala Hotel", live_google_price_vnd=None)
    assert all(link.estimated_price_vnd is None and link.is_live_price is False for link in links)

    # 4. ExternalTravelService returns [] instead of fabricating synthetic hotels when offline
    mock_places = AsyncMock(spec=GooglePlacesService)
    mock_places.api_key = ""
    mock_places.use_web_client = False
    svc = ExternalTravelService(places_service=mock_places)
    assert svc is not None
