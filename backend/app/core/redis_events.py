"""
Redis Streams (XADD) & Redis Pub/Sub (plan:updated) Event Synchronization for TASK-402.
Owner: Ta Quang Huy (Backend Core Dev).
"""

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from opentelemetry.trace import SpanKind
from redis.asyncio import Redis

from app.core.redis import get_redis_client
from app.core.telemetry import extract_trace_context, get_tracer, inject_trace_context
from app.services.room_socket_manager import RoomSocketManager, room_socket_manager

logger = logging.getLogger(__name__)

AI_TASKS_STREAM = "ai:tasks"
PLAN_UPDATED_CHANNEL = "plan:updated"
CURATE_LOCK_TTL_SECONDS = 45


def _curate_lock_key(event_id: str, plan_id: Optional[str] = None) -> str:
    return f"ai:curate_lock:{event_id}:{plan_id or 'active'}"


async def acquire_curate_next_stop_lock(
    event_id: str,
    plan_id: Optional[str] = None,
    *,
    ttl_seconds: int = CURATE_LOCK_TTL_SECONDS,
    redis_client: Optional[Redis] = None,
) -> bool:
    """Acquire a short-TTL Redis in-flight lock preventing concurrent CURATE_NEXT_STOP tasks (Issue 60).

    Fail-open when Redis is unavailable (e.g., offline unit tests).
    """
    client = redis_client or get_redis_client()
    if client is None:
        return True
    key = _curate_lock_key(event_id, plan_id)
    try:
        acquired = await client.set(key, "1", nx=True, ex=max(5, int(ttl_seconds)))
        return bool(acquired)
    except Exception as exc:
        logger.warning("Failed to acquire curate lock '%s' (failing open): %s", key, exc)
        return True


async def release_curate_next_stop_lock(
    event_id: str,
    plan_id: Optional[str] = None,
    *,
    redis_client: Optional[Redis] = None,
) -> None:
    """Release the CURATE_NEXT_STOP in-flight Redis lock cleanly when worker finishes (Issue 60)."""
    client = redis_client or get_redis_client()
    if client is None:
        return
    keys = [_curate_lock_key(event_id, plan_id)]
    if plan_id:
        keys.append(_curate_lock_key(event_id, None))
    try:
        await client.delete(*keys)
    except Exception as exc:
        logger.debug("Failed to release curate lock for event %s: %s", event_id, exc)


async def enqueue_ai_task(
    event_id: str,
    task_type: str,
    payload: Dict[str, Any],
    *,
    stream_name: str = AI_TASKS_STREAM,
    redis_client: Optional[Redis] = None,
) -> Optional[str]:
    """
    Đẩy tác vụ xử lý AI vào Redis Streams (XADD) để AI Worker đọc và xử lý bất đồng bộ.
    Trả về Stream Entry ID (hoặc None nếu Redis chưa sẵn sàng).
    """
    client = redis_client or get_redis_client()
    if client is None:
        logger.warning("Redis client not initialized; cannot enqueue AI task.")
        return None

    with get_tracer("tripmate.redis").start_as_current_span(
        f"redis.xadd {stream_name}",
        kind=SpanKind.PRODUCER,
        attributes={
            "tripmate.stage": "redis",
            "messaging.system": "redis_streams",
            "messaging.destination.name": stream_name,
            "tripmate.event_id": event_id,
            "tripmate.task_type": task_type,
        },
    ):
        fields: Dict[str, Any] = {
            "event_id": event_id,
            "task_type": task_type,
            "payload": json.dumps(payload, ensure_ascii=False),
            "enqueued_at": datetime.now(timezone.utc).isoformat(),
        }
        trace_carrier = inject_trace_context()
        if "traceparent" in trace_carrier:
            fields["traceparent"] = trace_carrier["traceparent"]
        if "tracestate" in trace_carrier:
            fields["tracestate"] = trace_carrier["tracestate"]

        try:
            entry_id = await client.xadd(stream_name, fields, maxlen=10000, approximate=True)
            return str(entry_id)
        except Exception as exc:
            logger.warning(f"Failed to XADD AI task to stream '{stream_name}': {exc}")
            return None


