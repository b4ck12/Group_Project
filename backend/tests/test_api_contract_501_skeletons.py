"""Contract tests verifying PR #28-PR #35 API router skeletons return 501 Not Implemented."""
import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_new_chat_plan_and_vote_501_skeletons():
    """All remaining delegated plan versioning, dish, and fetch-more endpoints must return 501."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # GET/POST /events/{event_id}/chat implemented in TASK-404; tested in test_input_filter_and_chat_api.py

        # Plan generate & Input Filter validation
        r_gen_bad = await client.post(
            "/api/v1/events/ev-1/plans/generate",
            json={"destination": "Da Nang", "start_date": "2026-12-22", "end_date": "2026-12-20"},
        )
        assert r_gen_bad.status_code == 422

        r_gen = await client.post(
            "/api/v1/events/ev-1/plans/generate",
            json={"destination": "Da Nang", "start_date": "2026-12-20", "end_date": "2026-12-22"},
        )
        assert r_gen.status_code == 501

        # Clone version (macro-lock implemented in TASK-302; final-lock implemented in TASK-306)
        r_clone = await client.post(
            "/api/v1/events/ev-1/plans/p-1/clone-version",
            json={"target_status": "FINALIZED", "change_summary": "Lock v2"},
        )
        assert r_clone.status_code == 501

        # Fetch-more backups & Dish recommendations
        r_more = await client.post(
            "/api/v1/events/ev-1/plans/p-1/stops/s-1/backup-options/fetch-more",
            json={"clarification_notes": "Prefer quiet BBQ"},
        )
        assert r_more.status_code == 501

        r_dishes = await client.get("/api/v1/events/ev-1/plans/p-1/stops/s-1/dishes")
        assert r_dishes.status_code == 501

        # PR #35 Candidate Voting & Plan Votes list implemented in TASK-304; tested in test_vote_api.py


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
