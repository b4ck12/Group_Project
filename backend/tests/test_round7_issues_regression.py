"""Regression tests for Round 7 Cross-Day Stop Deduplication & CURATE_NEXT_STOP In-Flight Lock (Issue 60)."""

from __future__ import annotations

from decimal import Decimal
import json
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.ai_agents.dal import AgentCheckpointDAL
from app.ai_agents.grounding.map_verifier import (
    PlaceVerificationResult,
    VerificationStatus,
)
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmRequest,
    LlmResponse,
    Message,
)
from app.ai_agents.state import AgentPhase, AgentState, DailyThemeDTO, PlaceStopDTO
from app.ai_agents.toolkits import (
    build_commit_micro_plan_tool,
    build_commit_next_stop_tool,
)
from app.api.v1.dependencies import require_member
from app.core.database import Base, get_db
from app.core.redis_events import (
    acquire_curate_next_stop_lock,
    release_curate_next_stop_lock,
)
from app.main import app
from app.models.enums import EventRole, PlanStatus, StopStatus
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.worker import AgentWorkerRuntime


def _verified_result(stop_like) -> PlaceVerificationResult:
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


def _stop_payload(
    *,
    day_number: int,
    order_index: int = 1,
    time_slot: str = "MORNING",
    place_name: str,
    place_ref_id: str,
    category: str = "ATTRACTION",
    lat: float = 21.4560,
    lng: float = 105.6430,
    backup_options: list | None = None,
    candidate_options: list | None = None,
) -> dict:
    date_str = f"2027-01-0{day_number}"
    return {
        "day_number": day_number,
        "stop_date": date_str,
        "time_slot": time_slot,
        "order_index": order_index,
        "start_time": f"{date_str}T09:00:00+07:00",
        "end_time": f"{date_str}T10:30:00+07:00",
        "duration_minutes": 90,
        "place_name": place_name,
        "place_ref_id": place_ref_id,
        "address": "Thị trấn Tam Đảo, Phú Thọ",
        "category": category,
        "lat": lat,
        "lng": lng,
        "estimated_cost": "100000",
        "cost_per_person": "50000",
        "candidate_options": candidate_options or [],
        "backup_options": backup_options or [],
    }


@pytest.mark.asyncio
async def test_issue_60_commit_next_stop_blocks_cross_day_duplicates_and_filters_candidates():
    """Issue 60: commit_next_stop rejects venues already scheduled on Day 1 when curating Day 2 and strips used POIs from candidates/backups."""
    verifier = MagicMock()
    verifier.verify_stop = AsyncMock(side_effect=lambda stop, destination=None: _verified_result(stop))
    tool_fn = build_commit_next_stop_tool(map_verifier=verifier)

    day1_stop = PlaceStopDTO.model_validate(
        {
            **_stop_payload(
                day_number=1,
                order_index=1,
                place_name="Quảng trường Tam Đảo",
                place_ref_id="ChIJQuangTruongTamDao01",
            ),
            "stop_status": StopStatus.SELECTED_AFTER_VOTE,
        }
    )

    state = AgentState(
        event_id=str(uuid.uuid4()),
        destination="Tam Đảo",
        macro_locked=True,
        final_locked=False,
        phase=AgentPhase.MICRO_CURATION,
        total_budget=Decimal("6000000"),
        plan_stops=[day1_stop],
    )

    # 1. Repeating Day 1 venue on Day 2 MUST raise ValueError citing Day 1
    with pytest.raises(ValueError, match="already scheduled on Day 1"):
        await tool_fn(
            state,
            output={
                "summary": "Repeat square on day 2",
                "stop": _stop_payload(
                    day_number=2,
                    order_index=1,
                    place_name="Quảng trường Tam Đảo",
                    place_ref_id="ChIJQuangTruongTamDao01",
                ),
                "is_day_complete": False,
                "is_itinerary_complete": False,
            },
        )

    # 2. Fresh Day 2 venue succeeds, and Day 1 venue is stripped from both candidate_options and backup_options
    res = await tool_fn(
        state,
        output={
            "summary": "Fresh morning stop on Day 2",
            "stop": _stop_payload(
                day_number=2,
                order_index=1,
                place_name="Cổng Trời Tam Đảo",
                place_ref_id="ChIJCongTroiTamDao0002",
                candidate_options=[
                    {
                        "candidate_id": "c1",
                        "place_name": "Cổng Trời Tam Đảo",
                        "place_ref_id": "ChIJCongTroiTamDao0002",
                        "category": "ATTRACTION",
                        "estimated_cost": 50000,
                        "distance_km": 0.0,
                    },
                    {
                        "candidate_id": "c-dup",
                        "place_name": "Quảng trường Tam Đảo",
                        "place_ref_id": "ChIJQuangTruongTamDao01",
                        "category": "ATTRACTION",
                        "estimated_cost": 0,
                        "distance_km": 0.4,
                    },
                    {
                        "candidate_id": "c2",
                        "place_name": "Nhà Thờ Đá Tam Đảo",
                        "place_ref_id": "ChIJNhaThoDaTamDao0003",
                        "category": "ATTRACTION",
                        "estimated_cost": 0,
                        "distance_km": 0.5,
                    },
                ],
                backup_options=[
                    {
                        "option_index": 2,
                        "place_name": "Quảng trường Tam Đảo",
                        "place_ref_id": "ChIJQuangTruongTamDao01",
                        "category": "ATTRACTION",
                        "estimated_cost": 0,
                        "distance_km": 0.4,
                    },
                    {
                        "option_index": 3,
                        "place_name": "Thác Bạc Tam Đảo",
                        "place_ref_id": "ChIJThacBacTamDao00004",
                        "category": "ATTRACTION",
                        "estimated_cost": 0,
                        "distance_km": 0.7,
                    },
                ],
            ),
            "is_day_complete": False,
            "is_itinerary_complete": False,
        },
    )

    assert res["status"] == "committed"
    assert res["day_number"] == 2
    added = state.plan_stops[-1]
    assert [c.place_ref_id for c in added.candidate_options] == [
        "ChIJCongTroiTamDao0002",
        "ChIJNhaThoDaTamDao0003",
    ]
    assert [b.place_ref_id for b in added.backup_options] == ["ChIJThacBacTamDao00004"]


