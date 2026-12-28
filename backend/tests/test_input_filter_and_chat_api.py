"""Unit and API integration tests for TASK-404 (Gateway Input Filter & Chat API)."""

from datetime import date, datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException, status
from httpx import ASGITransport, AsyncClient
import pytest

from app.api.v1.dependencies import get_event_membership, require_member
from app.core.database import get_db
from app.main import app
from app.middleware.input_filter import GatewayInputFilter
from app.models.chat_message import ChatMessage
from app.models.enums import BudgetTier, ChatMessageType, ChatRole, EventRole
from app.models.event import Event, EventMember
from app.schemas.plan import PlanGenerateRequest
from app.services.filter_service import (
    EventFilterContext,
    FilterDecision,
    InputFilterService,
)


def _make_scalar_result(value):
    result = MagicMock()
    result.scalar_one_or_none.return_value = value
    result.scalar_one.return_value = value
    return result


def _make_scalars_all_result(values):
    result = MagicMock()
    scalars_mock = MagicMock()
    scalars_mock.all.return_value = values
    result.scalars.return_value = scalars_mock
    return result


def _make_mock_db(execute_side_effects):
    db = MagicMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.execute = AsyncMock(side_effect=execute_side_effects)
    return db


def _sample_event(
    *,
    event_id: str = "evt_404",
    destination=None,
    location=None,
    start_date=None,
    end_date=None,
    budget_tier=BudgetTier.MODERATE,
):
    return Event(
        id=event_id,
        name="Chuyến đi nhóm",
        destination=destination,
        location=location,
        start_date=start_date,
        end_date=end_date,
        budget_tier=budget_tier,
    )


def _member(event_id: str = "evt_404", role: EventRole = EventRole.MEMBER):
    return EventMember(
        id="mem_404",
        event_id=event_id,
        user_id="usr_404",
        role=role,
    )


# ---------------------------------------------------------------------------
# 1. Unit Tests — InputFilterService (Step 1 Noise Filter & Step 2 Core Params)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "hello",
        "Hi!",
        "ok",
        "oke nhé",
        "hahahaha",
        "aaaaaa",
        "🔥🔥🔥",
        "Đi mấy giờ thế",
        "Mọi người ăn gì chưa",
        "Chào cả nhóm, chúng mình cùng chốt lịch trình Đà Lạt nhé!",
        "@TripMate hello",
    ],
)
def test_noise_and_chitchat_messages_never_trigger_ai(text: str):
    result = InputFilterService.evaluate(content=text, message_type=ChatMessageType.CHAT)
    assert result.decision == FilterDecision.PASS_CHAT_ONLY
    assert result.should_enqueue_ai is False
    assert result.task_type is None
    assert result.effective_message_type == ChatMessageType.CHAT


def test_system_message_stays_chat_only():
    result = InputFilterService.evaluate(
        content="Host đã khóa khung lộ trình",
        message_type=ChatMessageType.SYSTEM,
    )
    assert result.decision == FilterDecision.PASS_CHAT_ONLY
    assert result.should_enqueue_ai is False
    assert result.effective_message_type == ChatMessageType.SYSTEM


def test_plan_trigger_missing_both_location_and_date_returns_guidance():
    result = InputFilterService.evaluate(
        content="@TripMate lên giúp mình lịch trình đi chơi với",
        message_type=ChatMessageType.CHAT,
    )
    assert result.decision == FilterDecision.NEEDS_CLARIFICATION
    assert result.should_enqueue_ai is False
    assert result.task_type is None
    assert result.missing_fields == ["location", "date"]
    assert result.guidance_message is not None
    assert "ở đâu" in result.guidance_message
    assert "thời gian" in result.guidance_message


def test_plan_trigger_missing_date_only_returns_date_guidance():
    result = InputFilterService.evaluate(
        content="@TripMate lên lịch trình đi Đà Nẵng quán mở 24/7 giúp mình",
        message_type=ChatMessageType.CHAT,
    )
    assert result.decision == FilterDecision.NEEDS_CLARIFICATION
    assert result.should_enqueue_ai is False
    assert result.extracted_context.destination == "Đà Nẵng"
    assert result.missing_fields == ["date"]
    assert "Đà Nẵng" in (result.guidance_message or "")


