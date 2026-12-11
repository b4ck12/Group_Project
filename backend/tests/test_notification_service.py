"""Unit and API integration tests for TASK-311 (Email Notification Service - SMTP)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import ASGITransport, AsyncClient
import pytest

from app.api.v1.dependencies import require_host
from app.core.database import get_db
from app.main import app
from app.models.enums import EventRole, EventScope, InvitationStatus, PlanStatus, StopStatus
from app.models.event import Event, EventMember
from app.models.invitation import Invitation
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.models.user import User
from app.schemas.consensus import StopVoteResponse
from app.schemas.plan import PlanResponse
from app.services.invitation_service import InvitationService
from app.services.notification_service import NotificationDispatchResult, NotificationService
from app.services.plan_service import PlanService
from app.services.vote_service import VoteService


def _make_scalar_result(value):
    result = MagicMock()
    result.scalar_one_or_none.return_value = value
    result.scalar_one.return_value = value
    return result


def _make_first_result(row):
    result = MagicMock()
    result.first.return_value = row
    return result


def _make_scalars_all_result(values):
    result = MagicMock()
    scalars_mock = MagicMock()
    scalars_mock.all.return_value = values
    result.scalars.return_value = scalars_mock
    return result


def _make_mock_db(execute_side_effects=None):
    db = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    if execute_side_effects is not None:
        db.execute = AsyncMock(side_effect=execute_side_effects)
    else:
        db.execute = AsyncMock()
    return db


def _sample_event(event_id="evt_311"):
    now = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
    return Event(
        id=event_id,
        name="Chuyến đi Đà Lạt",
        scope=EventScope.VACATION,
        start_date=now,
        end_date=now + timedelta(days=3),
        total_budget=Decimal("6000000"),
        macro_locked=False,
        final_locked=False,
        created_by="usr_host",
        created_at=now,
    )


def _sample_plan(plan_id="pln_311", event_id="evt_311", version_number=1):
    now = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
    return Plan(
        id=plan_id,
        event_id=event_id,
        version_number=version_number,
        title="Lịch trình Đà Lạt 3N2Đ",
        status=PlanStatus.INITIAL,
        total_budget=Decimal("5500000"),
        macro_roadmap=[{"day": 1, "theme": "Khám phá trung tâm"}],
        created_at=now,
    )


def _sample_invitation(email="friend@example.com", token="tok_xyz789"):
    now = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
    return Invitation(
        id="inv_311",
        event_id="evt_311",
        invited_by="usr_host",
        email=email,
        invited_user_id=None,
        token=token,
        role=EventRole.MEMBER,
        status=InvitationStatus.PENDING,
        created_at=now,
        expires_at=now + timedelta(hours=72),
    )


# =====================================================================
# 1. Template Rendering, HTML Escaping & Batch Dispatch Tests
# =====================================================================


@pytest.mark.asyncio
async def test_send_room_invitation_email_escapes_html_and_builds_link():
    """Verify room invitation email renders invite link, role, expiry and escapes HTML."""
    mock_email = MagicMock()
    mock_email.send_email = AsyncMock(return_value=True)
    svc = NotificationService(email_service=mock_email)

    ok = await svc.send_room_invitation_email(
        to_email="friend@example.com",
        event_name="<script>alert(1)</script> Đà Nẵng",
        inviter_name="<b>An</b>",
        invite_link="http://localhost:5173/invite/tok_123",
        role="VIEWER",
        expires_at=datetime(2026, 12, 25, 10, 30, tzinfo=timezone.utc),
    )

    assert ok is True
    mock_email.send_email.assert_awaited_once()
    kwargs = mock_email.send_email.call_args.kwargs
    assert kwargs["to_email"] == "friend@example.com"
    assert "Đà Nẵng" in kwargs["subject"]
    assert "<script>" not in kwargs["html_body"]
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in kwargs["html_body"]
    assert "&lt;b&gt;An&lt;/b&gt;" in kwargs["html_body"]
    assert "http://localhost:5173/invite/tok_123" in kwargs["html_body"]
    assert "VIEWER" in kwargs["html_body"]
    assert "10:30 25/12/2026 (UTC)" in kwargs["html_body"]


@pytest.mark.asyncio
async def test_send_voting_opened_email_deduplicates_and_isolates_failures():
    """Verify batch dispatch deduplicates emails, supports stop details, and catches exceptions."""
    mock_email = MagicMock()
    mock_email.send_email = AsyncMock(
        side_effect=[True, RuntimeError("SMTP hiccup"), False]
    )
    svc = NotificationService(email_service=mock_email)

    result = await svc.send_voting_opened_email(
        recipients=[
            "a@example.com",
            "A@example.com",
            " ",
            "b@example.com",
            "c@example.com",
        ],
        event_id="evt_311",
        event_name="Đà Lạt",
        plan_title="Plan v1",
        stop_name="Quán Bà Mua",
        day_number=2,
    )

    assert result.sent == 1
    assert result.failed == 2
    assert result.skipped == 0
    assert result.recipients == ["a@example.com", "b@example.com", "c@example.com"]
    first_call = mock_email.send_email.call_args_list[0].kwargs
    assert "Quán Bà Mua" in first_call["subject"]
    assert "Ngày 2" in first_call["html_body"]
    assert "/events/evt_311" in first_call["html_body"]


@pytest.mark.asyncio
async def test_send_plan_finalized_email_formats_summary_and_skips_empty_recipients():
    """Verify finalized plan email formats version, dates, stops count, and currency in VNĐ."""
    mock_email = MagicMock()
    mock_email.send_email = AsyncMock(return_value=True)
    svc = NotificationService(email_service=mock_email)

    empty_res = await svc.send_plan_finalized_email(
        recipients=["  ", ""],
        event_id="evt_311",
        event_name="Đà Lạt",
        plan_title="Lịch trình",
        version_number=2,
    )
    assert empty_res.skipped == 1
    assert empty_res.sent == 0
    mock_email.send_email.assert_not_awaited()

    res = await svc.send_plan_finalized_email(
        recipients=["m1@example.com", "m2@example.com"],
        event_id="evt_311",
        event_name="Đà Lạt",
        plan_title="Lịch trình 3N2Đ",
        version_number=2,
        start_date=datetime(2026, 12, 20, tzinfo=timezone.utc),
        end_date=datetime(2026, 12, 23, tzinfo=timezone.utc),
        total_budget=Decimal("5500000"),
        stops_count=6,
    )
    assert res.sent == 2
    assert res.failed == 0
    kwargs = mock_email.send_email.call_args_list[0].kwargs
    assert "v2" in kwargs["html_body"]
    assert "20/12/2026 – 23/12/2026" in kwargs["html_body"]
    assert "5,500,000 VNĐ" in kwargs["html_body"]
    assert ">6<" in kwargs["html_body"]


# =====================================================================
# 2. DB-Backed Orchestrator Unit Tests
# =====================================================================


@pytest.mark.asyncio
async def test_notify_room_invitation_db_success_and_skips_open_links():
    """Loads invitation/event/inviter from DB and skips links without recipient email."""
    mock_email = MagicMock()
    mock_email.send_email = AsyncMock(return_value=True)
    svc = NotificationService(email_service=mock_email)

    inv = _sample_invitation(email="guest@example.com", token="tok_live")
    event = _sample_event()
    inviter = User(id="usr_host", email="host@example.com", full_name="Dương")

    db_ok = _make_mock_db([_make_first_result((inv, event, inviter))])
    res = await svc.notify_room_invitation(db=db_ok, invitation_id="inv_311")
    assert res.sent == 1
    assert res.recipients == ["guest@example.com"]
    assert "/invite/tok_live" in mock_email.send_email.call_args.kwargs["html_body"]

    open_inv = _sample_invitation(email=None, token="tok_open")
    db_skip = _make_mock_db([_make_first_result((open_inv, event, inviter))])
    res_skip = await svc.notify_room_invitation(db=db_skip, invitation_id="inv_open")
    assert res_skip.skipped == 1
    assert res_skip.sent == 0


@pytest.mark.asyncio
async def test_notify_voting_opened_db_macro_and_specific_stop():
    """Fetches event, plan, optional stop, and member emails when announcing opened voting."""
    mock_email = MagicMock()
    mock_email.send_email = AsyncMock(return_value=True)
    svc = NotificationService(email_service=mock_email)

    event = _sample_event()
    plan = _sample_plan()
    stop = PlanStop(
        id="stop_2",
        plan_id=plan.id,
        day_number=1,
        order_index=2,
        place_name="Chợ đêm Đà Lạt",
        stop_status=StopStatus.VOTING_OPEN,
    )

    db = _make_mock_db(
        [
            _make_scalar_result(event),
            _make_scalar_result(plan),
            _make_scalar_result(stop),
            _make_scalars_all_result(["m1@example.com", "m2@example.com"]),
        ]
    )
    res = await svc.notify_voting_opened(
        db=db,
        event_id=event.id,
        plan_id=plan.id,
        stop_id="stop_2",
        exclude_user_id="usr_host",
    )
    assert res.sent == 2
    assert "Chợ đêm Đà Lạt" in mock_email.send_email.call_args_list[0].kwargs["subject"]

    db_missing = _make_mock_db([_make_scalar_result(None), _make_scalar_result(None)])
    res_missing = await svc.notify_voting_opened(db=db_missing, event_id="x", plan_id="y")
    assert res_missing.skipped == 1


@pytest.mark.asyncio
async def test_notify_plan_finalized_db_uses_fallback_event_budget_and_notifies_all():
    """Loads finalized plan, stop count, and emails all members including Host."""
    mock_email = MagicMock()
    mock_email.send_email = AsyncMock(return_value=True)
    svc = NotificationService(email_service=mock_email)

    event = _sample_event()
    plan = _sample_plan(version_number=2)
    plan.total_budget = None  # Falls back to event.total_budget (6,000,000)

    db = _make_mock_db(
        [
            _make_scalar_result(event),
            _make_scalar_result(plan),
            _make_scalar_result(4),
            _make_scalars_all_result(["host@example.com", "member@example.com"]),
        ]
    )
    res = await svc.notify_plan_finalized(db=db, event_id=event.id, plan_id=plan.id)
    assert res.sent == 2
    html = mock_email.send_email.call_args_list[0].kwargs["html_body"]
    assert "6,000,000 VNĐ" in html
    assert ">4<" in html


# =====================================================================
# 3. Background Wrapper Safety Tests
# =====================================================================


@pytest.mark.asyncio
async def test_background_dispatch_skips_when_smtp_not_configured():
    """Background wrappers exit immediately without opening DB when SMTP is unconfigured."""
    with (
        patch("app.services.notification_service._is_smtp_configured", return_value=False),
        patch("app.services.notification_service.AsyncSessionLocal") as session_factory,
    ):
        await NotificationService.dispatch_room_invitation_in_background("inv_1")
        await NotificationService.dispatch_voting_opened_in_background("evt_1", "pln_1")
        await NotificationService.dispatch_plan_finalized_in_background("evt_1", "pln_2")
        session_factory.assert_not_called()


@pytest.mark.asyncio
async def test_background_dispatch_runs_when_configured_and_swallows_exceptions():
    """Background wrappers open AsyncSessionLocal when configured and never crash on error."""
    fake_session = AsyncMock()
    fake_cm = AsyncMock()
    fake_cm.__aenter__.return_value = fake_session
    fake_cm.__aexit__.return_value = False

    with (
        patch("app.services.notification_service._is_smtp_configured", return_value=True),
        patch("app.services.notification_service.AsyncSessionLocal", return_value=fake_cm),
        patch.object(
            NotificationService,
            "notify_plan_finalized",
            new=AsyncMock(return_value=NotificationDispatchResult(sent=1)),
        ) as notify_mock,
    ):
        await NotificationService.dispatch_plan_finalized_in_background("evt_1", "pln_2")
        notify_mock.assert_awaited_once_with(db=fake_session, event_id="evt_1", plan_id="pln_2")

    with (
        patch("app.services.notification_service._is_smtp_configured", return_value=True),
        patch("app.services.notification_service.AsyncSessionLocal", side_effect=RuntimeError("DB down")),
    ):
        # Must not propagate exception out of BackgroundTask
        await NotificationService.dispatch_room_invitation_in_background("inv_1")
        await NotificationService.dispatch_voting_opened_in_background("evt_1", "pln_1")
        await NotificationService.dispatch_plan_finalized_in_background("evt_1", "pln_2")


# =====================================================================
# 4. Router Integration Tests — BackgroundTasks Trigger Verification
# =====================================================================


@pytest.mark.asyncio
async def test_router_create_invitation_queues_email_only_when_email_present():
    """POST /events/{id}/invitations dispatches email task only for email invitations."""
    host = EventMember(id="mem_1", event_id="evt_311", user_id="usr_host", role=EventRole.HOST)
    mock_db = _make_mock_db()
    email_inv = _sample_invitation(email="friend@example.com")
    open_inv = _sample_invitation(email=None)

    try:
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[require_host] = lambda: host

        with (
            patch.object(
                InvitationService,
                "create_invitation",
                new=AsyncMock(side_effect=[email_inv, open_inv]),
            ),
            patch.object(
                NotificationService,
                "dispatch_room_invitation_in_background",
                new=AsyncMock(),
            ) as bg_mock,
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                r1 = await client.post(
                    "/api/v1/events/evt_311/invitations",
                    json={"email": "friend@example.com"},
                )
                assert r1.status_code == 201
                bg_mock.assert_awaited_once_with(invitation_id="inv_311")

                bg_mock.reset_mock()
                r2 = await client.post("/api/v1/events/evt_311/invitations", json={})
                assert r2.status_code == 201
                bg_mock.assert_not_awaited()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_router_macro_lock_and_final_lock_queue_notifications():
    """POST macro-lock queues voting email; POST final-lock queues finalized email."""
    host = EventMember(id="mem_1", event_id="evt_311", user_id="usr_host", role=EventRole.HOST)
    event = _sample_event()
    plan = _sample_plan()
    mock_db = _make_mock_db([_make_scalar_result(event), _make_scalar_result(plan)])

    finalized_dto = PlanResponse(
        id="pln_v2_311",
        event_id="evt_311",
        version_number=2,
        title="Lịch trình Đà Lạt 3N2Đ",
        status=PlanStatus.FINALIZED,
        is_ai_generated=True,
        is_active=True,
        created_at=datetime.now(timezone.utc),
    )

    try:
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[require_host] = lambda: host

        with (
            patch.object(
                NotificationService,
                "dispatch_voting_opened_in_background",
                new=AsyncMock(),
            ) as vote_bg,
            patch.object(
                PlanService,
                "final_lock_and_clone_snapshot",
                new=AsyncMock(return_value=finalized_dto),
            ),
            patch.object(
                NotificationService,
                "dispatch_plan_finalized_in_background",
                new=AsyncMock(),
            ) as final_bg,
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                r_macro = await client.post("/api/v1/events/evt_311/plans/pln_311/macro-lock")
                assert r_macro.status_code == 200
                vote_bg.assert_awaited_once_with(
                    event_id="evt_311",
                    plan_id="pln_311",
                    exclude_user_id="usr_host",
                )

                r_final = await client.post("/api/v1/events/evt_311/plans/pln_311/final-lock")
                assert r_final.status_code == 200
                final_bg.assert_awaited_once_with(
                    event_id="evt_311",
                    plan_id="pln_v2_311",
                )
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_router_lock_stop_queues_voting_email_only_when_next_stop_unlocked():
    """POST stops/{id}/lock triggers voting email iff next_unlocked_stop_id is present."""
    host = EventMember(id="mem_1", event_id="evt_311", user_id="usr_host", role=EventRole.HOST)
    mock_db = _make_mock_db()

    resp_unlocked = StopVoteResponse(
        stop_id="stop_1",
        selected_candidate_id="cand_a",
        quorum_reached=True,
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        next_unlocked_stop_id="stop_2",
        candidates=[],
    )
    resp_last = StopVoteResponse(
        stop_id="stop_2",
        selected_candidate_id="cand_b",
        quorum_reached=True,
        stop_status=StopStatus.SELECTED_AFTER_VOTE,
        next_unlocked_stop_id=None,
        candidates=[],
    )

    try:
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[require_host] = lambda: host

        with (
            patch.object(
                VoteService,
                "lock_stop_selection",
                new=AsyncMock(side_effect=[resp_unlocked, resp_last]),
            ),
            patch.object(
                NotificationService,
                "dispatch_voting_opened_in_background",
                new=AsyncMock(),
            ) as vote_bg,
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                r1 = await client.post("/api/v1/events/evt_311/plans/pln_311/stops/stop_1/lock")
                assert r1.status_code == 200
                vote_bg.assert_awaited_once_with(
                    event_id="evt_311",
                    plan_id="pln_311",
                    stop_id="stop_2",
                    exclude_user_id="usr_host",
                )

                vote_bg.reset_mock()
                r2 = await client.post("/api/v1/events/evt_311/plans/pln_311/stops/stop_2/lock")
                assert r2.status_code == 200
                vote_bg.assert_not_awaited()
    finally:
        app.dependency_overrides.clear()
