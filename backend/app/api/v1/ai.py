"""SSE streaming AI chat endpoint backed by LLMModelAbstraction + real DB context & read-only tools."""

from __future__ import annotations

from collections.abc import AsyncIterator
import inspect
import json
import logging
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse

from app.ai_agents.context_loader import (
    AgentContextLoader,
    RoomContextSnapshot,
    clean_optional_text,
)
from app.ai_agents.model_abstraction import (
    AllProvidersFailedError,
    ContentItem,
    LLMModelAbstraction,
    LlmRequest,
    Message,
    ToolCall,
    ToolResult,
)
from app.ai_agents.state import AgentState
from app.ai_agents.toolkits import build_chat_qa_toolkit
from app.core.database import AsyncSessionLocal
from app.core.sanitization import sanitize_ai_prompt
from app.services.metrics_logger import LatencyTracker

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ai", tags=["ai"])

DEFAULT_STREAM_INSTRUCTIONS = (
    "You are TripMate AI, a concise and helpful group travel assistant. "
    "Use the real room context and read-only live tools (`get_room_context`, `search_places`, "
    "`get_place_details`, `get_place_reviews`, `get_weather`, `get_exchange_rate`) to answer "
    "questions accurately without modifying the itinerary. Never fabricate prices, places, or "
    "trip details that the group did not provide; if information is missing, ask clearly."
)


def get_llm_model() -> LLMModelAbstraction:
    """FastAPI dependency returning an OpenAI-compatible LLMModelAbstraction."""
    return LLMModelAbstraction.from_settings()


def _format_sse_event(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _load_room_snapshot_best_effort(event_id: str) -> Optional[RoomContextSnapshot]:
    """Load real room/member/plan/chat context from Postgres without failing offline tests."""
    try:
        async with AsyncSessionLocal() as db_session:
            return await AgentContextLoader.load_room_context(db_session, event_id)
    except Exception as exc:
        logger.debug("Skipping DB room context load for SSE stream event_id=%s: %s", event_id, exc)
        return None


@router.get("/chat/stream")
async def chat_stream(
    prompt: str = Query(..., min_length=1, max_length=2000),
    event_id: Optional[str] = Query(default=None),
    destination: Optional[str] = Query(default=None),
    use_tools: bool = Query(default=True),
    model: LLMModelAbstraction = Depends(get_llm_model),
) -> StreamingResponse:
    """Stream AI response tokens over Server-Sent Events (SSE) with real room context & live tools."""
    try:
        clean_prompt = sanitize_ai_prompt(prompt, max_length=2000)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    snapshot: Optional[RoomContextSnapshot] = None
    if event_id:
        snapshot = await _load_room_snapshot_best_effort(event_id)

    instructions = [DEFAULT_STREAM_INSTRUCTIONS]
    contents: List[ContentItem] = []

    if snapshot is not None:
        instructions.append(
            "Real Room Context:\n"
            + json.dumps(snapshot.to_compact_dict(), ensure_ascii=False)
        )
        for msg in snapshot.recent_messages[-10:]:
            if msg.content:
                role_str = "assistant" if msg.role.upper() == "AI" else "user"
                contents.append(Message(role=role_str, content=msg.content))
    else:
        clean_dest = clean_optional_text(destination)
        if clean_dest or event_id:
            context_parts = []
            if event_id:
                context_parts.append(f"event_id={event_id}")
            if clean_dest:
                context_parts.append(f"destination={clean_dest}")
            instructions.append(f"Room context: {', '.join(context_parts)}")

    contents.append(Message(role="user", content=clean_prompt))

    qa_state = AgentState(
        event_id=event_id or "stream-ephemeral",
        destination=snapshot.destination if snapshot else clean_optional_text(destination),
    )
    if snapshot is not None:
        qa_state = AgentContextLoader.hydrate_agent_state(qa_state, snapshot)

    can_run_tools = (
        use_tools
        and inspect.iscoroutinefunction(getattr(model, "generate", None))
        and bool(getattr(model, "providers", True))
    )

    async def _event_generator() -> AsyncIterator[str]:
        tracker = LatencyTracker()
        chunks_emitted = 0
        try:
            active_contents: List[ContentItem] = list(contents)
            direct_answer: Optional[str] = None

            if can_run_tools:
                qa_tools = build_chat_qa_toolkit(session_factory=AsyncSessionLocal)
                tool_defs = [
                    t.tool_definition for t in qa_tools if t.tool_definition is not None
                ]
                tools_by_name = {t.name: t for t in qa_tools}

                for _step in range(3):
                    resp = await model.generate(
                        LlmRequest(
                            instructions=instructions,
                            contents=active_contents,
                            tools=tool_defs,
                            tool_choice="auto",
                        )
                    )
                    tool_calls = [c for c in resp.content if isinstance(c, ToolCall)]
                    if not tool_calls:
                        for item in resp.content:
                            if isinstance(item, Message) and item.role == "assistant":
                                direct_answer = item.content
                                break
                        break

                    active_contents.extend(resp.content)
                    for tc in tool_calls:
                        tool_obj = tools_by_name.get(tc.name)
                        if tool_obj is None:
                            active_contents.append(
                                ToolResult(
                                    tool_call_id=tc.tool_call_id,
                                    name=tc.name,
                                    status="error",
                                    content=[f"Tool '{tc.name}' not available in read-only chat."],
                                )
                            )
                            continue
                        try:
                            out: Any = await tool_obj(qa_state, **tc.arguments)
                            active_contents.append(
                                ToolResult(
                                    tool_call_id=tc.tool_call_id,
                                    name=tc.name,
                                    status="success",
                                    content=[out],
                                )
                            )
                        except Exception as exc:
                            active_contents.append(
                                ToolResult(
                                    tool_call_id=tc.tool_call_id,
                                    name=tc.name,
                                    status="error",
                                    content=[f"Error executing '{tc.name}': {exc}"],
                                )
                            )

            if direct_answer is not None:
                tracker.mark_first_token()
                yield _format_sse_event("token", {"token": direct_answer, "index": 0})
                chunks_emitted = 1
            else:
                stream_request = LlmRequest(
                    instructions=instructions,
                    contents=active_contents,
                )
                async for token in model.stream_text(stream_request):
                    if chunks_emitted == 0:
                        tracker.mark_first_token()
                    yield _format_sse_event("token", {"token": token, "index": chunks_emitted})
                    chunks_emitted += 1

            total_ms = tracker.finish()
            yield _format_sse_event(
                "done",
                {
                    "ttft_ms": tracker.ttft_ms,
                    "total_duration_ms": total_ms,
                    "chunks": chunks_emitted,
                },
            )
        except AllProvidersFailedError as exc:
            logger.warning("SSE chat stream failed across all LLM providers: %s", exc)
            yield _format_sse_event("error", {"detail": str(exc)})
        except Exception as exc:
            logger.exception("Unexpected error during SSE chat stream")
            yield _format_sse_event("error", {"detail": str(exc)})
        finally:
            await model.aclose()

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
