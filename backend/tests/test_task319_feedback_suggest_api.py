"""
Unit and Integration Tests for TASK-319:
Macro Plan Two-Way Feedback & Chat Prep Form Endpoints.
Owner: Ta Quang Huy (Backend Core Dev).

Covers:
- ChatMessageType.PREP_FORM validation in ChatMessageCreate
- Positive-only vote rule (MacroOptionSuggestRequest rejects VoteValue.DOWN with 422)
- POST /api/v1/events/{event_id}/plans/{plan_id}/macro-options/suggest
- POST /api/v1/events/{event_id}/plans/{plan_id}/day-themes/suggest
- POST /api/v1/events/{event_id}/plans/{plan_id}/stops/{stop_id}/candidates/suggest
- Role guard (VIEWER blocked 403) and Not Found (404)
"""

from unittest.mock import AsyncMock, MagicMock
import pytest
from fastapi import status
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.enums import ChatMessageType, EventRole, PlanStatus, StopCategory
from app.models.event import EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.schemas.chat import ChatMessageCreate
from app.api.v1.dependencies import require_member
from app.core.database import get_db


@pytest.fixture
def member_actor():
    return EventMember(
        id="mem_319_1",
        event_id="evt_319_1",
        user_id="user_huy_319",
        role=EventRole.MEMBER,
    )


@pytest.fixture
def sample_plan():
    return Plan(
        id="pln_319_1",
        event_id="evt_319_1",
        version_number=1,
        title="Hội An 3N2Đ",
        status=PlanStatus.INITIAL,
        macro_roadmap=[{"day": 1, "theme": "Biển Mỹ Khê"}],
    )


@pytest.fixture
def sample_stop():
    return PlanStop(
        id="stop_319_1",
        plan_id="pln_319_1",
        day_number=1,
        order_index=1,
        place_name="Bữa trưa Ngày 1",
        candidate_options=[{"candidate_id": "cand_existing", "place_name": "Quán Cũ"}],
    )


def test_chat_message_prep_form_schema():
    """ChatMessageCreate supports message_type=PREP_FORM with structured prep metadata."""
    msg = ChatMessageCreate(
        content="Gửi thông tin chuẩn bị chuyến đi",
        message_type=ChatMessageType.PREP_FORM,
        metadata={
            "destination": "Hội An",
            "duration": "3 ngày 2 đêm",
            "budget": "5.000.000đ",
            "theme": "Ẩm thực & Phố cổ",
        },
    )
    assert msg.message_type == ChatMessageType.PREP_FORM
    assert msg.metadata_["destination"] == "Hội An"


