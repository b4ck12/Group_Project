"""
Room WebSocket Connection Manager for TASK-401: FastAPI WebSocket Room Server.
Owner: Ta Quang Huy (Backend Core Dev).
"""

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import WebSocket
from opentelemetry.trace import SpanKind

from app.core.telemetry import get_tracer


class RoomSocketManager:
    """
    Quản lý toàn bộ kết nối WebSocket theo từng phòng (room_id / event_id).
    Cấu trúc RAM: { room_id: { websocket_connection: user_id } }.
    """

    def __init__(self) -> None:
        self._rooms: Dict[str, Dict[WebSocket, str]] = {}
        self._user_sockets: Dict[str, List[WebSocket]] = {}

    async def connect_user(self, user_id: str, websocket: WebSocket) -> None:
        """Đăng ký kênh WebSocket cá nhân (Messenger/Facebook-style global live push)."""
        await websocket.accept()
        sockets = self._user_sockets.setdefault(user_id, [])
        if websocket not in sockets:
            sockets.append(websocket)

    def disconnect_user(self, user_id: str, websocket: WebSocket) -> None:
        """Gỡ kết nối WebSocket cá nhân khi đóng tab."""
        sockets = self._user_sockets.get(user_id)
        if not sockets:
            return
        if websocket in sockets:
            sockets.remove(websocket)
        if not sockets:
            self._user_sockets.pop(user_id, None)

    async def push_to_user(
        self, user_id: Optional[str], event_type: str, payload: Optional[Dict[str, Any]] = None
    ) -> int:
        """Đẩy sự kiện tức thì (< 30ms) tới mọi tab đang mở của 1 người dùng."""
        if not user_id:
            return 0
        sockets = list(self._user_sockets.get(user_id, []))
        if not sockets:
            return 0
        message = {
            "type": event_type,
            "user_id": user_id,
            "payload": payload or {},
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        sent = 0
        dead: List[WebSocket] = []
        for ws in sockets:
            try:
                await ws.send_json(message)
                sent += 1
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect_user(user_id, ws)
        return sent

    async def push_to_users(
        self,
        user_ids: List[str],
        event_type: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> int:
        """Đẩy sự kiện tức thì tới danh sách nhiều người dùng (loại trùng user_id)."""
        total = 0
        for uid in set(u for u in user_ids if u):
            total += await self.push_to_user(uid, event_type, payload)
        return total

    async def connect(self, room_id: str, websocket: WebSocket, user_id: str) -> None:
        """Chấp nhận kết nối WebSocket và đưa thành viên vào đúng phòng."""
        await websocket.accept()
        room = self._rooms.setdefault(room_id, {})
        room[websocket] = user_id

    def disconnect(self, room_id: str, websocket: WebSocket) -> Optional[str]:
        """Xóa kết nối khi thành viên đóng tab; tự dọn key phòng trống để tránh rò RAM."""
        room = self._rooms.get(room_id)
        if not room:
            return None
        user_id = room.pop(websocket, None)
        if not room:
            self._rooms.pop(room_id, None)
        return user_id

    def get_online_users(self, room_id: str) -> List[str]:
        """Trả về danh sách user_id đang online trong phòng (không trùng lặp nếu mở nhiều tab)."""
        room = self._rooms.get(room_id, {})
        return sorted(set(room.values()))

    def get_connection_count(self, room_id: str) -> int:
        """Đếm số kết nối WebSocket đang hoạt động trong 1 phòng."""
        return len(self._rooms.get(room_id, {}))

    async def send_personal_json(self, websocket: WebSocket, payload: Dict[str, Any]) -> bool:
        """Gửi gói JSON tới duy nhất 1 kết nối WebSocket."""
        try:
            await websocket.send_json(payload)
            return True
        except Exception:
            return False

    async def send_ack(
        self,
        websocket: WebSocket,
        *,
        event_type: str,
        client_msg_id: Optional[str],
        start_perf: float,
    ) -> Dict[str, Any]:
        """
        Gửi phản hồi ACK tức thì (< 80ms) về cho client ngay khi nhận được thao tác.
        """
        latency_ms = round((time.perf_counter() - start_perf) * 1000, 2)
        ack_payload: Dict[str, Any] = {
            "type": "ack",
            "event": event_type,
            "client_msg_id": client_msg_id,
            "latency_ms": latency_ms,
            "received_at": datetime.now(timezone.utc).isoformat(),
        }
        await self.send_personal_json(websocket, ack_payload)
        return ack_payload

    async def broadcast(
        self,
        room_id: str,
        payload: Dict[str, Any],
        *,
        exclude: Optional[WebSocket] = None,
        exclude_user_id: Optional[str] = None,
    ) -> int:
        """
        Phát sóng gói JSON tới toàn bộ thành viên đang mở kết nối trong room_id.
        Tự động phát hiện và dọn dẹp các socket bị rớt mạng.
        """
        with get_tracer("tripmate.websocket").start_as_current_span(
            "websocket.broadcast",
            kind=SpanKind.PRODUCER,
            attributes={
                "tripmate.stage": "websocket",
                "tripmate.room_id": room_id,
                "tripmate.event_type": str(payload.get("type", "unknown")),
            },
        ) as span:
            room = self._rooms.get(room_id)
            if not room:
                span.set_attribute("tripmate.delivered_count", 0)
                return 0

            dead_sockets: List[WebSocket] = []
            sent_count = 0

            for ws, uid in list(room.items()):
                if exclude is not None and ws is exclude:
                    continue
                if exclude_user_id is not None and uid == exclude_user_id:
                    continue
                try:
                    await ws.send_json(payload)
                    sent_count += 1
                except Exception:
                    dead_sockets.append(ws)

            for dead_ws in dead_sockets:
                self.disconnect(room_id, dead_ws)

            span.set_attribute("tripmate.delivered_count", sent_count)
            return sent_count

    async def broadcast_event(
        self,
        room_id: str,
        event_type: str,
        payload: Dict[str, Any],
        *,
        user_id: Optional[str] = None,
        exclude_user_id: Optional[str] = None,
    ) -> int:
        """Phát sóng trực tiếp sự kiện realtime qua WebSocket (hoạt động cả khi không bật Redis)."""
        return await self.broadcast(
            room_id,
            {
                "type": event_type,
                "room_id": room_id,
                "user_id": user_id,
                "payload": payload,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
            exclude_user_id=exclude_user_id,
        )


# Singleton dùng chung giữa WebSocket Router (TASK-401) và Redis Pub/Sub Listener (TASK-402)
room_socket_manager = RoomSocketManager()
