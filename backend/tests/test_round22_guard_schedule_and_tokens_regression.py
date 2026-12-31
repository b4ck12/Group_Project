"""Round 22 Regression Tests — Issues 113, 114, and 115 (100% offline mocked)."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import app.worker as worker_module
from app.ai_agents.dal import AgentCheckpointDAL
from app.ai_agents.grounding.geo_clustering import GeoClusteringService
from app.ai_agents.model_abstraction import LLMModelAbstraction, LlmRequest, LlmResponse, Message
from app.ai_agents.state import AgentPhase, AgentState, DailyThemeDTO, PlaceStopDTO
from app.ai_agents.state_machine import DEFAULT_NEXT_STOP_INSTRUCTIONS, VN_TIMEZONE
from app.ai_agents.toolkits import (
    build_commit_next_stop_tool,
    build_insert_plan_stop_tool,
    build_update_open_stop_tool,
)
from app.ai_agents.tools import FunctionTool
from app.core.config import Settings
from app.models.enums import EventScope, StopCategory, StopStatus, TimeSlot, TransportMode
from app.schemas.place import RouteMatrixCell, RouteMatrixResponse
from app.worker import AgentWorkerRuntime, _build_schedule_context


def _make_stop(
    *,
    day_number: int = 1,
    stop_date: date = date(2027, 1, 9),
    time_slot: TimeSlot = TimeSlot.AFTERNOON,
    order_index: int = 1,
    start_hm: tuple[int, int] = (14, 0),
    end_hm: tuple[int, int] = (15, 0),
    place_name: str = "La Fleur Premium Central",
    place_ref_id: str = "agoda:1001",
    category: StopCategory = StopCategory.HOTEL,
    lat: float = 11.9404,
    lng: float = 108.4383,
    slot_title: str | None = None,
    stop_status: StopStatus = StopStatus.SELECTED_AFTER_VOTE,
    metadata: dict | None = None,
) -> PlaceStopDTO:
    st = datetime(stop_date.year, stop_date.month, stop_date.day, start_hm[0], start_hm[1], tzinfo=VN_TIMEZONE)
    en = datetime(stop_date.year, stop_date.month, stop_date.day, end_hm[0], end_hm[1], tzinfo=VN_TIMEZONE)
    return PlaceStopDTO(
        day_number=day_number,
        stop_date=stop_date,
        time_slot=time_slot,
        order_index=order_index,
        start_time=st,
        end_time=en,
        duration_minutes=max(15, int((en - st).total_seconds() // 60)),
        slot_title=slot_title,
        place_name=place_name,
        place_ref_id=place_ref_id,
        address="Đà Lạt, Lâm Đồng",
        category=category,
        lat=lat,
        lng=lng,
        estimated_cost=Decimal("100000"),
        cost_per_person=Decimal("100000"),
        stop_status=stop_status,
        metadata=metadata or {},
    )


def _make_osrm_mock(distance_km: float = 4.0, duration_minutes: float = 8.0) -> MagicMock:
    svc = MagicMock()

    async def _matrix(req):
        cells = []
        for i in range(len(req.origins)):
            for j in range(len(req.destinations)):
                if i == j:
                    cells.append(RouteMatrixCell(origin_index=i, destination_index=j, distance_km=0.0, duration_minutes=0.0))
                else:
                    cells.append(
                        RouteMatrixCell(
                            origin_index=i,
                            destination_index=j,
                            distance_km=distance_km,
                            duration_minutes=duration_minutes,
                        )
                    )
        return RouteMatrixResponse(provider="osrm", cells=cells)

    svc.compute_route_matrix = AsyncMock(side_effect=_matrix)
    return svc


# ---------------------------------------------------------------------------
# Issue 113: Tier-3 Distance Guard ordering, return-hop allowance, & parity
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_113_placeholder_order_index_and_tsp_no_longer_reject_valid_attraction():
    """Reproduces Đà Lạt live case: 11:30 Lunch (#3) + 14:00 Hotel (#4) + 15:00 Vạn Thành ATTRACTION (order_index=1, 3.07 km / 8 min) passes."""
    lunch = _make_stop(
        order_index=3,
        time_slot=TimeSlot.AFTERNOON,
        start_hm=(11, 30),
        end_hm=(12, 45),
        place_name="Bánh canh Xuân An",
        place_ref_id="ChIJXuanAn001",
        category=StopCategory.RESTAURANT,
        lat=11.9412,
        lng=108.4368,
    )
    hotel = _make_stop(
        order_index=4,
        time_slot=TimeSlot.AFTERNOON,
        start_hm=(14, 0),
        end_hm=(14, 30),
        place_name="La Fleur Premium Central",
        place_ref_id="agoda:lafleur",
        category=StopCategory.HOTEL,
        lat=11.9404,
        lng=108.4383,
    )
    # 3.07 km west of downtown, intentionally given placeholder order_index=1 like insert_plan_stop
    van_thanh = _make_stop(
        order_index=1,
        time_slot=TimeSlot.AFTERNOON,
        start_hm=(15, 0),
        end_hm=(16, 30),
        place_name="Làng hoa Vạn Thành",
        place_ref_id="ChIJVanThanh001",
        category=StopCategory.ATTRACTION,
        lat=11.9404,
        lng=108.4101,
    )

    osrm = _make_osrm_mock(distance_km=4.0, duration_minutes=8.0)
    guard = GeoClusteringService(geo_service=osrm, category_aware=True)
    report = await guard.enforce_distance_guard_async(
        [lunch, hotel, van_thanh],
        use_osrm=True,
        preserve_chronological_order=True,
    )
    assert report.passed is True, report.violations
    assert len(report.rejected_stops) == 0
    assert [s.place_ref_id for s in report.ordered_stops] == [
        "ChIJXuanAn001",
        "agoda:lafleur",
        "ChIJVanThanh001",
    ]


@pytest.mark.asyncio
async def test_issue_113_sightseeing_return_hop_allowed_while_same_slot_far_cafe_stays_rejected():
    """AFTERNOON ATTRACTION -> EVENING downtown RESTAURANT and returning near earlier base pass; MORNING ATTRACTION -> MORNING CAFE 6 km stays rejected."""
    hotel = _make_stop(
        order_index=1,
        time_slot=TimeSlot.AFTERNOON,
        start_hm=(14, 0),
        end_hm=(14, 30),
        place_name="La Fleur Premium Central",
        place_ref_id="agoda:lafleur",
        category=StopCategory.HOTEL,
        lat=11.9404,
        lng=108.4383,
    )
    van_thanh = _make_stop(
        order_index=2,
        time_slot=TimeSlot.AFTERNOON,
        start_hm=(15, 0),
        end_hm=(16, 30),
        place_name="Làng hoa Vạn Thành",
        place_ref_id="ChIJVanThanh001",
        category=StopCategory.ATTRACTION,
        lat=11.9404,
        lng=108.4101,  # ~3.07 km west
    )
    evening_dinner = _make_stop(
        order_index=3,
        time_slot=TimeSlot.EVENING,
        start_hm=(18, 0),
        end_hm=(19, 30),
        place_name="Lẩu Gà Lá É Tao Ngộ",
        place_ref_id="ChIJLauGa001",
        category=StopCategory.RESTAURANT,
        lat=11.9420,
        lng=108.4400,  # back downtown
    )

    osrm = _make_osrm_mock(distance_km=4.0, duration_minutes=10.0)
    guard = GeoClusteringService(geo_service=osrm, category_aware=True)

    # 1. AFTERNOON ATTRACTION -> EVENING RESTAURANT (even with only those 2 stops) PASSES
    two_stop_report = await guard.enforce_distance_guard_async(
        [van_thanh, evening_dinner],
        use_osrm=True,
        preserve_chronological_order=True,
    )
    assert two_stop_report.passed is True, two_stop_report.violations

    # validate_itinerary_distances also accepts the AFTERNOON -> EVENING return hop
    val_report = guard.validate_itinerary_distances([van_thanh, evening_dinner])
    assert val_report.passed is True, val_report.violations

    # 2. Returning to an AFTERNOON cafe near the earlier downtown hotel base PASSES
    afternoon_cafe_near_base = _make_stop(
        order_index=3,
        time_slot=TimeSlot.AFTERNOON,
        start_hm=(16, 45),
        end_hm=(17, 45),
        place_name="An Cafe Trung Tâm",
        place_ref_id="ChIJAnCafe001",
        category=StopCategory.CAFE,
        lat=11.9410,
        lng=108.4390,  # ~0.1 km from hotel
    )
    return_base_report = await guard.enforce_distance_guard_async(
        [hotel, van_thanh, afternoon_cafe_near_base],
        use_osrm=True,
        preserve_chronological_order=True,
    )
    assert return_base_report.passed is True, return_base_report.violations

    # 3. Same-slot MORNING ATTRACTION -> MORNING CAFE 6 km away (no earlier base) MUST STAY REJECTED
    morning_attr = _make_stop(
        order_index=1,
        time_slot=TimeSlot.MORNING,
        start_hm=(8, 0),
        end_hm=(9, 30),
        place_name="Quảng trường Lâm Viên",
        place_ref_id="ChIJLamVien01",
        category=StopCategory.ATTRACTION,
        lat=11.9404,
        lng=108.4383,
    )
    far_morning_cafe = _make_stop(
        order_index=2,
        time_slot=TimeSlot.MORNING,
        start_hm=(10, 0),
        end_hm=(11, 15),
        place_name="Cafe Xa 6km",
        place_ref_id="ChIJCafeXa002",
        category=StopCategory.CAFE,
        lat=11.9944,
        lng=108.4383,  # ~6.0 km north
    )
    cafe_reject = await guard.enforce_distance_guard_async(
        [morning_attr, far_morning_cafe],
        use_osrm=True,
        preserve_chronological_order=True,
    )
    assert cafe_reject.passed is False
    assert len(cafe_reject.rejected_stops) == 1
    assert cafe_reject.rejected_stops[0].place_ref_id == "ChIJCafeXa002"


@pytest.mark.asyncio
async def test_issue_113_insert_and_update_open_stop_accept_van_thanh_and_exclude_fixed_checkout():
    """insert_plan_stop & update_open_stop accept valid 3.07 km ATTRACTION and exclude fixed Day N check-out."""
    evt_id = str(uuid.uuid4())
    state = AgentState(
        event_id=evt_id,
        destination="Đà Lạt",
        start_date=date(2027, 1, 9),
        end_date=date(2027, 1, 10),
        macro_locked=True,
        final_locked=False,
        phase=AgentPhase.MICRO_CURATION,
    )

    # Mock DB stops for insert_plan_stop: Day 1 Lunch (#3) + Hotel (#4)
    def _mock_orm_row(dto: PlaceStopDTO, stop_id: str | None = None) -> MagicMock:
        row = MagicMock()
        row.id = stop_id or str(uuid.uuid4())
        row.day_number = dto.day_number
        row.stop_date = dto.stop_date
        row.time_slot = dto.time_slot
        row.order_index = dto.order_index
        row.start_time = dto.start_time
        row.end_time = dto.end_time
        row.duration_minutes = dto.duration_minutes
        row.place_name = dto.place_name
        row.place_ref_id = dto.place_ref_id
        row.address = dto.address
        row.category = dto.category
        row.lat = dto.lat
        row.lng = dto.lng
        row.estimated_cost = dto.estimated_cost
        row.cost_per_person = dto.cost_per_person
        row.transport_mode = TransportMode.MOTORBIKE
        row.transit_duration_minutes = 5
        row.transit_distance_km = 1.0
        row.transit_cost = Decimal("0")
        row.stop_status = dto.stop_status
        row.is_initial_stop = True
        row.is_finalized_stop = False
        row.candidate_options = []
        row.backup_options = []
        row.selected_candidate_id = None
        row.note = dto.note
        row.metadata_ = dict(dto.metadata or {})
        return row

    lunch_row = _mock_orm_row(
        _make_stop(
            order_index=3,
            time_slot=TimeSlot.AFTERNOON,
            start_hm=(11, 30),
            end_hm=(12, 45),
            place_name="Bánh canh Xuân An",
            place_ref_id="ChIJXuanAn001",
            category=StopCategory.RESTAURANT,
            lat=11.9412,
            lng=108.4368,
        )
    )
    hotel_row = _mock_orm_row(
        _make_stop(
            order_index=4,
            time_slot=TimeSlot.AFTERNOON,
            start_hm=(14, 0),
            end_hm=(14, 30),
            place_name="La Fleur Premium Central",
            place_ref_id="agoda:lafleur",
            category=StopCategory.HOTEL,
            lat=11.9404,
            lng=108.4383,
        )
    )

    verifier = MagicMock()
    verifier.verify_stop = AsyncMock(
        side_effect=lambda stop, destination=None: MagicMock(
            is_verified=True,
            apply_to_stop=lambda s: s,
        )
    )
    clustering = GeoClusteringService(
        geo_service=_make_osrm_mock(distance_km=4.0, duration_minutes=8.0),
        category_aware=True,
    )

    class _DummySessionCtx:
        async def __aenter__(self):
            return AsyncMock()

        async def __aexit__(self, *_args):
            return False

    insert_tool = build_insert_plan_stop_tool(
        session_factory=lambda: _DummySessionCtx(),
        map_verifier=verifier,
        geo_clustering=clustering,
    )

    with (
        patch(
            "app.ai_agents.toolkits._load_active_db_stops",
            new_callable=AsyncMock,
            return_value=(MagicMock(id="plan-1"), [lunch_row, hotel_row]),
        ),
        patch(
            "app.ai_agents.toolkits.AgentPlanPersistenceService.insert_plan_stop_in_room",
            new_callable=AsyncMock,
            return_value={"stop_id": "new-stop-1", "plan_id": "plan-1", "day_number": 1, "order_index": 5},
        ) as mock_insert_persist,
    ):
        res = await insert_tool(
            state,
            day_number=1,
            stop_date="2027-01-09",
            time_slot="AFTERNOON",
            start_time="2027-01-09T15:00:00+07:00",
            end_time="2027-01-09T16:30:00+07:00",
            slot_title="Tham quan vườn hoa",
            place_name="Làng hoa Vạn Thành",
            place_ref_id="ChIJVanThanh001",
            address="40 Vạn Thành, Đà Lạt",
            category="ATTRACTION",
            lat=11.9404,
            lng=108.4101,
            estimated_cost=100000,
        )
    assert res["status"] == "inserted"
    mock_insert_persist.assert_awaited_once()

    # Parity check on update_open_stop: Day 2 has fixed 11:00 check-out (downtown) + open stop at order_index=1
    # shifted to 08:30–10:00 morning cafe 4 km away from check-out -> fixed check-out is excluded so update succeeds!
    day2_checkout_row = _mock_orm_row(
        _make_stop(
            day_number=2,
            stop_date=date(2027, 1, 10),
            time_slot=TimeSlot.MORNING,
            order_index=2,
            start_hm=(11, 0),
            end_hm=(11, 30),
            place_name="La Fleur Premium Central",
            place_ref_id="agoda:lafleur",
            category=StopCategory.HOTEL,
            lat=11.9404,
            lng=108.4383,
            slot_title="Trả phòng & dọn đồ",
            metadata={"fixed_anchor": True, "is_hotel_checkout": True, "slot_title": "Trả phòng & dọn đồ"},
        )
    )
    day2_open_row = _mock_orm_row(
        _make_stop(
            day_number=2,
            stop_date=date(2027, 1, 10),
            time_slot=TimeSlot.MORNING,
            order_index=1,
            start_hm=(7, 30),
            end_hm=(8, 30),
            place_name="Quán Cafe Cũ",
            place_ref_id="ChIJCafeOld01",
            category=StopCategory.CAFE,
            lat=11.9404,
            lng=108.4383,
            stop_status=StopStatus.VOTING_OPEN,
        ),
        stop_id="open-d2-1",
    )

    update_tool = build_update_open_stop_tool(
        session_factory=lambda: _DummySessionCtx(),
        map_verifier=verifier,
        geo_clustering=clustering,
    )
    with (
        patch(
            "app.ai_agents.toolkits._load_active_db_stops",
            new_callable=AsyncMock,
            return_value=(MagicMock(id="plan-1"), [day2_open_row, day2_checkout_row]),
        ),
        patch(
            "app.ai_agents.toolkits.AgentPlanPersistenceService.update_open_stop_in_room",
            new_callable=AsyncMock,
            return_value={"stop_id": "open-d2-1", "plan_id": "plan-1", "day_number": 2, "order_index": 1},
        ) as mock_update_persist,
    ):
        upd_res = await update_tool(
            state,
            stop_id="open-d2-1",
            start_time="2027-01-10T08:30:00+07:00",
            end_time="2027-01-10T10:00:00+07:00",
            time_slot="MORNING",
            place_name="Dưới Tán Thông Già Coffee House",
            place_ref_id="ChIJThongGia001",
            address="Triệu Việt Vương, Đà Lạt",
            category="CAFE",
            lat=11.9120,
            lng=108.4383,  # ~3.15 km from fixed check-out -> would fail if check-out were not excluded
        )
    assert upd_res["status"] == "updated"
    mock_update_persist.assert_awaited_once()


# ---------------------------------------------------------------------------
# Issue 114: Delete _compute_next_slot_target, pure-facts _build_schedule_context,
#            and deterministic requested_target_day lock in commit_next_stop
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_114_heuristic_deleted_schedule_context_and_requested_target_day_enforced():
    """_compute_next_slot_target is removed; CURATE_NEXT_STOP injects schedule_context and commit_next_stop rejects wrong-day jumps."""
    assert not hasattr(worker_module, "_compute_next_slot_target")

    # Reproduces Đà Lạt live state: Day 1 has 11:30–12:45 lunch (75 min gap before 14:00 hotel_booking),
    # 14:00–14:30 hotel, 15:00–16:30 attraction, 18:00–19:15 dinner.
    day1_stops = [
        _make_stop(
            day_number=1, order_index=1, time_slot=TimeSlot.MORNING,
            start_hm=(6, 55), end_hm=(8, 50), place_name="VN1573", place_ref_id="fl-out",
            category=StopCategory.TRANSPORT, metadata={"overview_role": "outbound_flight"},
        ),
        _make_stop(
            day_number=1, order_index=2, time_slot=TimeSlot.AFTERNOON,
            start_hm=(11, 30), end_hm=(12, 45), place_name="Bánh canh Xuân An", place_ref_id="ChIJXuanAn01",
            category=StopCategory.RESTAURANT,
        ),
        _make_stop(
            day_number=1, order_index=3, time_slot=TimeSlot.AFTERNOON,
            start_hm=(14, 0), end_hm=(14, 30), place_name="La Fleur Premium Central", place_ref_id="agoda:lafleur",
            category=StopCategory.HOTEL, metadata={"overview_role": "hotel_booking"},
        ),
        _make_stop(
            day_number=1, order_index=4, time_slot=TimeSlot.AFTERNOON,
            start_hm=(15, 0), end_hm=(16, 30), place_name="Làng hoa Vạn Thành", place_ref_id="ChIJVanThanh01",
            category=StopCategory.ATTRACTION, lat=11.9404, lng=108.4101,
        ),
        _make_stop(
            day_number=1, order_index=5, time_slot=TimeSlot.EVENING,
            start_hm=(18, 0), end_hm=(19, 15), place_name="Lẩu Gà Lá É", place_ref_id="ChIJLauGa01",
            category=StopCategory.RESTAURANT, lat=11.9410, lng=108.4390,
        ),
    ]

    state = AgentState(
        event_id=str(uuid.uuid4()),
        origin_city="Hà Nội",
        destination="Đà Lạt",
        scope=EventScope.VACATION,
        start_date=date(2027, 1, 9),
        end_date=date(2027, 1, 10),
        total_budget=Decimal("10000000"),
        macro_locked=True,
        final_locked=False,
        phase=AgentPhase.MICRO_CURATION,
        daily_themes=[
            DailyThemeDTO(day=1, theme="Đến Đà Lạt & healing nhẹ"),
            DailyThemeDTO(day=2, theme="Săn mây sớm & về Hà Nội"),
        ],
        plan_stops=day1_stops,
    )

    # 1. Pure-facts _build_schedule_context with requested_target_day=1
    sched = _build_schedule_context(
        state, day1_stops, requested_target_day=1, remaining_vnd=Decimal("7500000")
    )
    assert sched["requested_target_day"] == 1
    assert sched["target_day_locked"] is True
    assert sched["total_days"] == 2
    assert sched["has_hotel_in_plan"] is True
    assert sched["needs_return_transit"] is True
    assert len(sched["days"]) == 2
    assert [s["time"] for s in sched["days"][0]["stops"]] == [
        "06:55–08:50",
        "11:30–12:45",
        "14:00–14:30",
        "15:00–16:30",
        "18:00–19:15",
    ]
    assert sched["days"][0]["theme"] == "Đến Đà Lạt & healing nhẹ"
    assert sched["days"][1]["stops"] == []
    # Zero guessed heuristic keys
    assert "min_start_time_vn" not in sched
    assert "max_end_time_vn" not in sched

    # 2. _execute_curate_next_stop injects schedule_context + persists requested_target_day on state
    captured_requests: list[LlmRequest] = []

    class _CapturingModel(LLMModelAbstraction):
        def __init__(self) -> None:
            pass

        async def generate(self, request: LlmRequest) -> LlmResponse:
            captured_requests.append(request)
            return LlmResponse(
                content=[Message(role="assistant", content="Đã rõ.")],
                provider="deepseek",
                model="deepseek-chat",
                usage_metadata={"input_tokens": 50, "output_tokens": 10},
            )

    mock_dal = MagicMock(spec=AgentCheckpointDAL)
    mock_dal.recover_or_initialize_state = AsyncMock(return_value=(state.model_copy(deep=True), True))
    mock_dal.save_checkpoint = AsyncMock(return_value=MagicMock(version=2))
    runtime = AgentWorkerRuntime(model=_CapturingModel(), checkpoint_dal=mock_dal, session_factory=None)
    runtime._hydrate_state_from_db = AsyncMock(side_effect=lambda _eid, st: st)  # type: ignore[method-assign]
    runtime._persist_with_session = AsyncMock(return_value=None)  # type: ignore[method-assign]
    runtime._record_metrics = AsyncMock(return_value=None)  # type: ignore[method-assign]

    with (
        patch("app.worker.publish_room_event", new_callable=AsyncMock),
        patch("app.worker.release_curate_next_stop_lock", new_callable=AsyncMock),
    ):
        await runtime.execute_task(
            event_id=state.event_id,
            task_type="CURATE_NEXT_STOP",
            payload={"plan_id": str(uuid.uuid4()), "target_day": 1},
        )

    assert len(captured_requests) == 1
    assert captured_requests[0].instructions[0] == DEFAULT_NEXT_STOP_INSTRUCTIONS
    marker = "CURRENT PROGRESSIVE CURATION STATE (authoritative DB truth):\n"
    ctx_json = json.loads(captured_requests[0].instructions[1].split(marker, 1)[1])
    assert "next_slot_target" not in ctx_json
    assert ctx_json["schedule_context"]["requested_target_day"] == 1
    assert ctx_json["schedule_context"]["target_day_locked"] is True

    # 3. commit_next_stop REJECTS jumping to Day 2 when requested_target_day=1, and ACCEPTS Day 1 evening!
    verifier = MagicMock()
    verifier.verify_stop = AsyncMock(
        side_effect=lambda stop, destination=None: MagicMock(
            is_verified=True,
            apply_to_stop=lambda s: s,
        )
    )
    commit_tool = build_commit_next_stop_tool(
        map_verifier=verifier,
        geo_service=_make_osrm_mock(distance_km=1.2, duration_minutes=5.0),
    )
    locked_day1_state = state.model_copy(
        update={"user_desires": {"requested_target_day": 1}}
    )

    with pytest.raises(ValueError, match="Day lock violation"):
        await commit_tool(
            locked_day1_state,
            output={
                "summary": "Săn mây Ngày 2 (nhảy sai ngày!)",
                "stop": {
                    "day_number": 2,
                    "stop_date": "2027-01-10",
                    "time_slot": "MORNING",
                    "order_index": 1,
                    "start_time": "2027-01-10T05:45:00+07:00",
                    "end_time": "2027-01-10T07:15:00+07:00",
                    "duration_minutes": 90,
                    "slot_title": "Săn mây sáng sớm",
                    "place_name": "Đồi Thiên Phúc Đức",
                    "place_ref_id": "ChIJThienPhucDuc01",
                    "address": "Phường 7, Đà Lạt",
                    "category": "ATTRACTION",
                    "lat": 11.9850,
                    "lng": 108.4350,
                    "estimated_cost": 50000,
                },
            },
        )

    day1_evening_res = await commit_tool(
        locked_day1_state,
        output={
            "summary": "Dạo chợ đêm & uống sữa đậu nành nóng Ngày 1",
            "stop": {
                "day_number": 1,
                "stop_date": "2027-01-09",
                "time_slot": "EVENING",
                "order_index": 6,
                "start_time": "2027-01-09T19:30:00+07:00",
                "end_time": "2027-01-09T21:00:00+07:00",
                "duration_minutes": 90,
                "slot_title": "Dạo phố đêm & cà phê ấm",
                "place_name": "Chợ đêm Đà Lạt",
                "place_ref_id": "ChIJChoDemDaLat01",
                "address": "Nguyễn Thị Minh Khai, Đà Lạt",
                "category": "SHOPPING",
                "lat": 11.9424,
                "lng": 108.4375,
                "estimated_cost": 100000,
            },
        },
    )
    assert day1_evening_res["status"] == "committed"
    assert day1_evening_res["day_number"] == 1


# ---------------------------------------------------------------------------
# Issue 115: Default max_tokens=8192 & FunctionTool _raw/_parse_error guard
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_115_default_max_tokens_8192_and_function_tool_raw_json_guard():
    """Settings default AI_MAX_TOKENS_PER_REQUEST is 8192 and FunctionTool rejects truncated _raw dicts with ValueError."""
    assert Settings.model_fields["AI_MAX_TOKENS_PER_REQUEST"].default == 8192

    def _dummy_commit(output: dict) -> dict:
        return {"ok": True, "output": output}

    tool = FunctionTool(func=_dummy_commit, name="commit_next_stop")
    state = AgentState(event_id="evt-115")

    with pytest.raises(ValueError, match="malformed or truncated JSON arguments"):
        await tool.execute(
            state,
            _raw='{"output":{"stop":{"place_name":"Chợ đêm',
            _parse_error="Unterminated string starting at: line 1 column 34 (char 33)",
        )
