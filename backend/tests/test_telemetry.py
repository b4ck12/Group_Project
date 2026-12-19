"""Unit & End-to-End Distributed Tracing tests for OpenTelemetry (TASK-412)."""

import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import create_engine, text

from app.core.redis_events import enqueue_ai_task, handle_pubsub_message
from app.core.telemetry import (
    get_tracer,
    instrument_sqlalchemy_engine,
    setup_telemetry,
    shutdown_telemetry,
)
from app.main import app
from app.services.room_socket_manager import RoomSocketManager
from app.worker import process_stream_entry


@pytest.fixture()
def memory_exporter():
    """Khởi tạo TracerProvider với InMemorySpanExporter sạch cho từng test."""
    exporter = InMemorySpanExporter()
    setup_telemetry(
        service_name="tripmate-test",
        span_exporter=exporter,
        force_reinit=True,
    )
    yield exporter
    exporter.clear()
    shutdown_telemetry()
    setup_telemetry(service_name="tripmate-gateway", force_reinit=True)


@pytest.mark.asyncio
async def test_gateway_tracing_middleware_emits_span_and_propagates_w3c_traceparent(
    memory_exporter: InMemorySpanExporter,
):
    incoming_trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    incoming_traceparent = f"00-{incoming_trace_id}-00f067aa0ba902b7-01"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get(
            "/api/healthz",
            headers={"traceparent": incoming_traceparent},
        )

    assert resp.status_code == 200
    assert resp.headers["x-trace-id"] == incoming_trace_id

    spans = memory_exporter.get_finished_spans()
    gateway_spans = [s for s in spans if s.attributes.get("tripmate.stage") == "gateway"]
    assert len(gateway_spans) >= 1
    gw_span = gateway_spans[-1]
    assert format(gw_span.context.trace_id, "032x") == incoming_trace_id
    assert gw_span.attributes["http.request.method"] == "GET"
    assert gw_span.attributes["url.path"] == "/api/healthz"
    assert gw_span.attributes["http.response.status_code"] == 200


def test_sqlalchemy_engine_instrumentation_records_database_span(
    memory_exporter: InMemorySpanExporter,
):
    sqlite_engine = create_engine("sqlite:///:memory:")
    instrument_sqlalchemy_engine(sqlite_engine)

    with sqlite_engine.connect() as conn:
        result = conn.execute(text("SELECT 1")).scalar()
        assert result == 1

    sqlite_engine.dispose()

    spans = memory_exporter.get_finished_spans()
    db_spans = [s for s in spans if s.attributes.get("tripmate.stage") == "database"]
    assert len(db_spans) >= 1
    assert db_spans[0].attributes["db.operation"] == "SELECT"
    assert "SELECT 1" in str(db_spans[0].attributes["db.statement"])


@pytest.mark.asyncio
async def test_end_to_end_distributed_trace_links_all_stages_with_single_trace_id(
    memory_exporter: InMemorySpanExporter,
):
    """
    Xác minh 1 trace_id duy nhất nối liền toàn bộ chu trình:
    Gateway -> Redis Streams (XADD) -> AI Worker (process) -> Redis Pub/Sub (PUBLISH/CONSUME) -> WebSocket Broadcast.
    """
    captured_stream_fields: dict = {}
    captured_pubsub_messages: list[str] = []

    fake_redis = MagicMock()

    async def fake_xadd(stream, fields, **kwargs):
        captured_stream_fields.update(fields)
        return "1700000000000-0"

    async def fake_publish(channel, raw_msg):
        captured_pubsub_messages.append(raw_msg)
        return 1

    fake_redis.xadd = AsyncMock(side_effect=fake_xadd)
    fake_redis.publish = AsyncMock(side_effect=fake_publish)
    fake_redis.xack = AsyncMock(return_value=1)

    # 1. Gateway nhận yêu cầu và đẩy tác vụ sang Redis Streams
    with get_tracer("tripmate.gateway").start_as_current_span(
        "POST /api/v1/events/evt_412/chat",
        attributes={"tripmate.stage": "gateway"},
    ) as root_span:
        root_trace_id = format(root_span.get_span_context().trace_id, "032x")
        entry_id = await enqueue_ai_task(
            event_id="evt_412",
            task_type="macro_plan",
            payload={"destination": "Đà Nẵng"},
            redis_client=fake_redis,
        )

    assert entry_id == "1700000000000-0"
    assert "traceparent" in captured_stream_fields
    assert root_trace_id in captured_stream_fields["traceparent"]

    # 2. AI Worker đọc từ Redis Streams (bên ngoài span Gateway, chỉ nối qua traceparent!)
    worker_result = await process_stream_entry(
        fake_redis,
        entry_id,
        captured_stream_fields,
    )
    assert worker_result["status"] == "processed"
    assert len(captured_pubsub_messages) == 1

    published_envelope = json.loads(captured_pubsub_messages[0])
    assert "trace_context" in published_envelope
    assert root_trace_id in published_envelope["trace_context"]["traceparent"]

    # 3. Gateway Pub/Sub Listener nhận sự kiện và phát sóng xuống WebSocket Room
    ws_manager = RoomSocketManager()
    mock_ws = MagicMock()
    mock_ws.accept = AsyncMock()
    mock_ws.send_json = AsyncMock()
    await ws_manager.connect("evt_412", mock_ws, "usr_luan")

    delivered = await handle_pubsub_message(
        captured_pubsub_messages[0],
        socket_manager=ws_manager,
    )
    assert delivered == 1
    mock_ws.send_json.assert_awaited_once()

    # 4. Kiểm tra tất cả các chặng đều có span và cùng chia sẻ 1 trace_id duy nhất
    spans = memory_exporter.get_finished_spans()
    stages = {s.attributes.get("tripmate.stage") for s in spans}
    assert {"gateway", "redis", "ai_worker", "websocket"}.issubset(stages)

    trace_ids = {format(s.context.trace_id, "032x") for s in spans}
    assert trace_ids == {root_trace_id}
