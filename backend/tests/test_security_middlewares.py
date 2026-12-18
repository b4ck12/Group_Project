import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.core.middleware import SecurityHeadersMiddleware
from app.main import app


def test_settings_cors_and_allowed_hosts_parsing():
    s = Settings(
        _env_file=None,
        FRONTEND_URL="http://localhost:5173/",
        CORS_ORIGINS="https://tripmate.vercel.app, *, http://localhost:5173",
        ALLOWED_HOSTS="api.tripmate.ai, localhost",
    )
    # Không trùng, đã bỏ dấu '/' cuối và chặn wildcard '*'
    assert s.cors_origins_list == ["http://localhost:5173", "https://tripmate.vercel.app"]
    assert s.allowed_hosts_list == ["api.tripmate.ai", "localhost"]


def test_settings_allowed_hosts_fallback_when_empty():
    s = Settings(_env_file=None, ALLOWED_HOSTS="   ,  ")
    assert s.allowed_hosts_list == ["localhost", "127.0.0.1", "testserver", "test"]


@pytest.mark.asyncio
async def test_security_headers_present_on_response():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/")
        assert resp.status_code == 200
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["x-frame-options"] == "DENY"
        assert resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert resp.headers["x-xss-protection"] == "0"
        assert "permissions-policy" in resp.headers


@pytest.mark.asyncio
async def test_hsts_enabled_only_in_production_mode():
    dev_app = FastAPI()
    dev_app.add_middleware(SecurityHeadersMiddleware, enable_hsts=False)

    @dev_app.get("/ping")
    def dev_ping():
        return {"ok": True}

    async with AsyncClient(transport=ASGITransport(app=dev_app), base_url="http://test") as client:
        dev_resp = await client.get("/ping")
        assert dev_resp.status_code == 200
        assert "strict-transport-security" not in dev_resp.headers

    prod_app = FastAPI()
    prod_app.add_middleware(SecurityHeadersMiddleware, enable_hsts=True)

    @prod_app.get("/ping")
    def prod_ping():
        return {"ok": True}

    async with AsyncClient(transport=ASGITransport(app=prod_app), base_url="http://test") as client:
        prod_resp = await client.get("/ping")
        assert prod_resp.status_code == 200
        assert (
            prod_resp.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"
        )


@pytest.mark.asyncio
async def test_trusted_host_rejects_untrusted_host():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://evil.example.com") as client:
        resp = await client.get("/")
        assert resp.status_code == 400


@pytest.mark.asyncio
async def test_cors_allows_configured_origin_and_blocks_unknown():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        ok_resp = await client.options(
            "/",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert ok_resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert ok_resp.headers.get("access-control-allow-credentials") == "true"

        bad_resp = await client.options(
            "/",
            headers={
                "Origin": "https://evil-site.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert "access-control-allow-origin" not in bad_resp.headers
