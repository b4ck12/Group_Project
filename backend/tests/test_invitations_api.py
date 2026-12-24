"""Comprehensive unit and API integration tests for TASK-203 (Invitations, Links & Member Roles)."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
import pytest

from app.api.v1.dependencies import get_current_user_id, get_event_membership, require_host
from app.core.database import get_db
from app.main import app
from app.models.enums import EventRole, EventScope, InvitationStatus
from app.models.event import Event, EventMember
from app.models.invitation import Invitation
from app.models.user import User
from app.schemas.invitation import (
    EventMemberDetailResponse,
    InvitationAcceptRequest,
    InvitationAcceptResponse,
    InvitationCreate,
    InvitationResponse,
    InvitationUpdate,
)
from app.services.invitation_service import InvitationService


def _make_scalar_result(value):
    result = MagicMock()
    result.scalar_one_or_none.return_value = value
    result.scalar_one.return_value = value
    return result


def _make_scalars_all_result(values):
    result = MagicMock()
    scalars_mock = MagicMock()
    scalars_mock.all.return_value = values
    result.scalars.return_value = scalars_mock
    return result


def _make_rows_all_result(rows):
    result = MagicMock()
    result.all.return_value = rows
    return result


def _make_mock_db(execute_side_effects=None):
    db = MagicMock()
    db.add = MagicMock()
    db.delete = AsyncMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    if execute_side_effects is not None:
        db.execute = AsyncMock(side_effect=execute_side_effects)
    else:
        db.execute = AsyncMock()
    return db


def _sample_user(user_id="usr_guest", email="guest@example.com", name="Guest User"):
    return User(
        id=user_id,
        email=email,
        full_name=name,
        avatar_url="https://example.com/avatar.png",
        created_at=datetime.now(timezone.utc),
    )


def _sample_event(event_id="evt_1", created_by="usr_host"):
    now = datetime.now(timezone.utc)
    return Event(
        id=event_id,
        name="Da Nang Trip",
        scope=EventScope.VACATION,
        start_date=now + timedelta(days=5),
        end_date=now + timedelta(days=8),
        created_by=created_by,
        created_at=now,
    )


def _sample_invitation(
    inv_id="inv_1",
    event_id="evt_1",
    invited_by="usr_host",
    email=None,
    invited_user_id=None,
    token="tok_abc123",
    role=EventRole.MEMBER,
    status=InvitationStatus.PENDING,
    expires_offset_hours=72,
):
    now = datetime.now(timezone.utc)
    expires_at = (
        None if expires_offset_hours is None else now + timedelta(hours=expires_offset_hours)
    )
    return Invitation(
        id=inv_id,
        event_id=event_id,
        invited_by=invited_by,
        email=email,
        invited_user_id=invited_user_id,
        token=token,
        role=role,
        status=status,
        created_at=now,
        expires_at=expires_at,
    )


# =====================================================================
# 1. Schema Validation & Computed Link Tests
# =====================================================================


def test_invitation_create_defaults_and_blocks_host_role():
    """InvitationCreate defaults to MEMBER/72h, allows VIEWER, and forbids HOST."""
    default_payload = InvitationCreate()
    assert default_payload.role == EventRole.MEMBER
    assert default_payload.expires_in_hours == 72
    assert default_payload.email is None
    assert default_payload.invited_user_id is None

    viewer_payload = InvitationCreate(role=EventRole.VIEWER, expires_in_hours=24)
    assert viewer_payload.role == EventRole.VIEWER
    assert viewer_payload.expires_in_hours == 24

    with pytest.raises(ValidationError):
        InvitationCreate(role=EventRole.HOST)

    with pytest.raises(ValidationError):
        InvitationCreate(expires_in_hours=0)


def test_invitation_response_computes_invite_link_and_accept_request():
    """InvitationResponse builds invite_link from FRONTEND_URL when token exists."""
    inv = _sample_invitation(token="share-tok-99", role=EventRole.VIEWER)
    dto = InvitationResponse.model_validate(inv)
    assert dto.token == "share-tok-99"
    assert dto.role == EventRole.VIEWER
    assert dto.invite_link is not None
    assert dto.invite_link.endswith("/invite/share-tok-99")

    no_tok = _sample_invitation(token=None)
    assert InvitationResponse.model_validate(no_tok).invite_link is None

    with pytest.raises(ValidationError):
        InvitationAcceptRequest(token="")


# =====================================================================
# 2. Service Unit Tests — Create, List & Accept/Decline Invitations
# =====================================================================


@pytest.mark.asyncio
async def test_service_create_shareable_link_invitation():
    """Creating an invite without email/user_id issues an instant token link."""
    db = _make_mock_db([_make_scalar_result(_sample_event())])

    inv = await InvitationService.create_invitation(
        db=db,
        event_id="evt_1",
        invited_by="usr_host",
        payload=InvitationCreate(role=EventRole.VIEWER, expires_in_hours=48),
    )

    assert inv.event_id == "evt_1"
    assert inv.invited_by == "usr_host"
    assert inv.email is None
    assert inv.invited_user_id is None
    assert inv.token and len(inv.token) >= 20
    assert inv.role == EventRole.VIEWER
    assert inv.status == InvitationStatus.PENDING
    assert inv.expires_at is not None
    db.add.assert_called_once()
    db.commit.assert_awaited_once()
    db.refresh.assert_awaited_once_with(inv)


@pytest.mark.asyncio
async def test_service_create_invitation_error_paths_and_email_resolution():
    """Handles missing event (404), missing user_id (404), and already-enrolled user (409)."""
    db_no_event = _make_mock_db([_make_scalar_result(None)])
    with pytest.raises(HTTPException) as exc_evt:
        await InvitationService.create_invitation(
            db=db_no_event, event_id="missing", invited_by="usr_host", payload=InvitationCreate()
        )
    assert exc_evt.value.status_code == 404

    db_no_user = _make_mock_db([_make_scalar_result(_sample_event()), _make_scalar_result(None)])
    with pytest.raises(HTTPException) as exc_usr:
        await InvitationService.create_invitation(
            db=db_no_user,
            event_id="evt_1",
            invited_by="usr_host",
            payload=InvitationCreate(invited_user_id="unknown_user"),
        )
    assert exc_usr.value.status_code == 404

    target_user = _sample_user(user_id="usr_2", email="friend@example.com")
    existing_member = EventMember(id="mem_2", event_id="evt_1", user_id="usr_2", role=EventRole.MEMBER)
    db_dup = _make_mock_db(
        [
            _make_scalar_result(_sample_event()),
            _make_scalar_result(target_user),
            _make_scalar_result(existing_member),
        ]
    )
    with pytest.raises(HTTPException) as exc_dup:
        await InvitationService.create_invitation(
            db=db_dup,
            event_id="evt_1",
            invited_by="usr_host",
            payload=InvitationCreate(email="FRIEND@example.com"),
        )
    assert exc_dup.value.status_code == 409


@pytest.mark.asyncio
async def test_service_list_my_invitations_matches_user_id_or_email():
    """Returns targeted invitations addressed to the current user."""
    user = _sample_user(user_id="usr_2", email="friend@example.com")
    inv1 = _sample_invitation(inv_id="inv_1", invited_user_id="usr_2")
    inv2 = _sample_invitation(inv_id="inv_2", email="friend@example.com")
    db = _make_mock_db([_make_scalar_result(user), _make_scalars_all_result([inv1, inv2])])

    items = await InvitationService.list_my_invitations(db=db, user_id="usr_2")
    assert [i.id for i in items] == ["inv_1", "inv_2"]


@pytest.mark.asyncio
async def test_service_accept_shareable_link_keeps_link_reusable_and_blocks_duplicate_member():
    """Open links enroll users into event_members and stay PENDING for other group friends."""
    open_inv = _sample_invitation(email=None, invited_user_id=None, role=EventRole.MEMBER)
    guest = _sample_user(user_id="usr_guest", email="guest@example.com", name="Minh")
    db_ok = _make_mock_db(
        [
            _make_scalar_result(open_inv),
            _make_scalar_result(guest),
            _make_scalar_result(None),
        ]
    )

    res = await InvitationService.accept_by_token(
        db=db_ok, token="tok_abc123", user_id="usr_guest"
    )
    assert res.invitation.status == InvitationStatus.PENDING
    assert res.member.user_id == "usr_guest"
    assert res.member.event_id == "evt_1"
    assert res.member.role == EventRole.MEMBER
    assert res.member.full_name == "Minh"
    db_ok.add.assert_called_once()
    db_ok.commit.assert_awaited_once()

    existing_member = EventMember(
        id="mem_guest", event_id="evt_1", user_id="usr_guest", role=EventRole.MEMBER
    )
    db_dup = _make_mock_db(
        [
            _make_scalar_result(open_inv),
            _make_scalar_result(guest),
            _make_scalar_result(existing_member),
        ]
    )
    with pytest.raises(HTTPException) as exc_dup:
        await InvitationService.accept_by_token(db=db_dup, token="tok_abc123", user_id="usr_guest")
    assert exc_dup.value.status_code == 409


@pytest.mark.asyncio
async def test_service_accept_targeted_token_transitions_status_and_blocks_wrong_user():
    """Targeted invite rejects wrong user (403), accepts matching user (ACCEPTED), and blocks reuse (400)."""
    targeted = _sample_invitation(invited_user_id="usr_target", email="target@example.com")
    stranger = _sample_user(user_id="usr_other", email="other@example.com")

    db_wrong = _make_mock_db([_make_scalar_result(targeted), _make_scalar_result(stranger)])
    with pytest.raises(HTTPException) as exc_forbidden:
        await InvitationService.accept_by_token(db=db_wrong, token="tok_abc123", user_id="usr_other")
    assert exc_forbidden.value.status_code == 403

    target_user = _sample_user(user_id="usr_target", email="target@example.com", name="Lan")
    db_ok = _make_mock_db(
        [
            _make_scalar_result(targeted),
            _make_scalar_result(target_user),
            _make_scalar_result(None),
        ]
    )
    res = await InvitationService.accept_by_token(
        db=db_ok, token="tok_abc123", user_id="usr_target"
    )
    assert targeted.status == InvitationStatus.ACCEPTED
    assert res.invitation.status == InvitationStatus.ACCEPTED
    assert res.member.user_id == "usr_target"

    db_reused = _make_mock_db([_make_scalar_result(targeted)])
    with pytest.raises(HTTPException) as exc_reused:
        await InvitationService.accept_by_token(
            db=db_reused, token="tok_abc123", user_id="usr_target"
        )
    assert exc_reused.value.status_code == 400


@pytest.mark.asyncio
async def test_service_accept_expired_declined_or_missing_token():
    """Missing token returns 404; expired marks EXPIRED (400); declined returns 400."""
    db_missing = _make_mock_db([_make_scalar_result(None)])
    with pytest.raises(HTTPException) as exc_404:
        await InvitationService.accept_by_token(db=db_missing, token="nope", user_id="usr_guest")
    assert exc_404.value.status_code == 404

    declined = _sample_invitation(status=InvitationStatus.DECLINED)
    db_dec = _make_mock_db([_make_scalar_result(declined)])
    with pytest.raises(HTTPException) as exc_dec:
        await InvitationService.accept_by_token(
            db=db_dec, token="tok_abc123", user_id="usr_guest"
        )
    assert exc_dec.value.status_code == 400

    # Also verifies naive expires_at is normalized safely to UTC
    expired_naive = _sample_invitation(expires_offset_hours=None)
    expired_naive.expires_at = datetime.utcnow() - timedelta(hours=2)
    db_exp = _make_mock_db([_make_scalar_result(expired_naive)])
    with pytest.raises(HTTPException) as exc_exp:
        await InvitationService.accept_by_token(
            db=db_exp, token="tok_abc123", user_id="usr_guest"
        )
    assert exc_exp.value.status_code == 400
    assert expired_naive.status == InvitationStatus.EXPIRED
    db_exp.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_service_update_invitation_status_accept_decline_and_errors():
    """PATCH status handles ACCEPTED (enrolls), DECLINED (no enroll), and invalid states (400/404)."""
    guest = _sample_user(user_id="usr_guest", email="guest@example.com")

    inv_accept = _sample_invitation(email="guest@example.com", invited_user_id=None)
    db_acc = _make_mock_db(
        [
            _make_scalar_result(inv_accept),
            _make_scalar_result(guest),
            _make_scalar_result(None),
        ]
    )
    accepted = await InvitationService.update_invitation_status(
        db=db_acc,
        invitation_id="inv_1",
        user_id="usr_guest",
        payload=InvitationUpdate(status=InvitationStatus.ACCEPTED),
    )
    assert accepted.status == InvitationStatus.ACCEPTED
    assert accepted.invited_user_id == "usr_guest"
    db_acc.add.assert_called_once()
    db_acc.commit.assert_awaited_once()

    inv_decline = _sample_invitation(invited_user_id="usr_guest", email="guest@example.com")
    db_dec = _make_mock_db([_make_scalar_result(inv_decline), _make_scalar_result(guest)])
    declined = await InvitationService.update_invitation_status(
        db=db_dec,
        invitation_id="inv_1",
        user_id="usr_guest",
        payload=InvitationUpdate(status=InvitationStatus.DECLINED),
    )
    assert declined.status == InvitationStatus.DECLINED
    db_dec.add.assert_not_called()

    db_invalid = _make_mock_db([])
    with pytest.raises(HTTPException) as exc_bad:
        await InvitationService.update_invitation_status(
            db=db_invalid,
            invitation_id="inv_1",
            user_id="usr_guest",
            payload=InvitationUpdate(status=InvitationStatus.PENDING),
        )
    assert exc_bad.value.status_code == 400

    db_404 = _make_mock_db([_make_scalar_result(None)])
    with pytest.raises(HTTPException) as exc_404:
        await InvitationService.update_invitation_status(
            db=db_404,
            invitation_id="missing",
            user_id="usr_guest",
            payload=InvitationUpdate(status=InvitationStatus.ACCEPTED),
        )
    assert exc_404.value.status_code == 404


# =====================================================================
# 3. Service Unit Tests — Members List, Role Assignment & Removal
# =====================================================================


@pytest.mark.asyncio
async def test_service_list_event_members():
    """Returns enriched member records joined with user metadata."""
    now = datetime.now(timezone.utc)
    m1 = EventMember(id="mem_1", event_id="evt_1", user_id="usr_1", role=EventRole.HOST, created_at=now)
    u1 = _sample_user(user_id="usr_1", email="host@example.com", name="Huy")
    db = _make_mock_db([_make_rows_all_result([(m1, u1)])])

    members = await InvitationService.list_event_members(db=db, event_id="evt_1")
    assert len(members) == 1
    assert members[0].role == EventRole.HOST
    assert members[0].full_name == "Huy"
    assert members[0].email == "host@example.com"


@pytest.mark.asyncio
async def test_service_update_member_role_success_and_guards():
    """Changes member roles while protecting against demoting the sole remaining HOST."""
    member = EventMember(
        id="mem_2",
        event_id="evt_1",
        user_id="usr_2",
        role=EventRole.MEMBER,
        created_at=datetime.now(timezone.utc),
    )
    user = _sample_user(user_id="usr_2", email="m2@example.com", name="Nam")
    db_ok = _make_mock_db([_make_scalar_result(member), _make_scalar_result(user)])

    updated = await InvitationService.update_member_role(
        db=db_ok, event_id="evt_1", member_id="mem_2", new_role=EventRole.HOST
    )
    assert updated.role == EventRole.HOST
    assert updated.full_name == "Nam"

    sole_host = EventMember(
        id="mem_1",
        event_id="evt_1",
        user_id="usr_host",
        role=EventRole.HOST,
        created_at=datetime.now(timezone.utc),
    )
    db_guard = _make_mock_db([_make_scalar_result(sole_host), _make_scalar_result(1)])
    with pytest.raises(HTTPException) as exc_last_host:
        await InvitationService.update_member_role(
            db=db_guard, event_id="evt_1", member_id="mem_1", new_role=EventRole.MEMBER
        )
    assert exc_last_host.value.status_code == 400
    assert "only HOST" in exc_last_host.value.detail

    db_missing = _make_mock_db([_make_scalar_result(None)])
    with pytest.raises(HTTPException) as exc_404:
        await InvitationService.update_member_role(
            db=db_missing, event_id="evt_1", member_id="missing", new_role=EventRole.VIEWER
        )
    assert exc_404.value.status_code == 404


@pytest.mark.asyncio
async def test_service_remove_member_guards_creator_and_sole_host():
    """Blocks removing event creator or sole HOST (400), removes other members cleanly."""
    event = _sample_event(event_id="evt_1", created_by="usr_creator")
    creator_member = EventMember(
        id="mem_1", event_id="evt_1", user_id="usr_creator", role=EventRole.HOST
    )
    db_creator = _make_mock_db([_make_scalar_result(creator_member), _make_scalar_result(event)])
    with pytest.raises(HTTPException) as exc_creator:
        await InvitationService.remove_member(db=db_creator, event_id="evt_1", member_id="mem_1")
    assert exc_creator.value.status_code == 400

    sole_cohost = EventMember(
        id="mem_cohost", event_id="evt_1", user_id="usr_cohost", role=EventRole.HOST
    )
    event_other_creator = _sample_event(event_id="evt_1", created_by="usr_creator")
    db_sole = _make_mock_db(
        [
            _make_scalar_result(sole_cohost),
            _make_scalar_result(event_other_creator),
            _make_scalar_result(1),
        ]
    )
    with pytest.raises(HTTPException) as exc_sole:
        await InvitationService.remove_member(
            db=db_sole, event_id="evt_1", member_id="mem_cohost"
        )
    assert exc_sole.value.status_code == 400

    regular = EventMember(id="mem_2", event_id="evt_1", user_id="usr_2", role=EventRole.MEMBER)
    db_ok = _make_mock_db([_make_scalar_result(regular), _make_scalar_result(event)])
    await InvitationService.remove_member(db=db_ok, event_id="evt_1", member_id="mem_2")
    db_ok.delete.assert_awaited_once_with(regular)
    db_ok.commit.assert_awaited_once()


# =====================================================================
# 4. API Integration Tests (FastAPI Router + RBAC Dependencies)
# =====================================================================


@pytest.mark.asyncio
async def test_api_create_invitation_host_allowed_and_non_host_forbidden():
    """POST /events/{id}/invitations returns 201 for Host (empty/no body) and 403 for non-Host."""
    host_member = EventMember(id="mem_1", event_id="evt_1", user_id="usr_host", role=EventRole.HOST)
    created_inv = _sample_invitation(token="instant_tok_123")
    mock_db = _make_mock_db()

    try:
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[require_host] = lambda: host_member

        with patch.object(
            InvitationService,
            "create_invitation",
            new=AsyncMock(return_value=created_inv),
        ) as svc_mock:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post("/api/v1/events/evt_1/invitations")
                assert resp.status_code == 201
                data = resp.json()
                assert data["token"] == "instant_tok_123"
                assert data["role"] == "MEMBER"
                assert data["invite_link"].endswith("/invite/instant_tok_123")
                svc_mock.assert_awaited_once()

                bad_role = await client.post(
                    "/api/v1/events/evt_1/invitations",
                    json={"role": "HOST"},
                )
                assert bad_role.status_code == 422

        # Real require_host guard with a MEMBER caller returns 403 Forbidden
        app.dependency_overrides.pop(require_host, None)
        regular_member = EventMember(
            id="mem_2", event_id="evt_1", user_id="usr_2", role=EventRole.MEMBER
        )
        app.dependency_overrides[get_event_membership] = lambda: regular_member
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            forbidden = await client.post("/api/v1/events/evt_1/invitations", json={})
            assert forbidden.status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_api_personal_invitations_and_token_accept():
    """Verify GET /invitations/me, POST /invitations/accept, and PATCH /invitations/{id}."""
    mock_db = _make_mock_db()
    inv = _sample_invitation(token="tok_live")
    inv_accepted = _sample_invitation(token="tok_live", status=InvitationStatus.ACCEPTED)
    member_dto = EventMemberDetailResponse(
        id="mem_new",
        event_id="evt_1",
        user_id="usr_guest",
        role=EventRole.MEMBER,
        created_at=datetime.now(timezone.utc),
        full_name="Guest",
        email="guest@example.com",
    )
    accept_resp = InvitationAcceptResponse(
        invitation=InvitationResponse.model_validate(inv),
        member=member_dto,
    )

    try:
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[get_current_user_id] = lambda: "usr_guest"

        with (
            patch.object(
                InvitationService, "list_my_invitations", new=AsyncMock(return_value=[inv])
            ),
            patch.object(
                InvitationService, "accept_by_token", new=AsyncMock(return_value=accept_resp)
            ),
            patch.object(
                InvitationService,
                "update_invitation_status",
                new=AsyncMock(return_value=inv_accepted),
            ),
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                r_me = await client.get("/api/v1/invitations/me")
                assert r_me.status_code == 200
                assert len(r_me.json()) == 1

                r_acc = await client.post("/api/v1/invitations/accept", json={"token": "tok_live"})
                assert r_acc.status_code == 200
                assert r_acc.json()["member"]["user_id"] == "usr_guest"
                assert r_acc.json()["event_id"] == "evt_1"
                assert r_acc.json()["role"] == EventRole.MEMBER.value
                r_empty_tok = await client.post("/api/v1/invitations/accept", json={"token": ""})
                assert r_empty_tok.status_code == 422

                r_patch = await client.patch(
                    "/api/v1/invitations/inv_1", json={"status": "ACCEPTED"}
                )
                assert r_patch.status_code == 200
                assert r_patch.json()["status"] == "ACCEPTED"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_api_member_list_role_assignment_and_removal_rbac():
    """Verify GET /members (any member), PATCH /role & DELETE /members/{id} (Host only)."""
    mock_db = _make_mock_db()
    host_member = EventMember(id="mem_1", event_id="evt_1", user_id="usr_host", role=EventRole.HOST)
    viewer_member = EventMember(
        id="mem_3", event_id="evt_1", user_id="usr_3", role=EventRole.VIEWER
    )
    member_dto = EventMemberDetailResponse(
        id="mem_2",
        event_id="evt_1",
        user_id="usr_2",
        role=EventRole.VIEWER,
        created_at=datetime.now(timezone.utc),
        full_name="Linh",
        email="linh@example.com",
    )

    try:
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[get_event_membership] = lambda: viewer_member
        app.dependency_overrides[require_host] = lambda: host_member

        with (
            patch.object(
                InvitationService,
                "list_event_members",
                new=AsyncMock(return_value=[member_dto]),
            ),
            patch.object(
                InvitationService,
                "update_member_role",
                new=AsyncMock(return_value=member_dto),
            ),
            patch.object(InvitationService, "remove_member", new=AsyncMock(return_value=None)),
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                r_members = await client.get("/api/v1/events/evt_1/members")
                assert r_members.status_code == 200
                assert r_members.json()[0]["role"] == "VIEWER"

                r_role = await client.patch(
                    "/api/v1/events/evt_1/members/mem_2/role",
                    json={"role": "VIEWER"},
                )
                assert r_role.status_code == 200
                assert r_role.json()["role"] == "VIEWER"

                r_del = await client.delete("/api/v1/events/evt_1/members/mem_2")
                assert r_del.status_code == 204

        # Non-host VIEWER cannot change roles or remove members -> 403 Forbidden
        app.dependency_overrides.pop(require_host, None)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            r_forbidden_role = await client.patch(
                "/api/v1/events/evt_1/members/mem_2/role",
                json={"role": "MEMBER"},
            )
            assert r_forbidden_role.status_code == 403

            r_forbidden_del = await client.delete("/api/v1/events/evt_1/members/mem_2")
            assert r_forbidden_del.status_code == 403
    finally:
        app.dependency_overrides.clear()
