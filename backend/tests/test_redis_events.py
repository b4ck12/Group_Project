"""
Unit and Integration Tests for TASK-402: Redis Streams & Redis Pub/Sub Event Synchronization.
Owner: Ta Quang Huy (Backend Core Dev).

Covers:
- enqueue_ai_task -> Redis Streams XADD (ai:tasks)
- publish_room_event -> Redis Pub/Sub PUBLISH (plan:updated)
- handle_pubsub_message -> parses str/bytes JSON and broadcasts to RoomSocketManager
- Graceful degradation when Redis is unavailable or JSON is malformed
- RedisPubSubListener start(), _listen_loop() message forwarding, and clean stop()
"""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock
import pytest

from app.core.redis_events import (
    AI_TASKS_STREAM,
    PLAN_UPDATED_CHANNEL,
    RedisPubSubListener,
    enqueue_ai_task,
    handle_pubsub_message,
    publish_room_event,
)
from app.services.room_socket_manager import RoomSocketManager


@pytest.mark.asyncio
async def test_enqueue_ai_task_calls_xadd():
    """enqueue_ai_task pushes structured job fields via Redis XADD and returns Entry ID."""
    mock_redis = MagicMock()
    mock_redis.xadd = AsyncMock(return_value="1734092400000-0")

    entry_id = await enqueue_ai_task(
        event_id="evt_402_1",
        task_type="MACRO_OPTION_SUGGEST",
        payload={"plan_id": "pln_1", "feedback": "Thêm phương án nghỉ dưỡng"},
        redis_client=mock_redis,
    )

    assert entry_id == "1734092400000-0"
    mock_redis.xadd.assert_awaited_once()
    call_args = mock_redis.xadd.call_args
    assert call_args.args[0] == AI_TASKS_STREAM
    fields = call_args.args[1]
    assert fields["event_id"] == "evt_402_1"
    assert fields["task_type"] == "MACRO_OPTION_SUGGEST"
    assert json.loads(fields["payload"])["plan_id"] == "pln_1"
    assert call_args.kwargs["maxlen"] == 10000


@pytest.mark.asyncio
async def test_enqueue_ai_task_graceful_when_redis_unavailable():
    """Returns None without raising when Redis client is not initialized."""
    entry_id = await enqueue_ai_task(
        event_id="evt_402_none",
        task_type="GENERATE_PLAN",
        payload={},
        redis_client=None,
    )
    assert entry_id is None


@pytest.mark.asyncio
async def test_publish_room_event_calls_publish():
    """publish_room_event publishes JSON envelope to plan:updated channel."""
    mock_redis = MagicMock()
    mock_redis.publish = AsyncMock(return_value=2)

    subs = await publish_room_event(
        room_id="evt_402_2",
        event_type="plan:updated",
        payload={"plan_id": "pln_v2", "status": "VOTING"},
        redis_client=mock_redis,
    )

    assert subs == 2
    mock_redis.publish.assert_awaited_once()
    channel, raw_msg = mock_redis.publish.call_args.args
    assert channel == PLAN_UPDATED_CHANNEL
    parsed = json.loads(raw_msg)
    assert parsed["type"] == "plan:updated"
    assert parsed["room_id"] == "evt_402_2"
    assert parsed["payload"]["plan_id"] == "pln_v2"


@pytest.mark.asyncio
async def test_handle_pubsub_message_broadcasts_to_room_websockets():
    """handle_pubsub_message decodes str/bytes JSON and broadcasts to connected room sockets."""
    manager = RoomSocketManager()
    ws_huy = MagicMock()
    ws_huy.accept = AsyncMock()
    ws_huy.send_json = AsyncMock()

    await manager.connect("evt_402_ws", ws_huy, "user_huy")

    raw_bytes = json.dumps(
        {
            "type": "plan:updated",
            "room_id": "evt_402_ws",
            "payload": {"plan_id": "pln_4"},
        }
    ).encode("utf-8")

    delivered = await handle_pubsub_message(raw_bytes, socket_manager=manager)
    assert delivered == 1
    ws_huy.send_json.assert_awaited_once()
    sent_payload = ws_huy.send_json.call_args.args[0]
    assert sent_payload["type"] == "plan:updated"
    assert sent_payload["payload"]["plan_id"] == "pln_4"


@pytest.mark.asyncio
async def test_handle_pubsub_message_ignores_invalid_json_or_missing_room():
    """Malformed JSON or missing room_id safely returns 0 without crashing."""
    manager = RoomSocketManager()
    assert await handle_pubsub_message("not-valid-json{{{", socket_manager=manager) == 0
    assert await handle_pubsub_message('{"type": "plan:updated"}', socket_manager=manager) == 0


@pytest.mark.asyncio
async def test_redis_pubsub_listener_start_listen_and_stop():
    """RedisPubSubListener subscribes, forwards 'message' events to WebSocket, and cleans up on stop()."""
    manager = RoomSocketManager()
    ws_client = MagicMock()
    ws_client.accept = AsyncMock()
    ws_client.send_json = AsyncMock()
    await manager.connect("evt_402_live", ws_client, "user_vy")

    event_payload = json.dumps(
        {
            "type": "plan:updated",
            "room_id": "evt_402_live",
            "payload": {"version": 2},
        }
    )

    async def fake_listen():
        yield {"type": "subscribe", "channel": PLAN_UPDATED_CHANNEL, "data": 1}
        yield {"type": "message", "channel": PLAN_UPDATED_CHANNEL, "data": event_payload}
        # Stay alive until stop() cancels the task
        await asyncio.sleep(10)

    mock_pubsub = MagicMock()
    mock_pubsub.subscribe = AsyncMock()
    mock_pubsub.unsubscribe = AsyncMock()
    mock_pubsub.aclose = AsyncMock()
    mock_pubsub.listen = fake_listen

    mock_redis = MagicMock()
    mock_redis.pubsub.return_value = mock_pubsub

    listener = RedisPubSubListener(channel=PLAN_UPDATED_CHANNEL, socket_manager=manager)
    await listener.start(redis_client=mock_redis)

    # Give event loop a moment to process the yielded message
    await asyncio.sleep(0.05)

    ws_client.send_json.assert_awaited_once()
    assert ws_client.send_json.call_args.args[0]["payload"]["version"] == 2

    await listener.stop()
    mock_pubsub.unsubscribe.assert_awaited_once_with(PLAN_UPDATED_CHANNEL)
    mock_pubsub.aclose.assert_awaited_once()
