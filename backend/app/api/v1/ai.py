"""SSE streaming AI chat endpoint backed by LLMModelAbstraction + real DB context & read-only tools."""

from __future__ import annotations

from collections.abc import AsyncIterator
import inspect
import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse

from app.ai_agents.context_loader import (
    AgentContextLoader,
    RoomContextSnapshot,
    clean_optional_text,
    compact_chat_history_messages,
)
from app.ai_agents.dal import AgentCheckpointDAL, CheckpointRecord
from app.ai_agents.model_abstraction import (
    AllProvidersFailedError,
    ContentItem,
    LLMModelAbstraction,
    LlmRequest,
    Message,
)
from app.ai_agents.qa_runner import DEFAULT_STREAM_INSTRUCTIONS, run_qa_tool_loop
from app.ai_agents.state import AgentState
from app.ai_agents.state_machine import get_vietnam_now_context
from app.ai_agents.toolkits import build_qa_toolkit
from app.core.database import AsyncSessionLocal
from app.core.sanitization import sanitize_ai_prompt
from app.services.metrics_logger import LatencyTracker
from app.services.room_socket_manager import room_socket_manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ai", tags=["ai"])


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


async def _load_latest_checkpoint_record_best_effort(event_id: str) -> Optional[CheckpointRecord]:
    """Load latest AgentCheckpoint record (state + metadata) so SSE stays 100% consistent with Worker turns (Issues 15, 48)."""
    try:
        dal = AgentCheckpointDAL(session_factory=AsyncSessionLocal)
        return await dal.load_latest_checkpoint(event_id)
    except Exception as exc:
        logger.debug("Skipping checkpoint load for SSE stream event_id=%s: %s", event_id, exc)
        return None


