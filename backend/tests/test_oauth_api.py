"""Unit and API contract tests for Google & Facebook OAuth2 login (TASK-103)."""

from datetime import datetime, timezone
import time
from typing import Any, Dict
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_db
from app.core.oauth import (
    FACEBOOK_DEBUG_TOKEN_URL,
    FACEBOOK_ME_URL,
    GOOGLE_TOKENINFO_URL,
    GOOGLE_TOKEN_URL,
    GOOGLE_USERINFO_URL,
    settings as oauth_settings,
)
from app.main import app
from app.models.enums import AuthProvider, SystemRole
from app.models.user import User


def _make_user(
    *,
    user_id: str = "usr_oauth_1",
    email: str = "duong@tripmate.ai",
    full_name: str = "Anh Duong",
    avatar_url: str | None = None,
    provider: AuthProvider = AuthProvider.GOOGLE,
) -> User:
    now = datetime.now(timezone.utc)
    return User(
        id=user_id,
        email=email,
        password_hash=None if provider != AuthProvider.LOCAL else "hashed",
        full_name=full_name,
        avatar_url=avatar_url,
        provider=provider,
        role=SystemRole.USER,
        created_at=now,
        updated_at=now,
    )


def _mock_response(status_code: int, payload: Dict[str, Any]) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    return resp