async def publish_room_event(
    room_id: str,
    event_type: str,
    payload: Dict[str, Any],
    *,
    user_id: Optional[str] = None,
    channel: str = PLAN_UPDATED_CHANNEL,
    redis_client: Optional[Redis] = None,
) -> int:
    """
    Phát sóng sự kiện lên Redis Pub/Sub (mặc định kênh 'plan:updated')
    để tất cả các instance Gateway nhận và đẩy qua WebSocket xuống client.
    """
    client = redis_client or get_redis_client()
    if client is None:
        logger.warning("Redis client not initialized; cannot publish room event.")
        return 0

    with get_tracer("tripmate.redis").start_as_current_span(
        f"redis.publish {channel}",
        kind=SpanKind.PRODUCER,
        attributes={
            "tripmate.stage": "redis",
            "messaging.system": "redis_pubsub",
            "messaging.destination.name": channel,
            "tripmate.room_id": room_id,
            "tripmate.event_type": event_type,
        },
    ):
        envelope: Dict[str, Any] = {
            "type": event_type,
            "room_id": room_id,
            "payload": payload,
            "published_at": datetime.now(timezone.utc).isoformat(),
        }
        if user_id is not None:
            envelope["user_id"] = user_id
        trace_carrier = inject_trace_context()
        if trace_carrier:
            envelope["trace_context"] = trace_carrier

        try:
            subscribers = await client.publish(channel, json.dumps(envelope, ensure_ascii=False))
            return int(subscribers)
        except Exception as exc:
            logger.warning(f"Failed to PUBLISH event to channel '{channel}': {exc}")
            return 0


async def handle_pubsub_message(
    raw_data: Any,
    socket_manager: RoomSocketManager = room_socket_manager,
) -> int:
    """
    Giải mã gói JSON nhận từ Redis Pub/Sub và broadcast xuống đúng phòng WebSocket.
    Trả về số lượng client WebSocket đã nhận được tin.
    """
    if isinstance(raw_data, bytes):
        raw_data = raw_data.decode("utf-8", errors="ignore")

    if isinstance(raw_data, str):
        try:
            data = json.loads(raw_data)
        except json.JSONDecodeError:
            logger.warning("Ignoring invalid JSON received from Redis Pub/Sub.")
            return 0
    elif isinstance(raw_data, dict):
        data = raw_data
    else:
        return 0

    room_id = data.get("room_id") or data.get("event_id")
    if not room_id:
        return 0

    parent_ctx = extract_trace_context(data.get("trace_context"))
    with get_tracer("tripmate.redis").start_as_current_span(
        "redis.pubsub.consume",
        context=parent_ctx,
        kind=SpanKind.CONSUMER,
        attributes={
            "tripmate.stage": "redis",
            "tripmate.room_id": str(room_id),
            "tripmate.event_type": str(data.get("type", "unknown")),
        },
    ):
        return await socket_manager.broadcast(str(room_id), data)


class RedisPubSubListener:
    """
    Background listener đăng ký kênh Redis Pub/Sub ('plan:updated') trên mỗi instance Gateway.
    Khi AI Worker cập nhật kế hoạch xong và PUBLISH, listener sẽ đẩy ngay tới WebSocket Room Server.
    """

    def __init__(
        self,
        channel: str = PLAN_UPDATED_CHANNEL,
        socket_manager: RoomSocketManager = room_socket_manager,
    ) -> None:
        self.channel = channel
        self.socket_manager = socket_manager
        self._task: Optional[asyncio.Task[None]] = None
        self._pubsub: Any = None
        self._running = False

    async def start(self, redis_client: Optional[Redis] = None) -> None:
        """Khởi động vòng lặp lắng nghe Redis Pub/Sub ở chế độ nền."""
        if self._running:
            return
        client = redis_client or get_redis_client()
        if client is None:
            logger.info("Redis client unavailable; skipping Pub/Sub listener startup.")
            return

        self._running = True
        self._task = asyncio.create_task(self._listen_loop(client))

    async def _listen_loop(self, client: Redis) -> None:
        try:
            self._pubsub = client.pubsub()
            await self._pubsub.subscribe(self.channel)
            logger.info(f"Subscribed to Redis Pub/Sub channel '{self.channel}'.")
            async for message in self._pubsub.listen():
                if not self._running:
                    break
                if message.get("type") == "message":
                    await handle_pubsub_message(message.get("data"), self.socket_manager)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(f"Redis Pub/Sub listener stopped due to error: {exc}")
        finally:
            await self._cleanup_pubsub()
            self._running = False

    async def _cleanup_pubsub(self) -> None:
        if self._pubsub is not None:
            try:
                await self._pubsub.unsubscribe(self.channel)
            except Exception:
                pass
            try:
                await self._pubsub.aclose()
            except Exception:
                pass
            self._pubsub = None

    async def stop(self) -> None:
        """Dừng listener nền và đóng kết nối Pub/Sub sạch sẽ khi tắt server."""
        self._running = False
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        await self._cleanup_pubsub()


redis_pubsub_listener = RedisPubSubListener()