async def _load_latest_checkpoint_best_effort(event_id: str) -> Optional[AgentState]:
    """Load latest AgentCheckpoint state (backwards-compatible wrapper)."""
    rec = await _load_latest_checkpoint_record_best_effort(event_id)
    return rec.state if rec is not None else None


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
    checkpoint_record: Optional[CheckpointRecord] = None
    checkpoint_state: Optional[AgentState] = None
    if event_id:
        snapshot = await _load_room_snapshot_best_effort(event_id)
        checkpoint_record = await _load_latest_checkpoint_record_best_effort(event_id)
        if checkpoint_record is not None:
            checkpoint_state = checkpoint_record.state
        else:
            checkpoint_state = await _load_latest_checkpoint_best_effort(event_id)

    last_execution_status = (
        str(checkpoint_record.metadata.get("execution_status"))
        if checkpoint_record is not None
        and isinstance(checkpoint_record.metadata, dict)
        and checkpoint_record.metadata.get("execution_status") is not None
        else None
    )

    now_ctx = get_vietnam_now_context()
    instructions = [DEFAULT_STREAM_INSTRUCTIONS]
    contents: List[ContentItem] = []

    if snapshot is not None:
        combined_context: Dict[str, Any] = snapshot.to_compact_dict(
            include_recent_messages=False
        )
        combined_context["plan_stops_count"] = (
            len(snapshot.active_plan.stops) if snapshot.active_plan is not None else 0
        )
        if last_execution_status is not None:
            combined_context["last_execution_status"] = last_execution_status
        if checkpoint_state is not None:
            ckpt_extra: Dict[str, Any] = {
                "phase": checkpoint_state.phase.value,
                "daily_themes_count": len(checkpoint_state.daily_themes),
            }
            if checkpoint_state.pending_questions:
                ckpt_extra["pending_questions"] = checkpoint_state.pending_questions
            if checkpoint_state.missing_fields:
                ckpt_extra["missing_fields"] = checkpoint_state.missing_fields
            if checkpoint_state.transit_info and not combined_context.get("transit_mode"):
                ckpt_extra["transit_info"] = checkpoint_state.transit_info.model_dump(mode="json")
            if checkpoint_state.plan_stops and not combined_context["plan_stops_count"]:
                combined_context["plan_stops_count"] = len(checkpoint_state.plan_stops)
            combined_context["agent_checkpoint"] = ckpt_extra
        instructions.append(
            "Real Room Context:\n"
            + json.dumps(combined_context, ensure_ascii=False, separators=(",", ":"))
        )
        compacted_stream_msgs = compact_chat_history_messages(
            [
                {
                    "role": msg.role,
                    "author_name": msg.author_name,
                    "content": msg.content,
                }
                for msg in snapshot.recent_messages[-10:]
                if msg.content
            ]
        )
        for msg in compacted_stream_msgs:
            role_str = "assistant" if str(msg.get("role") or "").upper() == "AI" else "user"
            msg_text = str(msg["content"])
            author_name = msg.get("author_name")
            if role_str == "user" and author_name:
                author = str(author_name).strip()
                if author and author.upper() not in ("USER", "AI", "SYSTEM"):
                    msg_text = f"[{author}]: {msg_text}"
            contents.append(Message(role=role_str, content=msg_text))
    else:
        clean_dest = clean_optional_text(destination)
        if clean_dest or event_id:
            context_parts = []
            if event_id:
                context_parts.append(f"event_id={event_id}")
            if clean_dest:
                context_parts.append(f"destination={clean_dest}")
            instructions.append(f"Room context: {', '.join(context_parts)}")
        if checkpoint_state is not None:
            instructions.append(
                "Agent Checkpoint State:\n"
                + json.dumps(
                    {
                        "destination": checkpoint_state.destination,
                        "pending_questions": checkpoint_state.pending_questions,
                        "missing_fields": checkpoint_state.missing_fields,
                    },
                    ensure_ascii=False,
                )
            )

    instructions.append(
        f"Current Local Time ({now_ctx['timezone']}, UTC{now_ctx['utc_offset']}): "
        f"{now_ctx['human_vi']} (ISO: {now_ctx['iso_datetime']})"
    )

    contents.append(Message(role="user", content=clean_prompt))

    qa_state = (
        checkpoint_state.model_copy(deep=True)
        if checkpoint_state is not None
        else AgentState(
            event_id=event_id or "stream-ephemeral",
            destination=snapshot.destination if snapshot else clean_optional_text(destination),
        )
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
        agent_trace: List[str] = []
        if event_id:
            try:
                await room_socket_manager.broadcast_event(
                    room_id=event_id,
                    event_type="chat:typing",
                    payload={"sender": "concierge", "name": "@TripMate", "is_typing": True},
                )
            except Exception:
                pass
        try:
            active_contents: List[ContentItem] = list(contents)
            direct_answer: Optional[str] = None
            stream_tool_defs: List[Dict[str, Any]] = []

            if can_run_tools:
                qa_tools = build_qa_toolkit(stage=None, session_factory=AsyncSessionLocal)
                stream_tool_defs = [
                    t.tool_definition for t in qa_tools if t.tool_definition is not None
                ]
                loop_res = await run_qa_tool_loop(
                    model=model,
                    state=qa_state,
                    instructions=instructions,
                    contents=active_contents,
                    tools=qa_tools,
                    max_steps=3,
                    event_id=event_id or "",
                    agent_name="tripmate_sse_qa",
                    log_prefix="sse_tool_call",
                    swallow_model_errors=False,
                )
                active_contents = loop_res.contents
                direct_answer = loop_res.answer_text
                agent_trace.extend(loop_res.trace)

            if direct_answer is not None:
                tracker.mark_first_token()
                yield _format_sse_event("token", {"token": direct_answer, "index": 0})
                chunks_emitted = 1
            else:
                stream_request = LlmRequest(
                    instructions=instructions,
                    contents=active_contents,
                    tools=stream_tool_defs,
                    tool_choice="none" if stream_tool_defs else None,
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
                    "agentTrace": agent_trace,
                },
            )
        except AllProvidersFailedError as exc:
            logger.warning("SSE chat stream failed across all LLM providers: %s", exc)
            yield _format_sse_event("error", {"detail": str(exc)})
        except Exception as exc:
            logger.exception("Unexpected error during SSE chat stream")
            yield _format_sse_event("error", {"detail": str(exc)})
        finally:
            if event_id:
                try:
                    await room_socket_manager.broadcast_event(
                        room_id=event_id,
                        event_type="chat:typing",
                        payload={"sender": "concierge", "name": "@TripMate", "is_typing": False},
                    )
                except Exception:
                    pass
            await model.aclose()

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