@pytest.mark.asyncio
async def test_google_login_with_id_token_creates_user_and_sets_cookie():
    # Arrange
    mock_repo = MagicMock()
    mock_repo.get_by_email = AsyncMock(return_value=None)
    mock_repo.create = AsyncMock(
        side_effect=lambda u: _make_user(
            email=u.email,
            full_name=u.full_name,
            avatar_url=u.avatar_url,
            provider=u.provider,
        )
    )
    mock_http = MagicMock()
    mock_http.get = AsyncMock(
        return_value=_mock_response(
            200,
            {
                "aud": "google-client-id",
                "iss": "https://accounts.google.com",
                "exp": str(int(time.time()) + 3600),
                "email": "Duong@tripmate.ai",
                "email_verified": "true",
                "name": "Anh Duong",
                "picture": "https://lh3.googleusercontent.com/avatar.png",
            },
        )
    )

    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch.object(oauth_settings, "GOOGLE_CLIENT_ID", "google-client-id"),
            patch("app.core.oauth.get_http_client", return_value=mock_http),
            patch("app.services.auth_service.UserRepository", return_value=mock_repo),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # Act
                resp = await client.post(
                    "/api/v1/auth/login/google",
                    json={"id_token": "valid-google-id-token"},
                )

        # Assert
        assert resp.status_code == 200
        body = resp.json()
        assert body["access_token"]
        assert body["token_type"] == "bearer"
        assert "refresh_token" in resp.cookies
        created_user = mock_repo.create.call_args.args[0]
        assert created_user.email == "duong@tripmate.ai"
        assert created_user.full_name == "Anh Duong"
        assert created_user.provider == AuthProvider.GOOGLE
        assert created_user.password_hash is None
        mock_http.get.assert_awaited_once_with(
            GOOGLE_TOKENINFO_URL,
            params={"id_token": "valid-google-id-token"},
            timeout=8.0,
        )
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_google_login_with_code_uses_redirect_uri_and_updates_missing_avatar():
    # Arrange
    existing_user = _make_user(avatar_url=None, provider=AuthProvider.GOOGLE)
    mock_repo = MagicMock()
    mock_repo.get_by_email = AsyncMock(return_value=existing_user)

    async def _fake_update(u: User, updates: dict) -> User:
        for key, value in updates.items():
            setattr(u, key, value)
        return u

    mock_repo.update = AsyncMock(side_effect=_fake_update)
    mock_http = MagicMock()
    mock_http.post = AsyncMock(return_value=_mock_response(200, {"access_token": "g-access"}))
    mock_http.get = AsyncMock(
        return_value=_mock_response(
            200,
            {
                "email": "duong@tripmate.ai",
                "email_verified": True,
                "name": "Anh Duong",
                "picture": "https://lh3.googleusercontent.com/new.png",
            },
        )
    )

    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch.object(oauth_settings, "GOOGLE_CLIENT_ID", "google-client-id"),
            patch.object(oauth_settings, "GOOGLE_CLIENT_SECRET", "google-secret"),
            patch.object(
                oauth_settings,
                "GOOGLE_CALLBACK_URL",
                "http://localhost:8000/api/v1/auth/google/callback",
            ),
            patch("app.core.oauth.get_http_client", return_value=mock_http),
            patch("app.services.auth_service.UserRepository", return_value=mock_repo),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # Act
                resp = await client.post(
                    "/api/v1/auth/login/google",
                    json={"code": "auth-code-123", "id_token": "   "},
                )

        # Assert
        assert resp.status_code == 200
        assert existing_user.avatar_url == "https://lh3.googleusercontent.com/new.png"
        mock_http.post.assert_awaited_once_with(
            GOOGLE_TOKEN_URL,
            data={
                "code": "auth-code-123",
                "client_id": "google-client-id",
                "client_secret": "google-secret",
                "redirect_uri": "http://localhost:8000/api/v1/auth/google/callback",
                "grant_type": "authorization_code",
            },
            timeout=8.0,
        )
        mock_http.get.assert_awaited_once_with(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": "Bearer g-access"},
            timeout=8.0,
        )
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_google_login_missing_client_id_returns_503():
    # Arrange
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with patch.object(oauth_settings, "GOOGLE_CLIENT_ID", ""):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # Act
                resp = await client.post(
                    "/api/v1/auth/login/google",
                    json={"id_token": "any-token"},
                )

        # Assert
        assert resp.status_code == 503
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tokeninfo_payload",
    [
        {
            "aud": "wrong-client-id",
            "iss": "https://accounts.google.com",
            "exp": str(int(time.time()) + 3600),
            "email": "duong@tripmate.ai",
            "email_verified": "true",
        },
        {
            "aud": "google-client-id",
            "iss": "https://evil.example.com",
            "exp": str(int(time.time()) + 3600),
            "email": "duong@tripmate.ai",
            "email_verified": "true",
        },
        {
            "aud": "google-client-id",
            "iss": "https://accounts.google.com",
            "exp": str(int(time.time()) - 60),
            "email": "duong@tripmate.ai",
            "email_verified": "true",
        },
        {
            "aud": "google-client-id",
            "iss": "https://accounts.google.com",
            "exp": str(int(time.time()) + 3600),
            "email": "duong@tripmate.ai",
            "email_verified": "false",
        },
    ],
)
async def test_google_login_rejects_untrusted_or_expired_id_token(
    tokeninfo_payload: Dict[str, Any],
):
    # Arrange
    mock_http = MagicMock()
    mock_http.get = AsyncMock(return_value=_mock_response(200, tokeninfo_payload))

    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch.object(oauth_settings, "GOOGLE_CLIENT_ID", "google-client-id"),
            patch("app.core.oauth.get_http_client", return_value=mock_http),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # Act
                resp = await client.post(
                    "/api/v1/auth/login/google",
                    json={"id_token": "untrusted-token"},
                )

        # Assert
        assert resp.status_code == 401
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_facebook_login_verifies_debug_token_and_creates_user():
    # Arrange
    mock_repo = MagicMock()
    mock_repo.get_by_email = AsyncMock(return_value=None)
    mock_repo.create = AsyncMock(
        side_effect=lambda u: _make_user(
            email=u.email,
            full_name=u.full_name,
            avatar_url=u.avatar_url,
            provider=u.provider,
        )
    )
    mock_http = MagicMock()
    mock_http.get = AsyncMock(
        side_effect=[
            _mock_response(200, {"data": {"is_valid": True, "app_id": "fb-app-123"}}),
            _mock_response(
                200,
                {
                    "id": "fb_1",
                    "email": "DuongFB@tripmate.ai",
                    "name": "   ",
                    "picture": {"data": {"url": "https://graph.facebook.com/pic.jpg"}},
                },
            ),
        ]
    )

    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch.object(oauth_settings, "FACEBOOK_APP_ID", "fb-app-123"),
            patch.object(oauth_settings, "FACEBOOK_APP_SECRET", "fb-secret-xyz"),
            patch("app.core.oauth.get_http_client", return_value=mock_http),
            patch("app.services.auth_service.UserRepository", return_value=mock_repo),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # Act
                resp = await client.post(
                    "/api/v1/auth/login/facebook",
                    json={"access_token": "fb-user-token"},
                )

        # Assert
        assert resp.status_code == 200
        assert resp.json()["access_token"]
        assert "refresh_token" in resp.cookies
        created_user = mock_repo.create.call_args.args[0]
        assert created_user.email == "duongfb@tripmate.ai"
        assert created_user.full_name == "DuongFB"
        assert created_user.provider == AuthProvider.FACEBOOK
        assert mock_http.get.await_args_list[0].args[0] == FACEBOOK_DEBUG_TOKEN_URL
        assert mock_http.get.await_args_list[1].args[0] == FACEBOOK_ME_URL
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_facebook_login_missing_config_returns_503():
    # Arrange
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch.object(oauth_settings, "FACEBOOK_APP_ID", ""),
            patch.object(oauth_settings, "FACEBOOK_APP_SECRET", ""),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # Act
                resp = await client.post(
                    "/api/v1/auth/login/facebook",
                    json={"access_token": "fb-user-token"},
                )

        # Assert
        assert resp.status_code == 503
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "debug_payload",
    [
        {"data": {"is_valid": False, "app_id": "fb-app-123"}},
        {"data": {"is_valid": True, "app_id": "other-app-999"}},
    ],
)
async def test_facebook_login_rejects_invalid_or_foreign_app_token(
    debug_payload: Dict[str, Any],
):
    # Arrange
    mock_http = MagicMock()
    mock_http.get = AsyncMock(return_value=_mock_response(200, debug_payload))

    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch.object(oauth_settings, "FACEBOOK_APP_ID", "fb-app-123"),
            patch.object(oauth_settings, "FACEBOOK_APP_SECRET", "fb-secret-xyz"),
            patch("app.core.oauth.get_http_client", return_value=mock_http),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # Act
                resp = await client.post(
                    "/api/v1/auth/login/facebook",
                    json={"access_token": "foreign-fb-token"},
                )

        # Assert
        assert resp.status_code == 401
        mock_http.get.assert_awaited_once()
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_facebook_login_missing_email_returns_400():
    # Arrange
    mock_http = MagicMock()
    mock_http.get = AsyncMock(
        side_effect=[
            _mock_response(200, {"data": {"is_valid": True, "app_id": "fb-app-123"}}),
            _mock_response(200, {"id": "fb_1", "name": "No Email User"}),
        ]
    )

    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch.object(oauth_settings, "FACEBOOK_APP_ID", "fb-app-123"),
            patch.object(oauth_settings, "FACEBOOK_APP_SECRET", "fb-secret-xyz"),
            patch("app.core.oauth.get_http_client", return_value=mock_http),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # Act
                resp = await client.post(
                    "/api/v1/auth/login/facebook",
                    json={"access_token": "fb-user-token"},
                )

        # Assert
        assert resp.status_code == 400
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_oauth_login_rejects_blank_credentials_with_422():
    # Arrange
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Act
            resp_google = await client.post(
                "/api/v1/auth/login/google",
                json={"code": "   ", "id_token": ""},
            )
            resp_facebook = await client.post(
                "/api/v1/auth/login/facebook",
                json={"access_token": "   "},
            )

        # Assert
        assert resp_google.status_code == 422
        assert resp_facebook.status_code == 422
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_oauth_login_blocks_cross_provider_account_hijack():
    # Arrange
    local_user = _make_user(provider=AuthProvider.LOCAL)
    mock_repo = MagicMock()
    mock_repo.get_by_email = AsyncMock(return_value=local_user)
    mock_http = MagicMock()
    mock_http.get = AsyncMock(
        return_value=_mock_response(
            200,
            {
                "aud": "google-client-id",
                "iss": "accounts.google.com",
                "exp": str(int(time.time()) + 3600),
                "email": "duong@tripmate.ai",
                "email_verified": True,
                "name": "Anh Duong",
            },
        )
    )

    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch.object(oauth_settings, "GOOGLE_CLIENT_ID", "google-client-id"),
            patch("app.core.oauth.get_http_client", return_value=mock_http),
            patch("app.services.auth_service.UserRepository", return_value=mock_repo),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # Act
                resp = await client.post(
                    "/api/v1/auth/login/google",
                    json={"id_token": "valid-google-id-token"},
                )

        # Assert
        assert resp.status_code == 400
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_oauth_network_error_returns_503_without_leaking_details():
    # Arrange
    mock_http = MagicMock()
    mock_http.get = AsyncMock(
        side_effect=httpx.ConnectError("internal-url?id_token=secret-token-leak")
    )

    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch.object(oauth_settings, "GOOGLE_CLIENT_ID", "google-client-id"),
            patch("app.core.oauth.get_http_client", return_value=mock_http),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # Act
                resp = await client.post(
                    "/api/v1/auth/login/google",
                    json={"id_token": "secret-token-leak"},
                )

        # Assert
        assert resp.status_code == 503
        detail = resp.json()["detail"]
        assert "secret-token-leak" not in detail
        assert "internal-url" not in detail
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_facebook_oauth_start_redirects_to_meta_dialog():
    with (
        patch.object(oauth_settings, "FACEBOOK_APP_ID", "fb-app-123"),
        patch.object(oauth_settings, "FRONTEND_URL", "http://localhost:5173"),
    ):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/v1/auth/facebook/start", follow_redirects=False)

    assert resp.status_code == 307
    loc = resp.headers["location"]
    assert loc.startswith("https://www.facebook.com/v21.0/dialog/oauth?")
    assert "client_id=fb-app-123" in loc
    assert "redirect_uri=http%3A%2F%2Flocalhost%3A5173%2Fapi%2Fv1%2Fauth%2Ffacebook%2Fcallback" in loc