@pytest.mark.asyncio
async def test_issue_60_commit_micro_plan_rejects_cross_day_duplicates():
    """Issue 60: Bulk commit_micro_plan also rejects repeating the same place_ref_id across days."""
    verifier = MagicMock()
    verifier.verify_stops_batch = AsyncMock(
        side_effect=lambda stops, destination=None: [_verified_result(s) for s in stops]
    )
    tool_fn = build_commit_micro_plan_tool(map_verifier=verifier)
    state = AgentState(
        event_id=str(uuid.uuid4()),
        destination="Tam Đảo",
        macro_locked=True,
        final_locked=False,
        phase=AgentPhase.MICRO_CURATION,
        total_budget=Decimal("6000000"),
    )

    with pytest.raises(ValueError, match="Duplicate venues detected across itinerary stops"):
        await tool_fn(
            state,
            output={
                "summary": "2-day plan with duplicate square",
                "stops": [
                    _stop_payload(
                        day_number=1,
                        order_index=1,
                        place_name="Quảng trường Tam Đảo",
                        place_ref_id="ChIJQuangTruongTamDao01",
                    ),
                    _stop_payload(
                        day_number=2,
                        order_index=1,
                        place_name="Quảng trường Tam Đảo",
                        place_ref_id="ChIJQuangTruongTamDao01",
                    ),
                ],
            },
        )


@pytest.mark.asyncio
async def test_issue_60_worker_filters_cached_poi_pool_and_releases_curate_lock():
    """Issue 60: Worker filters already-used POIs out of cached_poi_pool and always releases Redis curate lock."""
    event_id = str(uuid.uuid4())
    plan_id = str(uuid.uuid4())
    captured_instructions: list[str] = []

    class _InspectingModel(LLMModelAbstraction):
        def __init__(self) -> None:
            pass

        async def generate(self, request: LlmRequest) -> LlmResponse:
            joined = (
                "\n".join(request.instructions)
                if isinstance(request.instructions, list)
                else str(request.instructions or "")
            )
            captured_instructions.append(joined)
            return LlmResponse(
                content=[Message(role="assistant", content="Không tìm được thêm điểm.")],
                provider="deepseek",
                model="deepseek-chat",
                usage_metadata={"input_tokens": 10, "output_tokens": 5},
            )

    day1_stop = PlaceStopDTO.model_validate(
        {
            **_stop_payload(
                day_number=1,
                order_index=1,
                place_name="Quảng trường Tam Đảo",
                place_ref_id="ChIJUsedDay1Venue00001",
            ),
            "stop_status": StopStatus.SELECTED_AFTER_VOTE,
        }
    )
    initial_state = AgentState(
        event_id=event_id,
        destination="Tam Đảo",
        macro_locked=True,
        final_locked=False,
        phase=AgentPhase.MICRO_CURATION,
        daily_themes=[
            DailyThemeDTO(day=1, theme="Ngày 1"),
            DailyThemeDTO(day=2, theme="Ngày 2"),
        ],
        plan_stops=[day1_stop],
        user_desires={
            "cached_poi_pool": [
                {"place_id": "ChIJUsedDay1Venue00001", "name": "Quảng trường Tam Đảo"},
                {"place_id": "ChIJFreshDay2Venue0002", "name": "Cổng Trời Tam Đảo"},
            ]
        },
    )

    mock_dal = MagicMock(spec=AgentCheckpointDAL)
    mock_dal.recover_or_initialize_state = AsyncMock(return_value=(initial_state, True))
    mock_dal.save_checkpoint = AsyncMock(return_value=MagicMock(version=3))

    runtime = AgentWorkerRuntime(
        model=_InspectingModel(),
        checkpoint_dal=mock_dal,
        session_factory=None,
    )

    with (
        patch("app.worker.publish_room_event", new=AsyncMock()),
        patch("app.worker.release_curate_next_stop_lock", new=AsyncMock()) as mock_release,
    ):
        await runtime.execute_task(
            event_id=event_id,
            task_type="CURATE_NEXT_STOP",
            payload={"event_id": event_id, "plan_id": plan_id},
        )

    assert captured_instructions, "Expected worker to invoke model with progressive instructions"
    marker = "CURRENT PROGRESSIVE CURATION STATE (authoritative DB truth):\n"
    raw_json = captured_instructions[0].split(marker, 1)[1].splitlines()[0]
    ctx = json.loads(raw_json)
    assert ctx["already_used_place_ref_ids"] == ["ChIJUsedDay1Venue00001"]
    assert [p["place_id"] for p in ctx["cached_poi_pool"]] == ["ChIJFreshDay2Venue0002"]
    mock_release.assert_awaited_once_with(event_id, plan_id)