def test_plan_trigger_missing_location_only_returns_location_guidance():
    result = InputFilterService.evaluate(
        content="@TripMate chưa biết đi đâu, lên lịch 3 ngày 2 đêm giúp nhóm",
        message_type=ChatMessageType.CHAT,
    )
    assert result.decision == FilterDecision.NEEDS_CLARIFICATION
    assert result.should_enqueue_ai is False
    assert result.extracted_context.destination is None
    assert result.extracted_context.duration_days == 3
    assert result.missing_fields == ["location"]
    assert "địa điểm" in (result.guidance_message or "")


def test_plan_trigger_rejects_inverted_date_range():
    result = InputFilterService.evaluate(
        content="Lập kế hoạch đi Phú Quốc từ 22/12/2026 đến 20/12/2026",
        message_type=ChatMessageType.AGENT_TRIGGER,
    )
    assert result.decision == FilterDecision.NEEDS_CLARIFICATION
    assert result.should_enqueue_ai is False
    assert result.filter_reason == "invalid_date_range"
    assert "date" in result.missing_fields
    assert "lớn hơn hoặc bằng" in (result.guidance_message or "")


def test_plan_trigger_with_location_and_duration_passes():
    result = InputFilterService.evaluate(
        content="@TripMate lên lịch Đà Nẵng 3N2Đ",
        message_type=ChatMessageType.CHAT,
    )
    assert result.decision == FilterDecision.ALLOW_PLAN_TRIGGER
    assert result.should_enqueue_ai is True
    assert result.task_type == "GENERATE_PLAN"
    assert result.effective_message_type == ChatMessageType.AGENT_TRIGGER
    assert result.extracted_context.destination == "Đà Nẵng"
    assert result.extracted_context.duration_days == 3
    assert result.missing_fields == []


def test_plan_trigger_extracts_vietnamese_date_range_and_unlisted_city():
    result = InputFilterService.evaluate(
        content="@TripMate lên lịch đi Cà Mau từ ngày 15/10 đến 17/10 giúp mình",
        message_type=ChatMessageType.CHAT,
        reference_date=date(2026, 9, 1),
    )
    assert result.decision == FilterDecision.ALLOW_PLAN_TRIGGER
    assert result.should_enqueue_ai is True
    assert result.extracted_context.destination == "Cà Mau"
    assert result.extracted_context.start_date == date(2026, 10, 15)
    assert result.extracted_context.end_date == date(2026, 10, 17)
    assert result.extracted_context.duration_days == 3


def test_prep_form_extracts_structured_metadata():
    result = InputFilterService.evaluate(
        content="Đã gửi Phụ lục Chuẩn bị chuyến đi",
        message_type=ChatMessageType.PREP_FORM,
        metadata={
            "destination": "Hội An",
            "start_date": "2026-12-20",
            "end_date": "2026-12-22",
            "budget_tier": "MODERATE",
            "dietary_preferences": {"vegetarian": True},
        },
    )
    assert result.decision == FilterDecision.ALLOW_PLAN_TRIGGER
    assert result.should_enqueue_ai is True
    assert result.effective_message_type == ChatMessageType.PREP_FORM
    assert result.task_type == "GENERATE_PLAN"
    assert result.extracted_context.destination == "Hội An"
    assert result.extracted_context.start_date == date(2026, 12, 20)
    assert result.extracted_context.end_date == date(2026, 12, 22)
    assert result.extracted_context.duration_days == 3
    assert result.extracted_context.budget_tier == BudgetTier.MODERATE
    assert result.extracted_context.dietary_preferences == {"vegetarian": True}


def test_event_context_fallback_and_strict_override():
    ev_ctx = EventFilterContext(
        destination="Đà Lạt",
        start_date=date(2026, 12, 20),
        end_date=date(2026, 12, 22),
        budget_tier=BudgetTier.BUDGET,
    )
    with_fallback = InputFilterService.evaluate(
        content="Lập kế hoạch giúp nhóm nhé",
        message_type=ChatMessageType.AGENT_TRIGGER,
        event_context=ev_ctx,
        use_event_fallback=True,
    )
    assert with_fallback.decision == FilterDecision.ALLOW_PLAN_TRIGGER
    assert with_fallback.extracted_context.destination == "Đà Lạt"
    assert with_fallback.extracted_context.duration_days == 3

    without_fallback = InputFilterService.evaluate(
        content="Lập kế hoạch giúp nhóm nhé",
        message_type=ChatMessageType.AGENT_TRIGGER,
        event_context=ev_ctx,
        use_event_fallback=False,
    )
    assert without_fallback.decision == FilterDecision.NEEDS_CLARIFICATION
    assert without_fallback.missing_fields == ["location", "date"]


