"""
Nền tảng SQLAlchemy async cho toàn bộ project:
- Base: mọi model (User, Event, Plan...) đều kế thừa từ đây, để Alembic quét được hết bảng.
- engine: kết nối thật tới Postgres, chỉ tạo 1 lần duy nhất, dùng chung toàn app.
- AsyncSessionLocal: factory tạo session (1 phiên làm việc với DB) cho mỗi request.

"""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.telemetry import instrument_sqlalchemy_engine

from app.models.base import Base

def is_supavisor_transaction_pooler(database_url: str) -> bool:
    """Detect Supabase Supavisor Transaction Mode pooler (port 6543)."""
    lowered = (database_url or "").lower()
    return ":6543" in lowered or "pooler.supabase.com" in lowered


def build_async_engine_connect_args(database_url: str) -> dict[str, int]:
    """Disable asyncpg prepared-statement caches under Supavisor Transaction Mode."""
    if is_supavisor_transaction_pooler(database_url):
        return {
            "statement_cache_size": 0,
            "prepared_statement_cache_size": 0,
        }
    return {}


_is_sqlite = (settings.DATABASE_URL or "").startswith("sqlite")
_engine_kwargs: dict = {
    "echo": settings.ENVIRONMENT == "development",
    "future": True,
}
if _is_sqlite:
    _engine_kwargs["execution_options"] = {"schema_translate_map": {"core": None, "checkpoints": None}}
else:
    _engine_kwargs.update(
        {
            "pool_size": 15,
            "max_overflow": 5,
            "pool_recycle": 300,
            "pool_pre_ping": True,
            "connect_args": build_async_engine_connect_args(settings.DATABASE_URL),
        }
    )

# echo=True: in ra toàn bộ câu SQL thật khi chạy — hữu ích lúc dev để debug,
# nên tắt (echo=False) khi deploy production vì log sẽ rất nhiều.
engine = create_async_engine(
    settings.DATABASE_URL or "sqlite+aiosqlite:///./tripmate_dev.db",
    **_engine_kwargs,
)
instrument_sqlalchemy_engine(engine)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,  # tránh lỗi truy cập object sau khi đã commit
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    Dùng trong route: `db: AsyncSession = Depends(get_db)`.
    yield thay vì return để FastAPI tự đóng session lại sau khi trả response,
    kể cả khi route đó bị lỗi giữa chừng (nhờ try/finally).
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
