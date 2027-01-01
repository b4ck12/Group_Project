"""OpenAI-compatible Model Abstraction Layer for TripMate AI (TASK-110, ADR-001)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
import inspect
import json
import logging
import time
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple, Type, TypeVar, Union
import uuid

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    RateLimitError,
)
from pydantic import BaseModel, Field

from app.core.config import settings

logger = logging.getLogger(__name__)
TModel = TypeVar("TModel", bound=BaseModel)


class Message(BaseModel):
    """A text message in the agent execution conversation."""

    type: Literal["message"] = "message"
    role: Literal["system", "user", "assistant"]
    content: str
    reasoning_content: Optional[str] = None


class ToolCall(BaseModel):
    """LLM request to invoke a registered function tool."""

    type: Literal["tool_call"] = "tool_call"
    tool_call_id: str
    name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    raw_arguments: Optional[str] = None
    reasoning_content: Optional[str] = None


class ToolResult(BaseModel):
    """Result returned by executing a tool."""

    type: Literal["tool_result"] = "tool_result"
    tool_call_id: str
    name: str
    status: Literal["success", "error"]
    content: List[Any] = Field(default_factory=list)


ContentItem = Union[Message, ToolCall, ToolResult]


class AgentEvent(BaseModel):
    """A recorded step event during agent execution."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    execution_id: str
    timestamp: float = Field(default_factory=lambda: datetime.now().timestamp())
    author: str
    content: List[ContentItem] = Field(default_factory=list)


class LlmRequest(BaseModel):
    """Provider-agnostic request payload built from execution context."""

    instructions: List[str] = Field(default_factory=list)
    contents: List[ContentItem] = Field(default_factory=list)
    tools: List[Dict[str, Any]] = Field(default_factory=list)
    tool_choice: Optional[Union[str, Dict[str, Any]]] = None
    response_format: Optional[Dict[str, Any]] = None
    max_tokens: Optional[int] = None
    temperature: Optional[float] = None


class LlmResponse(BaseModel):
    """Normalized LLM response with parsed content and token/latency usage."""

    content: List[ContentItem] = Field(default_factory=list)
    error_message: Optional[str] = None
    finish_reason: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    usage_metadata: Dict[str, Any] = Field(default_factory=dict)


class LLMProviderConfig(BaseModel):
    """Configuration for a single OpenAI-compatible LLM provider endpoint."""

    name: str
    model: str
    api_key: str = ""
    base_url: Optional[str] = None
    timeout: float = 30.0


class AllProvidersFailedError(RuntimeError):
    """Raised when no configured LLM provider succeeds."""

    def __init__(self, message: str, errors: Optional[List[str]] = None):
        super().__init__(message)
        self.errors = errors or []


def _serialize_tool_content(content: List[Any]) -> str:
    """Serialize ToolResult content list into a string for Chat Completions tool role."""
    if not content:
        return ""
    value = content[0] if len(content) == 1 else content
    if isinstance(value, str):
        return value
    if isinstance(value, BaseModel):
        return value.model_dump_json()
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    except TypeError:
        return str(value)


def _approx_tokens(char_count: int) -> int:
    """Fast deterministic token approximation (~4 chars/token) for per-step attribution."""
    return (char_count + 3) // 4 if char_count > 0 else 0


def estimate_request_token_attribution(request: LlmRequest) -> Dict[str, int]:
    """Break down an LlmRequest into approximate char and token sizes across 5 buckets (Issue 86)."""
    tools_chars = (
        len(json.dumps(request.tools, ensure_ascii=False, separators=(",", ":")))
        if request.tools
        else 0
    )
    system_prompt_chars = len(request.instructions[0]) if request.instructions else 0
    room_context_chars = (
        sum(len(part) for part in request.instructions[1:])
        if len(request.instructions) > 1
        else 0
    )

    chat_history_chars = 0
    tool_results_chars = 0
    for item in request.contents:
        if isinstance(item, Message):
            chat_history_chars += len(item.content or "")
            if item.reasoning_content:
                chat_history_chars += len(item.reasoning_content)
        elif isinstance(item, ToolCall):
            args_str = (
                item.raw_arguments
                if item.raw_arguments is not None
                else json.dumps(item.arguments, ensure_ascii=False, separators=(",", ":"))
            )
            tool_results_chars += len(item.name) + len(args_str)
            if item.reasoning_content:
                tool_results_chars += len(item.reasoning_content)
        elif isinstance(item, ToolResult):
            tool_results_chars += len(item.name) + len(_serialize_tool_content(item.content))

    total_chars = (
        tools_chars
        + system_prompt_chars
        + room_context_chars
        + chat_history_chars
        + tool_results_chars
    )
    return {
        "tools_chars": tools_chars,
        "tools_tokens": _approx_tokens(tools_chars),
        "system_prompt_chars": system_prompt_chars,
        "system_prompt_tokens": _approx_tokens(system_prompt_chars),
        "room_context_chars": room_context_chars,
        "room_context_tokens": _approx_tokens(room_context_chars),
        "chat_history_chars": chat_history_chars,
        "chat_history_tokens": _approx_tokens(chat_history_chars),
        "tool_results_chars": tool_results_chars,
        "tool_results_tokens": _approx_tokens(tool_results_chars),
        "total_chars": total_chars,
        "total_est_tokens": _approx_tokens(total_chars),
    }


