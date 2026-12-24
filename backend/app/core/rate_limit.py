"""
Rate Limiter cho các endpoint xác thực (TASK-117 — Auth Security Audit).
Ưu tiên dùng Redis (phân tán giữa nhiều worker); tự động fallback sang bộ nhớ cục bộ
(sliding window) nếu Redis chưa khởi tạo hoặc tạm thời mất kết nối để không fail-open.
"""

from collections import defaultdict, deque
import logging
import math
import time
from typing import Deque

from fastapi import HTTPException, Request, Response, status

from app.core.config import settings
from app.core.redis import get_redis_client

logger = logging.getLogger(__name__)

AUTH_RATE_LIMIT_WINDOW_SECONDS = 60

# In-memory sliding window fallback: bucket_key -> deque[monotonic timestamps]
_memory_buckets: dict[str, Deque[float]] = defaultdict(deque)
# Short circuit-breaker when Redis is unreachable locally so auth/OAuth never stalls 2s+ per request
_redis_unavailable_until: float = 0.0
REDIS_RETRY_COOLDOWN_SECONDS = 60.0


def reset_in_memory_rate_limits() -> None:
    """Xóa sạch bộ đếm in-memory (phục vụ cô lập dữ liệu trong unit tests)."""
    global _redis_unavailable_until
    _memory_buckets.clear()
    _redis_unavailable_until = 0.0


def extract_client_ip(request: Request) -> str:
    """Trích xuất IP client ưu tiên X-Forwarded-For (khi chạy sau reverse proxy Render/Vercel)."""
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for:
        first_ip = forwarded_for.split(",")[0].strip()
        if first_ip:
            return first_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _consume_in_memory(bucket_key: str, limit: int, window_seconds: int) -> tuple[bool, int, int]:
    """Kiểm tra và ghi nhận 1 lượt gọi theo sliding window trong bộ nhớ."""
    now = time.monotonic()
    cutoff = now - window_seconds
    timestamps = _memory_buckets[bucket_key]

    while timestamps and timestamps[0] <= cutoff:
        timestamps.popleft()

    if len(timestamps) >= limit:
        retry_after = max(1, math.ceil(window_seconds - (now - timestamps[0])))
        return False, 0, retry_after

    timestamps.append(now)
    remaining = max(0, limit - len(timestamps))
    return True, remaining, 0


async def _consume_redis(
    bucket_key: str, limit: int, window_seconds: int
) -> tuple[bool, int, int] | None:
    """Dùng Redis fixed-window counter nếu client sẵn sàng; trả None nếu lỗi để fallback."""
    global _redis_unavailable_until
    if time.monotonic() < _redis_unavailable_until:
        return None
    client = get_redis_client()
    if client is None:
        return None
    try:
        count = int(await client.incr(bucket_key))
        if count == 1:
            await client.expire(bucket_key, window_seconds)
        if count > limit:
            ttl = int(await client.ttl(bucket_key))
            retry_after = ttl if ttl > 0 else window_seconds
            return False, 0, retry_after
        remaining = max(0, limit - count)
        return True, remaining, 0
    except Exception as exc:
        _redis_unavailable_until = time.monotonic() + REDIS_RETRY_COOLDOWN_SECONDS
        logger.warning("Redis rate limiter unavailable, falling back to in-memory: %s", exc)
        return None


async def auth_rate_limit(request: Request, response: Response) -> None:
    """
    FastAPI Dependency giới hạn tần suất gọi API xác thực (mặc định 10 req/phút/IP/endpoint).
    Trả về HTTP 429 Too Many Requests kèm Retry-After khi vượt ngưỡng.
    """
    limit = settings.RATE_LIMIT_AUTH_PER_MINUTE
    window = AUTH_RATE_LIMIT_WINDOW_SECONDS
    client_ip = extract_client_ip(request)
    bucket_key = f"rate_limit:auth:{client_ip}:{request.url.path}"

    redis_result = await _consume_redis(bucket_key, limit, window)
    if redis_result is not None:
        allowed, remaining, retry_after = redis_result
    else:
        allowed, remaining, retry_after = _consume_in_memory(bucket_key, limit, window)

    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Quá nhiều yêu cầu xác thực. Vui lòng thử lại sau.",
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )

    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-RateLimit-Remaining"] = str(remaining)
