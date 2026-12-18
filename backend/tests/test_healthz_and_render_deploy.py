"""Unit tests for Healthz, Render Blueprint, Keep-Alive CD, and AI Worker (TASK-216)."""

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import yaml
from httpx import ASGITransport, AsyncClient
from redis.exceptions import ResponseError

from app.main import app
from app.worker import ensure_consumer_group, process_stream_entry

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.asyncio
async def test_healthz_returns_200_healthy_when_redis_connected():
    mock_redis_health = {"status": "healthy", "connected": True}
    with patch("app.api.healthz.check_redis_health", AsyncMock(return_value=mock_redis_health)):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for path in ("/api/healthz", "/api/v1/healthz"):
                resp = await client.get(path)
                assert resp.status_code == 200
                body = resp.json()
                assert body["status"] == "healthy"
                assert body["service"] == "tripmate-gateway"
                assert "environment" in body
                assert "timestamp" in body
                assert body["redis"]["connected"] is True


@pytest.mark.asyncio
async def test_healthz_returns_200_degraded_when_redis_unavailable():
    mock_redis_health = {"status": "unhealthy", "connected": False, "error": "down"}
    with patch("app.api.healthz.check_redis_health", AsyncMock(return_value=mock_redis_health)):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/api/healthz")
            # Keep-Alive & Render healthcheck vẫn nhận 200 OK để không restart vòng lặp khi Redis tạm gián đoạn
            assert resp.status_code == 200
            body = resp.json()
            assert body["status"] == "degraded"
            assert body["redis"]["connected"] is False


def test_render_blueprint_and_dockerfiles_are_valid():
    render_path = REPO_ROOT / "render.yaml"
    assert render_path.exists()
    blueprint = yaml.safe_load(render_path.read_text(encoding="utf-8"))
    services = {svc["name"]: svc for svc in blueprint["services"]}

    assert "tripmate-gateway" in services
    assert "tripmate-ai-worker" in services

    web = services["tripmate-gateway"]
    assert web["type"] == "web"
    assert web["runtime"] == "docker"
    assert web["healthCheckPath"] == "/api/healthz"
    assert web["dockerfilePath"] == "./backend/Dockerfile.prod"
    assert (REPO_ROOT / "backend" / "Dockerfile.prod").exists()

    worker = services["tripmate-ai-worker"]
    assert worker["type"] == "worker"
    assert worker["runtime"] == "docker"
    assert worker["dockerfilePath"] == "./backend/Dockerfile.worker"
    assert (REPO_ROOT / "backend" / "Dockerfile.worker").exists()


def test_cd_backend_workflow_has_10_minute_keep_alive_cron():
    wf_path = REPO_ROOT / ".github" / "workflows" / "cd-backend.yml"
    assert wf_path.exists()
    wf = yaml.safe_load(wf_path.read_text(encoding="utf-8"))

    # PyYAML 1.1 parses unquoted 'on' as boolean True
    triggers = wf.get("on") or wf.get(True)
    assert "schedule" in triggers
    crons = [entry["cron"] for entry in triggers["schedule"]]
    assert "*/10 * * * *" in crons

    jobs = wf["jobs"]
    assert "verify-backend" in jobs
    assert "deploy-render" in jobs
    assert "keep-alive-ping" in jobs


@pytest.mark.asyncio
async def test_worker_consumer_group_and_stream_processing():
    fake_redis = MagicMock()
    fake_redis.xgroup_create = AsyncMock(side_effect=[None, ResponseError("BUSYGROUP exists")])
    fake_redis.publish = AsyncMock(return_value=1)
    fake_redis.xack = AsyncMock(return_value=1)

    await ensure_consumer_group(fake_redis)
    await ensure_consumer_group(fake_redis)  # BUSYGROUP không ném lỗi

    result = await process_stream_entry(
        fake_redis,
        "1700000000000-0",
        {
            "event_id": "evt_123",
            "task_type": "macro_plan",
            "payload": json.dumps({"destination": "Da Lat"}),
        },
    )
    assert result["status"] == "processed"
    assert result["payload"] == {"destination": "Da Lat"}
    fake_redis.publish.assert_awaited_once()
    fake_redis.xack.assert_awaited_once()
