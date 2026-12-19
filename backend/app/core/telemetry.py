"""
OpenTelemetry Distributed Tracing Setup (TASK-412 — Feature #42).
Đo lường và trực quan hóa độ trễ xuyên suốt 5 chặng:
Gateway (FastAPI) -> Redis (Streams/PubSub) -> AI Worker -> Database (SQLAlchemy) -> WebSocket.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Any, Mapping, Optional

from opentelemetry import propagate, trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import SERVICE_NAME, SERVICE_VERSION, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.trace import SpanKind, Status, StatusCode
from sqlalchemy import event
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings

logger = logging.getLogger(__name__)

_provider: Optional[TracerProvider] = None
_instrumented_engines: set[int] = set()


def setup_telemetry(
    service_name: Optional[str] = None,
    *,
    span_exporter: Optional[SpanExporter] = None,
    otlp_endpoint: Optional[str] = None,
    console_export: Optional[bool] = None,
    force_reinit: bool = False,
) -> TracerProvider:
    """
    Khởi tạo OpenTelemetry TracerProvider chuẩn W3C Trace Context.
    - Ưu tiên `span_exporter` tùy chỉnh (dùng trong unit test với InMemorySpanExporter).
    - Nếu có `OTEL_EXPORTER_OTLP_ENDPOINT`: xuất span bất đồng bộ qua OTLP/HTTP (Jaeger/Tempo/SigNoz).
    - Nếu `OTEL_CONSOLE_EXPORT=True`: in span ra stdout phục vụ debug cục bộ.
    """
    global _provider
    if _provider is not None and not force_reinit:
        return _provider

    resolved_service = service_name or settings.OTEL_SERVICE_NAME
    resource = Resource.create(
        {
            SERVICE_NAME: resolved_service,
            SERVICE_VERSION: "1.0.0",
            "deployment.environment": settings.ENVIRONMENT,
        }
    )
    provider = TracerProvider(resource=resource)

    endpoint = (
        otlp_endpoint if otlp_endpoint is not None else settings.OTEL_EXPORTER_OTLP_ENDPOINT
    ).strip()
    use_console = console_export if console_export is not None else settings.OTEL_CONSOLE_EXPORT
    running_under_pytest = "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules

    if span_exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(span_exporter))
    elif endpoint and (otlp_endpoint is not None or not running_under_pytest):
        timeout_s = max(0.5, float(settings.OTEL_EXPORTER_TIMEOUT_SECONDS))
        exporter = OTLPSpanExporter(endpoint=endpoint, timeout=timeout_s)
        provider.add_span_processor(
            BatchSpanProcessor(
                exporter,
                export_timeout_millis=int(timeout_s * 1000),
            )
        )
        logger.info(
            "OpenTelemetry OTLP/HTTP exporter đã kích hoạt cho service '%s' -> %s",
            resolved_service,
            endpoint,
        )
    elif use_console:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    # Khi force_reinit trong test, cập nhật trực tiếp _TRACER_PROVIDER để tránh cảnh báo override
    if force_reinit:
        trace._TRACER_PROVIDER = provider  # type: ignore[attr-defined]
    else:
        trace.set_tracer_provider(provider)
    _provider = provider
    return provider


def shutdown_telemetry() -> None:
    """Flush toàn bộ span đang chờ và đóng TracerProvider khi ứng dụng dừng."""
    global _provider
    if _provider is not None:
        try:
            _provider.force_flush()
            _provider.shutdown()
        except Exception as exc:
            logger.warning("Lỗi khi đóng OpenTelemetry TracerProvider: %s", exc)
        _provider = None


def get_tracer(name: str = "tripmate") -> trace.Tracer:
    """Lấy OpenTelemetry Tracer gắn với module hiện tại."""
    return trace.get_tracer(name, "1.0.0")


def get_current_trace_id() -> Optional[str]:
    """Trả về trace_id dạng 32 ký tự hex của span đang chạy (hoặc None nếu không hợp lệ)."""
    span = trace.get_current_span()
    ctx = span.get_span_context()
    if ctx is None or not ctx.is_valid:
        return None
    return format(ctx.trace_id, "032x")


def inject_trace_context(carrier: Optional[dict[str, str]] = None) -> dict[str, str]:
    """Nhúng W3C traceparent/tracestate vào dict để truyền qua Redis Streams / PubSub."""
    target = carrier if carrier is not None else {}
    propagate.inject(target)
    return target


def extract_trace_context(carrier: Optional[Mapping[str, Any]]) -> Context:
    """Khôi phục W3C Trace Context từ headers HTTP hoặc payload Redis."""
    if not carrier:
        return Context()
    normalized = {str(k).lower(): str(v) for k, v in carrier.items() if v is not None}
    return propagate.extract(normalized)


def instrument_sqlalchemy_engine(async_or_sync_engine: Any) -> None:
    """
    Gắn event hook SQLAlchemy nhẹ để ghi span `db.query` (tripmate.stage='database')
    mà không cần thêm dependency nặng.
    """
    sync_engine = getattr(async_or_sync_engine, "sync_engine", async_or_sync_engine)
    engine_id = id(sync_engine)
    if engine_id in _instrumented_engines:
        return

    @event.listens_for(sync_engine, "before_cursor_execute")
    def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        if not settings.OTEL_ENABLED:
            return
        op = statement.strip().split(None, 1)[0].upper() if statement else "SQL"
        span = get_tracer("tripmate.database").start_span(
            f"db.{op.lower()}",
            kind=SpanKind.CLIENT,
            attributes={
                "tripmate.stage": "database",
                "db.system": "postgresql",
                "db.operation": op,
                "db.statement": statement[:200] if statement else "",
            },
        )
        context._otel_span = span

    @event.listens_for(sync_engine, "after_cursor_execute")
    def _after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        span = getattr(context, "_otel_span", None)
        if span is not None:
            span.set_status(Status(StatusCode.OK))
            span.end()
            context._otel_span = None

    @event.listens_for(sync_engine, "handle_error")
    def _handle_error(exception_context):
        exec_ctx = getattr(exception_context, "execution_context", None)
        span = getattr(exec_ctx, "_otel_span", None) if exec_ctx is not None else None
        if span is not None:
            orig_exc = getattr(exception_context, "original_exception", None)
            if orig_exc is not None:
                span.record_exception(orig_exc)
            span.set_status(Status(StatusCode.ERROR, str(orig_exc or "DB error")))
            span.end()
            exec_ctx._otel_span = None

    _instrumented_engines.add(engine_id)


class TracingMiddleware:
    """
    Pure ASGI middleware tạo root/child SERVER span cho mỗi HTTP request tại FastAPI Gateway,
    tiếp nối W3C `traceparent` từ client và trả về header `X-Trace-ID`.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not settings.OTEL_ENABLED:
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "HTTP")
        path = scope.get("path", "/")
        raw_headers = {
            k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])
        }
        parent_ctx = extract_trace_context(raw_headers)

        with get_tracer("tripmate.gateway").start_as_current_span(
            f"{method} {path}",
            context=parent_ctx,
            kind=SpanKind.SERVER,
            attributes={
                "tripmate.stage": "gateway",
                "http.request.method": method,
                "url.path": path,
            },
        ) as span:
            trace_id = get_current_trace_id()
            status_code = 500

            async def send_with_trace_header(message: Message) -> None:
                nonlocal status_code
                if message["type"] == "http.response.start":
                    status_code = int(message.get("status", 200))
                    if trace_id:
                        headers = MutableHeaders(scope=message)
                        headers.setdefault("X-Trace-ID", trace_id)
                await send(message)

            try:
                await self.app(scope, receive, send_with_trace_header)
                span.set_attribute("http.response.status_code", status_code)
                if status_code >= 500:
                    span.set_status(Status(StatusCode.ERROR, f"HTTP {status_code}"))
                else:
                    span.set_status(Status(StatusCode.OK))
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, str(exc)))
                raise
