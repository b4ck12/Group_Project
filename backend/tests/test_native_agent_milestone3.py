"""Unit tests for Milestone 3: Context-aware tool-using chat, SSE stream, and checkpoint resumption."""

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import ASGITransport, AsyncClient
import pytest

from app.ai_agents.context_loader import (
    RoomChatHistoryItem,
    RoomContextSnapshot,
    RoomMemberContext,
)
from app.ai_agents.dal import AgentCheckpointDAL
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmRequest,
    LlmResponse,
    Message,
    ToolCall,
)
from app.ai_agents.tools import tool
from app.api.v1.ai import get_llm_model
from app.main import app
from app.models.enums import BudgetTier, ChatMessageType, EventScope
from app.services.filter_service import FilterDecision, InputFilterService
from app.worker import AgentWorkerRuntime


class _EmptyDAL(AgentCheckpointDAL):
    def __init__(self) -> None:
        super().__init__(session_factory=None)
        self.saved = []

    async def load_latest_state(self, event_id: str, *, session=None):
        return None

    async def save_checkpoint(self, state, *, metadata=None, session=None):
        self.saved.append(state)
        raise AssertionError("AGENT_QA must never save or mutate checkpoints.")


@pytest.mark.asyncio
async def test_worker_agent_qa_uses_real_context_and_read_only_tools():
    @tool(name="get_weather", description="Mock weather tool.")
    async def fake_weather(lat: float, lng: float, days: int = 3) -> dict:
        return {"lat": lat, "lng": lng, "days": days, "condition": "Rain", "temperature_c": 23.0}

    captured_requests: list[LlmRequest] = []

    async def fake_generate(req: LlmRequest) -> LlmResponse:
        captured_requests.append(req)
        if len(captured_requests) == 1:
            return LlmResponse(
                provider="deepseek",
                model="deepseek-chat",
                content=[
                    ToolCall(
                        tool_call_id="tc_w1",
                        name="get_weather",
                        arguments={"lat": 16.4637, "lng": 107.5909, "days": 2},
                    )
                ],
                usage_metadata={"input_tokens": 50, "output_tokens": 20},
            )
        return LlmResponse(
            provider="deepseek",
            model="deepseek-chat",
            content=[Message(role="assistant", content="Huế đang có mưa nhẹ 23°C, nên mang áo mưa nhé.")],
            usage_metadata={"input_tokens": 80, "output_tokens": 30},
        )

    mock_model = AsyncMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(side_effect=fake_generate)

    dal = _EmptyDAL()
    runtime = AgentWorkerRuntime(model=mock_model, checkpoint_dal=dal)
    runtime.qa_tools = [fake_weather]

    result = await runtime.execute_task(
        event_id="evt_qa_tools",
        task_type="AGENT_QA",
        payload={
            "destination": "Huế",
            "content": "@TripMate thời tiết ở Huế mấy hôm tới thế nào?",
        },
    )

    assert result["event_type"] == "chat:message"
    assert "23°C" in result["answer"]
    assert len(captured_requests) == 2
    # Confirm read-only tool schema was exposed and real room destination injected
    assert any(
        t["function"]["name"] == "get_weather" for t in captured_requests[0].tools
    )
    assert "Huế" in captured_requests[0].instructions[1]
    assert dal.saved == []


