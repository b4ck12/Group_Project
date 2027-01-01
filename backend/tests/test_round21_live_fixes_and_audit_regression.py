"""Regression tests for Round 21 — Live Test Findings & Audit FIX-BROKEN Backlog (Issues 101-112)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.ai_agents.context_loader import AgentContextLoader
from app.ai_agents.grounding.geo_clustering import (
    GeoClusteringService,
    _derive_osrm_transit_fields,
    estimate_hop_metrics,
)
from app.ai_agents.model_abstraction import LlmRequest, LlmResponse, Message, ToolCall
from app.ai_agents.persistence import AgentPlanPersistenceService
from app.ai_agents.state import (
    AgentPhase,
    AgentState,
    BudgetBreakdownDTO,
    DailyThemeDTO,
    PlaceStopDTO,
    TransitInfoDTO,
)
from app.ai_agents.state_machine import TwoPhaseStateMachine, VN_TIMEZONE
from app.ai_agents.toolkits import build_insert_plan_stop_tool, build_remove_open_stop_tool
from app.ai_agents.tools import FunctionTool
from app.core.database import Base, get_db
from app.main import app
from app.api.v1.dependencies import require_host
from app.models.enums import (
    BudgetTier,
    ChatMessageType,
    EventRole,
    EventScope,
    PlanStatus,
    StopCategory,
    StopStatus,
    TimeSlot,
    TransportMode,
)
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.room_state import RoomLiveState
from app.models.stop import PlanStop
from app.models.user import User
from app.models.vote import PlanVote
from app.services.filter_service import FilterDecision, InputFilterService
from app.services.flight_service import (
    FlightService,
    is_hub_transfer_destination,
    resolve_airport_iata,
)
from app.services.vote_service import (
    _estimate_arrival_to_hotel_transfer_minutes,
    _sync_overview_logistics_anchors,
)
from app.worker import (
    _build_votable_flight_stop_dto,
    _build_votable_hotel_stop_dto,
    _build_schedule_context,
    _precompute_intercity_departure_route,
    resolve_qa_stage,
)


async def _make_sqlite_session_factory():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        future=True,
        execution_options={"schema_translate_map": {"core": None, "checkpoints": None}},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return engine, factory


# ---------------------------------------------------------------------------
# Issue 101: Stage 3 Single-Stop Removal (Persistence, AI Tool, Host API)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_101_remove_open_stop_and_host_delete_endpoint():
    engine, factory = await _make_sqlite_session_factory()
    event_id = str(uuid.uuid4())
    host_id = str(uuid.uuid4())
    plan_id = str(uuid.uuid4())
    stop_anchor_id = str(uuid.uuid4())
    stop_confirmed_id = str(uuid.uuid4())
    stop_open_id = str(uuid.uuid4())
    stop_after_id = str(uuid.uuid4())

    try:
        async with factory() as db:
            db.add(User(id=host_id, email="host101@test.dev", full_name="Host 101", password_hash="x"))
            db.add(
                Event(
                    id=event_id,
                    name="Da Nang Trip",
                    destination="Đà Nẵng",
                    scope=EventScope.VACATION,
                    start_date=datetime(2027, 1, 9, tzinfo=timezone.utc),
                    end_date=datetime(2027, 1, 10, tzinfo=timezone.utc),
                    macro_locked=True,
                    final_locked=False,
                    created_by=host_id,
                )
            )
            host_member = EventMember(
                id=str(uuid.uuid4()),
                event_id=event_id,
                user_id=host_id,
                role=EventRole.HOST,
            )
            db.add(host_member)
            db.add(
                Plan(
                    id=plan_id,
                    event_id=event_id,
                    version_number=1,
                    title="Đà Nẵng 2N1Đ",
                    status=PlanStatus.VOTING,
                    is_active=True,
                    is_ai_generated=True,
                    macro_roadmap=[{"day": 1, "theme": "Biển Mỹ Khê"}],
                )
            )
            db.add_all(
                [
                    PlanStop(
                        id=stop_anchor_id,
                        plan_id=plan_id,
                        day_number=1,
                        stop_date=date(2027, 1, 9),
                        time_slot=TimeSlot.MORNING,
                        order_index=1,
                        place_name="VN169 HAN -> DAD",
                        place_ref_id="flight-out-1",
                        category=StopCategory.TRANSPORT,
                        start_time=datetime(2027, 1, 9, 8, 0, tzinfo=VN_TIMEZONE),
                        end_time=datetime(2027, 1, 9, 9, 30, tzinfo=VN_TIMEZONE),
                        stop_status=StopStatus.SELECTED_AFTER_VOTE,
                        metadata_={"overview_role": "outbound_flight", "slot_title": "Chuyến bay đi"},
                    ),
                    PlanStop(
                        id=stop_confirmed_id,
                        plan_id=plan_id,
                        day_number=1,
                        stop_date=date(2027, 1, 9),
                        time_slot=TimeSlot.AFTERNOON,
                        order_index=2,
                        place_name="Bãi biển Mỹ Khê",
                        place_ref_id="ChIJmykhe1234567890",
                        category=StopCategory.ATTRACTION,
                        start_time=datetime(2027, 1, 9, 15, 0, tzinfo=VN_TIMEZONE),
                        end_time=datetime(2027, 1, 9, 17, 0, tzinfo=VN_TIMEZONE),
                        stop_status=StopStatus.SELECTED_AFTER_VOTE,
                        metadata_={"slot_title": "Tắm biển"},
                    ),
                    PlanStop(
                        id=stop_open_id,
                        plan_id=plan_id,
                        day_number=1,
                        stop_date=date(2027, 1, 9),
                        time_slot=TimeSlot.EVENING,
                        order_index=3,
                        place_name="Hải sản Bé Mặn",
                        place_ref_id="ChIJbeman1234567890",
                        category=StopCategory.RESTAURANT,
                        start_time=datetime(2027, 1, 9, 18, 0, tzinfo=VN_TIMEZONE),
                        end_time=datetime(2027, 1, 9, 19, 30, tzinfo=VN_TIMEZONE),
                        stop_status=StopStatus.VOTING_OPEN,
                        metadata_={"slot_title": "Ăn tối hải sản"},
                    ),
                    PlanStop(
                        id=stop_after_id,
                        plan_id=plan_id,
                        day_number=1,
                        stop_date=date(2027, 1, 9),
                        time_slot=TimeSlot.EVENING,
                        order_index=4,
                        place_name="Cầu Rồng Đà Nẵng",
                        place_ref_id="ChIJcaurong12345678",
                        category=StopCategory.ATTRACTION,
                        start_time=datetime(2027, 1, 9, 20, 0, tzinfo=VN_TIMEZONE),
                        end_time=datetime(2027, 1, 9, 21, 0, tzinfo=VN_TIMEZONE),
                        stop_status=StopStatus.VOTING_OPEN,
                        metadata_={"slot_title": "Dạo cầu Rồng"},
                    ),
                ]
            )
            await db.flush()
            db.add(
                PlanVote(
                    id=str(uuid.uuid4()),
                    stop_id=stop_open_id,
                    user_id=host_id,
                    candidate_id="cand-1",
                )
            )
            await db.commit()

        # Verify Stage 3 QA exposes remove_open_stop
        stage_id, _instr, allowed_tools = resolve_qa_stage(
            AgentState(event_id=event_id, macro_locked=True, final_locked=False, phase=AgentPhase.MICRO_CURATION)
        )
        assert stage_id == "stage3_detailed"
        assert "remove_open_stop" in allowed_tools

        tool = build_remove_open_stop_tool(factory)
        state = AgentState(event_id=event_id, macro_locked=True, final_locked=False, phase=AgentPhase.MICRO_CURATION)

        # 1. Protected overview anchor cannot be deleted
        with pytest.raises(ValueError, match="protected trip logistics anchor"):
            await tool.func(state, stop_id=stop_anchor_id)

        # 2. Confirmed stop cannot be deleted by AI tool (allow_confirmed=False)
        with pytest.raises(ValueError, match="already confirmed"):
            await tool.func(state, stop_id=stop_confirmed_id)

        # 3. Open stop CAN be deleted by AI tool; dependent votes cleaned & remaining stops re-indexed 1..N
        res = await tool.func(state, stop_id=stop_open_id, reason="Nhóm muốn bỏ bữa này")
        assert res["status"] == "removed"
        assert res["removed_stop_id"] == stop_open_id
        assert res["remaining_day_stops_count"] == 3
        assert [s["order_index"] for s in res["day_order"]] == [1, 2, 3]
        assert res["day_order"][2]["stop_id"] == stop_after_id

        # 4. Host DELETE endpoint CAN delete a confirmed non-anchor stop
        async def override_get_db():
            async with factory() as session:
                yield session

        async def override_host():
            return EventMember(id="m1", event_id=event_id, user_id=host_id, role=EventRole.HOST)

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[require_host] = override_host
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.delete(
                    f"/api/v1/events/{event_id}/plans/{plan_id}/stops/{stop_confirmed_id}"
                )
                assert resp.status_code == 200, resp.text
                body = resp.json()
                assert body["status"] == "deleted"
                assert body["removed_stop_id"] == stop_confirmed_id
                assert body["remaining_day_stops_count"] == 2
                # Protected overview anchor still rejected with HTTP 400
                resp_anchor = await client.delete(
                    f"/api/v1/events/{event_id}/plans/{plan_id}/stops/{stop_anchor_id}"
                )
                assert resp_anchor.status_code == 400
        finally:
            app.dependency_overrides.clear()
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# Issue 102: Kiwi USD Flight Fares Converted to VND (Never Stamped 139đ)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_102_kiwi_usd_flight_converted_to_vnd_and_never_stamped_dong():
    fake_flight_res = SimpleNamespace(
        currency="USD",
        search_url="https://www.kiwi.com/test",
        group_info=None,
        flights=[
            SimpleNamespace(
                airlines=["Vietnam Airlines"],
                segments=[SimpleNamespace(flight_number="VN1237")],
                origin="HAN",
                destination="PQC",
                departure_date="2027-01-09",
                departure_time="07:05",
                arrival_date="2027-01-09",
                arrival_time="09:15",
                duration_minutes=130,
                duration_text="2h 10m",
                stops=0,
                price=278,
                price_per_person=139,
                currency="USD",
                is_best=True,
                booking_link="",
                layovers=[],
            )
        ],
    )
    fake_currency_svc = MagicMock()
    fake_currency_svc.get_exchange_rates = AsyncMock(
        return_value=SimpleNamespace(rates={"VND": 25400.0})
    )
    svc = FlightService(
        search_fn=lambda *a, **kw: fake_flight_res,
        enabled=True,
        currency_service=fake_currency_svc,
    )
    with patch("app.services.flight_service.cache_service._get_active_cache") as mock_cache_fn:
        mock_cache = MagicMock()
        mock_cache.get = AsyncMock(return_value=None)
        mock_cache.set = AsyncMock(return_value=None)
        mock_cache_fn.return_value = mock_cache

        res = await svc.search_flights("Hà Nội", "Phú Quốc", "2027-01-09", adults=2, currency="VND")

    assert res["available"] is True
    assert res["currency"] == "VND"
    fl = res["flights"][0]
    assert fl["currency"] == "VND"
    assert fl["converted_to_vnd"] is True
    assert fl["original_currency"] == "USD"
    assert fl["original_price_per_person"] == 139
    assert fl["price_per_person"] == int(round(139 * 25400.0))
    assert fl["price"] == int(round(278 * 25400.0))

    # Even if a raw non-VND flight reaches _build_votable_flight_stop_dto (FX offline), NEVER append 'đ'
    state = AgentState(event_id="ev-102", origin_city="Hà Nội", destination="Phú Quốc", group_size=2)
    dto_unconverted = _build_votable_flight_stop_dto(
        state=state,
        route_info={
            "origin_city": "Hà Nội",
            "destination": "Phú Quốc",
            "flight_candidates": [
                {
                    "airlines": ["Vietnam Airlines"],
                    "flight_numbers": ["VN1237"],
                    "departure_date": "2027-01-09",
                    "departure_time": "07:05",
                    "arrival_date": "2027-01-09",
                    "arrival_time": "09:15",
                    "duration_minutes": 130,
                    "stops": 0,
                    "price": 278,
                    "price_per_person": 139,
                    "currency": "USD",
                }
            ],
        },
        day_number=1,
        stop_date=date(2027, 1, 9),
        leg="outbound",
    )
    assert dto_unconverted is not None
    assert dto_unconverted.candidate_options[0].estimated_cost is None
    assert "139đ" not in (dto_unconverted.candidate_options[0].description or "")
    assert "139 USD" in (dto_unconverted.candidate_options[0].description or "")
    assert dto_unconverted.metadata["price_unknown"] is True


# ---------------------------------------------------------------------------
# Issue 103 & 104: Unpriced OTA Hotels & Budget-Aware Ranking + Unit Metadata
# ---------------------------------------------------------------------------


def test_issue_103_hotel_ranking_prefers_priced_budget_aligned_and_preserves_none():
    state = AgentState(
        event_id="ev-103",
        destination="Đà Nẵng",
        group_size=2,
        total_budget=Decimal("10000000"),
        budget_breakdown=BudgetBreakdownDTO(
            total_budget=Decimal("10000000"),
            land_budget=Decimal("10000000"),
            accommodation_budget=Decimal("3500000"),
        ),
    )
    hotel_result = {
        "hotels": [
            {
                "name": "Nhà Nghỉ Hòa Bình",
                "provider": "agoda",
                "hotel_id": "h-unpriced",
                "is_available": True,
                "price_per_night": None,
                "total_price": None,
                "lat": 16.05,
                "lng": 108.24,
            },
            {
                "name": "InterContinental Ultra Luxury",
                "provider": "agoda",
                "hotel_id": "h-lux",
                "is_available": True,
                "price_per_night": 13_100_000,
                "total_price": 13_100_000,
                "lat": 16.12,
                "lng": 108.30,
            },
            {
                "name": "Hanami Hotel Danang",
                "provider": "agoda",
                "hotel_id": "h-budget-1",
                "is_available": True,
                "price_per_night": 650_000,
                "total_price": 650_000,
                "lat": 16.05,
                "lng": 108.24,
            },
            {
                "name": "Golden Lotus Grand",
                "provider": "agoda",
                "hotel_id": "h-budget-2",
                "is_available": True,
                "price_per_night": 1_380_000,
                "total_price": 1_380_000,
                "lat": 16.06,
                "lng": 108.24,
            },
            {
                "name": "Meliá Vinpearl Riverfront",
                "provider": "agoda",
                "hotel_id": "h-budget-3",
                "is_available": True,
                "price_per_night": 1_750_000,
                "total_price": 1_750_000,
                "lat": 16.07,
                "lng": 108.22,
            },
        ]
    }
    dto = _build_votable_hotel_stop_dto(
        state=state,
        hotel_result=hotel_result,
        stop_date=date(2027, 1, 9),
        rooms_count=1,
        nights=1,
    )
    assert dto is not None
    picked_names = [c.place_name for c in dto.candidate_options]
    assert picked_names == [
        "Hanami Hotel Danang",
        "Golden Lotus Grand",
        "Meliá Vinpearl Riverfront",
    ]
    assert dto.metadata["price_unit"] == "total_stay"
    assert dto.metadata["nights"] == 1
    assert dto.metadata["rooms_count"] == 1

    # When ONLY unpriced hotels exist, preserve estimated_cost=None and price_unknown=True (never 0 -> Miễn phí)
    unpriced_dto = _build_votable_hotel_stop_dto(
        state=state,
        hotel_result={"hotels": [hotel_result["hotels"][0]]},
        stop_date=date(2027, 1, 9),
        rooms_count=1,
        nights=1,
    )
    assert unpriced_dto is not None
    assert unpriced_dto.candidate_options[0].estimated_cost is None
    assert unpriced_dto.metadata["price_unknown"] is True
    assert "Chưa có giá" in (unpriced_dto.candidate_options[0].description or "")


# ---------------------------------------------------------------------------
# Issue 106: Nearest-Airport IATA Mapping, Single-Flight Threshold, & Overview Role Insert
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_106_nearest_airport_iata_and_overview_role_insert():
    # Direct regional coastal hubs resolve immediately
    assert resolve_airport_iata("Bà Rịa - Vũng Tàu") == "SGN"
    assert resolve_airport_iata("Vũng Tàu") == "SGN"
    assert resolve_airport_iata("Hồ Tràm") == "SGN"
    assert resolve_airport_iata("Mũi Né") == "SGN"
    assert is_hub_transfer_destination("Bà Rịa - Vũng Tàu") is True

    # Strict default still returns None for mountain towns without airports (backward compatibility)
    assert resolve_airport_iata("Tam Đảo") is None
    assert resolve_airport_iata("Sa Pa") is None
    # With allow_nearest_hub=True (used when group explicitly chose FLIGHT), resolves nearest hub
    assert resolve_airport_iata("Sa Pa", allow_nearest_hub=True) == "HAN"
    assert resolve_airport_iata("Ninh Bình", allow_nearest_hub=True) == "HAN"

    # _precompute_intercity_departure_route resolves Vũng Tàu -> SGN and adds hub transfer disclosure
    state = AgentState(
        event_id="ev-106",
        origin_city="Hà Nội",
        destination="Bà Rịa - Vũng Tàu",
        start_date=date(2027, 1, 9),
        end_date=date(2027, 1, 11),
        group_size=12,
        transit_info=TransitInfoDTO(transit_mode="FLIGHT"),
    )
    fake_flight_svc = MagicMock()
    fake_flight_svc.search_flights = AsyncMock(
        return_value={
            "available": True,
            "flights": [
                {
                    "airlines": ["Vietnam Airlines"],
                    "flight_numbers": ["VN213"],
                    "origin": "HAN",
                    "destination": "SGN",
                    "departure_date": "2027-01-09",
                    "departure_time": "08:00",
                    "arrival_date": "2027-01-09",
                    "arrival_time": "10:10",
                    "duration_minutes": 130,
                    "stops": 0,
                    "price": 24_000_000,
                    "price_per_person": 2_000_000,
                    "currency": "VND",
                }
            ],
        }
    )
    route_info = await _precompute_intercity_departure_route(state, flight_service=fake_flight_svc)
    assert route_info is not None
    assert route_info["origin_iata"] == "HAN"
    assert route_info["destination_iata"] == "SGN"
    assert len(route_info["flight_candidates"]) == 1
    assert "SGN" in route_info.get("hub_transfer_note", "")

    # insert_plan_stop supports overview_role='outbound_flight' so flights inserted via chat land on Tổng Quan
    engine, factory = await _make_sqlite_session_factory()
    ev_id = str(uuid.uuid4())
    uid = str(uuid.uuid4())
    pid = str(uuid.uuid4())
    try:
        async with factory() as db:
            db.add(User(id=uid, email="u106@test.dev", full_name="U106", password_hash="x"))
            db.add(
                Event(
                    id=ev_id,
                    name="Da Nang",
                    destination="Đà Nẵng",
                    macro_locked=True,
                    final_locked=False,
                    created_by=uid,
                )
            )
            db.add(
                Plan(
                    id=pid,
                    event_id=ev_id,
                    version_number=1,
                    title="Đà Nẵng",
                    status=PlanStatus.VOTING,
                    is_active=True,
                    is_ai_generated=True,
                )
            )
            await db.commit()

        insert_tool = build_insert_plan_stop_tool(factory)
        st = AgentState(event_id=ev_id, destination="Đà Nẵng", macro_locked=True, final_locked=False)
        ins_res = await insert_tool.func(
            st,
            day_number=1,
            time_slot="MORNING",
            start_time="2027-01-09T08:00:00+07:00",
            end_time="2027-01-09T09:25:00+07:00",
            slot_title="Chọn chuyến bay đi",
            place_name="Vietnam Airlines (VN169) · 08:00–09:25",
            place_ref_id="flight-out-custom-1",
            category="TRANSPORT",
            address="Hà Nội → Đà Nẵng",
            lat=16.0439,
            lng=108.1994,
            estimated_cost=2200000,
            overview_role="outbound_flight",
        )
        assert ins_res["status"] == "inserted"
        async with factory() as db:
            saved = (
                await db.execute(select(PlanStop).where(PlanStop.id == ins_res["stop_id"]))
            ).scalar_one()
            assert saved.metadata_["overview_role"] == "outbound_flight"
            assert saved.metadata_["price_unit"] == "per_person"
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# Issue 107: Separate room_member_count from user-stated group_size
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_107_group_size_preserved_separately_from_room_members():
    engine, factory = await _make_sqlite_session_factory()
    ev_id = str(uuid.uuid4())
    u1, u2 = str(uuid.uuid4()), str(uuid.uuid4())
    try:
        async with factory() as db:
            db.add_all(
                [
                    User(id=u1, email="a107@test.dev", full_name="An", password_hash="x"),
                    User(id=u2, email="b107@test.dev", full_name="Binh", password_hash="x"),
                ]
            )
            db.add(Event(id=ev_id, name="Vung Tau 12 pax", destination="Vũng Tàu", created_by=u1))
            db.add_all(
                [
                    EventMember(id=str(uuid.uuid4()), event_id=ev_id, user_id=u1, role=EventRole.HOST),
                    EventMember(id=str(uuid.uuid4()), event_id=ev_id, user_id=u2, role=EventRole.MEMBER),
                ]
            )
            db.add(
                RoomLiveState(
                    event_id=ev_id,
                    invite_code="VT1234",
                    plan_stage="empty",
                    prep_state_json={"dest": "Vũng Tàu"},
                )
            )
            await db.commit()

            # Sync explicit user-stated group_size=12 (while room only has 2 accounts)
            state_12 = AgentState(
                event_id=ev_id,
                destination="Vũng Tàu",
                group_size=12,
                user_desires={"last_updated_facts": {"group_size": 12}},
            )
            updated_prep = await AgentPlanPersistenceService.sync_confirmed_facts_to_room(
                db, ev_id, state_12
            )
            assert updated_prep is not None
            assert updated_prep["groupSize"] == 12

            # Next turn load_room_context + hydrate_agent_state keeps group_size=12 & room_member_count=2
            snapshot = await AgentContextLoader.load_room_context(db, ev_id)
            assert snapshot.room_member_count == 2
            assert snapshot.group_size == 12

            hydrated = AgentContextLoader.hydrate_agent_state(
                AgentState(event_id=ev_id), snapshot
            )
            assert hydrated.group_size == 12
            assert len(hydrated.user_desires["members"]) == 2
            assert "room_member_count" not in hydrated.user_desires
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# Issue 108: No premature Day 2 auto-jump at 19:45; honor explicit target_day_hint
# ---------------------------------------------------------------------------


def test_issue_108_no_premature_day2_auto_jump_after_1945_dinner():
    state = AgentState(
        event_id="ev-108",
        destination="Phú Quốc",
        start_date=date(2027, 1, 9),
        end_date=date(2027, 1, 11),
        daily_themes=[
            DailyThemeDTO(day=1, theme="Bắc Đảo"),
            DailyThemeDTO(day=2, theme="Nam Đảo"),
        ],
    )
    day1_stops = [
        PlaceStopDTO(
            day_number=1,
            stop_date=date(2027, 1, 9),
            time_slot=TimeSlot.MORNING,
            order_index=1,
            start_time=datetime(2027, 1, 9, 10, 0, tzinfo=VN_TIMEZONE),
            end_time=datetime(2027, 1, 9, 11, 30, tzinfo=VN_TIMEZONE),
            duration_minutes=90,
            place_name="Stop 1",
            place_ref_id="ChIJstop11111111111",
            address="Phú Quốc",
            category=StopCategory.ATTRACTION,
            lat=10.33,
            lng=103.85,
            stop_status=StopStatus.SELECTED_AFTER_VOTE,
        ),
        PlaceStopDTO(
            day_number=1,
            stop_date=date(2027, 1, 9),
            time_slot=TimeSlot.AFTERNOON,
            order_index=2,
            start_time=datetime(2027, 1, 9, 12, 0, tzinfo=VN_TIMEZONE),
            end_time=datetime(2027, 1, 9, 13, 30, tzinfo=VN_TIMEZONE),
            duration_minutes=90,
            place_name="Stop 2",
            place_ref_id="ChIJstop22222222222",
            address="Phú Quốc",
            category=StopCategory.RESTAURANT,
            lat=10.33,
            lng=103.85,
            stop_status=StopStatus.SELECTED_AFTER_VOTE,
        ),
        PlaceStopDTO(
            day_number=1,
            stop_date=date(2027, 1, 9),
            time_slot=TimeSlot.AFTERNOON,
            order_index=3,
            start_time=datetime(2027, 1, 9, 15, 0, tzinfo=VN_TIMEZONE),
            end_time=datetime(2027, 1, 9, 17, 0, tzinfo=VN_TIMEZONE),
            duration_minutes=120,
            place_name="Stop 3",
            place_ref_id="ChIJstop33333333333",
            address="Phú Quốc",
            category=StopCategory.ATTRACTION,
            lat=10.33,
            lng=103.85,
            stop_status=StopStatus.SELECTED_AFTER_VOTE,
        ),
        PlaceStopDTO(
            day_number=1,
            stop_date=date(2027, 1, 9),
            time_slot=TimeSlot.EVENING,
            order_index=4,
            start_time=datetime(2027, 1, 9, 18, 0, tzinfo=VN_TIMEZONE),
            end_time=datetime(2027, 1, 9, 19, 45, tzinfo=VN_TIMEZONE),
            duration_minutes=105,
            place_name="Hải sản Cường Kua",
            place_ref_id="ChIJstop44444444444",
            address="Phú Quốc",
            category=StopCategory.RESTAURANT,
            lat=10.33,
            lng=103.85,
            stop_status=StopStatus.SELECTED_AFTER_VOTE,
        ),
    ]
    # Without requested_target_day, full Day 1 timeline up to 19:45 is exposed with zero auto-day-jump
    sched = _build_schedule_context(state, day1_stops)
    assert sched["requested_target_day"] is None
    assert sched["target_day_locked"] is False
    assert sched["days"][0]["stops"][-1]["time"] == "18:00–19:45"

    # Explicit requested_target_day=2 cleanly locks Day 2
    sched_d2 = _build_schedule_context(state, day1_stops, requested_target_day=2)
    assert sched_d2["requested_target_day"] == 2
    assert sched_d2["target_day_locked"] is True


# ---------------------------------------------------------------------------
# Issue 109: Dynamic Airport-to-Hotel Transfer & check_in - 60m Luggage Rule
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_109_dynamic_transfer_and_luggage_cutoff():
    # SGN airport -> Vũng Tàu (~95km road) should estimate a long realistic transfer (> 90 min, not 30 min)
    flight_sgn = PlanStop(
        id="fl-sgn",
        plan_id="p1",
        day_number=1,
        stop_date=date(2027, 1, 9),
        category=StopCategory.TRANSPORT,
        transport_mode=TransportMode.FLIGHT,
        place_name="VN213 HAN -> SGN",
        address="Hà Nội → Bà Rịa - Vũng Tàu",
        lat=10.8188,
        lng=106.6519,
        start_time=datetime(2027, 1, 9, 8, 0, tzinfo=VN_TIMEZONE),
        end_time=datetime(2027, 1, 9, 10, 10, tzinfo=VN_TIMEZONE),
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        metadata_={"overview_role": "outbound_flight", "destination_iata": "SGN"},
    )
    hotel_vt = PlanStop(
        id="ht-vt",
        plan_id="p1",
        day_number=1,
        stop_date=date(2027, 1, 9),
        category=StopCategory.HOTEL,
        place_name="Imperial Hotel Vũng Tàu",
        lat=10.3459,
        lng=107.0942,
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        metadata_={"overview_role": "hotel_booking", "check_in_time": "14:00", "check_out_time": "12:00"},
    )
    fake_geo_fail = MagicMock()
    fake_geo_fail.compute_route = AsyncMock(side_effect=RuntimeError("offline"))
    transfer_vt = await _estimate_arrival_to_hotel_transfer_minutes(
        flight_sgn, hotel_vt, geo_service=fake_geo_fail
    )
    assert transfer_vt >= 100

    # Local 12:05 arrival with 15:00 check-in (>= 60m gap after transfer) SHOULD still create luggage drop
    engine, factory = await _make_sqlite_session_factory()
    ev_id, uid, pid = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    try:
        async with factory() as db:
            db.add(User(id=uid, email="u109@test.dev", full_name="U109", password_hash="x"))
            db.add(
                Event(
                    id=ev_id,
                    name="Da Nang",
                    destination="Đà Nẵng",
                    start_date=datetime(2027, 1, 9, tzinfo=timezone.utc),
                    end_date=datetime(2027, 1, 10, tzinfo=timezone.utc),
                    macro_locked=True,
                    created_by=uid,
                )
            )
            plan = Plan(
                id=pid,
                event_id=ev_id,
                version_number=1,
                title="Đà Nẵng",
                status=PlanStatus.VOTING,
                is_active=True,
                macro_roadmap=[{"day": 1, "theme": "Biển"}, {"day": 2, "theme": "Về"}],
            )
            db.add(plan)
            arr_stop = PlanStop(
                id=str(uuid.uuid4()),
                plan_id=pid,
                day_number=1,
                stop_date=date(2027, 1, 9),
                time_slot=TimeSlot.AFTERNOON,
                order_index=1,
                category=StopCategory.TRANSPORT,
                transport_mode=TransportMode.CAR,
                place_name="Huế → Đà Nẵng",
                address="Huế → Đà Nẵng",
                lat=16.0544,
                lng=108.2400,
                start_time=datetime(2027, 1, 9, 10, 0, tzinfo=VN_TIMEZONE),
                end_time=datetime(2027, 1, 9, 12, 5, tzinfo=VN_TIMEZONE),
                stop_status=StopStatus.SELECTED_AFTER_VOTE,
                metadata_={"slot_title": "Khởi hành & Di chuyển"},
            )
            hotel_stop = PlanStop(
                id=str(uuid.uuid4()),
                plan_id=pid,
                day_number=1,
                stop_date=date(2027, 1, 9),
                time_slot=TimeSlot.AFTERNOON,
                order_index=2,
                category=StopCategory.HOTEL,
                place_name="Hanami Hotel",
                place_ref_id="agoda:hanami",
                address="Mỹ Khê, Đà Nẵng",
                lat=16.0545,
                lng=108.2401,
                stop_status=StopStatus.SELECTED_AFTER_VOTE,
                metadata_={
                    "overview_role": "hotel_booking",
                    "check_in_time": "15:00",
                    "check_out_time": "12:00",
                    "check_in_out_is_default": False,
                },
            )
            db.add_all([arr_stop, hotel_stop])
            await db.commit()

            with patch("app.services.vote_service.GeoMasterService") as mock_geo_cls:
                mock_geo_cls.return_value.compute_route = AsyncMock(side_effect=RuntimeError("offline"))
                await _sync_overview_logistics_anchors(
                    db, event_id=ev_id, plan=plan, locked_stop=hotel_stop, now=datetime.now(timezone.utc)
                )
            await db.commit()

            stops = list(
                (await db.execute(select(PlanStop).where(PlanStop.plan_id == pid))).scalars().all()
            )
            lug = next((s for s in stops if (s.metadata_ or {}).get("is_luggage_drop")), None)
            assert lug is not None, "Arrival at 12:05 before 15:00 check-in (>= 60m gap) must create luggage drop"
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# Issue 110: Group-Size-Aware & Preferred-Mode-Aware Transit Derivation
# ---------------------------------------------------------------------------


def test_issue_110_large_group_never_forced_onto_motorbike_and_preferred_mode_respected():
    # Large group (12 pax) for 2.0 km hop must use TAXI_GRAB, never MOTORBIKE
    mode_lg, dur_lg, cost_lg = _derive_osrm_transit_fields(2.0, 6.0, group_size=12)
    assert mode_lg == TransportMode.TAXI_GRAB
    assert dur_lg == 6
    assert cost_lg > Decimal("0")

    # Explicit TAXI_GRAB preferred_mode on 0.7 km hop is respected instead of overwritten with WALKING
    mode_taxi, dur_taxi, _ = _derive_osrm_transit_fields(
        0.7, 3.0, preferred_mode=TransportMode.TAXI_GRAB, group_size=2
    )
    assert mode_taxi == TransportMode.TAXI_GRAB
    assert dur_taxi == 3

    # Backward compatible default (preferred_mode=None, group_size=None) still derives WALKING <= 0.8 km
    mode_def, dur_def, cost_def = _derive_osrm_transit_fields(0.6, 1.0)
    assert mode_def == TransportMode.WALKING
    assert dur_def == 7
    assert cost_def == Decimal("0")

    # estimate_hop_metrics propagates group_size=12 cleanly
    a = PlaceStopDTO(
        day_number=1,
        stop_date=date(2027, 1, 9),
        time_slot=TimeSlot.AFTERNOON,
        order_index=1,
        start_time=datetime(2027, 1, 9, 14, 0, tzinfo=VN_TIMEZONE),
        end_time=datetime(2027, 1, 9, 15, 0, tzinfo=VN_TIMEZONE),
        duration_minutes=60,
        place_name="A",
        place_ref_id="ChIJA11111111111111",
        address="A",
        category=StopCategory.ATTRACTION,
        lat=16.0544,
        lng=108.2022,
    )
    b = a.model_copy(
        update={
            "order_index": 2,
            "place_name": "B",
            "place_ref_id": "ChIJB22222222222222",
            "lat": 16.0700,
            "lng": 108.2022,
        }
    )
    hop = estimate_hop_metrics(a, b, osrm_distance_km=2.0, osrm_duration_minutes=6.0, group_size=12)
    assert hop.transport_mode == TransportMode.TAXI_GRAB


# ---------------------------------------------------------------------------
# Issue 111: Addressed Conversational Confirmations Route to Worker AGENT_QA
# ---------------------------------------------------------------------------


def test_issue_111_addressed_confirmations_route_to_worker_agent_qa():
    for text in ("@TripMate ok nhé", "@TripMate được đó", "@TripMate oke nhé", "@TripMate cảm ơn"):
        res = InputFilterService.evaluate(content=text, message_type=ChatMessageType.CHAT)
        assert res.decision == FilterDecision.ALLOW_AGENT_QA, text
        assert res.should_enqueue_ai is True, text
        assert res.task_type == "AGENT_QA", text

    # Casual unaddressed chitchat still stays PASS_CHAT_ONLY
    casual = InputFilterService.evaluate(content="ok nhé", message_type=ChatMessageType.CHAT)
    assert casual.decision == FilterDecision.PASS_CHAT_ONLY
    assert casual.should_enqueue_ai is False


# ---------------------------------------------------------------------------
# Issue 112: Frozen state_context Per Turn in TwoPhaseStateMachine (KV-Cache Stability)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_112_macro_planning_freezes_state_context_across_steps():
    captured_requests: list[LlmRequest] = []
    call_idx = 0

    class FakeModel:
        async def generate(self, request: LlmRequest) -> LlmResponse:
            nonlocal call_idx
            captured_requests.append(request)
            call_idx += 1
            if call_idx == 1:
                return LlmResponse(
                    content=[
                        ToolCall(
                            tool_call_id="tc-1",
                            name="mutate_facts",
                            arguments={},
                        )
                    ],
                    finish_reason="tool_calls",
                    usage_metadata={"input_tokens": 1000, "output_tokens": 50},
                )
            return LlmResponse(
                content=[Message(role="assistant", content="Đã cập nhật xong!")],
                finish_reason="stop",
                usage_metadata={"input_tokens": 1100, "output_tokens": 40},
            )

    def mutate_facts(state: AgentState) -> dict:
        state.destination = "Đà Nẵng"
        state.origin_city = "Hà Nội"
        state.group_size = 4
        state.total_budget = Decimal("20000000")
        return {"updated": ["destination", "origin_city", "group_size", "total_budget"]}

    sm = TwoPhaseStateMachine(
        model=FakeModel(),  # type: ignore[arg-type]
        macro_tools=[
            FunctionTool(
                func=mutate_facts,
                name="mutate_facts",
                description="Mutate state facts mid-turn",
            )
        ],
        max_steps=5,
    )
    state = AgentState(event_id="ev-112", phase=AgentPhase.MACRO_PLANNING)
    result = await sm.run(state, user_input="Đi Đà Nẵng 4 người 20tr")

    assert result.status == "awaiting_macro_lock"
    assert len(captured_requests) == 2
    # System prefix (instructions[0], instructions[1] frozen state_context, instructions[2] frozen clock)
    # MUST be 100% byte-identical across step 1 and step 2 even though mutate_facts updated state!
    assert captured_requests[0].instructions == captured_requests[1].instructions
    assert result.state.destination == "Đà Nẵng"
    assert result.state.group_size == 4


@pytest.mark.asyncio
async def test_issue_106_macro_lock_syncs_winning_proposal_destination_and_flight_mode():
    """Locking Stage 2 syncs winning proposal destination & FLIGHT mode into Event/prep_state before curation."""
    from app.api.v1.plans import _sync_room_plan_stage_best_effort

    engine, factory = await _make_sqlite_session_factory()
    ev_id, uid, pid = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    try:
        async with factory() as db:
            db.add(User(id=uid, email="u106m@test.dev", full_name="Host", password_hash="x"))
            ev = Event(
                id=ev_id,
                name="Beach Trip",
                destination="Vũng Tàu",
                macro_locked=True,
                final_locked=False,
                created_by=uid,
            )
            plan = Plan(
                id=pid,
                event_id=ev_id,
                version_number=1,
                title="Beach Trip",
                status=PlanStatus.VOTING,
                is_active=True,
            )
            rls = RoomLiveState(
                event_id=ev_id,
                invite_code="ML1061",
                plan_stage="proposals",
                prep_state_json={"dest": "Vũng Tàu", "originCity": "Hà Nội", "transitMode": ""},
                proposals_json=[
                    {
                        "key": "A",
                        "title": "Vũng Tàu · Tự túc đường bộ",
                        "vibe": "Chậm rãi",
                        "votes": [],
                    },
                    {
                        "key": "B",
                        "title": "Côn Đảo · Bay thẳng ra đảo nghỉ dưỡng",
                        "destination": "Côn Đảo",
                        "vibe": "Đi máy bay khứ hồi, tắm biển",
                        "votes": ["Host", "Member 2"],
                    },
                ],
            )
            db.add_all([ev, plan, rls])
            await db.commit()

            synced = await _sync_room_plan_stage_best_effort(
                db, ev_id, "detailed", event=ev, plan=plan
            )
            assert synced is not None
            assert synced.plan_stage == "detailed"
            assert ev.destination == "Côn Đảo"
            assert synced.prep_state_json["dest"] == "Côn Đảo"
            assert synced.prep_state_json["transitMode"] == "FLIGHT"
    finally:
        await engine.dispose()
