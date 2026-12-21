"""Contract tests verifying PR #28-PR #35 API routes are registered and no longer return 501."""
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.v1.dependencies import require_member
from app.core.database import get_db
from app.main import app
from app.models.enums import EventRole
from app.models.event import EventMember


@pytest.mark.asyncio
async def test_new_chat_plan_and_vote_501_skeletons():
    """All previously delegated plan endpoints are implemented and enforce validation/auth."""
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_db = MagicMock()
    mock_db.execute = AsyncMock(return_value=mock_result)

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"X-User-Id": "non-member-user"}

            # All previously 501 endpoints now enforce membership (403) instead of returning 501
            r_gen = await client.post(
                "/api/v1/events/ev-1/plans/generate",
                headers=headers,
                json={"destination": "Da Nang", "start_date": "2026-12-20", "end_date": "2026-12-22"},
            )
            assert r_gen.status_code == 403

            # Authorized member still gets 422 on invalid date range
            app.dependency_overrides[require_member] = lambda: EventMember(
                id="m-1", event_id="ev-1", user_id="u-1", role=EventRole.MEMBER
            )
            r_gen_bad = await client.post(
                "/api/v1/events/ev-1/plans/generate",
                headers=headers,
                json={"destination": "Da Nang", "start_date": "2026-12-22", "end_date": "2026-12-20"},
            )
            assert r_gen_bad.status_code == 422
            app.dependency_overrides.pop(require_member, None)

            r_create = await client.post(
                "/api/v1/events/ev-1/plans",
                headers=headers,
                json={"title": "Draft v1"},
            )
            assert r_create.status_code == 403

            r_clone = await client.post(
                "/api/v1/events/ev-1/plans/p-1/clone-version",
                headers=headers,
                json={"target_status": "FINALIZED", "change_summary": "Lock v2"},
            )
            assert r_clone.status_code == 403

            r_status = await client.patch(
                "/api/v1/events/ev-1/plans/p-1/status",
                headers=headers,
                json={"status": "VOTING"},
            )
            assert r_status.status_code == 403

            r_more = await client.post(
                "/api/v1/events/ev-1/plans/p-1/stops/s-1/backup-options/fetch-more",
                headers=headers,
                json={"clarification_notes": "Prefer quiet BBQ"},
            )
            assert r_more.status_code == 403

            r_dishes = await client.get(
                "/api/v1/events/ev-1/plans/p-1/stops/s-1/dishes",
                headers=headers,
            )
            assert r_dishes.status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_openapi_registers_all_pr35_routes():
    """Verify Swagger OpenAPI schema exposes all new chat, plan versioning, and candidate vote paths."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/openapi.json")
        assert resp.status_code == 200
        paths = resp.json()["paths"]

        expected_paths = [
            "/api/v1/events/{event_id}/chat",
            "/api/v1/events/{event_id}/plans/generate",
            "/api/v1/events/{event_id}/plans/{plan_id}/clone-version",
            "/api/v1/events/{event_id}/plans/{plan_id}/macro-lock",
            "/api/v1/events/{event_id}/plans/{plan_id}/final-lock",
            "/api/v1/events/{event_id}/plans/{plan_id}/stops/{stop_id}/backup-options/fetch-more",
            "/api/v1/events/{event_id}/plans/{plan_id}/stops/{stop_id}/dishes",
            "/api/v1/events/{event_id}/plans/{plan_id}/stops/{stop_id}/vote",
            "/api/v1/events/{event_id}/plans/{plan_id}/votes",
        ]
        for p in expected_paths:
            assert p in paths, f"Missing OpenAPI path: {p}"
