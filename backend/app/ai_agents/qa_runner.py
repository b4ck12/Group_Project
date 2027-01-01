"""Shared QA base instructions and bounded ReAct tool loop for Worker AGENT_QA and SSE chat stream."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.ai_agents.model_abstraction import (
    ContentItem,
    LLMModelAbstraction,
    LlmRequest,
    Message,
    ToolCall,
    ToolResult,
    log_step_token_attribution,
)
from app.ai_agents.shared_helpers import extract_assistant_text
from app.ai_agents.state import AgentState
from app.ai_agents.tools import BaseTool

logger = logging.getLogger(__name__)

from app.ai_agents.prompts import (  # noqa: E402, F401
    BASE_QA_INSTRUCTIONS,
    DEFAULT_STREAM_INSTRUCTIONS,
    REALTIME_CAPABILITY_BOUNDARIES,
)


def _extract_assistant_text(content: Sequence[ContentItem]) -> str:
    return extract_assistant_text(content, join_all=True) or ""


@dataclass
class QALoopResult:
    """Outcome of a bounded ReAct Q&A tool-calling loop."""

    answer_text: Optional[str] = None
    contents: List[ContentItem] = field(default_factory=list)
    usage: List[Dict[str, Any]] = field(default_factory=list)
    trace: List[str] = field(default_factory=list)
    last_provider: Optional[str] = None
    last_model: Optional[str] = None
    had_error: bool = False
    error_detail: Optional[str] = None
    circuit_broken: bool = False


async def run_qa_tool_loop(
    *,
    model: LLMModelAbstraction,
    state: AgentState,
    instructions: List[str],
    contents: Sequence[ContentItem],
    tools: Sequence[BaseTool],
    max_steps: int = 8,
    event_id: str = "",
    agent_name: str = "tripmate_qa",
    log_prefix: str = "agent_qa_tool_call",
    swallow_model_errors: bool = True,
) -> QALoopResult:
    """Run a bounded ReAct tool loop with 3-strike warning / 4-strike circuit breaker."""
    tool_defs = [t.tool_definition for t in tools if t.tool_definition is not None]
    tools_by_name = {t.name: t for t in tools}

    active_contents: List[ContentItem] = list(contents)
    result = QALoopResult(contents=active_contents)
    consecutive_error_sig: Optional[Tuple[str, str]] = None
    consecutive_error_count = 0

    for step_idx in range(max(1, int(max_steps))):
        request = LlmRequest(
            instructions=instructions,
            contents=active_contents,
            tools=tool_defs,
            tool_choice="auto" if tool_defs else None,
        )
        try:
            llm_response = await model.generate(request)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not swallow_model_errors:
                raise
            result.had_error = True
            result.error_detail = f"{type(exc).__name__}: {exc}"
            logger.warning(
                "%s model error event_id=%s step=%d: %s",
                agent_name,
                event_id,
                step_idx,
                result.error_detail,
            )
            result.answer_text = (
                "Xin lỗi, @TripMate AI đang gặp sự cố kết nối tạm thời nên chưa thể trả lời "
                "lượt này. Bạn thử gửi lại sau giây lát giúp mình nhé!"
            )
            break

        result.last_provider = llm_response.provider
        result.last_model = llm_response.model
        if llm_response.usage_metadata:
            result.usage.append(llm_response.usage_metadata)
        log_step_token_attribution(
            event_id=event_id,
            agent_name=agent_name,
            step=step_idx + 1,
            request=request,
            usage_metadata=llm_response.usage_metadata,
        )

        tool_calls = [c for c in llm_response.content if isinstance(c, ToolCall)]
        if not tool_calls:
            extracted = _extract_assistant_text(llm_response.content)
            result.answer_text = extracted if extracted else None
            break

        active_contents.extend(llm_response.content)
        step_results: List[ToolResult] = []
        for tc in tool_calls:
            t_start = time.perf_counter()
            tool_obj = tools_by_name.get(tc.name)
            if tool_obj is None:
                dur_ms = int((time.perf_counter() - t_start) * 1000)
                logger.info(
                    "%s event_id=%s tool=%s status=not_found duration_ms=%d",
                    log_prefix,
                    event_id,
                    tc.name,
                    dur_ms,
                )
                result.trace.append(f"{tc.name} -> not_found ({dur_ms}ms)")
                tr = ToolResult(
                    tool_call_id=tc.tool_call_id,
                    name=tc.name,
                    status="error",
                    content=[f"Tool '{tc.name}' is not available in this mode."],
                )
                active_contents.append(tr)
                step_results.append(tr)
                continue
            try:
                out: Any = await tool_obj(state, **tc.arguments)
                dur_ms = int((time.perf_counter() - t_start) * 1000)
                logger.info(
                    "%s event_id=%s tool=%s status=success duration_ms=%d",
                    log_prefix,
                    event_id,
                    tc.name,
                    dur_ms,
                )
                result.trace.append(f"{tc.name} -> ok ({dur_ms}ms)")
                tr = ToolResult(
                    tool_call_id=tc.tool_call_id,
                    name=tc.name,
                    status="success",
                    content=[out],
                )
                active_contents.append(tr)
                step_results.append(tr)
            except Exception as exc:
                dur_ms = int((time.perf_counter() - t_start) * 1000)
                logger.info(
                    "%s event_id=%s tool=%s status=error duration_ms=%d error=%s",
                    log_prefix,
                    event_id,
                    tc.name,
                    dur_ms,
                    str(exc)[:180],
                )
                result.trace.append(f"{tc.name} -> error ({dur_ms}ms)")
                tr = ToolResult(
                    tool_call_id=tc.tool_call_id,
                    name=tc.name,
                    status="error",
                    content=[f"Error executing '{tc.name}': {exc}"],
                )
                active_contents.append(tr)
                step_results.append(tr)

        # 3-strike warning / 4-strike consecutive-identical-tool-error circuit breaker
        failed = [tr for tr in step_results if tr.status == "error"]
        if failed and len(failed) == len(step_results):
            first_err = failed[0]
            err_text = str(first_err.content[0] if first_err.content else "").strip()
            first_line = err_text.splitlines()[0][:160] if err_text else "unknown_error"
            sig = (first_err.name, first_line)
            if sig == consecutive_error_sig:
                consecutive_error_count += 1
            else:
                consecutive_error_sig = sig
                consecutive_error_count = 1

            if consecutive_error_count == 3:
                logger.warning(
                    "qa_circuit_breaker_warn event_id=%s tool=%s count=%d err=%s",
                    event_id,
                    first_err.name,
                    consecutive_error_count,
                    first_line,
                )
                active_contents.append(
                    Message(
                        role="user",
                        content=(
                            f"[SYSTEM GUARD] Tool '{first_err.name}' has failed 3 consecutive times "
                            f"with the same error ({first_line}). Do NOT retry the same failing call "
                            "again — change parameters, use another tool, or explain the blocker honestly."
                        ),
                    )
                )
            elif consecutive_error_count >= 4:
                logger.warning(
                    "qa_circuit_breaker_trip event_id=%s tool=%s count=%d err=%s",
                    event_id,
                    first_err.name,
                    consecutive_error_count,
                    first_line,
                )
                result.circuit_broken = True
                result.had_error = True
                result.error_detail = f"Repeated error in '{first_err.name}': {first_line}"
                result.answer_text = (
                    "Xin lỗi, @TripMate AI gặp lỗi lặp lại khi xử lý thao tác này nên đã tạm dừng. "
                    "Bạn thử nói rõ hơn yêu cầu hoặc thử lại sau giây lát nhé!"
                )
                break
        else:
            consecutive_error_sig = None
            consecutive_error_count = 0

    result.contents = active_contents
    return result
