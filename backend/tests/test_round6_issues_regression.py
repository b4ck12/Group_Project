"""Regression tests for Round 6 Day Theme Deduplication & Chat Macro Proposal Draft Plan Creation (Issues 57 & 58)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.ai_agents.persistence import AgentPlanPersistenceService
from app.ai_agents.state import AgentState
from app.ai_agents.toolkits import (
    build_upsert_day_theme_option_tool,
    build_upsert_macro_proposal_tool,
)
from app.api.v1.dependencies import require_host
from app.core.database import Base, get_db
from app.main import app
from app.models.enums import EventRole, PlanStatus
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.room_state import RoomLiveState


async def _create_sqlite_session_factory():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        future=True,
        execution_options={"schema_translate_map": {"core": None, "checkpoints": None}},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    return engine, session_factory


@pytest.mark.asyncio
async def test_issue_57_upsert_day_theme_option_deduplicates_normalized_titles():
    """Issue 57: Reject exact/normalized duplicate day theme titles unless replace_option_id is passed."""
    engine, session_factory = await _create_sqlite_session_factory()
    event_id = str(uuid.uuid4())
    try:
        async with session_factory() as db:
            db.add(
                Event(
                    id=event_id,
                    name="Tam Đảo 3N2Đ",
                    destination="Tam Đảo",
                    total_budget=6000000.0,
                    macro_locked=False,
                    final_locked=False,
                )
            )
            db.add(
                RoomLiveState(
                    event_id=event_id,
                    invite_code="TD-R6-057",
                    plan_stage="empty",
                    prep_state_json={"dest": "Tam Đảo", "days": "3 ngày 2 đêm"},
                    proposals_json=[],
                )
            )
            await db.commit()

            # 1. Seed Option A with 3 daily themes (Option #1 per day)
            macro_res = await AgentPlanPersistenceService.upsert_macro_proposal_in_room(
                db,
                event_id,
                title="Tam Đảo · Săn mây & nghỉ dưỡng",
                vibe="Nhẹ nhàng, thư giãn",
                daily_themes=[
                    {"day": 1, "theme": "Lên núi & nhận phòng", "summary": "Di chuyển lên thị trấn."},
                    {"day": 2, "theme": "Ngắm cảnh thư thái", "summary": "Cafe view mây & dạo thị trấn."},
                    {"day": 3, "theme": "Thư giãn & về Hà Nội", "summary": "Mua đặc sản & khởi hành về."},
                ],
            )
            assert macro_res["plan_id"] is not None

            # 2. Exact & whitespace/case-variant duplicates MUST be rejected with clear ValueError
            with pytest.raises(ValueError, match="already exists on Day 1"):
                await AgentPlanPersistenceService.upsert_day_theme_option_in_room(
                    db,
                    event_id,
                    day_number=1,
                    theme_title="Lên núi & nhận phòng",
                    main_mission="Lặp lại chủ đề ngày 1",
                )

            with pytest.raises(ValueError, match="already exists on Day 2"):
                await AgentPlanPersistenceService.upsert_day_theme_option_in_room(
                    db,
                    event_id,
                    day_number=2,
                    theme_title="  ngắm   cảnh THƯ THÁI  ",
                    main_mission="Trùng tiêu đề khác hoa/thường và khoảng trắng",
                )

            # 3. Genuinely distinct alternative theme appends cleanly as opt2 alongside opt1
            distinct_res = await AgentPlanPersistenceService.upsert_day_theme_option_in_room(
                db,
                event_id,
                day_number=1,
                theme_title="Săn mây & Cafe view núi",
                main_mission="Check-in sớm quán cafe săn mây và ăn đặc sản su su.",
            )
            assert distinct_res["action"] == "added"
            assert distinct_res["option_id"] == "a-d1-opt2"
            assert distinct_res["plan_id"] == macro_res["plan_id"]

            day1_opts = distinct_res["proposals"][0]["daysOverview"][0]["themeOptions"]
            assert [o["themeTitle"] for o in day1_opts] == [
                "Lên núi & nhận phòng",
                "Săn mây & Cafe view núi",
            ]

            # 4. Passing replace_option_id still allows updating mission with the same title
            updated_res = await AgentPlanPersistenceService.upsert_day_theme_option_in_room(
                db,
                event_id,
                day_number=1,
                theme_title="Lên núi & nhận phòng",
                main_mission="Cập nhật mô tả chi tiết hơn cho Phương án 1.",
                replace_option_id="a-d1-opt1",
            )
            assert updated_res["action"] == "updated"
            assert updated_res["option_id"] == "a-d1-opt1"

            # Verify Plan.macro_roadmap stays synchronized with both options
            plan = (
                await db.execute(select(Plan).where(Plan.id == macro_res["plan_id"]))
            ).scalar_one()
            day1_rm = next(item for item in (plan.macro_roadmap or []) if item.get("day") == 1)
            assert len(day1_rm["theme_options"]) == 2
            assert day1_rm["theme_options"][0]["main_mission"] == "Cập nhật mô tả chi tiết hơn cho Phương án 1."
            assert day1_rm["theme_options"][1]["theme_title"] == "Săn mây & Cafe view núi"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_58_upsert_macro_proposal_auto_creates_plan_and_enables_macro_lock():
    """Issue 58: Creating macro proposal from chat on a blank room auto-creates Plan v1 & allows immediate macro-lock."""
    engine, session_factory = await _create_sqlite_session_factory()
    event_id = str(uuid.uuid4())
    host_user_id = str(uuid.uuid4())
    try:
        async with session_factory() as db:
            db.add(
                Event(
                    id=event_id,
                    name="Tam Đảo Cuối Tuần",
                    destination="Tam Đảo",
                    total_budget=8000000.0,
                    macro_locked=False,
                    final_locked=False,
                )
            )
            db.add(
                RoomLiveState(
                    event_id=event_id,
                    invite_code="TD-R6-058",
                    plan_stage="empty",
                    prep_state_json={"dest": "Tam Đảo", "days": "2 ngày 1 đêm"},
                    proposals_json=[],
                )
            )
            await db.commit()

            # Confirm zero plans exist initially
            initial_plans = (
                await db.execute(select(Plan).where(Plan.event_id == event_id))
            ).scalars().all()
            assert initial_plans == []

        # Invoke via tool wrapper to verify both DB persistence AND queued WS broadcasts carry real plan_id
        tool_macro = build_upsert_macro_proposal_tool(session_factory)
        tool_theme = build_upsert_day_theme_option_tool(session_factory)
        state = AgentState(event_id=event_id, destination="Tam Đảo")

        macro_tool_out = await tool_macro(
            state,
            title="Tam Đảo · Săn mây 2N1Đ",
            vibe="Thư giãn, chụp ảnh cafe núi, ẩm thực địa phương",
            daily_themes=[
                {"day": 1, "theme": "Săn mây & Thị trấn sương mù", "summary": "Nhận phòng & dạo quảng trường."},
                {"day": 2, "theme": "Thác Bạc & Đặc sản về Hà Nội", "summary": "Tham quan nhẹ & mua quà."},
            ],
        )
        created_plan_id = macro_tool_out["plan_id"]
        assert created_plan_id is not None

        # Verify queued WS events carry real plan_id
        broadcasts = state.turn_scratchpad.get("room_ui_broadcasts") or []
        assert any(
            b["event_type"] == "room:state_updated" and b["payload"].get("plan_id") == created_plan_id
            for b in broadcasts
        )
        assert any(
            b["event_type"] == "plan:updated" and b["payload"].get("plan_id") == created_plan_id
            for b in broadcasts
        )

        # Verify Plan v1 exists in DB with synced macro_roadmap
        async with session_factory() as db:
            plan = (
                await db.execute(select(Plan).where(Plan.id == created_plan_id))
            ).scalar_one_or_none()
            assert plan is not None
            assert plan.version_number == 1
            assert plan.status == PlanStatus.INITIAL
            assert plan.is_ai_generated is True
            assert plan.is_active is True
            assert plan.title == "Tam Đảo · Săn mây 2N1Đ"
            assert float(plan.total_budget) == 8000000.0
            assert len(plan.macro_roadmap or []) == 2

        # Add a distinct day theme option via tool wrapper
        theme_out = await tool_theme(
            state,
            day_number=1,
            theme_title="Ẩm thực núi rừng & Chợ đêm",
            main_mission="Tập trung trải nghiệm đồ nướng, lẩu gà đen và chợ đêm Tam Đảo.",
        )
        assert theme_out["plan_id"] == created_plan_id
        assert theme_out["option_id"] == "a-d1-opt2"

        # Now call POST /api/v1/events/{event_id}/plans/{plan_id}/macro-lock directly!
        host_member = EventMember(event_id=event_id, user_id=host_user_id, role=EventRole.HOST)

        async def _override_get_db():
            async with session_factory() as sess:
                yield sess

        app.dependency_overrides[get_db] = _override_get_db
        app.dependency_overrides[require_host] = lambda: host_member
        try:
            with (
                patch("app.api.v1.plans.enqueue_ai_task", new=AsyncMock()) as mock_enqueue,
                patch(
                    "app.api.v1.plans.room_socket_manager.broadcast_event",
                    new=AsyncMock(),
                ),
                patch(
                    "app.api.v1.plans.NotificationService.dispatch_voting_opened_in_background",
                    new=AsyncMock(),
                ),
            ):
                transport = ASGITransport(app=app)
                async with AsyncClient(transport=transport, base_url="http://test") as client:
                    resp = await client.post(
                        f"/api/v1/events/{event_id}/plans/{created_plan_id}/macro-lock",
                        json={"macro_locked": True},
                    )
                assert resp.status_code == 200, resp.text
                body = resp.json()
                assert body["macro_locked"] is True
                assert len(body["roadmap_themes"]) == 2
                mock_enqueue.assert_awaited_once()
                assert mock_enqueue.await_args.kwargs["task_type"] == "CURATE_NEXT_STOP"
        finally:
            app.dependency_overrides.clear()
    finally:
        await engine.dispose()