def log_step_token_attribution(
    *,
    event_id: str,
    agent_name: str,
    step: int,
    request: LlmRequest,
    usage_metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, int]:
    """Emit observability-only per-step token attribution alongside provider cache stats (Issue 86)."""
    attr = estimate_request_token_attribution(request)
    usage = usage_metadata or {}
    input_tokens = int(usage.get("input_tokens") or 0)
    cached_input_tokens = int(usage.get("cached_input_tokens") or 0)
    uncached_input_tokens = max(0, input_tokens - cached_input_tokens)
    output_tokens = int(usage.get("output_tokens") or 0)
    logger.info(
        "agent_step_tokens event_id=%s agent=%s step=%d "
        "est_total=%d est_tools=%d est_system=%d est_context=%d est_history=%d est_tool_results=%d "
        "input_tokens=%d cached_input_tokens=%d uncached_input_tokens=%d output_tokens=%d",
        event_id,
        agent_name,
        step,
        attr["total_est_tokens"],
        attr["tools_tokens"],
        attr["system_prompt_tokens"],
        attr["room_context_tokens"],
        attr["chat_history_tokens"],
        attr["tool_results_tokens"],
        input_tokens,
        cached_input_tokens,
        uncached_input_tokens,
        output_tokens,
    )
    return attr


def _provider_supports_reasoning_content(provider: LLMProviderConfig) -> bool:
    """Return True for DeepSeek endpoints that require `reasoning_content` in thinking mode."""
    name_lower = (provider.name or "").strip().lower()
    base_lower = (provider.base_url or "").strip().lower()
    return name_lower == "deepseek" or "deepseek" in base_lower


def _extract_reasoning_content(message: Any) -> Optional[str]:
    """Extract optional `reasoning_content` returned by DeepSeek thinking models (Issue 76)."""
    if message is None:
        return None
    if isinstance(message, dict):
        val = message.get("reasoning_content")
        return val if isinstance(val, str) else None
    val = getattr(message, "reasoning_content", None)
    if isinstance(val, str):
        return val
    extra = getattr(message, "model_extra", None)
    if isinstance(extra, dict):
        extra_val = extra.get("reasoning_content")
        if isinstance(extra_val, str):
            return extra_val
    return None


def build_messages(
    request: LlmRequest,
    *,
    include_reasoning_content: bool = True,
) -> List[Dict[str, Any]]:
    """Convert an LlmRequest into OpenAI Chat Completions `messages` payload."""
    messages: List[Dict[str, Any]] = []

    for instruction in request.instructions:
        if instruction:
            messages.append({"role": "system", "content": instruction})

    for item in request.contents:
        if isinstance(item, Message):
            msg_dict: Dict[str, Any] = {"role": item.role, "content": item.content}
            if (
                include_reasoning_content
                and item.role == "assistant"
                and item.reasoning_content is not None
            ):
                msg_dict["reasoning_content"] = item.reasoning_content
            messages.append(msg_dict)
        elif isinstance(item, ToolCall):
            raw_args = (
                item.raw_arguments
                if item.raw_arguments is not None
                else json.dumps(item.arguments, ensure_ascii=False)
            )
            tool_call_dict = {
                "id": item.tool_call_id,
                "type": "function",
                "function": {
                    "name": item.name,
                    "arguments": raw_args,
                },
            }
            if (
                messages
                and messages[-1]["role"] == "assistant"
                and "tool_calls" in messages[-1]
            ):
                messages[-1]["tool_calls"].append(tool_call_dict)
                if (
                    include_reasoning_content
                    and "reasoning_content" not in messages[-1]
                    and item.reasoning_content is not None
                ):
                    messages[-1]["reasoning_content"] = item.reasoning_content
            elif messages and messages[-1]["role"] == "assistant":
                # Merge preceding assistant text message from the same turn with its tool calls.
                messages[-1]["tool_calls"] = [tool_call_dict]
                if (
                    include_reasoning_content
                    and "reasoning_content" not in messages[-1]
                    and item.reasoning_content is not None
                ):
                    messages[-1]["reasoning_content"] = item.reasoning_content
            else:
                assistant_msg: Dict[str, Any] = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [tool_call_dict],
                }
                if include_reasoning_content and item.reasoning_content is not None:
                    assistant_msg["reasoning_content"] = item.reasoning_content
                messages.append(assistant_msg)
        elif isinstance(item, ToolResult):
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": item.tool_call_id,
                    "content": _serialize_tool_content(item.content),
                }
            )

    return messages