@pytest.mark.asyncio
async def test_issue_60_redis_in_flight_lock_and_curate_next_stop_endpoint_dedup():
    """Issue 60: Redis lock prevents duplicate concurrent CURATE_NEXT_STOP enqueues until released."""
    fake_store: dict[str, str] = {}

    class _FakeRedis:
        async def set(self, key: str, value: str, *, nx: bool = False, ex: int | None = None):
            if nx and key in fake_store:
                return False
            fake_store[key] = value
            return True

        async def delete(self, *keys: str):
            for k in keys:
                fake_store.pop(k, None)

    fake_redis = _FakeRedis()
    event_id = str(uuid.uuid4())
    plan_id = str(uuid.uuid4())

    assert await acquire_curate_next_stop_lock(event_id, plan_id, redis_client=fake_redis) is True
    assert await acquire_curate_next_stop_lock(event_id, plan_id, redis_client=fake_redis) is False
    await release_curate_next_stop_lock(event_id, plan_id, redis_client=fake_redis)
    assert await acquire_curate_next_stop_lock(event_id, plan_id, redis_client=fake_redis) is True
    await release_curate_next_stop_lock(event_id, plan_id, redis_client=fake_redis)

    # Also verify POST /curate-next-stop returns ALREADY_IN_PROGRESS without re-enqueuing when lock is held
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        future=True,
        execution_options={"schema_translate_map": {"core": None, "checkpoints": None}},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    user_id = str(uuid.uuid4())
    try:
        async with session_factory() as db:
            db.add(
                Event(
                    id=event_id,
                    name="Tam Đảo Lock Test",
                    destination="Tam Đảo",
                    macro_locked=True,
                    final_locked=False,
                )
            )
            db.add(
                Plan(
                    id=plan_id,
                    event_id=event_id,
                    version_number=1,
                    title="Tam Đảo v1",
                    status=PlanStatus.VOTING,
                    is_active=True,
                )
            )
            await db.commit()

        async def _override_get_db():
            async with session_factory() as sess:
                yield sess

        app.dependency_overrides[get_db] = _override_get_db
        app.dependency_overrides[require_member] = lambda: EventMember(
            event_id=event_id, user_id=user_id, role=EventRole.HOST
        )
        try:
            with (
                patch("app.core.redis_events.get_redis_client", return_value=fake_redis),
                patch("app.api.v1.plans.enqueue_ai_task", new=AsyncMock()) as mock_enqueue,
                patch(
                    "app.api.v1.plans.room_socket_manager.broadcast_event",
                    new=AsyncMock(),
                ),
            ):
                transport = ASGITransport(app=app)
                async with AsyncClient(transport=transport, base_url="http://test") as client:
                    first = await client.post(
                        f"/api/v1/events/{event_id}/plans/{plan_id}/curate-next-stop",
                        json={},
                    )
                    second = await client.post(
                        f"/api/v1/events/{event_id}/plans/{plan_id}/curate-next-stop",
                        json={},
                    )

                assert first.status_code == 200
                assert first.json()["status"] == "QUEUED"
                assert second.status_code == 200
                assert second.json()["status"] == "ALREADY_IN_PROGRESS"
                assert mock_enqueue.await_count == 1
        finally:
            app.dependency_overrides.clear()
    finally:
        await engine.dispose()
