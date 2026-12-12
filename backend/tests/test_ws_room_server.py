"""
Unit and Integration Tests for TASK-401: FastAPI WebSocket Room Server.
Owner: Ta Quang Huy (Backend Core Dev).

Covers:
- WS /api/v1/ws/rooms/{room_id} connection, presence joined/left events
- Immediate ACK response (< 80ms latency_ms)
- Room broadcast between multiple members (excluding sender)
- Room isolation (different room_id channels do not leak events)
- Automatic cleanup of dead/disconnected sockets in RoomSocketManager
"""

from unittest.mock import AsyncMock, MagicMock
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.room_socket_manager import RoomSocketManager, room_socket_manager


def test_ws_connect_presence_and_fast_ack_under_80ms():
    """Connecting sends presence joined, ping returns ACK < 80ms, disconnect cleans RAM."""
    client = TestClient(app)
    room_id = "room_401_ack"

    with client.websocket_connect(f"/api/v1/ws/rooms/{room_id}?user_id=user_huy") as ws:
        joined_msg = ws.receive_json()
        assert joined_msg["type"] == "presence"
        assert joined_msg["action"] == "joined"
        assert joined_msg["user_id"] == "user_huy"
        assert joined_msg["online_users"] == ["user_huy"]
        assert room_socket_manager.get_connection_count(room_id) == 1

        ws.send_json({"type": "ping", "client_msg_id": "ping_001"})
        ack = ws.receive_json()
        assert ack["type"] == "ack"
        assert ack["event"] == "ping"
        assert ack["client_msg_id"] == "ping_001"
        assert ack["latency_ms"] < 80.0

    # After context exits, socket and empty room must be cleaned up
    assert room_socket_manager.get_connection_count(room_id) == 0
    assert room_socket_manager.get_online_users(room_id) == []


def test_ws_broadcast_between_two_members_in_same_room():
    """Events sent by user_huy return ACK to user_huy and broadcast to user_vy."""
    client = TestClient(app)
    room_id = "room_401_broadcast"

    with client.websocket_connect(f"/api/v1/ws/rooms/{room_id}?user_id=user_huy") as ws_huy:
        _ = ws_huy.receive_json()  # huy joined

        with client.websocket_connect(f"/api/v1/ws/rooms/{room_id}?user_id=user_vy") as ws_vy:
            # Both receive vy joined presence
            huy_sees_vy = ws_huy.receive_json()
            vy_sees_self = ws_vy.receive_json()
            assert huy_sees_vy["online_users"] == ["user_huy", "user_vy"]
            assert vy_sees_self["online_users"] == ["user_huy", "user_vy"]

            # Huy casts a vote event
            ws_huy.send_json(
                {
                    "type": "vote:cast",
                    "client_msg_id": "vote_101",
                    "payload": {"stop_id": "stop_1", "candidate_id": "cand_ba_mua"},
                }
            )

            # Huy receives immediate ACK
            ack = ws_huy.receive_json()
            assert ack["type"] == "ack"
            assert ack["event"] == "vote:cast"
            assert ack["client_msg_id"] == "vote_101"
            assert ack["latency_ms"] < 80.0

            # Vy receives broadcasted vote:cast event
            broadcast_msg = ws_vy.receive_json()
            assert broadcast_msg["type"] == "vote:cast"
            assert broadcast_msg["room_id"] == room_id
            assert broadcast_msg["user_id"] == "user_huy"
            assert broadcast_msg["payload"]["candidate_id"] == "cand_ba_mua"

        # After Vy disconnects, Huy receives presence left
        left_msg = ws_huy.receive_json()
        assert left_msg["type"] == "presence"
        assert left_msg["action"] == "left"
        assert left_msg["user_id"] == "user_vy"
        assert left_msg["online_users"] == ["user_huy"]

    assert room_socket_manager.get_connection_count(room_id) == 0


def test_ws_room_isolation():
    """Two different room_ids maintain completely isolated online user lists."""
    client = TestClient(app)

    with client.websocket_connect("/api/v1/ws/rooms/room_iso_A?user_id=user_a") as ws_a:
        _ = ws_a.receive_json()
        with client.websocket_connect("/api/v1/ws/rooms/room_iso_B?user_id=user_b") as ws_b:
            _ = ws_b.receive_json()
            assert room_socket_manager.get_online_users("room_iso_A") == ["user_a"]
            assert room_socket_manager.get_online_users("room_iso_B") == ["user_b"]

    assert room_socket_manager.get_connection_count("room_iso_A") == 0
    assert room_socket_manager.get_connection_count("room_iso_B") == 0


@pytest.mark.asyncio
async def test_room_socket_manager_cleans_dead_sockets_on_broadcast():
    """Broadcasting automatically removes broken sockets while still delivering to healthy ones."""
    manager = RoomSocketManager()
    healthy_ws = MagicMock()
    healthy_ws.accept = AsyncMock()
    healthy_ws.send_json = AsyncMock()

    dead_ws = MagicMock()
    dead_ws.accept = AsyncMock()
    dead_ws.send_json = AsyncMock(side_effect=RuntimeError("connection closed"))

    await manager.connect("room_dead", healthy_ws, "user_ok")
    await manager.connect("room_dead", dead_ws, "user_dead")
    assert manager.get_connection_count("room_dead") == 2

    sent = await manager.broadcast("room_dead", {"type": "plan:updated"})
    assert sent == 1
    healthy_ws.send_json.assert_awaited_once_with({"type": "plan:updated"})
    assert manager.get_connection_count("room_dead") == 1
    assert manager.get_online_users("room_dead") == ["user_ok"]
