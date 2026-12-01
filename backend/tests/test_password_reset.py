"""Unit and API tests for Forgot & Reset Password flow (TASK-105)."""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from app.core.database import get_db
from app.core.security import verify_password
from app.main import app
from app.models.enums import AuthProvider, SystemRole
from app.models.user import User
from app.schemas.user import ResetPasswordRequest
from app.services.auth_service import AuthService
from app.services.cache_service import InMemoryCache
from app.services.email_service import EmailService, settings as email_settings


def _make_user(
    *,
    user_id: str = "usr_reset_1",
    email: str = "duong@tripmate.ai",
    provider: AuthProvider = AuthProvider.LOCAL,
) -> User:
    now = datetime.now(timezone.utc)
    return User(
        id=user_id,
        email=email,
        password_hash="old_hash" if provider == AuthProvider.LOCAL else None,
        full_name="Anh Duong",
        provider=provider,
        role=SystemRole.USER,
        created_at=now,
        updated_at=now,
    )


@pytest.mark.asyncio
async def test_forgot_and_reset_password_single_use_flow():
    # Arrange
    user = _make_user()
    cache = InMemoryCache()
    mock_email = MagicMock()
    mock_email.send_password_reset_email = AsyncMock(return_value=True)
    mock_repo = MagicMock()
    mock_repo.get_by_email = AsyncMock(return_value=user)
    mock_repo.get_by_id = AsyncMock(return_value=user)

    async def _fake_update(u: User, updates: dict) -> User:
        u.password_hash = updates["password_hash"]
        return u

    mock_repo.update = AsyncMock(side_effect=_fake_update)

    # Act & Assert
    with patch("app.services.auth_service.UserRepository", return_value=mock_repo):
        service = AuthService(db=MagicMock(), cache=cache, email_service=mock_email)
        msg = await service.request_password_reset("duong@tripmate.ai")

        assert msg == "Nếu email tồn tại trong hệ thống, liên kết đã được gửi."
        mock_email.send_password_reset_email.assert_awaited_once()
        raw_token = mock_email.send_password_reset_email.call_args.args[1]

        await service.reset_password(
            ResetPasswordRequest(token=raw_token, new_password="NewStrongPassword123")
        )
        assert verify_password("NewStrongPassword123", user.password_hash)

        with pytest.raises(HTTPException) as exc_info:
            await service.reset_password(
                ResetPasswordRequest(token=raw_token, new_password="AnotherPassword123")
            )
        assert exc_info.value.status_code == 400


@pytest.mark.asyncio
async def test_forgot_password_unknown_email_does_not_leak_or_send_mail():
    # Arrange
    cache = InMemoryCache()
    mock_email = MagicMock()
    mock_email.send_password_reset_email = AsyncMock()
    mock_repo = MagicMock()
    mock_repo.get_by_email = AsyncMock(return_value=None)

    # Act
    with patch("app.services.auth_service.UserRepository", return_value=mock_repo):
        service = AuthService(db=MagicMock(), cache=cache, email_service=mock_email)
        msg = await service.request_password_reset("nobody@tripmate.ai")

    # Assert
    assert msg == "Nếu email tồn tại trong hệ thống, liên kết đã được gửi."
    mock_email.send_password_reset_email.assert_not_awaited()


@pytest.mark.asyncio
async def test_forgot_password_oauth_user_does_not_send_mail():
    # Arrange
    oauth_user = _make_user(provider=AuthProvider.GOOGLE)
    cache = InMemoryCache()
    mock_email = MagicMock()
    mock_email.send_password_reset_email = AsyncMock()
    mock_repo = MagicMock()
    mock_repo.get_by_email = AsyncMock(return_value=oauth_user)

    # Act
    with patch("app.services.auth_service.UserRepository", return_value=mock_repo):
        service = AuthService(db=MagicMock(), cache=cache, email_service=mock_email)
        msg = await service.request_password_reset("duong@tripmate.ai")

    # Assert
    assert msg == "Nếu email tồn tại trong hệ thống, liên kết đã được gửi."
    mock_email.send_password_reset_email.assert_not_awaited()


@pytest.mark.asyncio
async def test_forgot_password_cache_failure_raises_503_and_skips_email():
    # Arrange
    user = _make_user()
    mock_cache = MagicMock()
    mock_cache.set = AsyncMock(return_value=False)
    mock_email = MagicMock()
    mock_email.send_password_reset_email = AsyncMock()
    mock_repo = MagicMock()
    mock_repo.get_by_email = AsyncMock(return_value=user)

    # Act & Assert
    with patch("app.services.auth_service.UserRepository", return_value=mock_repo):
        service = AuthService(db=MagicMock(), cache=mock_cache, email_service=mock_email)
        with pytest.raises(HTTPException) as exc_info:
            await service.request_password_reset("duong@tripmate.ai")

    assert exc_info.value.status_code == 503
    mock_email.send_password_reset_email.assert_not_awaited()


@pytest.mark.asyncio
async def test_reset_password_invalid_token_raises_400():
    # Arrange
    cache = InMemoryCache()
    service = AuthService(db=MagicMock(), cache=cache, email_service=MagicMock())

    # Act & Assert
    with pytest.raises(HTTPException) as exc_info:
        await service.reset_password(
            ResetPasswordRequest(token="nonexistent-token", new_password="NewStrongPassword123")
        )
    assert exc_info.value.status_code == 400


