"""Regression tests for Round 14 Issue 80 — Natural Agent-Generated Post-Lock Discussion Nudge."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.ai_agents.dal import AgentCheckpointDAL
from app.ai_agents.model_abstraction import (
    AllProvidersFailedError,
    LLMModelAbstraction,
    LlmRequest,
    LlmResponse,
    Message,
)
from app.api.v1.dependencies import require_host
from app.api.v1.votes import build_post_lock_discussion_nudge
from app.core.database import Base, get_db
from app.main import app
from app.models.chat_message import ChatMessage
from app.models.enums import (
    ChatMessageType,
    ChatRole,
    EventRole,
    PlanStatus,
    StopCategory,
    StopStatus,
    TimeSlot,
)
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.models.user import User
from app.worker import AgentWorkerRuntime, POST_LOCK_NUDGE_INSTRUCTIONS, process_stream_entry

_VN_TZ = timezone(timedelta(hours=7))


async def _create_solo_tam_dao_room(*, group_size: int = 1):
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        execution_options={"schema_translate_map": {"core": None, "checkpoints": None}},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ev_id = str(uuid.uuid4())
    plan_id = str(uuid.uuid4())
    stop1_id = str(uuid.uuid4())
    stop2_id = str(uuid.uuid4())
    host_uid = str(uuid.uuid4())

    async with session_factory() as db:
        db.add(User(id=host_uid, email="solo@example.com", full_name="Duong", password_hash="x"))
        db.add(
            Event(
                id=ev_id,
                name="Tam Đảo Solo",
                destination="Tam Đảo",
                macro_locked=True,
                final_locked=False,
            )
        )
        db.add(EventMember(id=str(uuid.uuid4()), event_id=ev_id, user_id=host_uid, role=EventRole.HOST))
        for idx in range(1, group_size):
            uid = str(uuid.uuid4())
            db.add(User(id=uid, email=f"mem{idx}@example.com", full_name=f"Member {idx}", password_hash="x"))
            db.add(EventMember(id=str(uuid.uuid4()), event_id=ev_id, user_id=uid, role=EventRole.MEMBER))

        db.add(
            Plan(
                id=plan_id,
                event_id=ev_id,
                version_number=1,
                title="Tam Đảo v1",
                status=PlanStatus.VOTING,
                is_active=True,
                macro_roadmap=[
                    {"day": 1, "theme": "Lên núi thong thả & chill view mây", "main_mission": "Ăn sáng, nhận phòng homestay, dạo thị trấn"},
                    {"day": 2, "theme": "Săn mây sớm & về Hà Nội", "main_mission": "Cà phê săn mây & về"},
                ],
            )
        )
        db.add(
            PlanStop(
                id=stop1_id,
                plan_id=plan_id,
                day_number=1,
                order_index=1,
                time_slot=TimeSlot.MORNING,
                start_time=datetime(2027, 1, 2, 6, 30, tzinfo=_VN_TZ),
                end_time=datetime(2027, 1, 2, 8, 15, tzinfo=_VN_TZ),
                place_name="Hà Nội → Tam Đảo",
                place_ref_id="intercity-hn-td",
                category=StopCategory.TRANSPORT,
                stop_status=StopStatus.SELECTED_AFTER_VOTE,
                metadata_={"slot_title": "Khởi hành & Di chuyển"},
            )
        )
        db.add(
            PlanStop(
                id=stop2_id,
                plan_id=plan_id,
                day_number=1,
                order_index=2,
                time_slot=TimeSlot.MORNING,
                start_time=datetime(2027, 1, 2, 8, 15, tzinfo=_VN_TZ),
                end_time=datetime(2027, 1, 2, 9, 15, tzinfo=_VN_TZ),
                place_name="Nhà Hàng Quang Vi tam đảo ( cháo , bún phở sáng )",
                place_ref_id="ChIJQuangVi01",
                category=StopCategory.RESTAURANT,
                stop_status=StopStatus.VOTING_OPEN,
                metadata_={"slot_title": "Ăn sáng nóng"},
                candidate_options=[
                    {
                        "candidate_id": "cand-1",
                        "place_name": "Nhà Hàng Quang Vi tam đảo ( cháo , bún phở sáng )",
                        "place_ref_id": "ChIJQuangVi01",
                        "lat": 21.4567,
                        "lng": 105.6458,
                    }
                ],
            )
        )
        db.add(
            ChatMessage(
                id=str(uuid.uuid4()),
                event_id=ev_id,
                user_id=None,
                role=ChatRole.AI,
                message_type=ChatMessageType.AGENT_TRIGGER,
                content="Chốt xong bữa sáng thì mình sẽ tìm homestay view núi để bạn nhận phòng nghỉ chân nhé.",
            )
        )
        await db.commit()

    return engine, session_factory, {
        "event_id": ev_id,
        "plan_id": plan_id,
        "stop1_id": stop1_id,
        "stop2_id": stop2_id,
        "host_uid": host_uid,
    }


def test_issue_80_template_fallback_respects_solo_vs_group_and_avoids_nested_parens():
    roadmap = [
        {"day": 1, "theme": "Lên núi thong thả & chill view mây"},
        {"day": 2, "theme": "Săn mây sớm"},
    ]
    stop = PlanStop(
        id="s-qv",
        plan_id="p-1",
        day_number=1,
        order_index=2,
        time_slot=TimeSlot.MORNING,
        place_name="Nhà Hàng Quang Vi tam đảo ( cháo , bún phở sáng )",
        start_time=datetime(2027, 1, 2, 8, 15, tzinfo=_VN_TZ),
        end_time=datetime(2027, 1, 2, 9, 15, tzinfo=_VN_TZ),
    )

    solo_msg = build_post_lock_discussion_nudge(stop, macro_roadmap=roadmap, group_size=1)
    assert "Cả nhóm" not in solo_msg
    assert "Trưởng nhóm" not in solo_msg
    assert "Bạn " in solo_msg
    assert "))" not in solo_msg
    assert "@TripMate" in solo_msg
    assert "Tìm điểm tiếp theo" in solo_msg

    group_msg = build_post_lock_discussion_nudge(stop, macro_roadmap=roadmap, group_size=4)
    assert "Cả nhóm" in group_msg
    assert "))" not in group_msg

    final_solo = build_post_lock_discussion_nudge(
        stop, macro_roadmap=roadmap, is_itinerary_complete=True, group_size=1
    )
    assert "Trưởng nhóm" not in final_solo
    assert "Khóa lịch" in final_solo


@pytest.mark.asyncio
async def test_issue_80_lock_stop_enqueues_post_lock_nudge_on_tail_only():
    engine, session_factory, ids = await _create_solo_tam_dao_room(group_size=1)
    host = EventMember(id="m-h", event_id=ids["event_id"], user_id=ids["host_uid"], role=EventRole.HOST)

    async def override_get_db():
        async with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_host] = lambda: host
    try:
        with (
            patch("app.api.v1.votes.enqueue_ai_task", AsyncMock(return_value="100-0")) as mock_eq,
            patch("app.services.room_socket_manager.room_socket_manager.broadcast_event", AsyncMock()) as mock_ws,
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                # 1. Locking tail stop #2 enqueues POST_LOCK_NUDGE and does NOT post template immediately
                r_tail = await client.post(
                    f"/api/v1/events/{ids['event_id']}/plans/{ids['plan_id']}/stops/{ids['stop2_id']}/lock",
                    json={"candidate_id": "cand-1"},
                )
                assert r_tail.status_code == 200, r_tail.text
                mock_eq.assert_awaited_once()
                assert mock_eq.await_args.kwargs["task_type"] == "POST_LOCK_NUDGE"
                assert mock_eq.await_args.kwargs["payload"]["plan_id"] == ids["plan_id"]
                assert mock_eq.await_args.kwargs["payload"]["locked_stop_id"] == ids["stop2_id"]
                assert mock_eq.await_args.kwargs["payload"]["user_id"] == ids["host_uid"]
                assert not any(
                    c.kwargs.get("event_type") == "chat:message" for c in mock_ws.await_args_list
                )

                # 2. Re-opening & re-locking earlier stop #1 MUST NOT enqueue POST_LOCK_NUDGE
                mock_eq.reset_mock()
                async with session_factory() as db:
                    s1 = (
                        await db.execute(select(PlanStop).where(PlanStop.id == ids["stop1_id"]))
                    ).scalar_one()
                    s1.stop_status = StopStatus.VOTING_OPEN
                    s1.candidate_options = [
                        {
                            "candidate_id": "cand-dep",
                            "place_name": "Hà Nội → Tam Đảo",
                            "place_ref_id": "intercity-hn-td",
                        }
                    ]
                    await db.commit()

                r_earlier = await client.post(
                    f"/api/v1/events/{ids['event_id']}/plans/{ids['plan_id']}/stops/{ids['stop1_id']}/lock",
                    json={"candidate_id": "cand-dep"},
                )
                assert r_earlier.status_code == 200, r_earlier.text
                mock_eq.assert_not_awaited()
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_80_worker_post_lock_nudge_calls_llm_once_zero_tools_persists_and_broadcasts():
    engine, session_factory, ids = await _create_solo_tam_dao_room(group_size=1)
    try:
        # Mark Stop #2 as already locked (just after /lock committed)
        async with session_factory() as db:
            s2 = (await db.execute(select(PlanStop).where(PlanStop.id == ids["stop2_id"]))).scalar_one()
            s2.stop_status = StopStatus.SELECTED_AFTER_VOTE
            await db.commit()

        captured_requests: list[LlmRequest] = []

        async def _fake_generate(req: LlmRequest) -> LlmResponse:
            captured_requests.append(req)
            return LlmResponse(
                content=[
                    Message(
                        role="assistant",
                        content=(
                            "Đã chốt bữa sáng tại Nhà Hàng Quang Vi từ 08:15–09:15 nhé! "
                            "Tiếp theo bạn muốn mình tìm homestay view núi để nhận phòng nghỉ chân không? "
                            "Bạn cứ ghi chú tự nhiên trong chat rồi tag @TripMate hoặc bấm Tìm điểm tiếp theo khi sẵn sàng nhé."
                        ),
                    )
                ],
                provider="deepseek",
                model="deepseek-flash",
                usage_metadata={"input_tokens": 310, "output_tokens": 85, "cached_input_tokens": 128},
            )

        mock_model = MagicMock(spec=LLMModelAbstraction)
        mock_model.generate = AsyncMock(side_effect=_fake_generate)

        runtime = AgentWorkerRuntime(
            model=mock_model,
            checkpoint_dal=AgentCheckpointDAL(session_factory=session_factory),
            session_factory=session_factory,
        )
        runtime._record_metrics = AsyncMock()  # type: ignore[method-assign]

        redis_client = AsyncMock()
        redis_client.xack = AsyncMock(return_value=1)

        with patch("app.worker.publish_room_event", new_callable=AsyncMock) as mock_pub:
            envelope = await process_stream_entry(
                redis_client,
                "200-0",
                {
                    "event_id": ids["event_id"],
                    "task_type": "POST_LOCK_NUDGE",
                    "payload": json.dumps(
                        {
                            "plan_id": ids["plan_id"],
                            "locked_stop_id": ids["stop2_id"],
                            "user_id": ids["host_uid"],
                        }
                    ),
                },
                runtime=runtime,
            )

        # Single zero-tool LLM call with solo context + recent chat
        assert len(captured_requests) == 1
        req = captured_requests[0]
        assert req.tools == []
        assert req.instructions[0] == POST_LOCK_NUDGE_INSTRUCTIONS
        ctx_json = req.instructions[1].split("Post-Lock Context:\n", 1)[1]
        ctx = json.loads(ctx_json)
        assert ctx["group_size"] == 1
        assert ctx["has_hotel_stop_in_plan"] is False
        assert ctx["locked_stop"]["place_name"].startswith("Nhà Hàng Quang Vi")
        assert any("homestay view núi" in line for line in ctx["recent_chat"])

        # Persisted in core.chat_messages & broadcast with user_id="ai_agent" + XACKed
        assert envelope["agent_result"]["status"] == "completed"
        assert envelope["agent_result"]["post_lock_nudge"] is True
        redis_client.xack.assert_awaited_once()
        assert any(
            c.kwargs.get("event_type") == "chat:message"
            and c.kwargs.get("user_id") == "ai_agent"
            and "homestay view núi" in (c.kwargs.get("payload", {}).get("agent_result", {}).get("answer") or "")
            for c in mock_pub.await_args_list
        )

        async with session_factory() as db:
            msgs = (
                await db.execute(select(ChatMessage).where(ChatMessage.event_id == ids["event_id"]))
            ).scalars().all()
            nudge_msgs = [m for m in msgs if isinstance(m.metadata_, dict) and m.metadata_.get("post_lock_nudge")]
            assert len(nudge_msgs) == 1
            assert nudge_msgs[0].role == ChatRole.AI
            assert "homestay view núi" in nudge_msgs[0].content

        runtime._record_metrics.assert_awaited_once()
        assert runtime._record_metrics.await_args.kwargs["agent_name"] == "tripmate_post_lock_nudge"
        assert runtime._record_metrics.await_args.kwargs["status"] == "SUCCESS"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_80_worker_post_lock_nudge_skips_stale_before_and_after_llm():
    engine, session_factory, ids = await _create_solo_tam_dao_room(group_size=1)
    try:
        # Case 1: Stale BEFORE LLM (Stop #2 is still VOTING_OPEN / new open stop exists)
        mock_model = MagicMock(spec=LLMModelAbstraction)
        mock_model.generate = AsyncMock()
        runtime = AgentWorkerRuntime(
            model=mock_model,
            checkpoint_dal=AgentCheckpointDAL(session_factory=session_factory),
            session_factory=session_factory,
        )
        redis_client = AsyncMock()
        redis_client.xack = AsyncMock(return_value=1)

        with patch("app.worker.publish_room_event", new_callable=AsyncMock) as mock_pub:
            env1 = await process_stream_entry(
                redis_client,
                "201-0",
                {
                    "event_id": ids["event_id"],
                    "task_type": "POST_LOCK_NUDGE",
                    "payload": json.dumps(
                        {"plan_id": ids["plan_id"], "locked_stop_id": ids["stop2_id"]}
                    ),
                },
                runtime=runtime,
            )

        assert env1["agent_result"]["status"] == "skipped"
        assert env1["agent_result"]["reason"] == "stale_before_llm"
        mock_model.generate.assert_not_awaited()
        assert not any(c.kwargs.get("event_type") == "chat:message" for c in mock_pub.await_args_list)
        redis_client.xack.assert_awaited_once()

        # Case 2: Fresh before LLM, becomes STALE during LLM call (new Stop #3 VOTING_OPEN arrives in-flight)
        async with session_factory() as db:
            s2 = (await db.execute(select(PlanStop).where(PlanStop.id == ids["stop2_id"]))).scalar_one()
            s2.stop_status = StopStatus.SELECTED_AFTER_VOTE
            await db.commit()

        async def _generate_while_stop3_created(_req: LlmRequest) -> LlmResponse:
            async with session_factory() as db:
                db.add(
                    PlanStop(
                        id=str(uuid.uuid4()),
                        plan_id=ids["plan_id"],
                        day_number=1,
                        order_index=3,
                        time_slot=TimeSlot.MORNING,
                        start_time=datetime(2027, 1, 2, 10, 0, tzinfo=_VN_TZ),
                        end_time=datetime(2027, 1, 2, 11, 30, tzinfo=_VN_TZ),
                        place_name="Chân Mây Homestay",
                        place_ref_id="ChIJChanMay03",
                        category=StopCategory.HOTEL,
                        stop_status=StopStatus.VOTING_OPEN,
                    )
                )
                await db.commit()
            return LlmResponse(
                content=[Message(role="assistant", content="Stale nudge that must not be posted.")],
                provider="deepseek",
                model="deepseek-flash",
                usage_metadata={"input_tokens": 100, "output_tokens": 30},
            )

        mock_model.generate = AsyncMock(side_effect=_generate_while_stop3_created)
        runtime._record_metrics = AsyncMock()  # type: ignore[method-assign]
        redis_client.xack.reset_mock()

        with patch("app.worker.publish_room_event", new_callable=AsyncMock) as mock_pub:
            env2 = await process_stream_entry(
                redis_client,
                "202-0",
                {
                    "event_id": ids["event_id"],
                    "task_type": "POST_LOCK_NUDGE",
                    "payload": json.dumps(
                        {"plan_id": ids["plan_id"], "locked_stop_id": ids["stop2_id"]}
                    ),
                },
                runtime=runtime,
            )

        assert env2["agent_result"]["status"] == "skipped"
        assert env2["agent_result"]["reason"] == "stale_after_llm"
        assert not any(c.kwargs.get("event_type") == "chat:message" for c in mock_pub.await_args_list)
        redis_client.xack.assert_awaited_once()

        async with session_factory() as db:
            msgs = (
                await db.execute(select(ChatMessage).where(ChatMessage.event_id == ids["event_id"]))
            ).scalars().all()
            assert not any(isinstance(m.metadata_, dict) and m.metadata_.get("post_lock_nudge") for m in msgs)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_issue_80_worker_post_lock_nudge_falls_back_to_solo_template_on_llm_error():
    engine, session_factory, ids = await _create_solo_tam_dao_room(group_size=1)
    try:
        async with session_factory() as db:
            s2 = (await db.execute(select(PlanStop).where(PlanStop.id == ids["stop2_id"]))).scalar_one()
            s2.stop_status = StopStatus.SELECTED_AFTER_VOTE
            await db.commit()

        mock_model = MagicMock(spec=LLMModelAbstraction)
        mock_model.generate = AsyncMock(side_effect=AllProvidersFailedError("deepseek down"))

        runtime = AgentWorkerRuntime(
            model=mock_model,
            checkpoint_dal=AgentCheckpointDAL(session_factory=session_factory),
            session_factory=session_factory,
        )
        runtime._record_metrics = AsyncMock()  # type: ignore[method-assign]

        res = await runtime.execute_task(
            event_id=ids["event_id"],
            task_type="POST_LOCK_NUDGE",
            payload={"plan_id": ids["plan_id"], "locked_stop_id": ids["stop2_id"]},
        )

        assert res["status"] == "completed"
        assert res["used_fallback_template"] is True
        assert "Cả nhóm" not in res["answer"]
        assert "Bạn " in res["answer"]
        assert "))" not in res["answer"]
        assert "@TripMate" in res["answer"]
        runtime._record_metrics.assert_awaited_once()
        assert runtime._record_metrics.await_args.kwargs["status"] == "ERROR"
    finally:
        await engine.dispose()
