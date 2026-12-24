"""Integration tests for TASK-416: Trip Memories, memory_comments, and multi-filter search."""

from datetime import datetime, timedelta, timezone
import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import models as _models  # noqa: F401
from app.api.v1 import memories as memories_api
from app.core.database import get_db
from app.core.security import create_access_token
from app.models.base import Base
from app.models.enums import EventRole, SystemRole
from app.models.event import Event, EventMember
from app.models.memory import MemoryComment
from app.models.user import User


def _build_test_app() -> FastAPI:
    test_app = FastAPI()
    test_app.include_router(memories_api.router, prefix="/api/v1")
    return test_app


@pytest_asyncio.fixture
async def memories_env():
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

    now = datetime.now(timezone.utc)
    async with session_factory() as session:
        session.add_all(
            [
                User(id="u_host", email="host@tripmate.ai", full_name="Host User", password_hash="hashed", role=SystemRole.USER),
                User(id="u_mem", email="mem@tripmate.ai", full_name="Member User", password_hash="hashed", role=SystemRole.USER),
                User(id="u_out", email="out@tripmate.ai", full_name="Outsider User", password_hash="hashed", role=SystemRole.USER),
                Event(
                    id="evt_hoian",
                    name="Hoi An Trip",
                    destination="Hoi An",
                    start_date=now,
                    end_date=now + timedelta(days=2),
                    allow_guest_preview=True,
                    created_by="u_host",
                ),
                Event(
                    id="evt_private",
                    name="Da Lat Private",
                    destination="Da Lat",
                    start_date=now,
                    end_date=now + timedelta(days=2),
                    allow_guest_preview=False,
                    created_by="u_host",
                ),
                EventMember(event_id="evt_hoian", user_id="u_host", role=EventRole.HOST),
                EventMember(event_id="evt_hoian", user_id="u_mem", role=EventRole.MEMBER),
                EventMember(event_id="evt_private", user_id="u_host", role=EventRole.HOST),
            ]
        )
        await session.commit()

    yield test_app, session_factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_memories_crud_rating_comments_and_search(memories_env):
    test_app, session_factory = memories_env
    host_h = {"Authorization": f"Bearer {create_access_token('u_host')}"}
    mem_h = {"Authorization": f"Bearer {create_access_token('u_mem')}"}
    out_h = {"Authorization": f"Bearer {create_access_token('u_out')}"}

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        # Outsider cannot post
        assert (
            await client.post(
                "/api/v1/events/evt_hoian/memories",
                headers=out_h,
                json={"title": "Spam", "content": "Nope"},
            )
        ).status_code == 403

        # Invalid rating -> 422
        assert (
            await client.post(
                "/api/v1/events/evt_hoian/memories",
                headers=mem_h,
                json={"title": "Bad", "content": "Too high", "rating": 6},
            )
        ).status_code == 422

        # Create memories
        m1_res = await client.post(
            "/api/v1/events/evt_hoian/memories",
            headers=mem_h,
            json={
                "title": "Com Ga Ba Buoi",
                "content": "Mon com ga rat ngon tai pho co",
                "stop_name": "Ba Buoi",
                "location_tag": "Hoi An",
                "rating": 5,
            },
        )
        assert m1_res.status_code == 201
        m1_id = m1_res.json()["id"]

        m2_res = await client.post(
            "/api/v1/events/evt_private/memories",
            headers=host_h,
            json={
                "title": "Ho Xuan Huong",
                "content": "Sang som suong mu",
                "location_tag": "Da Lat",
                "rating": 4,
            },
        )
        assert m2_res.status_code == 201
        m2_id = m2_res.json()["id"]

        # Toggle like on/off
        liked = (await client.post(f"/api/v1/memories/{m1_id}/like", headers=host_h)).json()
        assert "u_host" in liked["likes"]
        unliked = (await client.post(f"/api/v1/memories/{m1_id}/like", headers=host_h)).json()
        assert "u_host" not in unliked["likes"]

        # Add comment and reply (persisted in memory_comments table)
        c1_res = await client.post(
            f"/api/v1/memories/{m1_id}/comments",
            headers=host_h,
            json={"content": "Ngon tuyet!"},
        )
        assert c1_res.status_code == 200
        c1_id = c1_res.json()["comments"][0]["id"]

        c2_res = await client.post(
            f"/api/v1/memories/{m1_id}/comments",
            headers=mem_h,
            json={"content": "Dong y luon", "parent_comment_id": c1_id},
        )
        assert c2_res.status_code == 200
        assert len(c2_res.json()["comments"]) == 2
        assert c2_res.json()["comments"][1]["parent_comment_id"] == c1_id

        async with session_factory() as session:
            db_comments = (
                await session.execute(
                    select(MemoryComment).where(MemoryComment.memory_id == m1_id)
                )
            ).scalars().all()
            assert len(db_comments) == 2

        # Search & filter by q, trip_id, location
        by_q = (await client.get("/api/v1/memories?q=com+ga", headers=host_h)).json()
        assert len(by_q) == 1 and by_q[0]["id"] == m1_id

        by_trip = (await client.get("/api/v1/memories?trip_id=evt_private", headers=host_h)).json()
        assert len(by_trip) == 1 and by_trip[0]["id"] == m2_id

        by_loc = (await client.get("/api/v1/memories?location=Hoi+An&min_rating=5", headers=host_h)).json()
        assert len(by_loc) == 1 and by_loc[0]["id"] == m1_id

        # Outsider cannot view any trip memories (guest preview disabled)
        out_preview = (await client.get("/api/v1/memories?trip_id=evt_hoian", headers=out_h)).json()
        assert len(out_preview) == 0
        out_private = (await client.get("/api/v1/memories?trip_id=evt_private", headers=out_h)).json()
        assert out_private == []

        # Edit memory (author OK, outsider 403)
        assert (await client.patch(f"/api/v1/memories/{m1_id}", headers=out_h, json={"title": "Hack"})).status_code == 403
        upd = await client.patch(f"/api/v1/memories/{m1_id}", headers=mem_h, json={"title": "Com Ga Ba Buoi Hoi An"})
        assert upd.status_code == 200 and upd.json()["title"] == "Com Ga Ba Buoi Hoi An"

        # Delete comment & delete memory (cascades comments)
        assert (await client.delete(f"/api/v1/memories/{m1_id}/comments/{c1_id}", headers=host_h)).status_code == 204
        assert (await client.delete(f"/api/v1/memories/{m1_id}", headers=mem_h)).status_code == 204
        async with session_factory() as session:
            remaining = (
                await session.execute(
                    select(MemoryComment).where(MemoryComment.memory_id == m1_id)
                )
            ).scalars().all()
            assert remaining == []