@pytest.mark.asyncio
async def test_reset_password_missing_user_raises_404():
    # Arrange
    user = _make_user()
    cache = InMemoryCache()
    mock_email = MagicMock()
    mock_email.send_password_reset_email = AsyncMock(return_value=True)
    mock_repo = MagicMock()
    mock_repo.get_by_email = AsyncMock(return_value=user)
    mock_repo.get_by_id = AsyncMock(return_value=None)

    # Act & Assert
    with patch("app.services.auth_service.UserRepository", return_value=mock_repo):
        service = AuthService(db=MagicMock(), cache=cache, email_service=mock_email)
        await service.request_password_reset("duong@tripmate.ai")
        raw_token = mock_email.send_password_reset_email.call_args.args[1]

        with pytest.raises(HTTPException) as exc_info:
            await service.reset_password(
                ResetPasswordRequest(token=raw_token, new_password="NewStrongPassword123")
            )
    assert exc_info.value.status_code == 404


@pytest.mark.asyncio
async def test_forgot_and_reset_password_api_endpoints():
    # Arrange
    user = _make_user()
    cache = InMemoryCache()
    mock_repo = MagicMock()
    mock_repo.get_by_email = AsyncMock(return_value=user)
    mock_repo.get_by_id = AsyncMock(return_value=user)

    async def _fake_update(u: User, updates: dict) -> User:
        u.password_hash = updates["password_hash"]
        return u

    mock_repo.update = AsyncMock(side_effect=_fake_update)
    mock_email = MagicMock()
    mock_email.send_password_reset_email = AsyncMock(return_value=True)

    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch("app.services.auth_service.UserRepository", return_value=mock_repo),
            patch("app.services.auth_service.get_default_cache", return_value=cache),
            patch("app.services.auth_service.EmailService", return_value=mock_email),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # Act: forgot password
                resp_forgot = await client.post(
                    "/api/v1/auth/forgot-password",
                    json={"email": "duong@tripmate.ai"},
                )
                assert resp_forgot.status_code == 200
                assert "message" in resp_forgot.json()

                raw_token = mock_email.send_password_reset_email.call_args.args[1]

                # Act: reset password
                resp_reset = await client.post(
                    "/api/v1/auth/reset-password",
                    json={"token": raw_token, "new_password": "UpdatedPassword123"},
                )
                assert resp_reset.status_code == 200
                assert resp_reset.json()["message"] == "Đặt lại mật khẩu thành công"
                assert verify_password("UpdatedPassword123", user.password_hash)

                # Assert: token cannot be reused
                resp_reuse = await client.post(
                    "/api/v1/auth/reset-password",
                    json={"token": raw_token, "new_password": "AnotherPassword123"},
                )
                assert resp_reuse.status_code == 400
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_reset_password_api_rejects_blank_token_and_short_password():
    # Arrange
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Act & Assert: blank token
            resp_blank = await client.post(
                "/api/v1/auth/reset-password",
                json={"token": "   ", "new_password": "ValidPassword123"},
            )
            assert resp_blank.status_code == 422

            # Act & Assert: short password
            resp_short = await client.post(
                "/api/v1/auth/reset-password",
                json={"token": "some-token", "new_password": "123"},
            )
            assert resp_short.status_code == 422
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_email_service_skips_when_smtp_not_configured():
    # Arrange
    service = EmailService()

    # Act
    with (
        patch.object(email_settings, "SMTP_USER", ""),
        patch.object(email_settings, "SMTP_PASSWORD", ""),
    ):
        sent = await service.send_password_reset_email("duong@tripmate.ai", "tok-123")

    # Assert
    assert sent is False


@pytest.mark.asyncio
async def test_email_service_builds_valid_reset_link_and_sends_smtp():
    # Arrange
    service = EmailService()
    mock_smtp_instance = MagicMock()
    mock_smtp_cls = MagicMock()
    mock_smtp_cls.return_value.__enter__.return_value = mock_smtp_instance

    # Act
    with (
        patch.object(email_settings, "SMTP_HOST", "smtp.example.com"),
        patch.object(email_settings, "SMTP_PORT", 587),
        patch.object(email_settings, "SMTP_USER", "noreply@tripmate.ai"),
        patch.object(email_settings, "SMTP_PASSWORD", "app-password"),
        patch.object(email_settings, "FRONTEND_URL", "http://localhost:5173/"),
        patch("app.services.email_service.smtplib.SMTP", mock_smtp_cls),
    ):
        sent = await service.send_password_reset_email("duong@tripmate.ai", "tok-abc")

    # Assert
    assert sent is True
    mock_smtp_instance.starttls.assert_called_once()
    mock_smtp_instance.login.assert_called_once_with("noreply@tripmate.ai", "app-password")
    mock_smtp_instance.send_message.assert_called_once()
    sent_msg = mock_smtp_instance.send_message.call_args.args[0]
    html_part = sent_msg.get_body(preferencelist=("html",)).get_content()
    assert '<a href="http://localhost:5173/reset-password?token=tok-abc">' in html_part