@pytest.mark.asyncio
async def test_sse_chat_stream_hydrates_db_room_context_and_executes_read_only_tools():
    snapshot = RoomContextSnapshot(
        event_id="evt_sse_ctx",
        event_name="Hue Foodies",
        destination="Huế",
        scope=EventScope.VACATION,
        start_date=date(2026, 12, 20),
        end_date=date(2026, 12, 22),
        total_budget=Decimal("12000000"),
        budget_tier=BudgetTier.MODERATE,
        group_size=3,
        members=[
            RoomMemberContext(user_id="u1", full_name="An", dietary_notes="Ăn chay"),
        ],
        dietary_preferences={"member_dietary_notes": ["Ăn chay"]},
        recent_messages=[
            RoomChatHistoryItem(
                id="m1",
                role="USER",
                author_name="An",
                content="Nhóm mình thích món chay ở Huế",
                created_at=datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc).isoformat(),
            )
        ],
    )

    captured_requests: list[LlmRequest] = []

    async def fake_generate(req: LlmRequest) -> LlmResponse:
        captured_requests.append(req)
        return LlmResponse(
            provider="deepseek",
            model="deepseek-chat",
            content=[Message(role="assistant", content="Gợi ý cơm chay Liên Hoa ở Huế cho bạn An ăn chay.")],
        )

    mock_model = MagicMock(spec=LLMModelAbstraction)
    mock_model.providers = [MagicMock()]
    mock_model.generate = fake_generate
    mock_model.aclose = AsyncMock()

    app.dependency_overrides[get_llm_model] = lambda: mock_model
    try:
        with patch(
            "app.api.v1.ai._load_room_snapshot_best_effort",
            AsyncMock(return_value=snapshot),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.get(
                    "/api/v1/ai/chat/stream",
                    params={
                        "prompt": "Gợi ý quán ăn phù hợp cho nhóm",
                        "event_id": "evt_sse_ctx",
                    },
                )

        assert resp.status_code == 200
        assert "Liên Hoa" in resp.text
        assert len(captured_requests) == 1
        assert "Ăn chay" in captured_requests[0].instructions[1]
        assert any(
            isinstance(item, Message) and "món chay ở Huế" in item.content
            for item in captured_requests[0].contents
        )
        # Read-only tools exposed, zero commit tools
        tool_names = [t["function"]["name"] for t in captured_requests[0].tools]
        assert "get_room_context" in tool_names
        assert "search_places" in tool_names
        assert "commit_macro_plan" not in tool_names
        assert "commit_micro_plan" not in tool_names
    finally:
        app.dependency_overrides.pop(get_llm_model, None)


def test_filter_service_resumes_awaiting_user_input_and_supports_native_clarification():
    # Issue 22: Casual member chat without @TripMate or reply_to AI MUST NOT auto-trigger AI
    casual = InputFilterService.evaluate(
        content="Đi tàu hỏa, ngân sách 10 triệu cho 4 người nhé",
        message_type=ChatMessageType.CHAT,
        awaiting_user_input=True,
    )
    assert casual.decision == FilterDecision.PASS_CHAT_ONLY
    assert casual.should_enqueue_ai is False

    # Explicit reply to AI message resumes cleanly when awaiting_user_input=True (Issue 23)
    resumed_reply = InputFilterService.evaluate(
        content="Đi tàu hỏa, ngân sách 10 triệu cho 4 người nhé",
        message_type=ChatMessageType.CHAT,
        awaiting_user_input=True,
        replied_to_ai=True,
    )
    assert resumed_reply.decision == FilterDecision.ALLOW_PLAN_TRIGGER
    assert resumed_reply.should_enqueue_ai is True
    assert resumed_reply.task_type == "GENERATE_PLAN"
    assert resumed_reply.filter_reason == "resume_awaiting_user_input"

    # Explicit @TripMate mention also resumes cleanly when awaiting_user_input=True
    resumed_mention = InputFilterService.evaluate(
        content="@TripMate Đi tàu hỏa, ngân sách 10 triệu cho 4 người nhé",
        message_type=ChatMessageType.CHAT,
        awaiting_user_input=True,
    )
    assert resumed_mention.decision == FilterDecision.ALLOW_PLAN_TRIGGER
    assert resumed_mention.should_enqueue_ai is True
    assert resumed_mention.task_type == "GENERATE_PLAN"
    assert resumed_mention.filter_reason == "resume_awaiting_user_input"

    # Pure noise still ignored even when awaiting_user_input=True and replied_to_ai=True
    noise = InputFilterService.evaluate(
        content="ok",
        message_type=ChatMessageType.CHAT,
        awaiting_user_input=True,
        replied_to_ai=True,
    )
    assert noise.decision == FilterDecision.PASS_CHAT_ONLY
    assert noise.should_enqueue_ai is False

    # Native clarification mode passes incomplete plan triggers straight to the native agent
    native_req = InputFilterService.evaluate(
        content="@TripMate lên lịch trình đi chơi cuối năm giúp nhóm",
        message_type=ChatMessageType.CHAT,
        native_clarification=True,
    )
    assert native_req.decision == FilterDecision.ALLOW_PLAN_TRIGGER
    assert native_req.should_enqueue_ai is True
    assert native_req.task_type == "GENERATE_PLAN"
    assert native_req.filter_reason == "native_agent_clarification"

    # Verify JSON serialization of metadata stays clean
    meta = json.loads(json.dumps(native_req.to_metadata_dict()))
    assert meta["decision"] == "ALLOW_PLAN_TRIGGER"
