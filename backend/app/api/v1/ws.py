"""
FastAPI WebSocket Room Server for TASK-401.
Owner: Ta Quang Huy (Backend Core Dev).
"""

import time
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect

from app.core.security import decode_token
from app.services.room_socket_manager import room_socket_manager

router = APIRouter(tags=["websocket"])


@router.websocket("/ws/rooms/{room_id}")
async def room_websocket_endpoint(
    websocket: WebSocket,
    room_id: str,
    user_id: Optional[str] = Query(default=None),
    token: Optional[str] = Query(default=None),
):
    """
    Kênh WebSocket theo phòng (/api/v1/ws/rooms/{room_id}):
    - Xác thực JWT qua ?token= hoặc Authorization: Bearer (ưu tiên), fallback ?user_id= cho test/dev.
    - Chấp nhận kết nối và thông báo danh sách user đang online trong phòng.
    - Phản hồi gói ACK tức thì (< 80ms) khi nhận thao tác từ client.
    - Phát sóng sự kiện tới các thành viên khác cùng phòng.
    """
    effective_user_id: Optional[str] = None
    raw_token = token
    if not raw_token:
        auth_header = websocket.headers.get("authorization") or ""
        if auth_header.lower().startswith("bearer "):
            raw_token = auth_header[7:].strip()

    if raw_token:
        try:
            payload = decode_token(raw_token)
            if payload.get("type") == "access" and payload.get("sub"):
                effective_user_id = str(payload["sub"])
        except HTTPException:
            await websocket.close(code=4401, reason="Invalid or expired token")
            return

    if not effective_user_id:
        effective_user_id = user_id or websocket.headers.get("x-user-id") or "anonymous"
    await room_socket_manager.connect(room_id, websocket, effective_user_id)

    # Thông báo cho cả phòng biết thành viên vừa tham gia
    await room_socket_manager.broadcast(
        room_id,
        {
            "type": "presence",
            "action": "joined",
            "room_id": room_id,
            "user_id": effective_user_id,
            "online_users": room_socket_manager.get_online_users(room_id),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )

    try:
        while True:
            raw_data = await websocket.receive_json()
            start_perf = time.perf_counter()

            event_type = str(raw_data.get("type") or "message")
            client_msg_id = raw_data.get("client_msg_id")

            # 1. Phản hồi ACK tức thì (< 80ms) về cho chính người gửi
            await room_socket_manager.send_ack(
                websocket,
                event_type=event_type,
                client_msg_id=client_msg_id,
                start_perf=start_perf,
            )

            # 2. Nếu không phải heartbeat ping thì phát sóng tới các thành viên khác trong phòng
            if event_type != "ping":
                await room_socket_manager.broadcast(
                    room_id,
                    {
                        "type": event_type,
                        "room_id": room_id,
                        "user_id": effective_user_id,
                        "payload": raw_data.get("payload", raw_data),
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    },
                    exclude=websocket,
                )
    except WebSocketDisconnect:
        left_user = room_socket_manager.disconnect(room_id, websocket)
        if left_user is not None:
            await room_socket_manager.broadcast(
                room_id,
                {
                    "type": "presence",
                    "action": "left",
                    "room_id": room_id,
                    "user_id": left_user,
                    "online_users": room_socket_manager.get_online_users(room_id),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            )


@router.websocket("/ws/user")
async def user_websocket_endpoint(
    websocket: WebSocket,
    token: Optional[str] = Query(default=None),
):
    """
    Kênh WebSocket cá nhân toàn cục (/api/v1/ws/user) giống Facebook / Messenger:
    - Nhận đẩy sự kiện tức thì (< 50ms) trên MỌI trang (Chuyến đi, Nhật ký, Bạn bè, Duyệt vào phòng)
      mà không cần polling hay F5 reload.
    """
    raw_token = token
    if not raw_token:
        auth_header = websocket.headers.get("authorization") or ""
        if auth_header.lower().startswith("bearer "):
            raw_token = auth_header[7:].strip()

    if not raw_token:
        await websocket.close(code=4401, reason="Missing token")
        return

    try:
        payload = decode_token(raw_token)
        if payload.get("type") != "access" or not payload.get("sub"):
            await websocket.close(code=4401, reason="Invalid token")
            return
        user_id = str(payload["sub"])
    except HTTPException:
        await websocket.close(code=4401, reason="Invalid or expired token")
        return

    await room_socket_manager.connect_user(user_id, websocket)
    await room_socket_manager.send_personal_json(
        websocket,
        {
            "type": "user:connected",
            "user_id": user_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )

    try:
        while True:
            raw_data = await websocket.receive_json()
            if str(raw_data.get("type") or "") == "ping":
                await room_socket_manager.send_personal_json(
                    websocket,
                    {"type": "pong", "timestamp": datetime.now(timezone.utc).isoformat()},
                )
    except WebSocketDisconnect:
        room_socket_manager.disconnect_user(user_id, websocket)
