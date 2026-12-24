"""Integration tests for TASK-216 (Part B): join-by-code, join requests, and guest preview."""

from datetime import datetime, timedelta, timezone
import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import models as _models  # noqa: F401
from app.api.v1 import events as events_api
from app.core.database import get_db
from app.core.security import create_access_token
from app.models.base import Base
from app.models.enums import SystemRole
from app.models.user import User


def _build_test_app() -> FastAPI:
    test_app = FastAPI()
    test_app.include_router(events_api.router, prefix="/api/v1")
    return test_app


@pytest_asyncio.fixture
async def events_env():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        execution_options={"schema_translate_map": {"core": None, "checkpoints": None}},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    test_app = _build_test_app()

    async def override_get_db():
        async with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_db] = override_get_db

    async with session_factory() as session:
        session.add_all(
            [
                User(id="u_host", email="host@tripmate.ai", full_name="Host", password_hash="hashed", role=SystemRole.USER),
                User(id="u_guest1", email="g1@tripmate.ai", full_name="Guest One", password_hash="hashed", role=SystemRole.USER),
                User(id="u_guest2", email="g2@tripmate.ai", full_name="Guest Two", password_hash="hashed", role=SystemRole.USER),
            ]
        )
        await session.commit()

    yield test_app, session_factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_join_by_code_policy_approval_reject_and_guest_preview(events_env):
    test_app, _ = events_env
    host_h = {"Authorization": f"Bearer {create_access_token('u_host')}"}
    g1_h = {"Authorization": f"Bearer {create_access_token('u_guest1')}"}
    g2_h = {"Authorization": f"Bearer {create_access_token('u_guest2')}"}

    start = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        # Host creates room requiring approval with guest preview enabled
        ev_res = await client.post(
            "/api/v1/events",
            headers=host_h,
            json={
                "name": "Hoi An Weekend",
                "destination": "Hoi An",
                "start_date": start,
                "end_date": end,
                "invite_policy": "APPROVAL_REQUIRED",
                "allow_guest_preview": True,
            },
        )
        assert ev_res.status_code == 201
        ev = ev_res.json()
        event_id = ev["id"]
        invite_code = ev["invite_code"]
        assert invite_code and len(invite_code) == 8
        assert ev["invite_policy"] == "APPROVAL_REQUIRED"
        assert ev["allow_guest_preview"] is True

        # Guest 1 tries mode="instant" with invite_code -> must NOT bypass APPROVAL_REQUIRED
        j1 = await client.post(
            "/api/v1/events/join-by-code",
            headers=g1_h,
            json={"code": invite_code.lower(), "mode": "instant", "message": "Cho minh vao!"},
        )
        assert j1.status_code == 200
        assert j1.json()["status"] == "pending_approval"
        req1_id = j1.json()["request_id"]

        # Duplicate pending request returns same request_id
        j1_dup = await client.post(
            "/api/v1/events/join-by-code",
            headers=g1_h,
            json={"code": invite_code, "mode": "approval"},
        )
        assert j1_dup.status_code == 200
        assert j1_dup.json()["request_id"] == req1_id

        # Non-host cannot view join requests
        assert (await client.get(f"/api/v1/events/{event_id}/join-requests", headers=g1_h)).status_code == 403

        # Guest 2 enters guest preview while enabled
        gp = await client.post(
            "/api/v1/events/join-by-code",
            headers=g2_h,
            json={"code": invite_code, "mode": "guest_preview"},
        )
        assert gp.status_code == 200
        assert gp.json()["status"] == "guest_preview"
        prev = await client.get(f"/api/v1/events/{event_id}/preview", headers=g2_h)
        assert prev.status_code == 200
        assert prev.json()["is_guest_preview"] is True
        assert prev.json()["is_member"] is False

        # Host approves Guest 1; re-approving returns 400
        app_res = await client.post(f"/api/v1/events/{event_id}/join-requests/{req1_id}/approve", headers=host_h)
        assert app_res.status_code == 200
        assert app_res.json()["status"] == "approved"
        assert (await client.post(f"/api/v1/events/{event_id}/join-requests/{req1_id}/approve", headers=host_h)).status_code == 400

        # Guest 2 requests and Host rejects
        j2 = await client.post("/api/v1/events/join-by-code", headers=g2_h, json={"code": event_id, "mode": "approval"})
        req2_id = j2.json()["request_id"]
        rej_res = await client.post(f"/api/v1/events/{event_id}/join-requests/{req2_id}/reject", headers=host_h)
        assert rej_res.status_code == 200
        assert rej_res.json()["status"] == "rejected"
        assert (await client.post(f"/api/v1/events/{event_id}/join-requests/{req2_id}/reject", headers=host_h)).status_code == 400

        # Host disables allow_guest_preview -> outsiders blocked 403
        upd = await client.patch(f"/api/v1/events/{event_id}", headers=host_h, json={"allow_guest_preview": False})
        assert upd.status_code == 200
        assert (await client.get(f"/api/v1/events/{event_id}/preview", headers=g2_h)).status_code == 403
        assert (await client.post("/api/v1/events/join-by-code", headers=g2_h, json={"code": invite_code, "mode": "guest_preview"})).status_code == 403


