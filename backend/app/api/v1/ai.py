"""SSE streaming AI chat endpoint backed by LLMModelAbstraction (TASK-401)."""

from __future__ import annotations

from collections.abc import AsyncIterator
import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse

from app.ai_agents.model_abstraction import (
    AllProvidersFailedError,
    LLMModelAbstraction,
    LlmRequest,
    Message,
)
from app.core.sanitization import sanitize_ai_prompt
from app.services.metrics_logger import LatencyTracker

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ai", tags=["ai"])

DEFAULT_STREAM_INSTRUCTIONS = (
    "You are TripMate AI, a concise and helpful group travel assistant. "
    "Answer questions directly, suggest local specialties and dietary-friendly "
    "dishes when relevant, and keep responses clear and actionable."
)


def get_llm_model() -> LLMModelAbstraction:
    """FastAPI dependency returning an OpenAI-compatible LLMModelAbstraction."""
    return LLMModelAbstraction.from_settings()


def _format_sse_event(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.get("/chat/stream")
async def chat_stream(
    prompt: str = Query(..., min_length=1, max_length=2000),
    event_id: Optional[str] = Query(default=None),
    destination: Optional[str] = Query(default=None),
    model: LLMModelAbstraction = Depends(get_llm_model),
) -> StreamingResponse:
    """Stream AI response tokens over Server-Sent Events (SSE)."""
    try:
        clean_prompt = sanitize_ai_prompt(prompt, max_length=2000)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    instructions = [DEFAULT_STREAM_INSTRUCTIONS]
    if destination or event_id:
        context_parts = []
        if event_id:
            context_parts.append(f"event_id={event_id}")
        if destination:
            context_parts.append(f"destination={destination}")
        instructions.append(f"Room context: {', '.join(context_parts)}")

    request = LlmRequest(
        instructions=instructions,
        contents=[Message(role="user", content=clean_prompt)],
    )

    async def _event_generator() -> AsyncIterator[str]:
        tracker = LatencyTracker()
        chunks_emitted = 0
        try:
            async for token in model.stream_text(request):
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
