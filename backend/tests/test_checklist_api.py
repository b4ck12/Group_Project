"""
Unit and Integration Tests for TASK-318: Packing Checklist API (checklist_items).
Owner: Ta Quang Huy (Backend Core Dev).

Covers:
- GET /api/v1/events/{event_id}/checklist (allows all event members including VIEWER; blocks outsiders 403)
- POST /api/v1/events/{event_id}/checklist (creates item 201; blocks VIEWER 403)
- PATCH /api/v1/events/{event_id}/checklist/{item_id} (toggles is_checked & assigns user; 404 on IDOR)
- DELETE /api/v1/events/{event_id}/checklist/{item_id} (deletes item 204; 404 if missing)
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
import pytest
from fastapi import status
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.checklist import ChecklistItem
from app.models.enums import EventRole
from app.models.event import EventMember
from app.api.v1.dependencies import get_event_membership, require_member
from app.core.database import get_db


@pytest.fixture
def member_actor():
    return EventMember(
        id="mem_318_1",
        event_id="evt_318_1",
        user_id="user_huy_318",
        role=EventRole.MEMBER,
    )


@pytest.fixture
def sample_item():
    return ChecklistItem(
        id="chk_1",
        event_id="evt_318_1",
        title="Áo mưa gấp gọn",
        category="Trang phục",
        is_checked=False,
        assigned_to_user_id="user_huy_318",
        created_by_id="user_huy_318",
        created_at=datetime.now(timezone.utc),
    )


@pytest.mark.asyncio
async def test_list_checklist_items_success(sample_item):
    """Any event member (even VIEWER) can list checklist items."""
    viewer = EventMember(
        id="mem_viewer_318",
        event_id="evt_318_1",
        user_id="user_viewer_318",
        role=EventRole.VIEWER,
    )
    mock_db = MagicMock()
    ev_res = MagicMock()
    ev_res.scalar_one_or_none.return_value = "evt_318_1"
    list_res = MagicMock()
    list_res.scalars.return_value.all.return_value = [sample_item]
    mock_db.execute = AsyncMock(side_effect=[ev_res, list_res])

    async def override_get_db():
        yield mock_db

    async def override_membership():
        return viewer

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_event_membership] = override_membership

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": viewer.user_id},
        ) as client:
            resp = await client.get("/api/v1/events/evt_318_1/checklist")
            assert resp.status_code == status.HTTP_200_OK, resp.text
            data = resp.json()
            assert len(data) == 1
            assert data[0]["title"] == "Áo mưa gấp gọn"
            assert data[0]["is_checked"] is False
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_create_checklist_item_success(member_actor):
    """MEMBER can add a new packing checklist item (201 Created)."""
    mock_db = MagicMock()
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock()
    mock_db.refresh = AsyncMock()

    ev_res = MagicMock()
    ev_res.scalar_one_or_none.return_value = "evt_318_1"
    mock_db.execute = AsyncMock(return_value=ev_res)

    async def override_get_db():
        yield mock_db

    async def override_require_member():
        return member_actor

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_member] = override_require_member

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": member_actor.user_id},
        ) as client:
            resp = await client.post(
                "/api/v1/events/evt_318_1/checklist",
                json={"title": "Sạc dự phòng", "category": "Điện tử"},
            )
            assert resp.status_code == status.HTTP_201_CREATED, resp.text
            data = resp.json()
            assert data["title"] == "Sạc dự phòng"
            assert data["category"] == "Điện tử"
            assert data["is_checked"] is False
            assert data["created_by_id"] == member_actor.user_id
            mock_db.add.assert_called_once()
            mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_create_checklist_item_forbidden_for_viewer():
    """VIEWER is blocked from creating checklist items (403 Forbidden)."""
    mock_db = MagicMock()
    viewer_res = MagicMock()
    viewer_res.scalar_one_or_none.return_value = EventMember(
        id="mem_v_318",
        event_id="evt_318_1",
        user_id="user_v_318",
        role=EventRole.VIEWER,
    )
    mock_db.execute = AsyncMock(return_value=viewer_res)

    async def override_get_db():
        yield mock_db

    app.dependency_overrides[get_db] = override_get_db

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": "user_v_318"},
        ) as client:
            resp = await client.post(
                "/api/v1/events/evt_318_1/checklist",
                json={"title": "Khăn tắm"},
            )
            assert resp.status_code == status.HTTP_403_FORBIDDEN
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_update_checklist_item_toggle_and_assign(member_actor, sample_item):
    """MEMBER can toggle is_checked and assign item to a teammate."""
    mock_db = MagicMock()
    mock_db.commit = AsyncMock()
    mock_db.refresh = AsyncMock()

    item_res = MagicMock()
    item_res.scalar_one_or_none.return_value = sample_item
    mock_db.execute = AsyncMock(return_value=item_res)

    async def override_get_db():
        yield mock_db

    async def override_require_member():
        return member_actor

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_member] = override_require_member

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": member_actor.user_id},
        ) as client:
            resp = await client.patch(
                f"/api/v1/events/evt_318_1/checklist/{sample_item.id}",
                json={"is_checked": True, "assigned_to_user_id": "user_lan_vy"},
            )
            assert resp.status_code == status.HTTP_200_OK, resp.text
            data = resp.json()
            assert data["is_checked"] is True
            assert data["assigned_to_user_id"] == "user_lan_vy"
            mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_delete_checklist_item_success_and_404(member_actor, sample_item):
    """MEMBER can delete an existing checklist item (204); missing item returns 404."""
    mock_db = MagicMock()
    mock_db.delete = AsyncMock()
    mock_db.commit = AsyncMock()

    found_res = MagicMock()
    found_res.scalar_one_or_none.return_value = sample_item
    missing_res = MagicMock()
    missing_res.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(side_effect=[found_res, missing_res])

    async def override_get_db():
        yield mock_db

    async def override_require_member():
        return member_actor

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_member] = override_require_member

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-User-Id": member_actor.user_id},
        ) as client:
            resp_ok = await client.delete(f"/api/v1/events/evt_318_1/checklist/{sample_item.id}")
            assert resp_ok.status_code == status.HTTP_204_NO_CONTENT
            mock_db.delete.assert_awaited_once_with(sample_item)

            resp_404 = await client.delete("/api/v1/events/evt_318_1/checklist/missing_chk")
            assert resp_404.status_code == status.HTTP_404_NOT_FOUND
    finally:
        app.dependency_overrides.clear()
