"""Unit and API security audit tests for Auth (TASK-117)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.core.config import MIN_JWT_SECRET_LENGTH, Settings, settings
from app.core.database import get_db
from app.core.rate_limit import reset_in_memory_rate_limits
from app.core.security import (
    BCRYPT_ROUNDS,
    MIN_BCRYPT_ROUNDS,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_bcrypt_cost,
    get_password_hash,
    validate_jwt_secret,
    verify_password,
)
from app.main import app


@pytest.fixture(autouse=True)
def _clean_rate_limit_buckets():
    """Đảm bảo bộ đếm rate limit luôn sạch trước và sau mỗi test."""
    reset_in_memory_rate_limits()
    yield
    reset_in_memory_rate_limits()


def test_bcrypt_cost_meets_minimum_security_requirement():
    assert MIN_BCRYPT_ROUNDS == 10
    assert BCRYPT_ROUNDS >= MIN_BCRYPT_ROUNDS

    hashed = get_password_hash("StrongPass!2026")
    cost = get_bcrypt_cost(hashed)
    assert cost >= 10
    assert cost == BCRYPT_ROUNDS
    assert verify_password("StrongPass!2026", hashed) is True
    assert verify_password("WrongPass!2026", hashed) is False


def test_jwt_secret_length_validation_in_settings():
    assert MIN_JWT_SECRET_LENGTH == 32

    with pytest.raises(ValidationError):
        Settings(_env_file=None, SECRET_KEY="short-secret-under-32")

    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENVIRONMENT="production", SECRET_KEY="")

    valid = Settings(
        _env_file=None,
        ENVIRONMENT="production",
        SECRET_KEY="a" * 32,
    )
    assert len(valid.SECRET_KEY) == 32


def test_jwt_helpers_reject_weak_secret_and_disallowed_algorithm(monkeypatch):
    with pytest.raises(ValueError):
        validate_jwt_secret("too-short-secret")

    monkeypatch.setattr(settings, "SECRET_KEY", "weak-secret")
    with pytest.raises(ValueError):
        create_access_token("usr_1")
    with pytest.raises(ValueError):
        create_refresh_token("usr_1")
    with pytest.raises(ValueError):
        decode_token("dummy.jwt.token")

    monkeypatch.setattr(settings, "SECRET_KEY", "x" * 40)
    monkeypatch.setattr(settings, "ALGORITHM", "none")
    with pytest.raises(ValueError):
        create_access_token("usr_1")


@pytest.mark.asyncio
async def test_auth_endpoints_enforce_10_requests_per_minute_rate_limit():
    assert settings.RATE_LIMIT_AUTH_PER_MINUTE == 10

    mock_repo = MagicMock()
    mock_repo.get_by_email = AsyncMock(return_value=None)
    app.dependency_overrides[get_db] = lambda: MagicMock()

    try:
        with patch("app.services.auth_service.UserRepository", return_value=mock_repo):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. Endpoint trả 200 (/forgot-password): kiểm tra header X-RateLimit-* giảm dần 9 -> 0
                for idx in range(10):
                    ok_resp = await client.post(
                        "/api/v1/auth/forgot-password",
                        json={"email": "nobody@example.com"},
                        headers={"X-Forwarded-For": "203.0.113.10"},
                    )
                    assert ok_resp.status_code == 200
                    assert ok_resp.headers["x-ratelimit-limit"] == "10"
                    assert ok_resp.headers["x-ratelimit-remaining"] == str(9 - idx)

                # Request thứ 11 trong cùng 1 phút bị chặn với HTTP 429
                blocked = await client.post(
                    "/api/v1/auth/forgot-password",
                    json={"email": "nobody@example.com"},
                    headers={"X-Forwarded-For": "203.0.113.10"},
                )
                assert blocked.status_code == 429
                assert blocked.headers["x-ratelimit-limit"] == "10"
                assert blocked.headers["x-ratelimit-remaining"] == "0"
                assert int(blocked.headers["retry-after"]) >= 1

                # 2. Chống brute-force đăng nhập sai mật khẩu (/login): 10 lần 400, lần 11 -> 429
                for _ in range(10):
                    failed_login = await client.post(
                        "/api/v1/auth/login",
                        json={"email": "attacker@example.com", "password": "wrong"},
                        headers={"X-Forwarded-For": "203.0.113.10"},
                    )
                    assert failed_login.status_code == 400

                blocked_login = await client.post(
                    "/api/v1/auth/login",
                    json={"email": "attacker@example.com", "password": "wrong"},
                    headers={"X-Forwarded-For": "203.0.113.10"},
                )
                assert blocked_login.status_code == 429
                assert blocked_login.headers["x-ratelimit-limit"] == "10"
                assert blocked_login.headers["x-ratelimit-remaining"] == "0"
                assert int(blocked_login.headers["retry-after"]) >= 1

                # 3. IP khác có hạn mức độc lập (không bị ảnh hưởng bởi IP đang bị chặn)
                other_ip_resp = await client.post(
                    "/api/v1/auth/forgot-password",
                    json={"email": "other@example.com"},
                    headers={"X-Forwarded-For": "203.0.113.99"},
                )
                assert other_ip_resp.status_code == 200
                assert other_ip_resp.headers["x-ratelimit-remaining"] == "9"
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_auth_rate_limiter_uses_redis_when_available():
    fake_redis = MagicMock()
    fake_redis.incr = AsyncMock(side_effect=[1, 11])
    fake_redis.expire = AsyncMock(return_value=True)
    fake_redis.ttl = AsyncMock(return_value=42)

    mock_repo = MagicMock()
    mock_repo.get_by_email = AsyncMock(return_value=None)
    app.dependency_overrides[get_db] = lambda: MagicMock()

    try:
        with (
            patch("app.core.rate_limit.get_redis_client", return_value=fake_redis),
            patch("app.services.auth_service.UserRepository", return_value=mock_repo),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                first = await client.post(
                    "/api/v1/auth/forgot-password",
                    json={"email": "user@example.com"},
                    headers={"X-Forwarded-For": "198.51.100.5"},
                )
                assert first.status_code == 200
                assert first.headers["x-ratelimit-remaining"] == "9"
                fake_redis.expire.assert_awaited_once()

                eleventh = await client.post(
                    "/api/v1/auth/forgot-password",
                    json={"email": "user@example.com"},
                    headers={"X-Forwarded-For": "198.51.100.5"},
                )
                assert eleventh.status_code == 429
                assert eleventh.headers["retry-after"] == "42"
    finally:
        app.dependency_overrides.pop(get_db, None)