def test_agent_qa_routed_without_blocking_for_dates():
    result = InputFilterService.evaluate(
        content="@TripMate quán Bếp Cuốn có món gì cho người ăn chay không?",
        message_type=ChatMessageType.CHAT,
    )
    assert result.decision == FilterDecision.ALLOW_AGENT_QA
    assert result.should_enqueue_ai is True
    assert result.effective_message_type == ChatMessageType.AGENT_QA
    assert result.task_type == "AGENT_QA"


# ---------------------------------------------------------------------------
# 2. Unit Tests — GatewayInputFilter (middleware/input_filter.py)
# ---------------------------------------------------------------------------


def test_validate_plan_generate_request_accepts_valid_and_rejects_placeholder():
    valid_req = PlanGenerateRequest(
        destination="Đà Nẵng",
        start_date=date(2026, 12, 20),
        end_date=date(2026, 12, 22),
        budget_tier=BudgetTier.MODERATE,
    )
    ok_result = GatewayInputFilter.validate_plan_generate_request(valid_req)
    assert ok_result.decision == FilterDecision.ALLOW_PLAN_TRIGGER
    assert ok_result.extracted_context.destination == "Đà Nẵng"
    assert ok_result.extracted_context.duration_days == 3

    placeholder_req = PlanGenerateRequest(
        destination="chưa biết",
        start_date=date(2026, 12, 20),
        end_date=date(2026, 12, 22),
    )
    with pytest.raises(HTTPException) as exc:
        GatewayInputFilter.validate_plan_generate_request(placeholder_req)
    assert exc.value.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
    assert exc.value.detail["code"] == "MISSING_CORE_PARAMETERS"
    assert "location" in exc.value.detail["missing_fields"]


@pytest.mark.asyncio
async def test_dispatch_if_allowed_enqueues_only_when_allowed():
    blocked = InputFilterService.evaluate(
        content="Lên giúp mình lịch trình đi chơi với",
        message_type=ChatMessageType.CHAT,
    )
    allowed = InputFilterService.evaluate(
        content="@TripMate lên lịch Hội An từ 2026-12-20 đến 2026-12-22",
        message_type=ChatMessageType.CHAT,
    )

    with patch(
        "app.middleware.input_filter.enqueue_ai_task",
        new_callable=AsyncMock,
        return_value="1734500000000-0",
    ) as mock_enqueue:
        entry_blocked = await GatewayInputFilter.dispatch_if_allowed(
            event_id="evt_404",
            message_id="msg_1",
            user_id="usr_404",
            content="Lên giúp mình lịch trình đi chơi với",
            filter_result=blocked,
        )
        assert entry_blocked is None
        mock_enqueue.assert_not_awaited()

        entry_ok = await GatewayInputFilter.dispatch_if_allowed(
            event_id="evt_404",
            message_id="msg_2",
            user_id="usr_404",
            content="@TripMate lên lịch Hội An từ 2026-12-20 đến 2026-12-22",
            filter_result=allowed,
        )
        assert entry_ok == "1734500000000-0"
        mock_enqueue.assert_awaited_once()
        kwargs = mock_enqueue.call_args.kwargs
        assert kwargs["event_id"] == "evt_404"
        assert kwargs["task_type"] == "GENERATE_PLAN"
        assert kwargs["payload"]["destination"] == "Hội An"
        assert kwargs["payload"]["start_date"] == "2026-12-20"
        assert kwargs["payload"]["end_date"] == "2026-12-22"
        assert kwargs["payload"]["duration_days"] == 3


