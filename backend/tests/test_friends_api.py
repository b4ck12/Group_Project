"""Integration tests for TASK-216 (Part A): Friends Network API."""

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import models as _models  # noqa: F401
from app.api.v1 import friends as friends_api
from app.core.database import get_db
from app.core.security import create_access_token
from app.models.base import Base
from app.models.enums import SystemRole
from app.models.user import User


def _build_test_app() -> FastAPI:
    test_app = FastAPI()
    test_app.include_router(friends_api.router, prefix="/api/v1")
    return test_app


@pytest_asyncio.fixture
async def friends_env():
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
        u1 = User(id="u_alice", email="alice@tripmate.ai", full_name="Alice Nguyen", password_hash="hashed", role=SystemRole.USER)
        u2 = User(id="u_bob", email="bob@tripmate.ai", full_name="Bob Tran", password_hash="hashed", role=SystemRole.USER)
        u3 = User(id="u_carol", email="carol@tripmate.ai", full_name="Carol Le", password_hash="hashed", role=SystemRole.USER)
        session.add_all([u1, u2, u3])
        await session.commit()

    yield test_app, session_factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_friend_request_lifecycle_permissions_and_filtering(friends_env):
    test_app, _ = friends_env
    alice_h = {"Authorization": f"Bearer {create_access_token('u_alice')}"}
    bob_h = {"Authorization": f"Bearer {create_access_token('u_bob')}"}
    carol_h = {"Authorization": f"Bearer {create_access_token('u_carol')}"}

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        # Cannot add self
        self_res = await client.post("/api/v1/friends/requests", headers=alice_h, json={"target": "alice@tripmate.ai"})
        assert self_res.status_code == 400

        # Alice sends request to Bob
        req_res = await client.post("/api/v1/friends/requests", headers=alice_h, json={"target": "bob@tripmate.ai"})
        assert req_res.status_code == 201
        fid = req_res.json()["id"]
        assert req_res.json()["status"] == "pending_out"

        # Duplicate request blocked
        dup_res = await client.post("/api/v1/friends/requests", headers=alice_h, json={"target": "bob@tripmate.ai"})
        assert dup_res.status_code == 409

        # Requester cannot self-accept
        self_acc = await client.post(f"/api/v1/friends/requests/{fid}/accept", headers=alice_h)
        assert self_acc.status_code == 403

        # Bob sees pending_in
        bob_list = (await client.get("/api/v1/friends?status=pending_in", headers=bob_h)).json()
        assert len(bob_list) == 1
        assert bob_list[0]["id"] == fid

        # Bob accepts
        acc_res = await client.post(f"/api/v1/friends/requests/{fid}/accept", headers=bob_h)
        assert acc_res.status_code == 200
        assert acc_res.json()["status"] == "accepted"

        # Search filter works
        found = (await client.get("/api/v1/friends?status=accepted&q=bob", headers=alice_h)).json()
        assert len(found) == 1 and found[0]["email"] == "bob@tripmate.ai"
        empty = (await client.get("/api/v1/friends?status=accepted&q=carol", headers=alice_h)).json()
        assert empty == []

        # Third-party cannot delete friendship
        unauth_del = await client.delete(f"/api/v1/friends/{fid}", headers=carol_h)
        assert unauth_del.status_code == 403

        # Alice removes Bob
        del_res = await client.delete(f"/api/v1/friends/{fid}", headers=alice_h)
        assert del_res.status_code == 204
        assert (await client.get("/api/v1/friends", headers=alice_h)).json() == []


@pytest.mark.asyncio
async def test_friend_request_reject_and_resend(friends_env):
    test_app, _ = friends_env
    alice_h = {"Authorization": f"Bearer {create_access_token('u_alice')}"}
    carol_h = {"Authorization": f"Bearer {create_access_token('u_carol')}"}

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        req = (await client.post("/api/v1/friends/requests", headers=alice_h, json={"target": "carol@tripmate.ai"})).json()
        fid = req["id"]

        # Alice cannot reject her own outgoing request
        assert (await client.post(f"/api/v1/friends/requests/{fid}/reject", headers=alice_h)).status_code == 403

        # Carol rejects
        rej = await client.post(f"/api/v1/friends/requests/{fid}/reject", headers=carol_h)
        assert rej.status_code == 200
        assert rej.json()["status"] == "rejected"

        # Rejected hidden from default list
        assert (await client.get("/api/v1/friends", headers=carol_h)).json() == []

        # Alice can resend after rejection
        resend = await client.post("/api/v1/friends/requests", headers=alice_h, json={"target": "carol@tripmate.ai"})
        assert resend.status_code == 201
        assert resend.json()["status"] == "pending_out"