@pytest.mark.asyncio
async def test_suggest_macro_option_success_and_rejects_dislike(member_actor, sample_plan):
    """
    POST /macro-options/suggest succeeds with positive vote (UP) and rejects DOWN (422).
    """
    mock_db = MagicMock()
    mock_db.commit = AsyncMock()
    ev_res = MagicMock()
    ev_res.scalar_one_or_none.return_value = "evt_319_1"
    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = sample_plan
    mock_db.execute = AsyncMock(side_effect=[ev_res, plan_res])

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
            # Dislike (DOWN) must be rejected at schema validation level
            resp_bad = await client.post(
                f"/api/v1/events/evt_319_1/plans/{sample_plan.id}/macro-options/suggest",
                json={"feedback": "Không thích", "vote": "DOWN"},
            )
            assert resp_bad.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

            # Positive vote (UP) succeeds
            resp_ok = await client.post(
                f"/api/v1/events/evt_319_1/plans/{sample_plan.id}/macro-options/suggest",
                json={
                    "feedback": "Thêm phương án nghỉ dưỡng nhẹ nhàng",
                    "preferred_theme": "Nghỉ dưỡng",
                    "vote": "UP",
                },
            )
            assert resp_ok.status_code == status.HTTP_200_OK, resp_ok.text
            data = resp_ok.json()
            assert data["target_type"] == "MACRO_OPTION"
            assert data["status"] == "QUEUED_FOR_TRIPMATE"
            assert sample_plan.change_summary == "Thêm phương án nghỉ dưỡng nhẹ nhàng"
            mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_suggest_day_theme_updates_existing_and_adds_new(member_actor, sample_plan):
    """
    POST /day-themes/suggest updates existing day theme and appends new day when absent.
    """
    mock_db = MagicMock()
    mock_db.commit = AsyncMock()
    ev_res_1 = MagicMock()
    ev_res_1.scalar_one_or_none.return_value = "evt_319_1"
    plan_res_1 = MagicMock()
    plan_res_1.scalar_one_or_none.return_value = sample_plan
    rls_res_1 = MagicMock()
    rls_res_1.scalar_one_or_none.return_value = None
    ev_res_2 = MagicMock()
    ev_res_2.scalar_one_or_none.return_value = "evt_319_1"
    plan_res_2 = MagicMock()
    plan_res_2.scalar_one_or_none.return_value = sample_plan
    rls_res_2 = MagicMock()
    rls_res_2.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(
        side_effect=[ev_res_1, plan_res_1, rls_res_1, ev_res_2, plan_res_2, rls_res_2]
    )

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
            r1 = await client.post(
                f"/api/v1/events/evt_319_1/plans/{sample_plan.id}/day-themes/suggest",
                json={"day_number": 1, "suggested_theme": "Sơn Trà & Biển"},
            )
            assert r1.status_code == status.HTTP_200_OK, r1.text
            # Issue 45: Original theme is preserved as opt1 and suggested theme is appended as opt2
            assert sample_plan.macro_roadmap[0]["theme"] == "Biển Mỹ Khê"
            day1_opts = sample_plan.macro_roadmap[0]["theme_options"]
            assert len(day1_opts) == 2
            assert day1_opts[0]["theme_title"] == "Biển Mỹ Khê"
            assert day1_opts[1]["theme_title"] == "Sơn Trà & Biển"

            r2 = await client.post(
                f"/api/v1/events/evt_319_1/plans/{sample_plan.id}/day-themes/suggest",
                json={"day_number": 2, "suggested_theme": "Phố cổ Hội An", "note": "Đi buổi chiều"},
            )
            assert r2.status_code == status.HTTP_200_OK, r2.text
            assert len(sample_plan.macro_roadmap) == 2
            assert sample_plan.macro_roadmap[1]["day"] == 2
            assert sample_plan.macro_roadmap[1]["theme"] == "Phố cổ Hội An"
            assert sample_plan.macro_roadmap[1]["theme_options"][0]["theme_title"] == "Phố cổ Hội An"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_suggest_stop_candidate_appends_option(member_actor, sample_plan, sample_stop):
    """
    POST /stops/{stop_id}/candidates/suggest appends a new candidate option and returns its ID.
    """
    mock_db = MagicMock()
    mock_db.commit = AsyncMock()
    ev_res = MagicMock()
    ev_res.scalar_one_or_none.return_value = "evt_319_1"
    plan_res = MagicMock()
    plan_res.scalar_one_or_none.return_value = sample_plan
    stop_res = MagicMock()
    stop_res.scalar_one_or_none.return_value = sample_stop
    mock_db.execute = AsyncMock(side_effect=[ev_res, plan_res, stop_res])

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
                f"/api/v1/events/evt_319_1/plans/{sample_plan.id}/stops/{sample_stop.id}/candidates/suggest",
                json={
                    "place_name": "Cơm Gà Bà Buội",
                    "category": StopCategory.RESTAURANT.value,
                    "address": "22 Phan Chu Trinh, Hội An",
                    "reason": "Quán nổi tiếng, giá hợp lý",
                },
            )
            assert resp.status_code == status.HTTP_200_OK, resp.text
            data = resp.json()
            assert data["target_type"] == "STOP_CANDIDATE"
            assert data["status"] == "ADDED"
            assert data["added_candidate_id"].startswith("cand_")
            assert len(sample_stop.candidate_options) == 2
            assert sample_stop.candidate_options[1]["place_name"] == "Cơm Gà Bà Buội"
            mock_db.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_suggest_forbidden_for_viewer():
    """VIEWER is blocked from calling /suggest endpoints (403 Forbidden)."""
    mock_db = MagicMock()
    viewer_res = MagicMock()
    viewer_res.scalar_one_or_none.return_value = EventMember(
        id="mem_v_319",
        event_id="evt_319_1",
        user_id="user_v_319",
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
            headers={"X-User-Id": "user_v_319"},
        ) as client:
            resp = await client.post(
                "/api/v1/events/evt_319_1/plans/pln_319_1/macro-options/suggest",
                json={"feedback": "Thử đổi hướng"},
            )
            assert resp.status_code == status.HTTP_403_FORBIDDEN
    finally:
        app.dependency_overrides.clear()