# ---------------------------------------------------------------------------
# 3. API Integration Tests — GET & POST /api/v1/events/{event_id}/chat
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_chat_messages_paginated_chronological_and_viewer_allowed():
    t1 = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 12, 18, 10, 5, tzinfo=timezone.utc)
    t3 = datetime(2026, 12, 18, 10, 10, tzinfo=timezone.utc)

    # DB returns newest first (limit + 1 = 3 rows when limit=2 -> has_more=True)
    m3 = ChatMessage(
        id="m3",
        event_id="evt_404",
        user_id="usr_404",
        role=ChatRole.USER,
        message_type=ChatMessageType.CHAT,
        content="Tin nhắn 3",
        metadata_={"tag": "latest"},
        created_at=t3,
    )
    m2 = ChatMessage(
        id="m2",
        event_id="evt_404",
        user_id=None,
        role=ChatRole.AI,
        message_type=ChatMessageType.AGENT_QA,
        content="Tin nhắn 2",
        metadata_={"intent": "dish_qa"},
        created_at=t2,
    )
    m1 = ChatMessage(
        id="m1",
        event_id="evt_404",
        user_id="usr_404",
        role=ChatRole.USER,
        message_type=ChatMessageType.CHAT,
        content="Tin nhắn 1",
        metadata_=None,
        created_at=t1,
    )

    mock_db = _make_mock_db(
        [
            _make_scalar_result("evt_404"),
            _make_scalar_result(3),
            _make_scalars_all_result([m3, m2, m1]),
        ]
    )
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_event_membership] = lambda: _member(
        role=EventRole.VIEWER
    )
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/v1/events/evt_404/chat?limit=2")

        assert resp.status_code == status.HTTP_200_OK, resp.text
        body = resp.json()
        assert body["total"] == 3
        assert body["has_more"] is True
        assert [m["id"] for m in body["messages"]] == ["m2", "m3"]
        assert body["messages"][0]["metadata"] == {"intent": "dish_qa"}
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_post_chat_chitchat_saves_without_calling_redis_streams():
    event = _sample_event()
    mock_db = _make_mock_db([_make_scalar_result(event)])

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[require_member] = lambda: _member()
    try:
        with (
            patch(
                "app.middleware.input_filter.enqueue_ai_task",
                new_callable=AsyncMock,
            ) as mock_enqueue,
            patch(
                "app.api.v1.chat.publish_room_event",
                new_callable=AsyncMock,
            ) as mock_publish,
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post(
                    "/api/v1/events/evt_404/chat",
                    json={"content": "Mọi người ăn gì chưa", "message_type": "CHAT"},
                )

        assert resp.status_code == status.HTTP_200_OK, resp.text
        data = resp.json()
        assert data["role"] == ChatRole.USER.value
        assert data["message_type"] == ChatMessageType.CHAT.value
        assert data["metadata"]["input_filter"]["decision"] == "PASS_CHAT_ONLY"
        assert data["metadata"]["input_filter"]["ai_enqueued"] is False
        mock_enqueue.assert_not_awaited()
        mock_publish.assert_not_awaited()
        assert mock_db.add.call_count == 1
        mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_post_chat_missing_core_params_blocks_ai_and_sends_guidance():
    event = _sample_event(destination=None, start_date=None, end_date=None)
    mock_db = _make_mock_db([_make_scalar_result(event)])

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[require_member] = lambda: _member()
    try:
        with (
            patch(
                "app.middleware.input_filter.enqueue_ai_task",
                new_callable=AsyncMock,
            ) as mock_enqueue,
            patch(
                "app.api.v1.chat.publish_room_event",
                new_callable=AsyncMock,
                return_value=1,
            ) as mock_publish,
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post(
                    "/api/v1/events/evt_404/chat",
                    json={
                        "content": "@TripMate lên giúp mình lịch trình đi chơi với",
                        "message_type": "CHAT",
                    },
                )

        assert resp.status_code == status.HTTP_200_OK, resp.text
        data = resp.json()
        flt = data["metadata"]["input_filter"]
        assert flt["decision"] == "NEEDS_CLARIFICATION"
        assert flt["ai_enqueued"] is False
        assert flt["missing_fields"] == ["location", "date"]
        assert flt["guidance_message"] is not None
        assert flt["guidance_message_id"] is not None
        mock_enqueue.assert_not_awaited()
        mock_publish.assert_awaited_once()
        # Both user message and system guidance message persisted
        assert mock_db.add.call_count == 2
        mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_post_chat_valid_plan_trigger_enqueues_redis_stream():
    event = _sample_event(destination=None, start_date=None, end_date=None)
    mock_db = _make_mock_db([_make_scalar_result(event)])

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[require_member] = lambda: _member()
    try:
        with patch(
            "app.middleware.input_filter.enqueue_ai_task",
            new_callable=AsyncMock,
            return_value="1734500111000-0",
        ) as mock_enqueue:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post(
                    "/api/v1/events/evt_404/chat",
                    json={
                        "content": "@TripMate lên lịch Đà Nẵng từ 2026-12-20 đến 2026-12-22",
                        "message_type": "CHAT",
                    },
                )

        assert resp.status_code == status.HTTP_200_OK, resp.text
        data = resp.json()
        assert data["message_type"] == ChatMessageType.AGENT_TRIGGER.value
        flt = data["metadata"]["input_filter"]
        assert flt["decision"] == "ALLOW_PLAN_TRIGGER"
        assert flt["ai_enqueued"] is True
        assert flt["task_type"] == "GENERATE_PLAN"
        assert flt["stream_entry_id"] == "1734500111000-0"
        assert flt["extracted_context"]["destination"] == "Đà Nẵng"
        assert flt["extracted_context"]["duration_days"] == 3
        mock_enqueue.assert_awaited_once()
        assert mock_db.add.call_count == 1
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_post_chat_agent_qa_enqueues_qa_task():
    event = _sample_event(destination="Đà Nẵng")
    mock_db = _make_mock_db([_make_scalar_result(event)])

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[require_member] = lambda: _member()
    try:
        with patch(
            "app.middleware.input_filter.enqueue_ai_task",
            new_callable=AsyncMock,
            return_value="1734500222000-0",
        ) as mock_enqueue:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post(
                    "/api/v1/events/evt_404/chat",
                    json={
                        "content": "@TripMate quán Bếp Cuốn có món gì cho người ăn chay không?",
                        "message_type": "CHAT",
                    },
                )

        assert resp.status_code == status.HTTP_200_OK, resp.text
        data = resp.json()
        assert data["message_type"] == ChatMessageType.AGENT_QA.value
        assert data["metadata"]["input_filter"]["task_type"] == "AGENT_QA"
        assert data["metadata"]["input_filter"]["ai_enqueued"] is True
        mock_enqueue.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_chat_endpoints_enforce_404_and_rbac_403():
    # 1. Missing event -> 404 on GET & POST
    mock_db_404 = _make_mock_db(
        [_make_scalar_result(None), _make_scalar_result(None)]
    )
    app.dependency_overrides[get_db] = lambda: mock_db_404
    app.dependency_overrides[get_event_membership] = lambda: _member()
    app.dependency_overrides[require_member] = lambda: _member()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            r_get = await client.get("/api/v1/events/evt_missing/chat")
            r_post = await client.post(
                "/api/v1/events/evt_missing/chat",
                json={"content": "hello"},
            )
        assert r_get.status_code == status.HTTP_404_NOT_FOUND
        assert r_post.status_code == status.HTTP_404_NOT_FOUND
    finally:
        app.dependency_overrides.clear()

    # 2. VIEWER blocked on POST /chat (403)
    app.dependency_overrides[get_event_membership] = lambda: _member(
        role=EventRole.VIEWER
    )
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            r_viewer = await client.post(
                "/api/v1/events/evt_404/chat",
                json={"content": "hello"},
            )
        assert r_viewer.status_code == status.HTTP_403_FORBIDDEN
    finally:
        app.dependency_overrides.clear()

    # 3. Non-member blocked on GET & POST /chat (403)
    mock_db_outsider = _make_mock_db(
        [_make_scalar_result(None), _make_scalar_result(None)]
    )
    app.dependency_overrides[get_db] = lambda: mock_db_outsider
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": "usr_outsider"},
        ) as client:
            r_get_out = await client.get("/api/v1/events/evt_404/chat")
            r_post_out = await client.post(
                "/api/v1/events/evt_404/chat",
                json={"content": "hello"},
            )
        assert r_get_out.status_code == status.HTTP_403_FORBIDDEN
        assert r_post_out.status_code == status.HTTP_403_FORBIDDEN
    finally:
        app.dependency_overrides.clear()
