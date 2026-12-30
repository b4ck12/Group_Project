"""Round 20 regression tests covering Issues 97-100:
- Issue 97: Real flight fares without budget double-counting + lock note/title sync.
- Issue 98: Lightweight 1-shot zero-tool Overview intro composer + fail-open fallback.
- Issue 99: Optional rooms_count & preferred_airline, time-bucket diversified flights, & Stage 3 flight rescheduling.
- Issue 100: Parallel Stage 3 Overview logistics seeding (flights + hotel), order-independent idempotent anchors,
  gap-aware intra-day cursor (`08:45->14:00` & Day N 90-min airport buffer), and post-overview lock nudge.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

import pytest

from app.ai_agents.context_loader import (
    ActivePlanSnapshot,
    AgentContextLoader,
    RoomContextSnapshot,
)
from app.ai_agents.dal import AgentCheckpointDAL
from app.ai_agents.model_abstraction import LlmResponse, Message
from app.ai_agents.persistence import (
    AgentPlanPersistenceService,
    is_fixed_checkout_stop,
    is_luggage_drop_stop,
)
from app.ai_agents.state import (
    AgentPhase,
    AgentState,
    DailyThemeDTO,
    PlaceStopDTO,
    TransitInfoDTO,
)
from app.ai_agents.state_machine import TwoPhaseStateMachine, VN_TIMEZONE
from app.ai_agents.toolkits import (
    build_add_stop_candidate_option_tool,
    build_commit_next_stop_tool,
    build_update_open_stop_tool,
    build_update_trip_facts_tool,
)
from app.api.v1.votes import build_post_lock_discussion_nudge
from app.models.enums import (
    EventScope,
    PlanStatus,
    StopCategory,
    StopStatus,
    TimeSlot,
    TransportMode,
)
from app.models.event import Event
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.schemas.consensus import CandidateOption
from app.services.vote_service import (
    _sync_candidate_to_stop,
    _sync_overview_logistics_anchors,
)
from app.worker import (
    AgentWorkerRuntime,
    _build_votable_flight_stop_dto,
    _build_votable_hotel_stop_dto,
    _compute_next_slot_target,
    _select_distinct_flight_candidates,
)


def _make_stop(
    *,
    day_number: int = 1,
    order_index: int = 1,
    stop_date: date = date(2027, 1, 3),
    start_hm: tuple[int, int] = (9, 0),
    end_hm: tuple[int, int] = (10, 0),
    place_name: str = "Mì Quảng Bà Mua",
    place_ref_id: str = "ChIJMiQuangBaMua001",
    category: StopCategory = StopCategory.RESTAURANT,
    lat: float = 16.0608,
    lng: float = 108.2452,
    estimated_cost: Decimal = Decimal("50000"),
    stop_status: StopStatus = StopStatus.SELECTED_AFTER_VOTE,
    metadata: dict | None = None,
    slot_title: str | None = None,
    candidate_options: list[CandidateOption] | None = None,
) -> PlaceStopDTO:
    st = datetime(stop_date.year, stop_date.month, stop_date.day, start_hm[0], start_hm[1], tzinfo=VN_TIMEZONE)
    en = datetime(stop_date.year, stop_date.month, stop_date.day, end_hm[0], end_hm[1], tzinfo=VN_TIMEZONE)
    slot = TimeSlot.MORNING if start_hm[0] < 12 else TimeSlot.AFTERNOON if start_hm[0] < 18 else TimeSlot.EVENING
    return PlaceStopDTO(
        day_number=day_number,
        stop_date=stop_date,
        time_slot=slot,
        order_index=order_index,
        start_time=st,
        end_time=en,
        duration_minutes=max(15, int((en - st).total_seconds() // 60)),
        slot_title=slot_title,
        place_name=place_name,
        place_ref_id=place_ref_id,
        address="Đà Nẵng, Việt Nam",
        category=category,
        lat=lat,
        lng=lng,
        estimated_cost=estimated_cost,
        stop_status=stop_status,
        metadata=metadata or {},
        candidate_options=candidate_options or [],
    )


# ---------------------------------------------------------------------------
# Issue 97 — Flight Fare Display Without Double-Counting & Lock Note/Title Sync
# ---------------------------------------------------------------------------


def test_issue_97_flight_fares_and_sync_candidate_note_and_slot_title():
    state = AgentState(
        event_id="evt-issue97",
        origin_city="Hà Nội",
        destination="Đà Nẵng",
        group_size=2,
        start_date=date(2027, 1, 3),
        end_date=date(2027, 1, 5),
    )
    route_info = {
        "origin_city": "Hà Nội",
        "destination": "Đà Nẵng",
        "distance_km": 605.0,
        "origin_lat": 21.0285,
        "origin_lng": 105.8542,
        "flight_candidates": [
            {
                "airlines": ["Vietravel Airlines"],
                "flight_numbers": ["VU201"],
                "origin": "HAN",
                "destination": "DAD",
                "departure_date": "2027-01-03",
                "departure_time": "06:15",
                "arrival_date": "2027-01-03",
                "arrival_time": "07:40",
                "duration_minutes": 85,
                "duration_text": "1h 25m",
                "stops": 0,
                "price": 2576442,
                "price_per_person": 1288221,
                "currency": "VND",
            },
            {
                "airlines": ["Vietnam Airlines"],
                "flight_numbers": ["VN167"],
                "origin": "HAN",
                "destination": "DAD",
                "departure_date": "2027-01-03",
                "departure_time": "09:30",
                "arrival_date": "2027-01-03",
                "arrival_time": "10:55",
                "duration_minutes": 85,
                "duration_text": "1h 25m",
                "stops": 0,
                "price": 3200000,
                "price_per_person": 1600000,
                "currency": "VND",
            },
        ],
    }
    dto = _build_votable_flight_stop_dto(
        state=state,
        route_info=route_info,
        day_number=1,
        stop_date=date(2027, 1, 3),
        leg="outbound",
    )
    assert dto is not None
    assert dto.estimated_cost == Decimal("1288221")
    assert dto.candidate_options[0].estimated_cost == 1288221.0
    assert dto.candidate_options[1].estimated_cost == 1600000.0
    assert dto.metadata["overview_role"] == "outbound_flight"

    # Locking Candidate #2 syncs description -> note and strips leading "Chọn " from slot_title via new dict copy
    orig_meta = {
        "overview_role": "outbound_flight",
        "slot_title": "Chọn chuyến bay đi (Hà Nội → Đà Nẵng)",
    }
    orm_stop = PlanStop(
        id="stop-fl-97",
        plan_id="plan-97",
        day_number=1,
        order_index=1,
        place_name=dto.place_name,
        place_ref_id=dto.place_ref_id,
        category=StopCategory.TRANSPORT,
        note="Chọn chuyến bay Hà Nội → Đà Nẵng phù hợp giờ đi của nhóm...",
        metadata_=orig_meta,
    )
    _sync_candidate_to_stop(orm_stop, dto.candidate_options[1].model_dump(mode="json"))
    assert orm_stop.estimated_cost == 1600000.0
    assert "HAN → DAD" in (orm_stop.note or "")
    assert "Chọn chuyến bay" not in (orm_stop.note or "")
    assert orm_stop.metadata_ is not orig_meta  # fresh dict copy for SQLAlchemy JSONB dirty tracking
    assert orm_stop.metadata_["slot_title"] == "Chuyến bay đi (Hà Nội → Đà Nẵng)"

    # Hotel slot_title "Chọn chỗ lưu trú" converts cleanly to "Nhận phòng & nghỉ ngơi"
    hotel_meta = {"overview_role": "hotel_booking", "slot_title": "Chọn chỗ lưu trú"}
    hotel_stop = PlanStop(
        id="stop-ht-97",
        plan_id="plan-97",
        day_number=1,
        order_index=2,
        place_name="Old Hotel",
        category=StopCategory.HOTEL,
        note="Chọn chỗ lưu trú cho 2 đêm...",
        metadata_=hotel_meta,
    )
    _sync_candidate_to_stop(
        hotel_stop,
        {
            "place_name": "Sala Danang Beach Hotel",
            "place_ref_id": "agoda:12345",
            "estimated_cost": 2800000,
            "description": "4★ · ~1,400,000đ/đêm · Nhận 14:00 – Trả 12:00",
        },
    )
    assert hotel_stop.metadata_["slot_title"] == "Nhận phòng & nghỉ ngơi"
    assert "4★" in (hotel_stop.note or "")


# ---------------------------------------------------------------------------
# Issue 98 — Lightweight 1-Shot Overview Intro Composer & Fail-Open Fallback
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_98_overview_intro_composer_and_fail_open_fallback():
    captured_requests = []

    async def _fake_generate(req):
        captured_requests.append(req)
        return LlmResponse(
            content=[Message(role="assistant", content="Mình đã chọn sẵn chuyến bay và khách sạn đẹp cho bạn trên tab Tổng Quan nhé!")],
            provider="deepseek",
            model="deepseek-chat",
            usage_metadata={"input_tokens": 320, "output_tokens": 45},
        )

    model_mock = MagicMock()
    model_mock.generate = AsyncMock(side_effect=_fake_generate)
    runtime = AgentWorkerRuntime(
        model=model_mock,
        checkpoint_dal=MagicMock(spec=AgentCheckpointDAL),
    )
    state = AgentState(event_id="evt-98", destination="Đà Nẵng", origin_city="Hà Nội", group_size=1)
    hotel_dto = _build_votable_hotel_stop_dto(
        state=state,
        hotel_result={
            "hotels": [
                {
                    "provider": "agoda",
                    "hotel_id": "999",
                    "name": "Sala Danang Beach Hotel",
                    "address": "36 Lâm Hoành, Đà Nẵng",
                    "lat": 16.0608,
                    "lng": 108.2452,
                    "price_per_night": 1400000,
                    "check_in_out_is_default": True,
                    "is_available": True,
                }
            ]
        },
        stop_date=date(2027, 1, 3),
        rooms_count=1,
        nights=2,
    )
    assert hotel_dto is not None

    msg = await runtime._compose_overview_logistics_chat_message(
        event_id="evt-98",
        state=state,
        overview_stops=[hotel_dto],
        confirmed_road_stop=None,
        recent_chat=["[Duong]: đi biển chill nhé"],
        user_id="user-1",
    )
    assert "Tổng Quan" in msg
    assert len(captured_requests) == 1
    assert captured_requests[0].tools == []  # strictly zero-tool 1-shot call

    # Truncated finish_reason='length' falls back cleanly instead of persisting half-written text
    model_mock.generate = AsyncMock(
        return_value=LlmResponse(
            content=[Message(role="assistant", content="Golden Lotus Grand Đ")],
            provider="deepseek",
            model="deepseek-chat",
            finish_reason="length",
        )
    )
    trunc_fallback = await runtime._compose_overview_logistics_chat_message(
        event_id="evt-98",
        state=state,
        overview_stops=[hotel_dto],
        confirmed_road_stop=None,
        recent_chat=[],
        user_id="user-1",
    )
    assert "Golden Lotus Grand Đ" not in trunc_fallback
    assert "Tổng Quan" in trunc_fallback and "14:00" in trunc_fallback

    # Fail-open fallback on model timeout/error (solo vs group + transparent 14:00/12:00 notice)
    model_mock.generate = AsyncMock(side_effect=RuntimeError("LLM timeout"))
    fallback_solo = await runtime._compose_overview_logistics_chat_message(
        event_id="evt-98",
        state=state,
        overview_stops=[hotel_dto],
        confirmed_road_stop=None,
        recent_chat=[],
        user_id="user-1",
    )
    assert "bạn" in fallback_solo
    assert "cả nhóm" not in fallback_solo
    assert "14:00" in fallback_solo and "12:00" in fallback_solo

    group_state = state.model_copy(update={"group_size": 4})
    fallback_group = await runtime._compose_overview_logistics_chat_message(
        event_id="evt-98",
        state=group_state,
        overview_stops=[hotel_dto],
        confirmed_road_stop=None,
        recent_chat=[],
        user_id="user-1",
    )
    assert "cả nhóm" in fallback_group and "Trưởng nhóm" in fallback_group


# ---------------------------------------------------------------------------
# Issue 99 — Preferences, Diversified Flight Buckets, & Stage 3 Rescheduling
# ---------------------------------------------------------------------------


def test_issue_99_rooms_airline_prefs_and_diversified_flight_buckets():
    # 1. update_trip_facts + hydrate_agent_state + Phase 1 AgentState Context
    tool = build_update_trip_facts_tool()
    st = AgentState(event_id="evt-99", destination="Đà Nẵng", group_size=4)
    res = tool.func(st, rooms_count=2, preferred_airline="Vietnam Airlines")
    assert res["updated_fields"]["rooms_count"] == 2
    assert res["updated_fields"]["preferred_airline"] == "Vietnam Airlines"

    snap = RoomContextSnapshot(
        event_id="evt-99",
        destination="Đà Nẵng",
        prep_state={"roomsCount": 2, "preferredAirline": "Vietnam Airlines"},
    )
    hydrated = AgentContextLoader.hydrate_agent_state(AgentState(event_id="evt-99"), snap)
    assert hydrated.user_desires["rooms_count"] == 2
    assert hydrated.user_desires["preferred_airline"] == "Vietnam Airlines"

    sm = TwoPhaseStateMachine(model=MagicMock())
    req = sm._build_llm_request(hydrated, [], [], [], "static")
    assert '"rooms_count":2' in req.instructions[1]
    assert '"preferred_airline":"Vietnam Airlines"' in req.instructions[1]

    # 2. Outbound diversification avoids 05:45/06:15/06:45 dawn clustering
    outbound_raw = [
        {"airlines": ["VietJet"], "departure_time": "05:45", "arrival_time": "07:10", "price_per_person": 900000},
        {"airlines": ["Vietravel"], "departure_time": "06:15", "arrival_time": "07:40", "price_per_person": 950000},
        {"airlines": ["VietJet"], "departure_time": "06:45", "arrival_time": "08:10", "price_per_person": 980000},
        {"airlines": ["Vietnam Airlines"], "departure_time": "09:30", "arrival_time": "10:55", "price_per_person": 1400000},
        {"airlines": ["Bamboo"], "departure_time": "11:00", "arrival_time": "12:25", "price_per_person": 1300000},
        {"airlines": ["Vietnam Airlines"], "departure_time": "14:20", "arrival_time": "15:45", "price_per_person": 1250000},
    ]
    out_div = _select_distinct_flight_candidates(outbound_raw, diversify_time_buckets=True, leg="outbound")
    assert [f["departure_time"] for f in out_div] == ["05:45", "11:00", "14:20"]

    # Preferred airline priority when >= 2 matching flights exist
    out_vna = _select_distinct_flight_candidates(
        outbound_raw, diversify_time_buckets=True, leg="outbound", preferred_airline="Vietnam Airlines"
    )
    assert all("Vietnam Airlines" in f["airlines"] for f in out_vna)
    assert [f["departure_time"] for f in out_vna] == ["09:30", "14:20"]

    # 3. Return diversification avoids 06:00 dawn return and spreads afternoon/evening
    return_raw = [
        {"airlines": ["VietJet"], "departure_time": "06:00", "arrival_time": "07:25", "price_per_person": 850000},
        {"airlines": ["VietJet"], "departure_time": "07:10", "arrival_time": "08:35", "price_per_person": 890000},
        {"airlines": ["Vietnam Airlines"], "departure_time": "13:15", "arrival_time": "14:40", "price_per_person": 1350000},
        {"airlines": ["Bamboo"], "departure_time": "16:30", "arrival_time": "17:55", "price_per_person": 1200000},
        {"airlines": ["Vietnam Airlines"], "departure_time": "20:00", "arrival_time": "21:25", "price_per_person": 1150000},
    ]
    ret_div = _select_distinct_flight_candidates(return_raw, diversify_time_buckets=True, leg="return")
    assert [f["departure_time"] for f in ret_div] == ["13:15", "16:30", "20:00"]


@pytest.mark.asyncio
async def test_issue_99_stage3_update_open_stop_flight_reschedule_and_candidate_times():
    flight_row = PlanStop(
        id="stop-out-fl",
        plan_id="plan-99",
        day_number=1,
        stop_date=date(2027, 1, 3),
        order_index=1,
        time_slot=TimeSlot.MORNING,
        start_time=datetime(2027, 1, 3, 6, 15, tzinfo=VN_TIMEZONE),
        end_time=datetime(2027, 1, 3, 7, 40, tzinfo=VN_TIMEZONE),
        duration_minutes=85,
        place_name="Vietravel Airlines (VU201) · 06:15–07:40",
        place_ref_id="flight-outbound-evt99-d1-1",
        address="Hà Nội → Đà Nẵng",
        category=StopCategory.TRANSPORT,
        lat=21.0285,
        lng=105.8542,
        estimated_cost=1200000.0,
        stop_status=StopStatus.VOTING_OPEN,
        metadata_={"overview_role": "outbound_flight", "slot_title": "Chọn chuyến bay đi (Hà Nội → Đà Nẵng)"},
    )
    fake_session = AsyncMock()

    class _FakeCM:
        async def __aenter__(self):
            return fake_session

        async def __aexit__(self, *args):
            return False

    verifier_mock = MagicMock()
    verifier_mock.verify_stop = AsyncMock(side_effect=AssertionError("MapVerifier must not run on TRANSPORT flight reschedule"))

    tool = build_update_open_stop_tool(lambda: _FakeCM(), map_verifier=verifier_mock)
    state = AgentState(
        event_id="evt-99",
        destination="Đà Nẵng",
        macro_locked=True,
        final_locked=False,
        phase=AgentPhase.MICRO_CURATION,
    )

    captured_kwargs = {}

    async def _fake_update_in_room(db, event_id, **kwargs):
        captured_kwargs.update(kwargs)
        return {
            "plan_id": "plan-99",
            "stop_id": "stop-out-fl",
            "day_number": 1,
            "order_index": 1,
            "overview_role": "outbound_flight",
        }

    with (
        patch("app.ai_agents.toolkits._load_active_db_stops", AsyncMock(return_value=(MagicMock(), [flight_row]))),
        patch.object(AgentPlanPersistenceService, "update_open_stop_in_room", AsyncMock(side_effect=_fake_update_in_room)),
    ):
        res = await tool(
            state,
            stop_id="stop-out-fl",
            start_time="2027-01-03T09:30:00+07:00",
            end_time="2027-01-03T10:55:00+07:00",
            time_slot="MORNING",
            place_name="Vietnam Airlines (VN167) · 09:30–10:55",
            place_ref_id="flight-outbound-evt99-d1-9",
            estimated_cost=1550000,
            candidate_options=[
                {
                    "place_name": "Vietnam Airlines (VN167) · 09:30–10:55",
                    "place_ref_id": "flight-outbound-evt99-d1-9",
                    "category": "TRANSPORT",
                    "estimated_cost": 1550000,
                    "start_time": "2027-01-03T09:30:00+07:00",
                    "end_time": "2027-01-03T10:55:00+07:00",
                    "duration_minutes": 85,
                },
                {
                    "place_name": "Bamboo Airways (QH103) · 10:40–12:05",
                    "place_ref_id": "flight-outbound-evt99-d1-10",
                    "category": "TRANSPORT",
                    "estimated_cost": 1420000,
                    "start_time": "2027-01-03T10:40:00+07:00",
                    "end_time": "2027-01-03T12:05:00+07:00",
                    "duration_minutes": 85,
                },
            ],
        )

    assert res["status"] == "updated"
    cands = captured_kwargs["candidate_options"]
    assert len(cands) == 2
    assert cands[0]["start_time"].startswith("2027-01-03T09:30:00+07:00")
    assert cands[1]["end_time"].startswith("2027-01-03T12:05:00+07:00")
    assert cands[1]["duration_minutes"] == 85
    assert state.user_desires["room_ui_broadcasts"][-1]["payload"]["overview_role"] == "outbound_flight"

    # add_stop_candidate_option also forwards optional start_time/end_time/duration_minutes
    add_tool = build_add_stop_candidate_option_tool(lambda: _FakeCM())
    captured_add = {}

    async def _fake_add(db, event_id, **kwargs):
        captured_add.update(kwargs)
        return {
            "plan_id": "plan-99",
            "stop_id": "stop-out-fl",
            "day_number": 1,
            "overview_role": "outbound_flight",
            "added_candidate_id": "cand-new",
            "reopened": False,
        }

    with patch.object(AgentPlanPersistenceService, "add_stop_candidate_option_in_room", AsyncMock(side_effect=_fake_add)):
        add_res = await add_tool(
            state,
            stop_id="stop-out-fl",
            place_name="VietJet Air (VJ511) · 11:20–12:45",
            place_ref_id="flight-outbound-evt99-d1-11",
            category="TRANSPORT",
            estimated_cost=1250000,
            start_time="2027-01-03T11:20:00+07:00",
            end_time="2027-01-03T12:45:00+07:00",
            duration_minutes=85,
        )
    assert add_res["status"] == "added"
    assert captured_add["start_time"].strftime("%H:%M") == "11:20"
    assert captured_add["duration_minutes"] == 85


# ---------------------------------------------------------------------------
# Issue 100 — Parallel Stage 3 Overview Seeding, Idempotent Anchors & Gap Cursor
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_100_parallel_overview_seeding_cases_and_guard():
    dal_mock = MagicMock(spec=AgentCheckpointDAL)
    saved_states = []

    async def _fake_save(st, metadata=None):
        saved_states.append(st)
        return SimpleNamespace(version=len(saved_states), phase=st.phase)

    dal_mock.save_checkpoint = AsyncMock(side_effect=_fake_save)

    model_mock = MagicMock()
    model_mock.generate = AsyncMock(
        return_value=LlmResponse(
            content=[Message(role="assistant", content="Đã chuẩn bị xong các lựa chọn trên tab Tổng Quan nhé!")],
            provider="deepseek",
            model="deepseek-chat",
            usage_metadata={"input_tokens": 200, "output_tokens": 30},
        )
    )
    persistence_mock = MagicMock(spec=AgentPlanPersistenceService)
    persistence_mock.append_curated_stop_to_plan = AsyncMock(
        side_effect=lambda db, eid, st, dto, plan_id=None: (
            SimpleNamespace(id=plan_id or "plan-100"),
            SimpleNamespace(id=f"db-{dto.place_ref_id}"),
        )
    )
    persistence_mock.persist_agent_chat_reply = AsyncMock(
        return_value=SimpleNamespace(id="chat-msg-100")
    )

    class _FakeCM:
        async def __aenter__(self):
            s = AsyncMock()
            s.add = MagicMock()
            return s

        async def __aexit__(self, *args):
            return False

    runtime = AgentWorkerRuntime(
        model=model_mock,
        checkpoint_dal=dal_mock,
        plan_persistence=persistence_mock,
        session_factory=lambda: _FakeCM(),
    )

    fake_out_route = {
        "origin_city": "Hà Nội",
        "destination": "Đà Nẵng",
        "transport_mode": "FLIGHT",
        "distance_km": 605.0,
        "duration_minutes": 175,
        "origin_lat": 21.0285,
        "origin_lng": 105.8542,
        "flight_candidates": [
            {"airlines": ["Vietravel"], "flight_numbers": ["VU201"], "departure_date": "2027-01-03", "departure_time": "06:15", "arrival_date": "2027-01-03", "arrival_time": "07:40", "duration_minutes": 85, "stops": 0, "price_per_person": 1200000, "price": 2400000},
            {"airlines": ["Vietnam Airlines"], "flight_numbers": ["VN167"], "departure_date": "2027-01-03", "departure_time": "09:30", "arrival_date": "2027-01-03", "arrival_time": "10:55", "duration_minutes": 85, "stops": 0, "price_per_person": 1500000, "price": 3000000},
        ],
    }
    fake_ret_route = {
        "origin_city": "Đà Nẵng",
        "destination": "Hà Nội",
        "transport_mode": "FLIGHT",
        "distance_km": 605.0,
        "duration_minutes": 175,
        "origin_lat": 16.0544,
        "origin_lng": 108.2022,
        "flight_candidates": [
            {"airlines": ["Bamboo"], "flight_numbers": ["QH106"], "departure_date": "2027-01-05", "departure_time": "14:00", "arrival_date": "2027-01-05", "arrival_time": "15:25", "duration_minutes": 85, "stops": 0, "price_per_person": 1300000, "price": 2600000},
            {"airlines": ["Vietnam Airlines"], "flight_numbers": ["VN178"], "departure_date": "2027-01-05", "departure_time": "17:00", "arrival_date": "2027-01-05", "arrival_time": "18:25", "duration_minutes": 85, "stops": 0, "price_per_person": 1450000, "price": 2900000},
        ],
    }
    fake_hotels = {
        "source": "hotel_api",
        "hotels": [
            {"provider": "agoda", "hotel_id": "101", "name": "Sala Danang Beach Hotel", "address": "36 Lâm Hoành", "lat": 16.0608, "lng": 108.2452, "price_per_night": 1400000, "check_in_out_is_default": True, "is_available": True},
            {"provider": "google_hotels", "hotel_id": "102", "name": "HAIAN Beach Hotel", "address": "278 Võ Nguyên Giáp", "lat": 16.0580, "lng": 108.2465, "price_per_night": 1600000, "check_in_time": "14:00", "check_out_time": "12:00", "check_in_out_is_default": False, "is_available": True},
        ],
    }

    # Case A: 3D2N Hà Nội -> Đà Nẵng flight trip -> 3 votable overview cards
    flight_trip_state = AgentState(
        event_id="evt-danang-3d2n",
        origin_city="Hà Nội",
        destination="Đà Nẵng",
        scope=EventScope.VACATION,
        start_date=date(2027, 1, 3),
        end_date=date(2027, 1, 5),
        group_size=2,
        macro_locked=True,
        phase=AgentPhase.MICRO_CURATION,
        transit_info=TransitInfoDTO(transit_mode="FLIGHT", is_prebooked=False),
        daily_themes=[
            DailyThemeDTO(day=1, theme="Biển Mỹ Khê"),
            DailyThemeDTO(day=2, theme="Bán đảo Sơn Trà"),
            DailyThemeDTO(day=3, theme="Chợ Hàn & về"),
        ],
    )
    dal_mock.recover_or_initialize_state = AsyncMock(return_value=(flight_trip_state, True))
    runtime._hydrate_state_from_db = AsyncMock(return_value=flight_trip_state)

    with (
        patch("app.worker._precompute_intercity_departure_route", AsyncMock(return_value=fake_out_route)),
        patch("app.worker._precompute_intercity_return_route", AsyncMock(return_value=fake_ret_route)),
        patch("app.worker.ExternalTravelService.search_hotels_live", AsyncMock(return_value=fake_hotels)),
    ):
        res_a = await runtime._execute_curate_next_stop(
            event_id="evt-danang-3d2n",
            task_type="CURATE_NEXT_STOP",
            payload={},
            plan_id="plan-100",
            user_id="host-1",
            raw_content="",
            tracker=MagicMock(ttft_ms=10, finish=lambda: 120),
        )

    assert res_a["action"] == "overview_logistics_curated"
    assert res_a["open_overview_tab"] is True
    assert res_a["overview_stops_count"] == 3
    assert res_a["chat_message_id"] == "chat-msg-100"
    roles_a = [s.metadata.get("overview_role") for s in saved_states[-1].plan_stops]
    assert roles_a == ["outbound_flight", "return_flight", "hotel_booking"]
    assert "hotel_candidates_meta" in saved_states[-1].plan_stops[2].metadata

    # Open Overview Guard: calling CURATE_NEXT_STOP while overview stops are still VOTING_OPEN returns pending guidance
    runtime._hydrate_state_from_db = AsyncMock(return_value=saved_states[-1])
    res_guard = await runtime._execute_curate_next_stop(
        event_id="evt-danang-3d2n",
        task_type="CURATE_NEXT_STOP",
        payload={},
        plan_id="plan-100",
        user_id="host-1",
        raw_content="",
        tracker=MagicMock(ttft_ms=10, finish=lambda: 20),
    )
    assert res_guard["action"] == "overview_logistics_pending"
    assert res_guard["open_overview_tab"] is True

    # Case B: 2D1N Hà Nội -> Tam Đảo motorbike road trip -> confirmed Day 1 road departure + 1 votable hotel card
    road_trip_state = AgentState(
        event_id="evt-tamdao-2d1n",
        origin_city="Hà Nội",
        destination="Tam Đảo",
        scope=EventScope.VACATION,
        start_date=date(2027, 1, 3),
        end_date=date(2027, 1, 4),
        group_size=2,
        macro_locked=True,
        phase=AgentPhase.MICRO_CURATION,
        transit_info=TransitInfoDTO(transit_mode="NONE", carrier_hint="xe máy tự có"),
        daily_themes=[DailyThemeDTO(day=1, theme="Lên núi"), DailyThemeDTO(day=2, theme="Săn mây")],
    )
    fake_road_route = {
        "origin_city": "Hà Nội",
        "destination": "Tam Đảo",
        "transport_mode": "MOTORBIKE",
        "distance_km": 75.0,
        "duration_minutes": 105,
        "duration_text": "1 giờ 45 phút",
        "origin_lat": 21.0285,
        "origin_lng": 105.8542,
    }
    dal_mock.recover_or_initialize_state = AsyncMock(return_value=(road_trip_state, True))
    runtime._hydrate_state_from_db = AsyncMock(return_value=road_trip_state)

    with (
        patch("app.worker._precompute_intercity_departure_route", AsyncMock(return_value=fake_road_route)),
        patch("app.worker.ExternalTravelService.search_hotels_live", AsyncMock(return_value=fake_hotels)),
    ):
        res_b = await runtime._execute_curate_next_stop(
            event_id="evt-tamdao-2d1n",
            task_type="CURATE_NEXT_STOP",
            payload={},
            plan_id="plan-road",
            user_id="host-1",
            raw_content="",
            tracker=MagicMock(ttft_ms=10, finish=lambda: 90),
        )
    assert res_b["action"] == "overview_logistics_curated"
    assert res_b["overview_stops_count"] == 1
    road_stops = saved_states[-1].plan_stops
    assert len(road_stops) == 2
    assert road_stops[0].category == StopCategory.TRANSPORT
    assert road_stops[0].stop_status == StopStatus.SELECTED_AFTER_VOTE
    assert road_stops[1].metadata.get("overview_role") == "hotel_booking"
    assert road_stops[1].stop_status == StopStatus.VOTING_OPEN

    # Case C: 1-day DAY_HANGOUT skips overview seeding completely (zero hotel/flight overview calls)
    hangout_state = AgentState(
        event_id="evt-hangout-1d",
        destination="Hà Nội",
        scope=EventScope.DAY_HANGOUT,
        start_date=date(2027, 1, 3),
        end_date=date(2027, 1, 3),
        group_size=3,
        macro_locked=True,
        phase=AgentPhase.MICRO_CURATION,
        daily_themes=[DailyThemeDTO(day=1, theme="Food tour phố cổ")],
    )
    dal_mock.recover_or_initialize_state = AsyncMock(return_value=(hangout_state, True))
    runtime._hydrate_state_from_db = AsyncMock(return_value=hangout_state)
    hotel_spy = AsyncMock()
    with (
        patch("app.worker.ExternalTravelService.search_hotels_live", hotel_spy),
        patch(
            "app.worker.TwoPhaseStateMachine.run",
            AsyncMock(
                return_value=SimpleNamespace(
                    state=hangout_state,
                    output="Cần thêm thông tin",
                    status="awaiting_user_input",
                    pending_question="Bạn muốn ăn sáng lúc mấy giờ?",
                    missing_fields=[],
                    suggested_options=[],
                    error_message=None,
                    usage_records=[],
                    agent_trace=[],
                )
            ),
        ),
        patch("app.worker.publish_room_event", AsyncMock()),
    ):
        res_c = await runtime._execute_curate_next_stop(
            event_id="evt-hangout-1d",
            task_type="CURATE_NEXT_STOP",
            payload={},
            plan_id="plan-1d",
            user_id="host-1",
            raw_content="",
            tracker=MagicMock(ttft_ms=10, finish=lambda: 50),
        )
    hotel_spy.assert_not_called()
    assert res_c.get("action") != "overview_logistics_curated"


@pytest.mark.asyncio
async def test_issue_100_order_independent_idempotent_anchors_and_reopen_cleanup():
    async def _run_lock_sequence(lock_order: list[str], flight_start_hm=(6, 15), flight_end_hm=(7, 40)):
        ev_row = Event(
            id="evt-sync",
            name="Đà Nẵng 3N2Đ",
            start_date=datetime(2027, 1, 3, 0, 0, tzinfo=timezone.utc),
            end_date=datetime(2027, 1, 5, 23, 59, tzinfo=timezone.utc),
        )
        plan_row = Plan(
            id="plan-sync",
            event_id="evt-sync",
            title="Đà Nẵng 3N2Đ",
            macro_roadmap=[{"day": 1, "theme": "D1"}, {"day": 2, "theme": "D2"}, {"day": 3, "theme": "D3"}],
        )
        flight_stop = PlanStop(
            id="stop-out",
            plan_id="plan-sync",
            day_number=1,
            stop_date=date(2027, 1, 3),
            order_index=1,
            place_name="VU201",
            place_ref_id="flight-out-1",
            category=StopCategory.TRANSPORT,
            start_time=datetime(2027, 1, 3, flight_start_hm[0], flight_start_hm[1], tzinfo=VN_TIMEZONE),
            end_time=datetime(2027, 1, 3, flight_end_hm[0], flight_end_hm[1], tzinfo=VN_TIMEZONE),
            stop_status=StopStatus.VOTING_OPEN,
            metadata_={"overview_role": "outbound_flight"},
        )
        hotel_stop = PlanStop(
            id="stop-hotel",
            plan_id="plan-sync",
            day_number=1,
            stop_date=date(2027, 1, 3),
            order_index=2,
            place_name="Sala Danang Beach Hotel",
            place_ref_id="agoda:101",
            address="36 Lâm Hoành",
            lat=16.0608,
            lng=108.2452,
            category=StopCategory.HOTEL,
            start_time=datetime(2027, 1, 3, 14, 0, tzinfo=VN_TIMEZONE),
            end_time=datetime(2027, 1, 3, 15, 0, tzinfo=VN_TIMEZONE),
            stop_status=StopStatus.VOTING_OPEN,
            selected_candidate_id="cand-h1",
            metadata_={
                "overview_role": "hotel_booking",
                "slot_title": "Chọn chỗ lưu trú",
                "hotel_candidates_meta": {
                    "cand-h1": {
                        "place_ref_id": "agoda:101",
                        "check_in_time": "14:00",
                        "check_out_time": "12:00",
                        "check_in_out_is_default": True,
                        "amenities": ["Hồ bơi", "Wi-Fi"],
                    },
                    "cand-h2": {
                        "place_ref_id": "google_hotels:202",
                        "check_in_time": "15:00",
                        "check_out_time": "11:00",
                        "check_in_out_is_default": False,
                        "amenities": ["Spa"],
                    },
                },
            },
        )
        live_stops = [flight_stop, hotel_stop]

        def _make_db():
            db = AsyncMock()
            db.add = MagicMock(side_effect=lambda obj: live_stops.append(obj))
            db.delete = AsyncMock(side_effect=lambda obj: live_stops.remove(obj) if obj in live_stops else None)

            async def _exec(stmt):
                res = MagicMock()
                sql_str = str(stmt)
                if "events" in sql_str:
                    res.scalar_one_or_none.return_value = ev_row
                else:
                    res.scalars.return_value.all.return_value = list(live_stops)
                return res

            db.execute = AsyncMock(side_effect=_exec)
            return db

        now = datetime.now(timezone.utc)
        for step in lock_order:
            target = flight_stop if step == "flight" else hotel_stop
            target.stop_status = StopStatus.SELECTED_AFTER_VOTE
            await _sync_overview_logistics_anchors(
                _make_db(), event_id="evt-sync", plan=plan_row, locked_stop=target, now=now
            )
        return live_stops, flight_stop, hotel_stop, _make_db, plan_row

    # 1. Flight -> Hotel vs Hotel -> Flight produce identical anchors!
    stops_fh, _, hotel_fh, _, _ = await _run_lock_sequence(["flight", "hotel"])
    stops_hf, fl_hf, hotel_hf, make_db_hf, plan_hf = await _run_lock_sequence(["hotel", "flight"])

    for label, stops_list, h_stop in [("F->H", stops_fh, hotel_fh), ("H->F", stops_hf, hotel_hf)]:
        lugs = [s for s in stops_list if is_luggage_drop_stop(s.metadata_)]
        cos = [s for s in stops_list if is_fixed_checkout_stop(s.metadata_)]
        assert len(lugs) == 1, f"{label} must have exactly 1 luggage drop"
        assert len(cos) == 1, f"{label} must have exactly 1 checkout"
        # Issue 109: Flight arrival (07:40) + 25m deplane + 30m default transfer = 08:35 luggage drop
        assert lugs[0].start_time.astimezone(VN_TIMEZONE).strftime("%H:%M") == "08:35"
        assert lugs[0].end_time.astimezone(VN_TIMEZONE).strftime("%H:%M") == "09:05"
        assert lugs[0].estimated_cost == 0.0
        assert cos[0].day_number == 3
        assert cos[0].end_time.astimezone(VN_TIMEZONE).strftime("%H:%M") == "12:00"
        assert cos[0].estimated_cost == 0.0
        assert "14:00" in (h_stop.note or "") and "lễ tân" in (h_stop.note or "").lower()

    # 2. Re-lock hotel with Candidate #2 (verified 15:00/11:00) -> updates in place, ZERO duplicates!
    hotel_hf.selected_candidate_id = "cand-h2"
    hotel_hf.place_name = "HAIAN Beach Hotel"
    hotel_hf.place_ref_id = "google_hotels:202"
    await _sync_overview_logistics_anchors(
        make_db_hf(), event_id="evt-sync", plan=plan_hf, locked_stop=hotel_hf, now=datetime.now(timezone.utc)
    )
    assert len([s for s in stops_hf if is_luggage_drop_stop(s.metadata_)]) == 1
    assert len([s for s in stops_hf if is_fixed_checkout_stop(s.metadata_)]) == 1
    assert hotel_hf.start_time.astimezone(VN_TIMEZONE).strftime("%H:%M") == "15:00"
    co_updated = next(s for s in stops_hf if is_fixed_checkout_stop(s.metadata_))
    assert co_updated.place_name == "HAIAN Beach Hotel"
    assert co_updated.end_time.astimezone(VN_TIMEZONE).strftime("%H:%M") == "11:00"

    # 3. Reopen flight and switch to afternoon arrival (13:00–14:25) -> removes stale luggage drop & shifts check-in past transfer (15:20)!
    fl_hf.start_time = datetime(2027, 1, 3, 13, 0, tzinfo=VN_TIMEZONE)
    fl_hf.end_time = datetime(2027, 1, 3, 14, 25, tzinfo=VN_TIMEZONE)
    await _sync_overview_logistics_anchors(
        make_db_hf(), event_id="evt-sync", plan=plan_hf, locked_stop=fl_hf, now=datetime.now(timezone.utc)
    )
    assert len([s for s in stops_hf if is_luggage_drop_stop(s.metadata_)]) == 0
    assert hotel_hf.start_time.astimezone(VN_TIMEZONE).strftime("%H:%M") == "15:20"


@pytest.mark.asyncio
async def test_issue_100_gap_aware_cursor_and_commit_next_stop_before_checkin_and_airport_buffer():
    state = AgentState(
        event_id="evt-gap",
        origin_city="Hà Nội",
        destination="Đà Nẵng",
        scope=EventScope.VACATION,
        start_date=date(2027, 1, 3),
        end_date=date(2027, 1, 5),
        group_size=2,
        macro_locked=True,
        phase=AgentPhase.MICRO_CURATION,
        total_budget=Decimal("10000000"),
        daily_themes=[
            DailyThemeDTO(day=1, theme="Biển Mỹ Khê"),
            DailyThemeDTO(day=2, theme="Sơn Trà"),
            DailyThemeDTO(day=3, theme="Chợ Hàn & về"),
        ],
    )
    out_fl = _make_stop(
        day_number=1, order_index=1, start_hm=(6, 15), end_hm=(7, 40),
        place_name="VU201 · 06:15–07:40", place_ref_id="flight-out-1",
        category=StopCategory.TRANSPORT, metadata={"overview_role": "outbound_flight"},
    )
    lug_drop = _make_stop(
        day_number=1, order_index=2, start_hm=(8, 10), end_hm=(8, 40),
        place_name="Sala Danang Beach Hotel", place_ref_id="agoda:101",
        category=StopCategory.HOTEL, estimated_cost=Decimal("0"),
        slot_title="Gửi hành lý tại khách sạn",
        metadata={"fixed_anchor": True, "is_luggage_drop": True},
    )
    hotel_ci = _make_stop(
        day_number=1, order_index=3, start_hm=(14, 0), end_hm=(15, 0),
        place_name="Sala Danang Beach Hotel", place_ref_id="agoda:101",
        category=StopCategory.HOTEL, estimated_cost=Decimal("2800000"),
        slot_title="Nhận phòng & nghỉ ngơi",
        metadata={"overview_role": "hotel_booking", "check_in_time": "14:00", "check_out_time": "12:00"},
    )
    day3_co = _make_stop(
        day_number=3, order_index=1, stop_date=date(2027, 1, 5), start_hm=(11, 0), end_hm=(12, 0),
        place_name="Sala Danang Beach Hotel", place_ref_id="agoda:101",
        category=StopCategory.HOTEL, estimated_cost=Decimal("0"),
        slot_title="Trả phòng & dọn đồ",
        metadata={"fixed_anchor": True, "is_hotel_checkout": True},
    )
    day3_ret = _make_stop(
        day_number=3, order_index=2, stop_date=date(2027, 1, 5), start_hm=(17, 0), end_hm=(18, 25),
        place_name="VN178 · 17:00–18:25", place_ref_id="flight-ret-1",
        category=StopCategory.TRANSPORT, estimated_cost=Decimal("1450000"),
        metadata={"overview_role": "return_flight"},
    )
    base_stops = [out_fl, lug_drop, hotel_ci, day3_co, day3_ret]

    # 1. Cursor targets Day 1 gap 08:40 -> 14:00 (NEVER skips to 15:00 and NEVER jumps to Day 3!)
    t1 = _compute_next_slot_target(state, base_stops)
    assert t1["target_day"] == 1
    assert t1["min_start_time_vn"] == "2027-01-03T08:40:00+07:00"
    assert t1["max_end_time_vn"] == "2027-01-03T14:00:00+07:00"
    assert t1["anchor_stop"]["place_name"] == "Sala Danang Beach Hotel"

    # 2. commit_next_stop ACCEPTS Day 1 breakfast at 09:00-10:00 BEFORE the 14:00 hotel check-in!
    st_commit = state.model_copy(update={"plan_stops": list(base_stops)})
    verifier_mock = MagicMock()
    verifier_mock.verify_stop = AsyncMock(
        side_effect=lambda stop, destination=None: MagicMock(
            is_verified=True,
            apply_to_stop=lambda s: s,
        )
    )
    commit_tool = build_commit_next_stop_tool(map_verifier=verifier_mock)
    bf_res = await commit_tool(
        st_commit,
        output={
            "summary": "Ăn sáng gần khách sạn",
            "stop": {
                "day_number": 1,
                "stop_date": "2027-01-03",
                "time_slot": "MORNING",
                "order_index": 3,
                "start_time": "2027-01-03T09:00:00+07:00",
                "end_time": "2027-01-03T10:00:00+07:00",
                "duration_minutes": 60,
                "slot_title": "Ăn sáng địa phương",
                "place_name": "Mì Quảng Bà Mua",
                "place_ref_id": "ChIJMiQuangBaMua00001",
                "address": "19 Trần Bình Trọng, Đà Nẵng",
                "category": "RESTAURANT",
                "lat": 16.0615,
                "lng": 108.2440,
                "estimated_cost": 100000,
            },
            "is_day_complete": False,
            "is_itinerary_complete": False,
        },
    )
    assert bf_res["status"] == "committed"

    # 3. Once morning/lunch fills up to 13:15 (< 60m left before 14:00), cursor cleanly steps over 14:00-15:00!
    lunch = _make_stop(
        day_number=1, order_index=4, start_hm=(12, 0), end_hm=(13, 15),
        place_name="Bánh Tráng Thịt Heo", place_ref_id="ChIJBanhTrang01",
    )
    t_after_lunch = _compute_next_slot_target(state, [*base_stops, lunch])
    assert t_after_lunch["target_day"] == 1
    assert t_after_lunch["min_start_time_vn"] == "2027-01-03T15:00:00+07:00"
    assert t_after_lunch["max_end_time_vn"] is None

    # 4. On Day 3: morning window before 11:00 checkout, then afternoon window 12:00 -> 15:30 (90m airport buffer)
    t_d3_morn = _compute_next_slot_target(state, base_stops, target_day_hint=3)
    assert t_d3_morn["target_day"] == 3
    assert t_d3_morn["min_start_time_vn"] is None
    assert t_d3_morn["max_end_time_vn"] == "2027-01-05T11:00:00+07:00"
    assert t_d3_morn["needs_return_transit"] is False

    d3_morn_stop = _make_stop(
        day_number=3, order_index=1, stop_date=date(2027, 1, 5), start_hm=(8, 30), end_hm=(10, 15),
        place_name="Chợ Hàn", place_ref_id="ChIJChoHan001", category=StopCategory.SHOPPING,
    )
    t_d3_aft = _compute_next_slot_target(state, [*base_stops, d3_morn_stop], target_day_hint=3)
    assert t_d3_aft["min_start_time_vn"] == "2027-01-05T12:00:00+07:00"
    assert t_d3_aft["max_end_time_vn"] == "2027-01-05T15:30:00+07:00"

    # commit_next_stop REJECTS a Day 3 stop violating the 90-minute airport check-in buffer (ending at 16:00 > 15:30)
    with pytest.raises(ValueError, match="90-minute airport check-in buffer"):
        await commit_tool(
            st_commit,
            output={
                "summary": "Cafe chiều muộn quá sát giờ bay",
                "stop": {
                    "day_number": 3,
                    "stop_date": "2027-01-05",
                    "time_slot": "AFTERNOON",
                    "order_index": 3,
                    "start_time": "2027-01-05T14:30:00+07:00",
                    "end_time": "2027-01-05T16:00:00+07:00",
                    "duration_minutes": 90,
                    "slot_title": "Cà phê chiều",
                    "place_name": "43 Factory Coffee",
                    "place_ref_id": "ChIJ43FactoryCoffee01",
                    "address": "Đà Nẵng",
                    "category": "CAFE",
                    "lat": 16.0605,
                    "lng": 108.2455,
                    "estimated_cost": 120000,
                },
                "is_day_complete": False,
                "is_itinerary_complete": False,
            },
        )

    # 5. Post-overview-completion nudge copy respects solo vs group
    fake_locked = PlanStop(
        id=str(uuid.uuid4()),
        plan_id="plan-gap",
        day_number=1,
        place_name="Sala Danang Beach Hotel",
        start_time=datetime(2027, 1, 3, 14, 0, tzinfo=VN_TIMEZONE),
        end_time=datetime(2027, 1, 3, 15, 0, tzinfo=VN_TIMEZONE),
    )
    solo_nudge = build_post_lock_discussion_nudge(
        fake_locked, group_size=1, overview_logistics_completed=True
    )
    group_nudge = build_post_lock_discussion_nudge(
        fake_locked, group_size=3, overview_logistics_completed=True
    )
    assert "Tổng Quan" in solo_nudge and "Ngày 1" in solo_nudge and "cả nhóm" not in solo_nudge.lower()
    assert "Tổng Quan" in group_nudge and "cả nhóm" in group_nudge.lower()
