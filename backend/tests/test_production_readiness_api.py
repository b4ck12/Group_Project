"""
End-to-end production-readiness API tests:
- Bearer JWT resolution in get_current_user_id (non-fallback)
- POST /api/v1/auth/logout cookie clearing
- User app_settings persistence via PATCH /api/v1/users/me
- WebSocket JWT authentication (?token=)
- Friends, Memories, Join-by-Code & Join-Requests APIs
- System Admin (Platform Admin, SystemRole.ADMIN) vs Room Admin (Host, EventRole.HOST)
"""

from datetime import datetime, timedelta, timezone
import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import get_db
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.base import Base
from app.models.enums import AuthProvider, SystemRole
from app.models.log import AgentLog
from app.models.user import User
from app import models as _models  # noqa: F401 - register all SQLAlchemy tables


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        execution_options={"schema_translate_map": {"core": None, "checkpoints": None}},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        async with session_factory() as session:
            yield session
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


@pytest.mark.asyncio
async def test_bearer_jwt_isolates_user_events_and_logout(db_session: AsyncSession):
    u1 = User(
        id="u_first",
        email="first@tripmate.ai",
        full_name="First User",
        password_hash=get_password_hash("Password123!"),
        provider=AuthProvider.LOCAL,
        role=SystemRole.USER,
    )
    u2 = User(
        id="u_second",
        email="second@tripmate.ai",
        full_name="Second User",
        password_hash=get_password_hash("Password123!"),
        provider=AuthProvider.LOCAL,
        role=SystemRole.USER,
    )
    db_session.add_all([u1, u2])
    await db_session.commit()

    token_u2 = create_access_token(u2.id)
    headers_u2 = {"Authorization": f"Bearer {token_u2}"}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # User 2 creates an event -> must be owned by u2, NOT first DB user u1!
        start = datetime.now(timezone.utc) + timedelta(days=5)
        end = start + timedelta(days=2)
        create_res = await client.post(
            "/api/v1/events",
            headers=headers_u2,
            json={
                "name": "Hoi An Trip",
                "destination": "Hoi An",
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
            },
        )
        assert create_res.status_code == 201, create_res.text
        evt = create_res.json()
        assert evt["created_by"] == u2.id

        # User 1 should NOT see User 2's event
        token_u1 = create_access_token(u1.id)
        list_u1 = await client.get("/api/v1/events", headers={"Authorization": f"Bearer {token_u1}"})
        assert list_u1.status_code == 200
        assert len(list_u1.json()) == 0

        # User 2 persists app_settings via PATCH /users/me
        patch_res = await client.patch(
            "/api/v1/users/me",
            headers=headers_u2,
            json={"app_settings": {"showAllDetails": True, "language": "en"}},
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["app_settings"] == {"showAllDetails": True, "language": "en"}

        # Logout clears refresh_token cookie
        logout_res = await client.post("/api/v1/auth/logout")
        assert logout_res.status_code == 200
        assert "refresh_token" in (logout_res.headers.get("set-cookie") or "")


@pytest.mark.asyncio
async def test_social_friends_memories_and_join_requests(db_session: AsyncSession):
    host = User(
        id="u_host",
        email="host@tripmate.ai",
        full_name="Room Host",
        password_hash=get_password_hash("Password123!"),
        role=SystemRole.USER,
    )
    guest = User(
        id="u_guest",
        email="guest@tripmate.ai",
        full_name="Guest Member",
        password_hash=get_password_hash("Password123!"),
        role=SystemRole.USER,
    )
    db_session.add_all([host, guest])
    await db_session.commit()

    host_headers = {"Authorization": f"Bearer {create_access_token(host.id)}"}
    guest_headers = {"Authorization": f"Bearer {create_access_token(guest.id)}"}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Host creates room
        start = datetime.now(timezone.utc) + timedelta(days=3)
        end = start + timedelta(days=2)
        ev = (
            await client.post(
                "/api/v1/events",
                headers=host_headers,
                json={"name": "Da Lat Escape", "destination": "Da Lat", "start_date": start.isoformat(), "end_date": end.isoformat()},
            )
        ).json()
        event_id = ev["id"]

        # Guest requests to join with approval mode
        join_res = await client.post(
            "/api/v1/events/join-by-code",
            headers=guest_headers,
            json={"code": event_id, "mode": "approval", "message": "Cho minh tham gia voi!"},
        )
        assert join_res.status_code == 200
        req_id = join_res.json()["request_id"]
        assert join_res.json()["status"] == "pending_approval"

        # Host lists & approves join request
        reqs = (await client.get(f"/api/v1/events/{event_id}/join-requests", headers=host_headers)).json()
        assert len(reqs) == 1
        app_res = await client.post(
            f"/api/v1/events/{event_id}/join-requests/{req_id}/approve",
            headers=host_headers,
        )
        assert app_res.status_code == 200
        assert app_res.json()["status"] == "approved"

        # Guest now sees the event in /events
        guest_events = (await client.get("/api/v1/events", headers=guest_headers)).json()
        assert any(e["id"] == event_id for e in guest_events)

        # Friends flow
        fr = (
            await client.post("/api/v1/friends/requests", headers=host_headers, json={"target": "guest@tripmate.ai"})
        ).json()
        assert fr["status"] == "pending_out"
        acc = (await client.post(f"/api/v1/friends/requests/{fr['id']}/accept", headers=guest_headers)).json()
        assert acc["status"] == "accepted"

        # Memories flow (create, like, comment)
        mem = (
            await client.post(
                f"/api/v1/events/{event_id}/memories",
                headers=host_headers,
                json={"title": "Ho Xuan Huong Sunset", "content": "Rat dep", "location_tag": "Da Lat"},
            )
        ).json()
        assert mem["title"] == "Ho Xuan Huong Sunset"
        liked = (await client.post(f"/api/v1/memories/{mem['id']}/like", headers=guest_headers)).json()
        assert guest.id in liked["likes"]
        commented = (
            await client.post(
                f"/api/v1/memories/{mem['id']}/comments",
                headers=guest_headers,
                json={"content": "Anh dep qua!"},
            )
        ).json()
        assert len(commented["comments"]) == 1


@pytest.mark.asyncio
async def test_system_admin_endpoints_and_rbac(db_session: AsyncSession):
    normal = User(
        id="u_normal",
        email="user@tripmate.ai",
        full_name="Normal User",
        password_hash=get_password_hash("Password123!"),
        role=SystemRole.USER,
    )
    sys_admin = User(
        id="u_sysadmin",
        email="admin@tripmate.ai",
        full_name="Platform Admin",
        password_hash=get_password_hash("AdminPass123!"),
        role=SystemRole.ADMIN,
    )
    log_row = AgentLog(
        agent_name="PlannerAgent",
        user_id=normal.id,
        input_tokens=1200,
        output_tokens=450,
        total_duration_ms=850,
        duration_ms=850,
        status="success",
    )
    db_session.add_all([normal, sys_admin, log_row])
    await db_session.commit()

    user_headers = {"Authorization": f"Bearer {create_access_token(normal.id)}"}
    admin_headers = {"Authorization": f"Bearer {create_access_token(sys_admin.id)}"}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Normal user must get 403 on all system admin endpoints
        assert (await client.get("/api/v1/admin/dashboard/stats", headers=user_headers)).status_code == 403
        assert (await client.get("/api/v1/admin/users", headers=user_headers)).status_code == 403

        # System Admin gets real stats, users, and token usage
        stats_res = await client.get("/api/v1/admin/dashboard/stats", headers=admin_headers)
        assert stats_res.status_code == 200
        stats = stats_res.json()
        assert stats["total_users"] == 2
        assert stats["admin_users"] == 1
        assert stats["total_input_tokens"] == 1200
        assert stats["total_output_tokens"] == 450

        users_res = await client.get("/api/v1/admin/users", headers=admin_headers)
        assert users_res.status_code == 200
        assert len(users_res.json()) == 2

        usage_res = await client.get("/api/v1/admin/usage/tokens", headers=admin_headers)
        assert usage_res.status_code == 200
        assert usage_res.json()["total_calls"] == 1
        assert usage_res.json()["by_agent"][0]["agent_name"] == "PlannerAgent"


def test_websocket_jwt_auth():
    valid_token = create_access_token("ws_jwt_user_99")
    client = TestClient(app)
    with client.websocket_connect(f"/api/v1/ws/rooms/room_jwt_test?token={valid_token}") as ws:
        presence = ws.receive_json()
        assert presence["type"] == "presence"
        assert presence["user_id"] == "ws_jwt_user_99"
