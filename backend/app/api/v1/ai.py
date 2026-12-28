"""SSE streaming AI chat endpoint backed by LLMModelAbstraction + real DB context & read-only tools."""

from __future__ import annotations

from collections.abc import AsyncIterator
import inspect
import json
import logging
import time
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
    ToolCall,
    ToolResult,
)
from app.ai_agents.state import AgentState
from app.ai_agents.state_machine import (
    REALTIME_CAPABILITY_BOUNDARIES,
    get_vietnam_now_context,
)
from app.ai_agents.toolkits import build_chat_qa_toolkit
from app.core.database import AsyncSessionLocal
from app.core.sanitization import sanitize_ai_prompt
from app.services.metrics_logger import LatencyTracker
from app.services.room_socket_manager import room_socket_manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ai", tags=["ai"])

DEFAULT_STREAM_INSTRUCTIONS = (
    "You are TripMate AI, a concise, friendly Vietnam & ASEAN group travel assistant. "
    "Use the real room context, latest agent checkpoint state, and read-only live tools "
    "(`get_current_time`, `get_room_context`, `list_checklist_items`, `search_places`, "
    "`get_place_details`, `get_place_reviews`, `search_hotels`, `inspect_hotel`, `search_flights`, "
    "`get_weather`, `get_exchange_rate`, `get_travel_route`) to answer "
    "questions accurately without modifying the itinerary.\n"
    "RULES:\n"
    "- Answer general or simple questions (such as current time or weather) directly and concisely; "
    "do NOT append an unsolicited room-planning pitch or checklist when the user did not ask to plan.\n"
    "- NEVER print raw internal enum names (VACATION, DAY_HANGOUT, MODERATE, ECONOMY, LUXURY, "
    "FLIGHT, TRAIN, INTERCITY_BUS, NONE) or internal schema limits; use natural human language.\n"
    "- Treat `event_name` as the room title, never as a conflicting destination when `destination` "
    "or `prep_state.dest` is already set.\n"
    "- Stay consistent with any facts or questions already confirmed in the Agent Checkpoint State.\n"
    "- Pay close attention to `[SpeakerName]:` prefixes in recent group chat so you never confuse who said what.\n"
    "- You have read-only tools only: NEVER claim that you saved, updated, or persisted any trip facts or form fields.\n"
    "- NEVER guess or cite specific road distances (km) or travel hours between cities or places "
    "from memory — either call `get_travel_route` first or omit specific km/hour numbers.\n"
    "- Never fabricate prices, places, or trip details that the group did not provide.\n"
    + REALTIME_CAPABILITY_BOUNDARIES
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
        combined_context["last_execution_status"] = last_execution_status
        if checkpoint_state is not None:
            combined_context["agent_checkpoint"] = {
                "phase": checkpoint_state.phase.value,
                "macro_locked": bool(snapshot.macro_locked or checkpoint_state.macro_locked),
                "final_locked": bool(snapshot.final_locked or checkpoint_state.final_locked),
                "plan_stage": snapshot.plan_stage,
                "last_execution_status": last_execution_status,
                "destination": checkpoint_state.destination,
                "start_date": checkpoint_state.start_date.isoformat()
                if checkpoint_state.start_date
                else None,
                "end_date": checkpoint_state.end_date.isoformat()
                if checkpoint_state.end_date
                else None,
                "total_budget": str(checkpoint_state.effective_total_budget())
                if checkpoint_state.effective_total_budget() is not None
                else None,
                "origin_city": checkpoint_state.origin_city,
                "transit_info": checkpoint_state.transit_info.model_dump(mode="json")
                if checkpoint_state.transit_info
                else None,
                "pending_questions": checkpoint_state.pending_questions,
                "missing_fields": checkpoint_state.missing_fields,
                "daily_themes_count": len(checkpoint_state.daily_themes),
                "plan_stops_count": len(checkpoint_state.plan_stops)
                or combined_context["plan_stops_count"],
            }
        instructions.append(
            "Real Room Context:\n"
            + json.dumps(combined_context, ensure_ascii=False)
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
                        t_start = time.perf_counter()
                        tool_obj = tools_by_name.get(tc.name)
                        if tool_obj is None:
                            dur_ms = int((time.perf_counter() - t_start) * 1000)
                            logger.info(
                                "sse_tool_call event_id=%s tool=%s status=not_found duration_ms=%d",
                                event_id,
                                tc.name,
                                dur_ms,
                            )
                            agent_trace.append(f"{tc.name} -> not_found ({dur_ms}ms)")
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
                            dur_ms = int((time.perf_counter() - t_start) * 1000)
                            logger.info(
                                "sse_tool_call event_id=%s tool=%s status=success duration_ms=%d",
                                event_id,
                                tc.name,
                                dur_ms,
                            )
                            agent_trace.append(f"{tc.name} -> ok ({dur_ms}ms)")
                            active_contents.append(
                                ToolResult(
                                    tool_call_id=tc.tool_call_id,
                                    name=tc.name,
                                    status="success",
                                    content=[out],
                                )
                            )
                        except Exception as exc:
                            dur_ms = int((time.perf_counter() - t_start) * 1000)
                            logger.info(
                                "sse_tool_call event_id=%s tool=%s status=error duration_ms=%d error=%s",
                                event_id,
                                tc.name,
                                dur_ms,
                                str(exc)[:180],
                            )
                            agent_trace.append(f"{tc.name} -> error ({dur_ms}ms)")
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
