"""
AI Agent Background Worker cho Render.com (TASK-216).
Chạy tiến trình Python AsyncIO tiêu thụ tác vụ từ Redis Streams (`ai:tasks`)
qua Consumer Group để xử lý bất đồng bộ (tối ưu RAM <= 512MB).
"""

import asyncio
import json
import logging
import os
import signal
import socket
from typing import Any

from opentelemetry.trace import SpanKind
from redis.asyncio import Redis
from redis.exceptions import ResponseError

from app.core.http_client import close_http_client, init_http_client
from app.core.redis import close_redis_pool, get_redis_client, init_redis_pool
from app.core.redis_events import AI_TASKS_STREAM, publish_room_event
from app.core.telemetry import (
    extract_trace_context,
    get_tracer,
    setup_telemetry,
    shutdown_telemetry,
)

logger = logging.getLogger(__name__)

WORKER_GROUP_NAME = os.getenv("AI_WORKER_GROUP", "tripmate-ai-workers")
WORKER_CONSUMER_NAME = os.getenv(
    "AI_WORKER_CONSUMER",
    f"worker-{socket.gethostname()}-{os.getpid()}",
)
READ_BLOCK_MS = 5000
READ_BATCH_COUNT = 5


async def ensure_consumer_group(
    redis_client: Redis,
    stream_name: str = AI_TASKS_STREAM,
    group_name: str = WORKER_GROUP_NAME,
) -> None:
    """Đảm bảo Redis Streams Consumer Group tồn tại trước khi đọc tác vụ."""
    try:
        await redis_client.xgroup_create(
            name=stream_name,
            groupname=group_name,
            id="0",
            mkstream=True,
        )
        logger.info("Đã tạo Consumer Group '%s' trên stream '%s'.", group_name, stream_name)
    except ResponseError as exc:
        if "BUSYGROUP" in str(exc):
            logger.debug("Consumer Group '%s' đã tồn tại.", group_name)
        else:
            raise


async def process_stream_entry(
    redis_client: Redis,
    entry_id: str,
    fields: dict[str, Any],
    *,
    stream_name: str = AI_TASKS_STREAM,
    group_name: str = WORKER_GROUP_NAME,
) -> dict[str, Any]:
    """Xử lý 1 thông điệp từ Redis Streams, phát sự kiện kết quả và XACK."""
    event_id = str(fields.get("event_id", ""))
    task_type = str(fields.get("task_type", "unknown"))
    raw_payload = fields.get("payload", "{}")
    try:
        payload = json.loads(raw_payload) if isinstance(raw_payload, str) else dict(raw_payload)
    except json.JSONDecodeError:
        payload = {"raw": str(raw_payload)}

    parent_ctx = extract_trace_context(fields)
    with get_tracer("tripmate.ai_worker").start_as_current_span(
        f"ai_worker.process {task_type}",
        context=parent_ctx,
        kind=SpanKind.CONSUMER,
        attributes={
            "tripmate.stage": "ai_worker",
            "tripmate.event_id": event_id,
            "tripmate.task_type": task_type,
            "tripmate.stream_entry_id": entry_id,
        },
    ):
        logger.info("Worker nhận task=%s event_id=%s entry_id=%s", task_type, event_id, entry_id)

        result_envelope = {
            "entry_id": entry_id,
            "task_type": task_type,
            "status": "processed",
            "payload": payload,
        }
        if event_id:
            await publish_room_event(
                room_id=event_id,
                event_type=f"ai:{task_type}:ack",
                payload=result_envelope,
                redis_client=redis_client,
            )

        await redis_client.xack(stream_name, group_name, entry_id)
        return result_envelope


async def run_worker_loop(stop_event: asyncio.Event) -> None:
    """Vòng lặp đọc và xử lý Redis Streams cho đến khi nhận tín hiệu dừng."""
    setup_telemetry(service_name="tripmate-ai-worker")
    await init_redis_pool()
    await init_http_client()
    client = get_redis_client()
    if client is None:
        raise RuntimeError("Không thể khởi tạo Redis client cho AI Worker.")

    try:
        await ensure_consumer_group(client)
        logger.info(
            "AI Worker '%s' sẵn sàng lắng nghe stream '%s' (group '%s').",
            WORKER_CONSUMER_NAME,
            AI_TASKS_STREAM,
            WORKER_GROUP_NAME,
        )
        while not stop_event.is_set():
            try:
                entries = await client.xreadgroup(
                    groupname=WORKER_GROUP_NAME,
                    consumername=WORKER_CONSUMER_NAME,
                    streams={AI_TASKS_STREAM: ">"},
                    count=READ_BATCH_COUNT,
                    block=READ_BLOCK_MS,
                )
                if not entries:
                    continue
                for _stream, messages in entries:
                    for entry_id, fields in messages:
                        await process_stream_entry(client, str(entry_id), fields)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Lỗi trong vòng lặp AI Worker (tự thử lại sau 2s): %s", exc)
                await asyncio.sleep(2.0)
    finally:
        await close_http_client()
        await close_redis_pool()
        shutdown_telemetry()
        logger.info("AI Worker đã dừng sạch sẽ.")


def main() -> None:
    """Entrypoint chạy `python -m app.worker` trong Render Background Worker."""
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    stop_event = asyncio.Event()

    async def _runner() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                pass
        await run_worker_loop(stop_event)

    asyncio.run(_runner())


if __name__ == "__main__":
    main()
