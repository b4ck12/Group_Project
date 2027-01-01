"""Regression tests for Round 9 Mid-Schedule Insertion, Open-Stop Rescheduling, & Pre-Final-Lock Reopen (Issues 64 & 65)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.ai_agents.dal import AgentCheckpointDAL
from app.ai_agents.grounding.geo_clustering import GeoClusteringService
from app.ai_agents.grounding.map_verifier import (
    PlaceVerificationResult,
    VerificationStatus,
)
from app.ai_agents.model_abstraction import LLMModelAbstraction
from app.ai_agents.state import AgentPhase, AgentState
from app.ai_agents.toolkits import (
    build_add_stop_candidate_option_tool,
    build_insert_plan_stop_tool,
    build_update_open_stop_tool,
)
from app.api.v1.dependencies import require_host, require_member
from app.core.database import Base, get_db
from app.main import app
from app.models.enums import (
    EventRole,
    PlanStatus,
    StopCategory,
    StopStatus,
    TimeSlot,
)
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.room_state import RoomLiveState
from app.models.stop import PlanStop
from app.worker import AgentWorkerRuntime, DEFAULT_QA_INSTRUCTIONS

_VN_TZ = timezone(timedelta(hours=7))


def _make_verified_result(stop_like) -> PlaceVerificationResult:
    return PlaceVerificationResult(
        status=VerificationStatus.VERIFIED,
        is_verified=True,
        verified_place_id=stop_like.place_ref_id,
        verified_name=stop_like.place_name,
        verified_address=stop_like.address,
        verified_lat=stop_like.lat,
        verified_lng=stop_like.lng,
        sources=["google_places"],
    )


async def _setup_duong_lam_room():
    """Create an isolated SQLite DB matching the Đường Lâm Day 1 scenario (Stops #1-#3 confirmed, Stop #4 open)."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        execution_options={"schema_translate_map": {"core": None, "checkpoints": None}},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    ev_id = str(uuid.uuid4())
    plan_id = str(uuid.uuid4())
    host_id = str(uuid.uuid4())
    stop1_id = str(uuid.uuid4())
    stop2_id = str(uuid.uuid4())
    stop3_id = str(uuid.uuid4())
    stop4_id = str(uuid.uuid4())

    day1 = date(2026, 12, 26)
    async with session_factory() as db:
        db.add(
            Event(
                id=ev_id,
                name="Đường Lâm 2N1Đ",
                destination="Đường Lâm, Sơn Tây, Hà Nội",
                macro_locked=True,
                final_locked=False,
                total_budget=3000000,
            )
        )
        db.add(
            EventMember(
                id=str(uuid.uuid4()),
                event_id=ev_id,
                user_id=host_id,
                role=EventRole.HOST,
            )
        )
        db.add(
            RoomLiveState(
                event_id=ev_id,
                invite_code="R9TEST01",
                plan_stage="detailed",
                prep_state_json={"dest": "Đường Lâm, Sơn Tây, Hà Nội", "days": "2 ngày 1 đêm"},
                proposals_json=[],
            )
        )
        db.add(
            Plan(
                id=plan_id,
                event_id=ev_id,
                version_number=1,
                title="Đường Lâm Draft",
                status=PlanStatus.VOTING,
                is_active=True,
                is_ai_generated=True,
            )
        )
        stops = [
            PlanStop(
                id=stop1_id,
                plan_id=plan_id,
                day_number=1,
                stop_date=day1,
                time_slot=TimeSlot.MORNING,
                order_index=1,
                start_time=datetime(2026, 12, 26, 9, 0, tzinfo=_VN_TZ),
                end_time=datetime(2026, 12, 26, 11, 30, tzinfo=_VN_TZ),
                duration_minutes=150,
                place_name="Làng cổ Đường Lâm",
                place_ref_id="ChIJDuongLamStop01",
                address="Đường Lâm, Sơn Tây, Hà Nội",
                category=StopCategory.ATTRACTION,
                lat=21.1585,
                lng=105.4622,
                estimated_cost=40000,
                stop_status=StopStatus.SELECTED_AFTER_VOTE,
                selected_candidate_id="orig-1",
                candidate_options=[
                    {
                        "candidate_id": "orig-1",
                        "place_name": "Làng cổ Đường Lâm",
                        "place_ref_id": "ChIJDuongLamStop01",
                        "category": "ATTRACTION",
                        "address": "Đường Lâm, Sơn Tây, Hà Nội",
                        "lat": 21.1585,
                        "lng": 105.4622,
                        "estimated_cost": 40000.0,
                        "votes": [],
                    }
                ],
            ),
            PlanStop(
                id=stop2_id,
                plan_id=plan_id,
                day_number=1,
                stop_date=day1,
                time_slot=TimeSlot.AFTERNOON,
                order_index=2,
                start_time=datetime(2026, 12, 26, 11, 45, tzinfo=_VN_TZ),
                end_time=datetime(2026, 12, 26, 13, 30, tzinfo=_VN_TZ),
                duration_minutes=105,
                place_name="Nhà Cổ Vững Tâm",
                place_ref_id="ChIJDuongLamStop02",
                address="Thôn Mông Phụ, Đường Lâm, Sơn Tây",
                category=StopCategory.RESTAURANT,
                lat=21.1592,
                lng=105.4628,
                estimated_cost=350000,
                stop_status=StopStatus.SELECTED_AFTER_VOTE,
            ),
            PlanStop(
                id=stop3_id,
                plan_id=plan_id,
                day_number=1,
                stop_date=day1,
                time_slot=TimeSlot.AFTERNOON,
                order_index=3,
                start_time=datetime(2026, 12, 26, 14, 0, tzinfo=_VN_TZ),
                end_time=datetime(2026, 12, 26, 15, 30, tzinfo=_VN_TZ),
                duration_minutes=90,
                place_name="Elephant's House Homestay",
                place_ref_id="ChIJDuongLamStop03",
                address="Đường Lâm, Sơn Tây, Hà Nội",
                category=StopCategory.HOTEL,
                lat=21.1601,
                lng=105.4635,
                estimated_cost=800000,
                stop_status=StopStatus.SELECTED_AFTER_VOTE,
            ),
            PlanStop(
                id=stop4_id,
                plan_id=plan_id,
                day_number=1,
                stop_date=day1,
                time_slot=TimeSlot.EVENING,
                order_index=4,
                start_time=datetime(2026, 12, 26, 18, 0, tzinfo=_VN_TZ),
                end_time=datetime(2026, 12, 26, 19, 30, tzinfo=_VN_TZ),
                duration_minutes=90,
                place_name="Nhà Hàng Vườn Hoa Đường Lâm",
                place_ref_id="ChIJDuongLamStop04",
                address="Đường Lâm, Sơn Tây, Hà Nội",
                category=StopCategory.RESTAURANT,
                lat=21.1595,
                lng=105.4640,
                estimated_cost=500000,
                stop_status=StopStatus.VOTING_OPEN,
                candidate_options=[
                    {
                        "candidate_id": "cand-dinner-1",
                        "place_name": "Nhà Hàng Vườn Hoa Đường Lâm",
                        "place_ref_id": "ChIJDuongLamStop04",
                        "category": "RESTAURANT",
                        "address": "Đường Lâm, Sơn Tây, Hà Nội",
                        "lat": 21.1595,
                        "lng": 105.4640,
                        "estimated_cost": 500000.0,
                        "votes": [],
                    }
                ],
            ),
        ]
        db.add_all(stops)
        await db.commit()

    return engine, session_factory, {
        "event_id": ev_id,
        "plan_id": plan_id,
        "host_id": host_id,
        "stop1_id": stop1_id,
        "stop2_id": stop2_id,
        "stop3_id": stop3_id,
        "stop4_id": stop4_id,
    }


@pytest.mark.asyncio
async def test_issue_64_insert_plan_stop_between_existing_stops_and_reject_overlap_or_duplicate():
    """insert_plan_stop inserts Chùa Mía (15:30-17:00) between Stop #3 and Stop #4, re-indexes 1..5, and rejects overlap/duplicate."""
    engine, session_factory, ids = await _setup_duong_lam_room()
    try:
        verifier = MagicMock()
        verifier.verify_stop = AsyncMock(side_effect=lambda stop, **_: _make_verified_result(stop))
        clustering = GeoClusteringService(geo_service=None, category_aware=True)
        insert_tool = build_insert_plan_stop_tool(
            session_factory,
            map_verifier=verifier,
            geo_clustering=clustering,
        )

        state = AgentState(
            event_id=ids["event_id"],
            destination="Đường Lâm, Sơn Tây, Hà Nội",
            phase=AgentPhase.MICRO_CURATION,
            macro_locked=True,
            final_locked=False,
            total_budget=Decimal("3000000"),
        )

        # 1. Insert 15:30-17:00 Chùa Mía cleanly into the afternoon gap between 14:00-15:30 and 18:00-19:30
        res = await insert_tool(
            state,
            day_number=1,
            time_slot="AFTERNOON",
            start_time="2026-12-26T15:30:00+07:00",
            end_time="2026-12-26T17:00:00+07:00",
            place_name="Chùa Mía",
            place_ref_id="ChIJChuaMiaDuongLam05",
            category="ATTRACTION",
            address="Thôn Đông Sàng, Đường Lâm, Sơn Tây",
            lat=21.1570,
            lng=105.4655,
            estimated_cost=0,
            note="Ngôi cổ tự nổi tiếng nhiều tượng Phật nghệ thuật tại Đường Lâm.",
            candidate_options=[
                {
                    "place_name": "Chùa Mía",
                    "place_ref_id": "ChIJChuaMiaDuongLam05",
                    "category": "ATTRACTION",
                    "address": "Thôn Đông Sàng, Đường Lâm, Sơn Tây",
                    "lat": 21.1570,
                    "lng": 105.4655,
                    "estimated_cost": 0,
                },
                {
                    "place_name": "Đền Và (Đông Cung)",
                    "place_ref_id": "ChIJDenVaSonTay06",
                    "category": "ATTRACTION",
                    "address": "Trung Hưng, Sơn Tây, Hà Nội",
                    "lat": 21.1520,
                    "lng": 105.4790,
                    "estimated_cost": 0,
                },
            ],
        )

        assert res["status"] == "inserted"
        assert res["order_index"] == 4
        assert res["stop_status"] == "VOTING_OPEN"
        assert res["candidates_count"] == 2
        assert [row["order_index"] for row in res["day_order"]] == [1, 2, 3, 4, 5]
        assert [row["place_name"] for row in res["day_order"]] == [
            "Làng cổ Đường Lâm",
            "Nhà Cổ Vững Tâm",
            "Elephant's House Homestay",
            "Chùa Mía",
            "Nhà Hàng Vườn Hoa Đường Lâm",
        ]
        # Verify WS broadcast queued
        broadcasts = state.turn_scratchpad.get("room_ui_broadcasts") or []
        assert any(
            b.get("event_type") == "plan:updated"
            and b.get("payload", {}).get("action") == "stop_inserted"
            for b in broadcasts
        )

        # Verify persisted DB order_index 1..5
        async with session_factory() as db:
            db_stops = (
                await db.execute(
                    select(PlanStop)
                    .where(PlanStop.plan_id == ids["plan_id"], PlanStop.day_number == 1)
                    .order_by(PlanStop.order_index.asc())
                )
            ).scalars().all()
            assert [s.order_index for s in db_stops] == [1, 2, 3, 4, 5]
            assert db_stops[3].place_name == "Chùa Mía"
            assert db_stops[4].place_name == "Nhà Hàng Vườn Hoa Đường Lâm"

        # 2. Reject overlapping time window (16:00-17:30 overlaps Chùa Mía 15:30-17:00)
        with pytest.raises(ValueError, match="Time overlap"):
            await insert_tool(
                state,
                day_number=1,
                time_slot="AFTERNOON",
                start_time="2026-12-26T16:00:00+07:00",
                end_time="2026-12-26T17:30:00+07:00",
                place_name="Đình Mông Phụ",
                place_ref_id="ChIJDinhMongPhu07",
                category="ATTRACTION",
                address="Đường Lâm, Sơn Tây",
                lat=21.1588,
                lng=105.4625,
            )

        # 3. Reject cross-day duplicate place_ref_id (Chùa Mía already on Day 1)
        with pytest.raises(ValueError, match="already scheduled"):
            await insert_tool(
                state,
                day_number=2,
                time_slot="MORNING",
                start_time="2026-12-27T09:00:00+07:00",
                end_time="2026-12-27T10:30:00+07:00",
                place_name="Chùa Mía",
                place_ref_id="ChIJChuaMiaDuongLam05",
                category="ATTRACTION",
                address="Đường Lâm, Sơn Tây",
                lat=21.1570,
                lng=105.4655,
            )

        # 4. Reject pre-dawn dining (03:00 AM RESTAURANT) via Round 8 time guards
        with pytest.raises(ValueError, match="pre-dawn|Unrealistic dining hour"):
            await insert_tool(
                state,
                day_number=2,
                time_slot="MORNING",
                start_time="2026-12-27T03:00:00+07:00",
                end_time="2026-12-27T04:00:00+07:00",
                place_name="Quán Phở Sớm",
                place_ref_id="ChIJPhoSomDuongLam08",
                category="RESTAURANT",
                address="Đường Lâm, Sơn Tây",
                lat=21.1588,
                lng=105.4625,
            )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_64_update_open_stop_reschedules_voting_open_and_rejects_confirmed():
    """update_open_stop shifts open dinner (18:00->19:00), rejects overlap, and refuses mutating SELECTED_AFTER_VOTE stops."""
    engine, session_factory, ids = await _setup_duong_lam_room()
    try:
        verifier = MagicMock()
        verifier.verify_stop = AsyncMock(side_effect=lambda stop, **_: _make_verified_result(stop))
        clustering = GeoClusteringService(geo_service=None, category_aware=True)
        update_tool = build_update_open_stop_tool(
            session_factory,
            map_verifier=verifier,
            geo_clustering=clustering,
        )

        state = AgentState(
            event_id=ids["event_id"],
            destination="Đường Lâm, Sơn Tây, Hà Nội",
            phase=AgentPhase.MICRO_CURATION,
            macro_locked=True,
            final_locked=False,
        )

        # 1. Shift open dinner Stop #4 from 18:00-19:30 to 19:00-20:30
        res = await update_tool(
            state,
            stop_id=ids["stop4_id"],
            start_time="2026-12-26T19:00:00+07:00",
            end_time="2026-12-26T20:30:00+07:00",
            time_slot="EVENING",
        )
        assert res["status"] == "updated"
        assert res["start_time"].startswith("2026-12-26T19:00:00+07:00")
        assert res["end_time"].startswith("2026-12-26T20:30:00+07:00")
        assert res["order_index"] == 4
        broadcasts = state.turn_scratchpad.get("room_ui_broadcasts") or []
        assert any(
            b.get("event_type") == "plan:updated"
            and b.get("payload", {}).get("action") == "stop_updated"
            for b in broadcasts
        )

        # 2. Reject overlap when trying to shift open Stop #4 into Stop #3's window (14:30-16:00)
        with pytest.raises(ValueError, match="Time overlap"):
            await update_tool(
                state,
                stop_id=ids["stop4_id"],
                start_time="2026-12-26T14:30:00+07:00",
                end_time="2026-12-26T16:00:00+07:00",
                time_slot="AFTERNOON",
            )

        # 3. Strictly refuse mutating the venue of an already-confirmed SELECTED_AFTER_VOTE stop (Stop #1)
        with pytest.raises(ValueError, match="already confirmed"):
            await update_tool(
                state,
                stop_id=ids["stop1_id"],
                place_name="Điểm thay thế trái phép",
                place_ref_id="ChIJInvalidVenueChange99",
            )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_65_add_candidate_auto_reopens_confirmed_stop_via_tool_and_api():
    """Adding a candidate to a SELECTED_AFTER_VOTE stop before final_locked auto-reopens it to VOTING_OPEN."""
    engine, session_factory, ids = await _setup_duong_lam_room()
    try:
        # Part A: AI tool `add_stop_candidate_option` on confirmed Stop #1
        add_tool = build_add_stop_candidate_option_tool(session_factory)
        state = AgentState(
            event_id=ids["event_id"],
            destination="Đường Lâm, Sơn Tây, Hà Nội",
            phase=AgentPhase.MICRO_CURATION,
            macro_locked=True,
            final_locked=False,
        )
        res = await add_tool(
            state,
            stop_id=ids["stop1_id"],
            place_name="Vườn Quốc Gia Ba Vì",
            place_ref_id="ChIJVuonQuocGiaBaVi09",
            category="ATTRACTION",
            address="Tản Lĩnh, Ba Vì, Hà Nội",
            lat=21.0811,
            lng=105.3672,
            estimated_cost=60000,
            reason="Điểm tham quan thiên nhiên thay thế cho buổi sáng Ngày 1",
        )
        assert res["status"] == "reopened_and_added"
        assert res["reopened"] is True
        assert res["stop_status"] == "VOTING_OPEN"
        assert res["candidates_count"] == 2
        broadcasts = state.turn_scratchpad.get("room_ui_broadcasts") or []
        assert any(
            b.get("event_type") == "plan:updated"
            and b.get("payload", {}).get("action") == "stop_reopened_with_candidate"
            and b.get("payload", {}).get("stop_id") == ids["stop1_id"]
            for b in broadcasts
        )

        async with session_factory() as db:
            stop1 = (
                await db.execute(select(PlanStop).where(PlanStop.id == ids["stop1_id"]))
            ).scalar_one()
            assert stop1.stop_status == StopStatus.VOTING_OPEN
            assert len(stop1.candidate_options or []) == 2

        # Part B: REST API `POST .../candidates/suggest` on confirmed Stop #2 (no prior candidates)
        async def _override_get_db():
            async with session_factory() as db:
                yield db

        member_actor = EventMember(
            id=str(uuid.uuid4()),
            event_id=ids["event_id"],
            user_id=ids["host_id"],
            role=EventRole.HOST,
        )
        app.dependency_overrides[get_db] = _override_get_db
        app.dependency_overrides[require_member] = lambda: member_actor
        try:
            with patch(
                "app.api.v1.plans.room_socket_manager.broadcast_event",
                new=AsyncMock(),
            ) as mock_ws:
                async with AsyncClient(
                    transport=ASGITransport(app=app),
                    base_url="http://test",
                ) as client:
                    resp = await client.post(
                        f"/api/v1/events/{ids['event_id']}/plans/{ids['plan_id']}/stops/{ids['stop2_id']}/candidates/suggest",
                        json={
                            "place_name": "Bếp Làng Đường Lâm",
                            "place_ref_id": "ChIJBepLangDuongLam10",
                            "category": "RESTAURANT",
                            "address": "Đường Lâm, Sơn Tây",
                            "reason": "Thêm lựa chọn cơm quê",
                        },
                    )
                assert resp.status_code == 200, resp.text
                body = resp.json()
                assert body["status"] == "REOPENED_AND_ADDED"
                assert any(
                    c.kwargs.get("payload", {}).get("action") == "stop_reopened_with_candidate"
                    and c.kwargs.get("payload", {}).get("stop_id") == ids["stop2_id"]
                    for c in mock_ws.await_args_list
                )

            async with session_factory() as db:
                stop2 = (
                    await db.execute(select(PlanStop).where(PlanStop.id == ids["stop2_id"]))
                ).scalar_one()
                assert stop2.stop_status == StopStatus.VOTING_OPEN
                # Candidate #1 (original AI stop) + Candidate #2 (user suggestion)
                assert len(stop2.candidate_options or []) == 2
                assert stop2.candidate_options[0]["place_name"] == "Nhà Cổ Vững Tâm"
                assert stop2.candidate_options[1]["place_name"] == "Bếp Làng Đường Lâm"
        finally:
            app.dependency_overrides.clear()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_65_host_reopen_endpoint_pre_and_post_final_lock():
    """Host POST .../stops/{stop_id}/reopen transitions SELECTED_AFTER_VOTE -> VOTING_OPEN pre-lock, and rejects post-lock."""
    engine, session_factory, ids = await _setup_duong_lam_room()
    try:
        async def _override_get_db():
            async with session_factory() as db:
                yield db

        host_actor = EventMember(
            id=str(uuid.uuid4()),
            event_id=ids["event_id"],
            user_id=ids["host_id"],
            role=EventRole.HOST,
        )
        app.dependency_overrides[get_db] = _override_get_db
        app.dependency_overrides[require_host] = lambda: host_actor
        try:
            with patch(
                "app.api.v1.plans.room_socket_manager.broadcast_event",
                new=AsyncMock(),
            ) as mock_ws:
                async with AsyncClient(
                    transport=ASGITransport(app=app),
                    base_url="http://test",
                ) as client:
                    # 1. Pre-final-lock: Host reopens Stop #3
                    r_ok = await client.post(
                        f"/api/v1/events/{ids['event_id']}/plans/{ids['plan_id']}/stops/{ids['stop3_id']}/reopen"
                    )
                    assert r_ok.status_code == 200, r_ok.text
                    data = r_ok.json()
                    assert data["stop_id"] == ids["stop3_id"]
                    assert data["stop_status"] == "VOTING_OPEN"
                    assert len(data["candidates"]) == 1
                    assert any(
                        c.kwargs.get("payload", {}).get("action") == "stop_reopened"
                        and c.kwargs.get("payload", {}).get("stop_id") == ids["stop3_id"]
                        for c in mock_ws.await_args_list
                    )

                    # 2. Post-final-lock: mark event.final_locked = True -> must reject with HTTP 400
                    async with session_factory() as db:
                        ev = (
                            await db.execute(select(Event).where(Event.id == ids["event_id"]))
                        ).scalar_one()
                        ev.final_locked = True
                        await db.commit()

                    r_blocked = await client.post(
                        f"/api/v1/events/{ids['event_id']}/plans/{ids['plan_id']}/stops/{ids['stop1_id']}/reopen"
                    )
                    assert r_blocked.status_code == 400
                    assert "final-locked" in r_blocked.text.lower()
        finally:
            app.dependency_overrides.clear()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_65_tail_only_auto_curation_guard_on_reopened_earlier_stop():
    """Re-confirming an earlier reopened stop (Stop #1) does NOT post a next-stop nudge; locking the tail Stop #4 posts a pause-to-discuss nudge (Issues 65, 73)."""
    engine, session_factory, ids = await _setup_duong_lam_room()
    try:
        # Prepare state where Stop #4 is ALREADY confirmed, and Stop #1 was reopened to VOTING_OPEN
        async with session_factory() as db:
            stop1 = (
                await db.execute(select(PlanStop).where(PlanStop.id == ids["stop1_id"]))
            ).scalar_one()
            stop4 = (
                await db.execute(select(PlanStop).where(PlanStop.id == ids["stop4_id"]))
            ).scalar_one()
            stop1.stop_status = StopStatus.VOTING_OPEN
            stop4.stop_status = StopStatus.SELECTED_AFTER_VOTE
            await db.commit()

        async def _override_get_db():
            async with session_factory() as db:
                yield db

        host_actor = EventMember(
            id=str(uuid.uuid4()),
            event_id=ids["event_id"],
            user_id=ids["host_id"],
            role=EventRole.HOST,
        )
        app.dependency_overrides[get_db] = _override_get_db
        app.dependency_overrides[require_host] = lambda: host_actor
        try:
            with patch(
                "app.services.room_socket_manager.room_socket_manager.broadcast_event",
                AsyncMock(),
            ) as mock_votes_ws:
                async with AsyncClient(
                    transport=ASGITransport(app=app),
                    base_url="http://test",
                ) as client:
                    # 1. Re-lock earlier Stop #1 -> Stop #2/#3/#4 follow it -> MUST NOT post tail nudge
                    r_lock1 = await client.post(
                        f"/api/v1/events/{ids['event_id']}/plans/{ids['plan_id']}/stops/{ids['stop1_id']}/lock",
                        json={"candidate_id": "orig-1"},
                    )
                    assert r_lock1.status_code == 200, r_lock1.text
                    assert not any(
                        c.kwargs.get("event_type") == "chat:message"
                        for c in mock_votes_ws.await_args_list
                    )

                    # 2. Reopen tail Stop #4 and lock it -> Stop #4 IS the latest stop -> posts pause-to-discuss AI nudge
                    r_reopen4 = await client.post(
                        f"/api/v1/events/{ids['event_id']}/plans/{ids['plan_id']}/stops/{ids['stop4_id']}/reopen"
                    )
                    assert r_reopen4.status_code == 200, r_reopen4.text

                    r_lock4 = await client.post(
                        f"/api/v1/events/{ids['event_id']}/plans/{ids['plan_id']}/stops/{ids['stop4_id']}/lock",
                        json={"candidate_id": "cand-dinner-1"},
                    )
                    assert r_lock4.status_code == 200, r_lock4.text
                    nudge_calls = [
                        c.kwargs
                        for c in mock_votes_ws.await_args_list
                        if c.kwargs.get("event_type") == "chat:message"
                        and c.kwargs.get("user_id") == "ai_agent"
                    ]
                    assert len(nudge_calls) == 1
                    assert "@TripMate" in (nudge_calls[0]["payload"].get("text") or "")
        finally:
            app.dependency_overrides.clear()
    finally:
        await engine.dispose()


def test_issue_64_65_worker_registers_qa_tools_and_instructions():
    """AgentWorkerRuntime exposes insert_plan_stop & update_open_stop in qa_tools with clear guidance."""
    fake_model = MagicMock(spec=LLMModelAbstraction)
    fake_dal = MagicMock(spec=AgentCheckpointDAL)
    runtime = AgentWorkerRuntime(model=fake_model, checkpoint_dal=fake_dal)
    qa_names = {t.name for t in runtime.qa_tools}
    assert "add_stop_candidate_option" in qa_names
    assert "insert_plan_stop" in qa_names
    assert "update_open_stop" in qa_names
    assert "adapt_finalized_stop" in qa_names

    assert "insert_plan_stop" in DEFAULT_QA_INSTRUCTIONS
    assert "update_open_stop" in DEFAULT_QA_INSTRUCTIONS
    assert "add_stop_candidate_option" in DEFAULT_QA_INSTRUCTIONS
    assert "VOTING_OPEN" in DEFAULT_QA_INSTRUCTIONS
    assert "SELECTED_AFTER_VOTE" in DEFAULT_QA_INSTRUCTIONS
