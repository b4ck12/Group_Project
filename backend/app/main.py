from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from app.core.config import settings
from app.core.redis import init_redis_pool, close_redis_pool
from app.core.redis_events import redis_pubsub_listener
from app.core.http_client import init_http_client, close_http_client
from app.api import healthz
from app.api.v1 import (
    admin,
    auth,
    chat,
    checklist,
    events,
    export,
    friends,
    invitations,
    memories,
    places,
    plans,
    room_state,
    votes,
    ai,
    users,
    utils,
    ws,
)
from starlette.middleware.trustedhost import TrustedHostMiddleware
from app.core.middleware import SecurityHeadersMiddleware
from app.core.telemetry import TracingMiddleware, setup_telemetry, shutdown_telemetry

setup_telemetry()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Quản lý vòng đời khởi tạo và dọn dẹp tài nguyên (OTel, Redis, Pub/Sub Listener, HTTPX Client)."""
    # Startup
    setup_telemetry()
    if (settings.DATABASE_URL or "").startswith("sqlite") or not settings.DATABASE_URL:
        from app.core.database import engine
        from app.models.base import Base
        import app.models  # noqa: F401
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    await init_redis_pool()
    await redis_pubsub_listener.start()
    await init_http_client()
    yield
    # Shutdown
    await redis_pubsub_listener.stop()
    await close_redis_pool()
    await close_http_client()
    shutdown_telemetry()


app = FastAPI(
    title="TripMateAI",
    version="1.0.0",
    lifespan=lifespan,
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Đảm bảo mọi lỗi 500 đều trả về JSON gọn gàng, không lộ câu lệnh SQLAlchemy/SQL thô."""
    logging.getLogger("tripmate.error").exception(
        "Unhandled error on %s %s: %s", request.method, request.url.path, exc
    )
    if isinstance(exc, SQLAlchemyError) or settings.ENVIRONMENT.lower() == "production":
        detail = "Máy chủ gặp sự cố khi xử lý dữ liệu (HTTP 500). Vui lòng thử lại sau."
    else:
        detail = f"Lỗi máy chủ ({type(exc).__name__}): {str(exc) or 'Không xác định'}"
    return JSONResponse(status_code=500, content={"detail": detail})

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "X-Request-ID"],
)

app.add_middleware(
    SecurityHeadersMiddleware,
    enable_hsts=settings.ENVIRONMENT.lower() == "production",
)

app.add_middleware(TracingMiddleware)

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=settings.allowed_hosts_list,
)

app.include_router(auth.router, prefix="/api/v1")
app.include_router(users.router, prefix="/api/v1")
app.include_router(events.router, prefix="/api/v1")
app.include_router(checklist.router, prefix="/api/v1")
app.include_router(chat.router, prefix="/api/v1")
app.include_router(invitations.router, prefix="/api/v1")
app.include_router(places.router, prefix="/api/v1")
app.include_router(plans.router, prefix="/api/v1")
app.include_router(votes.router, prefix="/api/v1")
app.include_router(ai.router, prefix="/api/v1")
app.include_router(utils.router, prefix="/api/v1")
app.include_router(export.router, prefix="/api/v1")
app.include_router(friends.router, prefix="/api/v1")
app.include_router(memories.router, prefix="/api/v1")
app.include_router(room_state.router, prefix="/api/v1")
app.include_router(admin.router, prefix="/api/v1")
app.include_router(ws.router, prefix="/api/v1")
app.include_router(healthz.router)


@app.get("/")
def root():
    return {"status": "ok"}
