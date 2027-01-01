"""Regression tests for Round 4 live-demo triage issues (Issues 49–54)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import event as sa_event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.ai_agents.context_loader import parse_budget_text_vnd
from app.ai_agents.grounding.geo_clustering import GeoClusteringService
from app.ai_agents.grounding.map_verifier import (
    PlaceVerificationResult,
    VerificationStatus,
)
from app.ai_agents.persistence import ensure_real_candidate_options
from app.ai_agents.schemas import NextStopCurationOutput
from app.ai_agents.state import AgentPhase, AgentState, PlaceStopDTO
from app.ai_agents.state_machine import DEFAULT_NEXT_STOP_INSTRUCTIONS
from app.ai_agents.toolkits import (
    _normalize_next_stop_output_payload,
    _sanitize_decimal_field,
    build_adapt_finalized_stop_tool,
    build_commit_next_stop_tool,
)
from app.api.v1.plans import swap_plan_stop
from app.main import unhandled_exception_handler
from app.models.base import Base
from app.models.enums import (
    EventRole,
    PlanStatus,
    StopCategory,
    StopStatus,
    TimeSlot,
    TransportMode,
)
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.models.user import User
from app.schemas.consensus import (
    BackupOption,
    CandidateOption,
    StopAdaptationRequest,
    StopSwapRequest,
)
from app.services.plan_service import PlanService
from app.worker import DEFAULT_QA_INSTRUCTIONS


async def _create_fk_sqlite_session_factory():
    """Create an in-memory SQLite async engine with PRAGMA foreign_keys=ON (Issue 52)."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        execution_options={"schema_translate_map": {"core": None, "checkpoints": None}},
    )

    @sa_event.listens_for(engine.sync_engine, "connect")
    def _enable_sqlite_fks(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return engine, factory


def test_issue_49_parse_budget_text_vnd_unicode_d_boundary():
    """Grouped VND strings immediately followed by Unicode 'đ' or 'vnd' must not truncate (Issue 49)."""
    assert parse_budget_text_vnd("14.000.000đ", budget_mode="total") == Decimal("14000000")
    assert parse_budget_text_vnd("6.000.000đ", budget_mode="total") == Decimal("6000000")
    assert parse_budget_text_vnd("800.000đ", budget_mode="total") == Decimal("800000")
    assert parse_budget_text_vnd(
        "800.000đ", budget_mode="per_person", group_size=2
    ) == Decimal("1600000")
    assert parse_budget_text_vnd("1,500,000vnd", budget_mode="total") == Decimal("1500000")
    assert parse_budget_text_vnd("14.000.000 vnđ", budget_mode="total") == Decimal("14000000")
    assert parse_budget_text_vnd("2.5tr", budget_mode="total") == Decimal("2500000")


def test_issue_50_normalize_micro_output_nested_dishes_and_k_shorthand():
    """Nested dish prices, candidate/backup costs, and '50k' shorthand must sanitize cleanly (Issue 50)."""
    assert _sanitize_decimal_field("50k") == "50000"
    assert _sanitize_decimal_field("45.5k") == "45500"
    assert _sanitize_decimal_field("60 nghìn") == "60000"
    assert _sanitize_decimal_field("45.000đ") == "45000"
    assert _sanitize_decimal_field("1.2tr") == "1200000"
    assert _sanitize_decimal_field("Miễn phí") == "0"
    assert _sanitize_decimal_field(None) == "0"

    raw_payload = {
        "summary": "Điểm ăn trưa Đà Lạt.",
        "stop": {
            "day_number": 1,
            "stop_date": "2026-08-10",
            "time_slot": "MORNING",
            "order_index": 1,
            "start_time": "2026-08-10T08:00:00+07:00",
            "end_time": "2026-08-10T09:30:00+07:00",
            "duration_minutes": 90,
            "place_name": "Tiệm Cơm Gánh Đà Lạt",
            "place_ref_id": "ChIJRealDalatComGanh01",
            "address": "12 Trần Phú, Đà Lạt",
            "category": "RESTAURANT",
            "lat": 11.9404,
            "lng": 108.4383,
            "estimated_cost": "180.000đ",
            "cost_per_person": "90k",
            "transit_cost": None,
            "recommended_dishes": [
                {
                    "dish_name": "Cơm niêu gà kho",
                    "estimated_price": "50k",
                    "tags": ["local"],
                    "dietary_match": True,
                },
                {
                    "dish_name": "Canh atiso",
                    "estimated_price": "45.000đ",
                    "tags": ["signature"],
                    "dietary_match": True,
                },
                {
                    "dish_name": "Trà nóng",
                    "estimated_price": None,
                    "tags": ["free"],
                    "dietary_match": True,
                },
            ],
            "candidate_options": [
                {
                    "candidate_id": "cand-1",
                    "place_name": "Tiệm Cơm Gánh Đà Lạt",
                    "place_ref_id": "ChIJRealDalatComGanh01",
                    "category": "RESTAURANT",
                    "estimated_cost": "180k",
                }
            ],
            "backup_options": [
                {
                    "option_index": 2,
                    "place_name": "Quán Bún Bò Huế Công",
                    "place_ref_id": "ChIJRealDalatBunBo02",
                    "category": "RESTAURANT",
                    "estimated_cost": "95.000đ",
                    "distance_km": 0.6,
                }
            ],
        },
    }

    normalized = _normalize_next_stop_output_payload(raw_payload)
    validated = NextStopCurationOutput.model_validate(normalized)
    assert validated.stop.estimated_cost == Decimal("180000")
    assert validated.stop.cost_per_person == Decimal("90000")
    assert validated.stop.recommended_dishes[0].estimated_price == Decimal("50000")
    assert validated.stop.recommended_dishes[1].estimated_price == Decimal("45000")
    assert validated.stop.recommended_dishes[2].estimated_price == Decimal("0")
    assert validated.stop.candidate_options[0].estimated_cost == 180000.0
    assert validated.stop.backup_options[0].estimated_cost == 95000.0


def test_issue_51_suburban_scenic_clustering_guidance_and_sole_morning_passes():
    """DEFAULT_NEXT_STOP_INSTRUCTIONS must guide suburban scenic isolation and sole MORNING passes Distance Guard (Issue 51)."""
    assert "SOLE `MORNING`" in DEFAULT_NEXT_STOP_INSTRUCTIONS
    assert "2.5 km" in DEFAULT_NEXT_STOP_INSTRUCTIONS

    suburban_morning = PlaceStopDTO(
        day_number=2,
        stop_date=date(2026, 8, 11),
        time_slot=TimeSlot.MORNING,
        order_index=1,
        start_time=datetime(2026, 8, 11, 5, 30, tzinfo=timezone.utc),
        end_time=datetime(2026, 8, 11, 9, 0, tzinfo=timezone.utc),
        duration_minutes=210,
        place_name="Đồi Chè Cầu Đất",
        place_ref_id="ChIJRealCauDatDalat01",
        address="Xuân Trường, Đà Lạt",
        category=StopCategory.ATTRACTION,
        lat=11.8384,
        lng=108.5670,
        estimated_cost=Decimal("0"),
    )
    downtown_afternoon = PlaceStopDTO(
        day_number=2,
        stop_date=date(2026, 8, 11),
        time_slot=TimeSlot.AFTERNOON,
        order_index=2,
        start_time=datetime(2026, 8, 11, 13, 0, tzinfo=timezone.utc),
        end_time=datetime(2026, 8, 11, 15, 0, tzinfo=timezone.utc),
        duration_minutes=120,
        place_name="Hồ Xuân Hương",
        place_ref_id="ChIJRealHoXuanHuong02",
        address="Trung tâm Đà Lạt",
        category=StopCategory.ATTRACTION,
        lat=11.9404,
        lng=108.4430,
        estimated_cost=Decimal("0"),
    )
    downtown_evening = PlaceStopDTO(
        day_number=2,
        stop_date=date(2026, 8, 11),
        time_slot=TimeSlot.EVENING,
        order_index=3,
        start_time=datetime(2026, 8, 11, 18, 0, tzinfo=timezone.utc),
        end_time=datetime(2026, 8, 11, 20, 0, tzinfo=timezone.utc),
        duration_minutes=120,
        place_name="Chợ Đêm Đà Lạt",
        place_ref_id="ChIJRealChoDemDalat03",
        address="Nguyễn Thị Minh Khai, Đà Lạt",
        category=StopCategory.RESTAURANT,
        lat=11.9425,
        lng=108.4368,
        estimated_cost=Decimal("200000"),
    )

    report = GeoClusteringService().enforce_distance_guard(
        [suburban_morning, downtown_afternoon, downtown_evening]
    )
    assert report.passed is True
    assert report.rejected_stops == []


@pytest.mark.asyncio
async def test_issue_52_swap_and_adapt_flush_order_fk_enforced_and_no_sql_leak():
    """swap_plan_stop & adapt_stop_on_trip must flush new_stop before setting replaced_by_stop_id (Issue 52)."""
    engine, session_factory = await _create_fk_sqlite_session_factory()
    try:
        user_id = str(uuid.uuid4())
        event_id = str(uuid.uuid4())
        v1_plan_id = str(uuid.uuid4())
        v1_stop_id = str(uuid.uuid4())
        start_dt = datetime(2026, 8, 10, 1, 0, tzinfo=timezone.utc)
        end_dt = datetime(2026, 8, 10, 2, 30, tzinfo=timezone.utc)

        async with session_factory() as db:
            db.add(
                User(
                    id=user_id,
                    email="fk-test@tripmate.com",
                    password_hash="hashed",
                    full_name="Host FK",
                )
            )
            db.add(
                Event(
                    id=event_id,
                    name="Đà Lạt FK Test",
                    destination="Đà Lạt",
                    macro_locked=True,
                    final_locked=False,
                )
            )
            member = EventMember(
                event_id=event_id,
                user_id=user_id,
                role=EventRole.HOST,
            )
            db.add(member)
            db.add(
                Plan(
                    id=v1_plan_id,
                    event_id=event_id,
                    version_number=1,
                    title="Đà Lạt v1",
                    status=PlanStatus.VOTING,
                    is_active=True,
                    created_by_id=user_id,
                )
            )
            db.add(
                PlanStop(
                    id=v1_stop_id,
                    plan_id=v1_plan_id,
                    day_number=1,
                    stop_date=date(2026, 8, 10),
                    time_slot=TimeSlot.MORNING,
                    order_index=1,
                    place_name="Tiệm Cơm Gánh",
                    place_ref_id="ChIJOldComGanh01",
                    address="12 Trần Phú, Đà Lạt",
                    lat=11.9404,
                    lng=108.4383,
                    category=StopCategory.RESTAURANT,
                    start_time=start_dt,
                    end_time=end_dt,
                    duration_minutes=90,
                    estimated_cost=Decimal("180000"),
                    transport_mode=TransportMode.WALKING,
                    transit_duration_minutes=8,
                    transit_distance_km=0.5,
                    transit_cost=Decimal("0"),
                    note="Quán cơm gia đình",
                    stop_status=StopStatus.VOTING_OPEN,
                    backup_options=[
                        {
                            "option_index": 2,
                            "place_name": "Bánh Căn Lệ",
                            "place_ref_id": "ChIJBackupBanhCan02",
                            "category": "RESTAURANT",
                            "address": "27/44 Yersin, Đà Lạt",
                            "estimated_cost": 120000.0,
                            "distance_km": 0.7,
                            "lat": 11.9415,
                            "lng": 108.4472,
                        }
                    ],
                )
            )
            await db.commit()

            # 1) Test swap_plan_stop under PRAGMA foreign_keys=ON
            swap_res = await swap_plan_stop(
                event_id=event_id,
                plan_id=v1_plan_id,
                stop_id=v1_stop_id,
                request=StopSwapRequest(
                    target_backup_place_ref_id="ChIJBackupBanhCan02",
                    change_reason="Đổi sang bánh căn nóng",
                ),
                _member=member,
                db=db,
            )
            assert swap_res.new_place_name == "Bánh Căn Lệ"

            old_row = (
                await db.execute(select(PlanStop).where(PlanStop.id == v1_stop_id))
            ).scalar_one()
            new_row = (
                await db.execute(select(PlanStop).where(PlanStop.id == swap_res.new_stop_id))
            ).scalar_one()
            assert old_row.stop_status == StopStatus.REJECTED_IN_VOTE
            assert old_row.replaced_by_stop_id == new_row.id
            assert new_row.start_time is not None
            assert new_row.end_time is not None
            assert new_row.duration_minutes == 90
            assert new_row.address == "27/44 Yersin, Đà Lạt"
            assert new_row.transport_mode == TransportMode.WALKING
            assert new_row.transit_duration_minutes == 8
            assert new_row.note == "Quán cơm gia đình"

            # 2) Final-lock v1 -> v2 and test PlanService.adapt_stop_on_trip under PRAGMA foreign_keys=ON
            v2_plan = await PlanService.final_lock_and_clone_snapshot(
                db=db,
                event_id=event_id,
                plan_id=v1_plan_id,
                host_user_id=user_id,
            )
            v2_stops = (
                await db.execute(select(PlanStop).where(PlanStop.plan_id == v2_plan.id))
            ).scalars().all()
            assert len(v2_stops) == 1
            v2_stop = v2_stops[0]

            adapt_res = await PlanService.adapt_stop_on_trip(
                db=db,
                event_id=event_id,
                plan_id=v2_plan.id,
                stop_id=v2_stop.id,
                request=StopAdaptationRequest(
                    new_place_name="Là Việt Coffee",
                    new_place_ref_id="ChIJRealLaVietCoffee03",
                    change_reason="Trời mưa to, đổi sang quán cafe trong nhà",
                    address="200 Nguyễn Công Trứ, Đà Lạt",
                    lat=11.9510,
                    lng=108.4420,
                    estimated_cost=90000.0,
                    category=StopCategory.CAFE,
                ),
                actor_user_id=user_id,
            )
            assert adapt_res.cloned_plan_id is not None
            assert adapt_res.new_place_name == "Là Việt Coffee"

            v3_stops = (
                await db.execute(
                    select(PlanStop).where(PlanStop.plan_id == adapt_res.cloned_plan_id)
                )
            ).scalars().all()
            assert len(v3_stops) == 2
            skipped = next(s for s in v3_stops if s.stop_status == StopStatus.SKIPPED_ON_TRIP)
            adapted = next(s for s in v3_stops if s.stop_status == StopStatus.ADAPTED_ON_TRIP)
            assert skipped.replaced_by_stop_id == adapted.id
            assert adapted.address == "200 Nguyễn Công Trứ, Đà Lạt"
            assert adapted.start_time is not None
            assert adapted.duration_minutes == 90

        # 3) Global exception handler must NOT leak raw SQLAlchemy SQL to users
        mock_req = MagicMock()
        mock_req.method = "POST"
        mock_req.url.path = "/api/v1/events/e1/plans/p1/stops/s1/swap"
        raw_db_err = IntegrityError(
            "UPDATE core.plan_stops SET replaced_by_stop_id=$1",
            {},
            Exception("fk_plan_stops_replaced_by_stop_id_plan_stops"),
        )
        resp = await unhandled_exception_handler(mock_req, raw_db_err)
        assert resp.status_code == 500
        body_text = resp.body.decode("utf-8")
        assert "UPDATE core.plan_stops" not in body_text
        assert "fk_plan_stops" not in body_text
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_53_adapt_finalized_stop_tool_and_no_unlock_hallucination():
    """QA instructions forbid unlock hallucinations and adapt_finalized_stop clones v2 -> v3 live (Issue 53)."""
    assert "mở khóa lịch trình cuối" in DEFAULT_QA_INSTRUCTIONS
    assert "adapt_finalized_stop" in DEFAULT_QA_INSTRUCTIONS
    assert "Rổ dự phòng -> Chọn đổi ngay" in DEFAULT_QA_INSTRUCTIONS

    engine, session_factory = await _create_fk_sqlite_session_factory()
    try:
        user_id = str(uuid.uuid4())
        event_id = str(uuid.uuid4())
        v2_plan_id = str(uuid.uuid4())
        v2_stop_id = str(uuid.uuid4())

        async with session_factory() as db:
            db.add(
                User(
                    id=user_id,
                    email="adapt-chat@tripmate.com",
                    password_hash="hashed",
                    full_name="Duong",
                )
            )
            db.add(
                Event(
                    id=event_id,
                    name="Đà Lạt Finalized",
                    destination="Đà Lạt",
                    macro_locked=True,
                    final_locked=True,
                )
            )
            db.add(
                Plan(
                    id=v2_plan_id,
                    event_id=event_id,
                    version_number=2,
                    title="Đà Lạt v2",
                    status=PlanStatus.FINALIZED,
                    is_active=True,
                    created_by_id=user_id,
                )
            )
            db.add(
                PlanStop(
                    id=v2_stop_id,
                    plan_id=v2_plan_id,
                    day_number=1,
                    stop_date=date(2026, 8, 10),
                    time_slot=TimeSlot.AFTERNOON,
                    order_index=1,
                    place_name="Hồ Xuân Hương",
                    place_ref_id="ChIJRealHoXuanHuong01",
                    address="Trung tâm Đà Lạt",
                    lat=11.9404,
                    lng=108.4430,
                    category=StopCategory.ATTRACTION,
                    start_time=datetime(2026, 8, 10, 7, 0, tzinfo=timezone.utc),
                    end_time=datetime(2026, 8, 10, 9, 0, tzinfo=timezone.utc),
                    duration_minutes=120,
                    estimated_cost=Decimal("0"),
                    stop_status=StopStatus.FINALIZED_LOCKED,
                    is_finalized_stop=True,
                )
            )
            await db.commit()

        mock_verifier = MagicMock()
        mock_verifier.verify_place = AsyncMock(
            return_value=PlaceVerificationResult(
                status=VerificationStatus.VERIFIED,
                is_verified=True,
                verified_place_id="ChIJRealAnCafeDalat99",
                verified_name="An Cafe Đà Lạt",
                verified_address="63 Bis Ba Tháng Hai, Đà Lạt",
                verified_lat=11.9412,
                verified_lng=108.4360,
            )
        )
        tool = build_adapt_finalized_stop_tool(session_factory, map_verifier=mock_verifier)

        # Guard 1: rejects when not final_locked
        unlocked_state = AgentState(
            event_id=event_id,
            phase=AgentPhase.MICRO_CURATION,
            macro_locked=True,
            final_locked=False,
            destination="Đà Lạt",
        )
        with pytest.raises(ValueError, match="not final-locked"):
            await tool(
                unlocked_state,
                new_place_name="An Cafe Đà Lạt",
                new_place_ref_id="ChIJRealAnCafeDalat99",
                change_reason="Trời mưa",
                target_place_name="Hồ Xuân Hương",
            )

        # Guard 2: rejects fabricated place_ref_id
        locked_state = AgentState(
            event_id=event_id,
            phase=AgentPhase.FINALIZED,
            macro_locked=True,
            final_locked=True,
            destination="Đà Lạt",
        )
        with pytest.raises(ValueError, match="Invalid `new_place_ref_id"):
            await tool(
                locked_state,
                new_place_name="An Cafe Đà Lạt",
                new_place_ref_id="fake cafe id",
                change_reason="Trời mưa",
                target_place_name="Hồ Xuân Hương",
            )

        # Guard 2b: rejects replacement venue > 2.5 km from target stop (Distance Guard)
        far_verifier = MagicMock()
        far_verifier.verify_place = AsyncMock(
            return_value=PlaceVerificationResult(
                status=VerificationStatus.VERIFIED,
                is_verified=True,
                verified_place_id="ChIJFarCauDatDalat99",
                verified_name="Đồi Chè Cầu Đất",
                verified_address="Xuân Trường, Đà Lạt",
                verified_lat=11.8331,
                verified_lng=108.5567,
            )
        )
        far_tool = build_adapt_finalized_stop_tool(session_factory, map_verifier=far_verifier)
        with pytest.raises(ValueError, match="Distance Guard"):
            await far_tool(
                locked_state,
                new_place_name="Đồi Chè Cầu Đất",
                new_place_ref_id="ChIJFarCauDatDalat99",
                change_reason="Trời mưa",
                target_place_name="Hồ Xuân Hương",
            )

        # Success: clones v2 -> v3 ONGOING and queues WS plan:updated broadcast
        res = await tool(
            locked_state,
            new_place_name="An Cafe Đà Lạt",
            new_place_ref_id="ChIJRealAnCafeDalat99",
            change_reason="Trời mưa to, chuyển vào quán cafe ấm cúng gần Hồ Xuân Hương",
            target_place_name="Hồ Xuân Hương",
            category="CAFE",
            estimated_cost=65000.0,
        )
        assert res["status"] == "adapted"
        assert res["cloned_plan_id"] is not None
        assert res["version_number"] == 3
        assert res["new_place_name"] == "An Cafe Đà Lạt"

        broadcasts = locked_state.turn_scratchpad.get("room_ui_broadcasts") or []
        assert any(
            b.get("event_type") == "plan:updated"
            and b.get("payload", {}).get("action") == "stop_adapted"
            and b.get("payload", {}).get("cloned_plan_id") == res["cloned_plan_id"]
            for b in broadcasts
        )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_54_phase2_prepopulates_real_candidate_options():
    """Phase 2 pre-populates real nearby candidate_options without fabricating venues (Issue 54)."""
    assert "candidate_options" in DEFAULT_NEXT_STOP_INSTRUCTIONS

    stop_with_real_backups = PlaceStopDTO(
        day_number=1,
        stop_date=date(2026, 8, 10),
        time_slot=TimeSlot.MORNING,
        order_index=1,
        start_time=datetime(2026, 8, 10, 1, 0, tzinfo=timezone.utc),
        end_time=datetime(2026, 8, 10, 2, 30, tzinfo=timezone.utc),
        duration_minutes=90,
        place_name="Tiệm Cơm Gánh",
        place_ref_id="ChIJRealComGanh01",
        address="12 Trần Phú, Đà Lạt",
        category=StopCategory.RESTAURANT,
        lat=11.9404,
        lng=108.4383,
        estimated_cost=Decimal("180000"),
        backup_options=[
            BackupOption(
                option_index=2,
                place_name="Bánh Căn Lệ",
                place_ref_id="ChIJRealBanhCanLe02",
                category=StopCategory.RESTAURANT,
                estimated_cost=120000.0,
                distance_km=0.6,
            ),
            BackupOption(
                option_index=3,
                place_name="Phở Thưng Đà Lạt",
                place_ref_id="osm:node:12345678",
                category=StopCategory.RESTAURANT,
                estimated_cost=110000.0,
                distance_km=1.1,
            ),
            BackupOption(
                option_index=4,
                place_name="Quán Quá Xa",
                place_ref_id="ChIJTooFarVenue99",
                category=StopCategory.RESTAURANT,
                estimated_cost=100000.0,
                distance_km=4.8,  # > 2.5 km -> excluded
            ),
        ],
    )
    seeded = ensure_real_candidate_options(stop_with_real_backups)
    assert len(seeded) == 3
    assert seeded[0].place_ref_id == "ChIJRealComGanh01"
    assert seeded[1].place_ref_id == "ChIJRealBanhCanLe02"
    assert seeded[2].place_ref_id == "osm:node:12345678"

    # Also verify primary stop is prepended when LLM only included alternatives
    stop_with_alt_only = stop_with_real_backups.model_copy(
        update={
            "candidate_options": [
                CandidateOption(
                    candidate_id="cand-alt-1",
                    place_name="Bánh Căn Lệ",
                    place_ref_id="ChIJRealBanhCanLe02",
                    category=StopCategory.RESTAURANT,
                    estimated_cost=120000.0,
                )
            ]
        }
    )
    merged = ensure_real_candidate_options(stop_with_alt_only)
    assert len(merged) == 2
    assert merged[0].place_ref_id == "ChIJRealComGanh01"
    assert merged[1].place_ref_id == "ChIJRealBanhCanLe02"

    # End-to-end through commit_next_stop tool
    mock_verifier = MagicMock()
    mock_verifier.verify_stop = AsyncMock(
        return_value=PlaceVerificationResult(
            status=VerificationStatus.VERIFIED,
            is_verified=True,
            verified_place_id="ChIJRealComGanh01",
            verified_name="Tiệm Cơm Gánh",
            verified_address="12 Trần Phú, Đà Lạt",
            verified_lat=11.9404,
            verified_lng=108.4383,
        )
    )
    commit_tool = build_commit_next_stop_tool(map_verifier=mock_verifier)
    state = AgentState(
        event_id="evt-54",
        phase=AgentPhase.MICRO_CURATION,
        macro_locked=True,
        destination="Đà Lạt",
        total_budget=Decimal("5000000"),
    )
    out = await commit_tool(
        state,
        output={
            "summary": "Đề xuất Điểm #1 Đà Lạt có phương án vote.",
            "stop": stop_with_real_backups.model_dump(mode="json"),
        },
    )
    assert out["status"] == "committed"
    assert len(state.plan_stops) == 1
    assert len(state.plan_stops[0].candidate_options) == 3
    assert state.plan_stops[0].candidate_options[0].place_name == "Tiệm Cơm Gánh"
