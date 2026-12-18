"""
Health Check & Anti-Sleep Keep-Alive Endpoint (TASK-216).
Phản hồi nhanh HTTP 200 OK mà không truy vấn database để phục vụ:
- Render Web Service healthCheckPath (/api/healthz)
- Cron ping 10 phút chống sleep trên Render Free Tier
- Docker Compose healthcheck cục bộ
"""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter

from app.core.config import settings
from app.core.redis import check_redis_health

router = APIRouter(tags=["health"])


@router.get(
    "/api/v1/healthz",
    summary="Kiểm tra sức khỏe hệ thống (v1)",
)
@router.get(
    "/api/healthz",
    summary="Kiểm tra sức khỏe hệ thống & Keep-Alive Ping",
)
async def health_check() -> dict[str, Any]:
    """Trả về HTTP 200 OK kèm trạng thái kết nối Redis và metadata dịch vụ."""
    redis_health = await check_redis_health()
    overall_status = "healthy" if redis_health.get("connected") else "degraded"
    return {
        "status": overall_status,
        "service": "tripmate-gateway",
        "environment": settings.ENVIRONMENT,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "redis": redis_health,
    }