@pytest.mark.asyncio
async def test_facebook_oauth_callback_exchanges_code_and_returns_postmessage():
    created_user = User(
        id="user-fb-cb",
        email="fb_cb@example.com",
        password_hash=None,
        full_name="FB Callback User",
        avatar_url="https://graph.facebook.com/pic.jpg",
        provider=AuthProvider.FACEBOOK,
    )
    mock_repo = MagicMock()
    mock_repo.get_by_email = AsyncMock(return_value=None)
    mock_repo.create = AsyncMock(return_value=created_user)

    mock_http = MagicMock()
    mock_http.get = AsyncMock(
        side_effect=[
            _mock_response(200, {"access_token": "fb-exchanged-token"}),
            _mock_response(200, {"data": {"is_valid": True, "app_id": "fb-app-123"}}),
            _mock_response(
                200,
                {
                    "id": "fb_999",
                    "name": "FB Callback User",
                    "email": "fb_cb@example.com",
                    "picture": {"data": {"url": "https://graph.facebook.com/pic.jpg"}},
                },
            ),
        ]
    )

    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch.object(oauth_settings, "FACEBOOK_APP_ID", "fb-app-123"),
            patch.object(oauth_settings, "FACEBOOK_APP_SECRET", "fb-secret-xyz"),
            patch.object(oauth_settings, "FRONTEND_URL", "http://localhost:5173"),
            patch("app.core.oauth.get_http_client", return_value=mock_http),
            patch("app.services.auth_service.UserRepository", return_value=mock_repo),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.get("/api/v1/auth/facebook/callback?code=valid-fb-code")

        assert resp.status_code == 200
        assert "tripmate:facebook-oauth" in resp.text
        assert "access_token" in resp.text
        assert "fb_cb@example.com" in resp.text
        assert "refresh_token=" in resp.headers.get("set-cookie", "")
    finally:
        app.dependency_overrides.pop(get_db, None)