def _parse_tool_arguments(raw_args: Optional[str]) -> Dict[str, Any]:
    """Parse tool call JSON arguments safely without crashing on malformed output."""
    if not raw_args:
        return {}
    try:
        parsed = json.loads(raw_args)
        if isinstance(parsed, dict):
            return parsed
        return {"_value": parsed}
    except json.JSONDecodeError as exc:
        return {"_raw": raw_args, "_parse_error": str(exc)}


def _extract_cached_token_metrics(usage: Any) -> Tuple[int, Optional[int]]:
    """Safely extract provider prompt-cache hit/miss token metrics (DeepSeek, OpenAI, Gemini)."""
    if usage is None:
        return 0, None

    def _get_field(obj: Any, key: str) -> Any:
        if obj is None:
            return None
        if isinstance(obj, dict):
            return obj.get(key)
        val = getattr(obj, key, None)
        if val is not None and not isinstance(val, (dict, list)) and type(val).__name__ != "MagicMock":
            return val
        if isinstance(val, dict):
            return val
        if val is not None and hasattr(val, "cached_tokens"):
            return val
        extra = getattr(obj, "model_extra", None)
        if isinstance(extra, dict):
            return extra.get(key)
        return None

    def _to_nonneg_int(val: Any) -> Optional[int]:
        if val is None or isinstance(val, bool):
            return None
        if not isinstance(val, (int, float, str)):
            return None
        try:
            parsed = int(val)
            return parsed if parsed >= 0 else None
        except (TypeError, ValueError):
            return None

    hit = _to_nonneg_int(_get_field(usage, "prompt_cache_hit_tokens"))
    miss = _to_nonneg_int(_get_field(usage, "prompt_cache_miss_tokens"))

    if hit is None:
        details = _get_field(usage, "prompt_tokens_details")
        hit = _to_nonneg_int(_get_field(details, "cached_tokens"))

    return (hit if hit is not None else 0), miss


def _parse_completion(
    response: Any,
    provider_name: str,
    model_name: str,
    duration_ms: int,
) -> LlmResponse:
    """Convert an OpenAI ChatCompletion response into normalized LlmResponse."""
    choice = response.choices[0]
    finish_reason = getattr(choice, "finish_reason", None)
    reasoning_content = _extract_reasoning_content(choice.message)
    content_items: List[ContentItem] = []

    if choice.message.content:
        content_items.append(
            Message(
                role="assistant",
                content=choice.message.content,
                reasoning_content=reasoning_content,
            )
        )

    if choice.message.tool_calls:
        for tc in choice.message.tool_calls:
            raw_args = tc.function.arguments
            content_items.append(
                ToolCall(
                    tool_call_id=tc.id,
                    name=tc.function.name,
                    arguments=_parse_tool_arguments(raw_args),
                    raw_arguments=raw_args,
                    reasoning_content=reasoning_content,
                )
            )

    usage = getattr(response, "usage", None)
    input_tokens = getattr(usage, "prompt_tokens", 0) or 0
    output_tokens = getattr(usage, "completion_tokens", 0) or 0
    total_tokens = getattr(usage, "total_tokens", None)
    if total_tokens is None:
        total_tokens = input_tokens + output_tokens
    cached_input_tokens, cache_miss_tokens = _extract_cached_token_metrics(usage)

    usage_metadata: Dict[str, Any] = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "cached_input_tokens": cached_input_tokens,
        "duration_ms": duration_ms,
        "finish_reason": finish_reason,
        "provider": provider_name,
        "model": model_name,
        "tools": [c.name for c in content_items if isinstance(c, ToolCall)],
    }
    if cache_miss_tokens is not None:
        usage_metadata["prompt_cache_miss_tokens"] = cache_miss_tokens

    return LlmResponse(
        content=content_items,
        finish_reason=finish_reason,
        provider=provider_name,
        model=model_name,
        usage_metadata=usage_metadata,
    )