@pytest.mark.asyncio
async def test_join_by_code_supports_full_urls_tm_fallback_and_invite_token(events_env):
    from app.api.v1 import invitations as invitations_api

    test_app, _ = events_env
    test_app.include_router(invitations_api.router, prefix="/api/v1")

    host_h = {"Authorization": f"Bearer {create_access_token('u_host')}"}
    g1_h = {"Authorization": f"Bearer {create_access_token('u_guest1')}"}
    g2_h = {"Authorization": f"Bearer {create_access_token('u_guest2')}"}

    start = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        # Instant room so valid joins immediately succeed
        ev_res = await client.post(
            "/api/v1/events",
            headers=host_h,
            json={
                "name": "Da Nang Open Room",
                "destination": "Da Nang",
                "start_date": start,
                "end_date": end,
                "invite_policy": "INSTANT",
                "allow_guest_preview": True,
            },
        )
        assert ev_res.status_code == 201
        ev = ev_res.json()
        event_id = ev["id"]
        invite_code = ev["invite_code"]

        # 1. Guest 1 pastes full /join/<code>?mode=open URL -> extracts code and joins
        url_join = await client.post(
            "/api/v1/events/join-by-code",
            headers=g1_h,
            json={"code": f"  http://localhost:5173/join/{invite_code.lower()}?mode=open  "},
        )
        assert url_join.status_code == 200
        assert url_join.json()["status"] == "joined"
        assert url_join.json()["event_id"] == event_id

        # 2. Guest 2 pastes legacy TM-<6-char-uuid> fallback code -> resolves event and joins
        tm_fallback = f"TM-{event_id.replace('-', '')[:6].upper()}"
        tm_join = await client.post(
            "/api/v1/events/join-by-code",
            headers=g2_h,
            json={"code": tm_fallback},
        )
        assert tm_join.status_code == 200
        assert tm_join.json()["status"] == "joined"
        assert tm_join.json()["event_id"] == event_id

        # 3. Private room with open invitation link /invite/<token> pasted into join-by-code
        ev2_res = await client.post(
            "/api/v1/events",
            headers=host_h,
            json={
                "name": "Sa Pa Invite Token Room",
                "destination": "Sa Pa",
                "start_date": start,
                "end_date": end,
                "invite_policy": "APPROVAL_REQUIRED",
            },
        )
        assert ev2_res.status_code == 201
        ev2_id = ev2_res.json()["id"]

        inv_res = await client.post(
            f"/api/v1/events/{ev2_id}/invitations",
            headers=host_h,
            json={"role": "MEMBER"},
        )
        assert inv_res.status_code == 201
        token = inv_res.json()["token"]

        token_join = await client.post(
            "/api/v1/events/join-by-code",
            headers=g1_h,
            json={"code": f"http://localhost:5173/invite/{token}"},
        )
        assert token_join.status_code == 200
        assert token_join.json()["status"] == "joined"
        assert token_join.json()["event_id"] == ev2_id
        assert token_join.json()["role"] == "MEMBER"

        # 4. Unknown code still returns 404
        not_found = await client.post(
            "/api/v1/events/join-by-code",
            headers=g2_h,
            json={"code": "https://tripmate.app/join/NOPE9999?mode=open"},
        )
        assert not_found.status_code == 404