def _strip_markdown_fences(raw_text: str) -> str:
    """Remove surrounding markdown ```json fences if an LLM includes them."""
    cleaned = raw_text.strip()
    if not cleaned.startswith("```"):
        return cleaned
    cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned[3:]
    if cleaned.endswith("```"):
        cleaned = cleaned.rsplit("```", 1)[0]
    if cleaned.startswith("json"):
        cleaned = cleaned[4:].lstrip()
    return cleaned.strip()


class LLMModelAbstraction:
    """Pure OpenAI SDK abstraction layer supporting DeepSeek primary and multi-provider fallback."""

    def __init__(
        self,
        providers: Optional[List[LLMProviderConfig]] = None,
        client_factory: Optional[Callable[[LLMProviderConfig], AsyncOpenAI]] = None,
        default_max_tokens: Optional[int] = None,
    ):
        self.providers = (
            providers if providers is not None else self._build_default_providers()
        )
        self._client_factory = client_factory
        self._clients: Dict[str, AsyncOpenAI] = {}
        self.default_max_tokens = (
            default_max_tokens
            if default_max_tokens is not None
            else settings.AI_MAX_TOKENS_PER_REQUEST
        )

    @classmethod
    def from_settings(
        cls,
        client_factory: Optional[Callable[[LLMProviderConfig], AsyncOpenAI]] = None,
        default_max_tokens: Optional[int] = None,
    ) -> LLMModelAbstraction:
        """Instantiate the abstraction layer from application Settings."""
        return cls(
            providers=cls._build_default_providers(),
            client_factory=client_factory,
            default_max_tokens=default_max_tokens,
        )

    @staticmethod
    def _build_default_providers() -> List[LLMProviderConfig]:
        """Build ordered primary -> fallback provider chain from Settings."""
        return [
            LLMProviderConfig(
                name="deepseek",
                model=settings.AI_MODEL_DEFAULT,
                api_key=settings.DEEPSEEK_API_KEY,
                base_url=settings.DEEPSEEK_BASE_URL,
                timeout=settings.AI_REQUEST_TIMEOUT,
            ),
            LLMProviderConfig(
                name="openai",
                model=settings.OPENAI_MODEL_FALLBACK,
                api_key=settings.OPENAI_API_KEY,
                base_url=None,
                timeout=settings.AI_REQUEST_TIMEOUT,
            ),
            LLMProviderConfig(
                name="gemini",
                model=settings.GEMINI_MODEL_FALLBACK,
                api_key=settings.GOOGLE_API_KEY,
                base_url=settings.GEMINI_BASE_URL,
                timeout=settings.AI_REQUEST_TIMEOUT,
            ),
        ]

    def _get_client(self, provider: LLMProviderConfig) -> AsyncOpenAI:
        """Return a cached AsyncOpenAI client for the given provider configuration."""
        if provider.name in self._clients:
            return self._clients[provider.name]

        if self._client_factory is not None:
            client = self._client_factory(provider)
        else:
            kwargs: Dict[str, Any] = {
                "api_key": provider.api_key,
                "timeout": provider.timeout,
            }
            if provider.base_url:
                kwargs["base_url"] = provider.base_url
            client = AsyncOpenAI(**kwargs)

        self._clients[provider.name] = client
        return client

    async def generate(self, request: LlmRequest) -> LlmResponse:
        """Execute Chat Completions with transparent fallback across configured providers."""
        configured = [p for p in self.providers if p.api_key and p.api_key.strip()]
        if not configured:
            raise AllProvidersFailedError(
                "No LLM provider API keys are configured.", errors=[]
            )

        errors: List[str] = []

        for provider in configured:
            client = self._get_client(provider)
            messages = build_messages(
                request,
                include_reasoning_content=_provider_supports_reasoning_content(provider),
            )
            kwargs: Dict[str, Any] = {
                "model": provider.model,
                "messages": messages,
                "max_tokens": request.max_tokens or self.default_max_tokens,
            }
            if request.tools:
                kwargs["tools"] = request.tools
                if request.tool_choice is not None:
                    kwargs["tool_choice"] = request.tool_choice
            if request.response_format is not None:
                kwargs["response_format"] = request.response_format
            if request.temperature is not None:
                kwargs["temperature"] = request.temperature

            start = time.perf_counter()
            try:
                completion = await client.chat.completions.create(**kwargs)
                duration_ms = int((time.perf_counter() - start) * 1000)
                return _parse_completion(
                    completion,
                    provider_name=provider.name,
                    model_name=provider.model,
                    duration_ms=duration_ms,
                )
            except (
                RateLimitError,
                APITimeoutError,
                APIConnectionError,
                APIStatusError,
            ) as exc:
                err_msg = f"{provider.name} ({provider.model}): {exc}"
                errors.append(err_msg)
                logger.warning("LLM provider failed (%s). Trying fallback...", err_msg)

        raise AllProvidersFailedError(
            f"All configured LLM providers failed: {'; '.join(errors)}",
            errors=errors,
        )

    async def generate_structured(
        self,
        prompt: str,
        response_model: Type[TModel],
        system_instruction: Optional[str] = None,
    ) -> Tuple[TModel, LlmResponse]:
        """Request JSON output matching full Pydantic schema (preserving `$defs`) and validate."""
        schema_json = json.dumps(response_model.model_json_schema(), ensure_ascii=False)
        instructions: List[str] = []
        if system_instruction:
            instructions.append(system_instruction)
        instructions.append(
            "Respond ONLY with valid JSON matching this JSON Schema:\n"
            f"{schema_json}"
        )

        request = LlmRequest(
            instructions=instructions,
            contents=[Message(role="user", content=prompt)],
            response_format={"type": "json_object"},
        )
        llm_response = await self.generate(request)

        raw_text = ""
        for item in llm_response.content:
            if isinstance(item, Message):
                raw_text = item.content
                break

        cleaned = _strip_markdown_fences(raw_text)
        parsed_model = response_model.model_validate_json(cleaned)
        return parsed_model, llm_response

    async def stream_text(self, request: LlmRequest) -> AsyncIterator[str]:
        """Stream assistant text tokens with transparent fallback before the first chunk."""
        configured = [p for p in self.providers if p.api_key and p.api_key.strip()]
        if not configured:
            raise AllProvidersFailedError(
                "No LLM provider API keys are configured.", errors=[]
            )

        errors: List[str] = []

        for provider in configured:
            client = self._get_client(provider)
            messages = build_messages(
                request,
                include_reasoning_content=_provider_supports_reasoning_content(provider),
            )
            kwargs: Dict[str, Any] = {
                "model": provider.model,
                "messages": messages,
                "max_tokens": request.max_tokens or self.default_max_tokens,
                "stream": True,
            }
            if request.tools:
                kwargs["tools"] = request.tools
                if request.tool_choice is not None:
                    kwargs["tool_choice"] = request.tool_choice
            if request.temperature is not None:
                kwargs["temperature"] = request.temperature

            yielded_any = False
            try:
                stream = await client.chat.completions.create(**kwargs)
                async for chunk in stream:
                    choices = getattr(chunk, "choices", None) or []
                    if not choices:
                        continue
                    delta = getattr(choices[0], "delta", None)
                    text = getattr(delta, "content", None) if delta is not None else None
                    if text:
                        yielded_any = True
                        yield str(text)
                return
            except (
                RateLimitError,
                APITimeoutError,
                APIConnectionError,
                APIStatusError,
            ) as exc:
                if yielded_any:
                    raise
                err_msg = f"{provider.name} ({provider.model}): {exc}"
                errors.append(err_msg)
                logger.warning(
                    "LLM streaming provider failed before first token (%s). Trying fallback...",
                    err_msg,
                )

        raise AllProvidersFailedError(
            f"All configured LLM providers failed during streaming: {'; '.join(errors)}",
            errors=errors,
        )

    async def aclose(self) -> None:
        """Close all cached AsyncOpenAI clients cleanly."""
        for client in list(self._clients.values()):
            close_fn = getattr(client, "close", None)
            if close_fn is None:
                continue
            maybe_coro = close_fn()
            if inspect.isawaitable(maybe_coro):
                await maybe_coro
        self._clients.clear()

    async def __aenter__(self) -> LLMModelAbstraction:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()
