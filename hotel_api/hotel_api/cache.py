"""Thread-safe in-memory TTL cache for production web backends."""
from __future__ import annotations

from collections import OrderedDict
import pickle
import threading
import time
from typing import Any, Optional, Protocol, runtime_checkable


@runtime_checkable
class CacheBackend(Protocol):
    """Pluggable cache protocol implemented by TTLCache, RedisCache, or custom backends."""

    def get(self, key: str) -> Optional[Any]: ...
    def set(self, key: str, value: Any, ttl: Optional[float] = None) -> None: ...
    def clear(self) -> None: ...


class TTLCache:
    """Thread-safe bounded in-memory TTL cache."""

    def __init__(self, default_ttl: float = 300.0, max_size: int = 512):
        self.default_ttl = default_ttl
        self.max_size = max_size
        self._lock = threading.RLock()
        self._store: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def get(self, key: str) -> Optional[Any]:
        if self.default_ttl <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if now >= expires_at:
                self._store.pop(key, None)
                return None
            self._store.move_to_end(key)
            return value

    def set(self, key: str, value: Any, ttl: Optional[float] = None) -> None:
        effective_ttl = self.default_ttl if ttl is None else ttl
        if effective_ttl <= 0 or self.max_size <= 0:
            return
        expires_at = time.monotonic() + effective_ttl
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = (expires_at, value)
            while len(self._store) > self.max_size:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


class RedisCache:
    """Optional Redis-backed cache for multi-worker FastAPI/Django deployments (lazy-imports `redis`)."""

    def __init__(
        self,
        url: str = "redis://localhost:6379/0",
        *,
        default_ttl: float = 300.0,
        prefix: str = "hotel_api:",
    ):
        try:
            import redis
        except ImportError as exc:
            raise RuntimeError(
                "RedisCache requires the 'redis' package. Install with: pip install redis"
            ) from exc
        self.default_ttl = default_ttl
        self.prefix = prefix
        self._client = redis.Redis.from_url(url)

    def _k(self, key: str) -> str:
        return f"{self.prefix}{key}"

    def get(self, key: str) -> Optional[Any]:
        raw = self._client.get(self._k(key))
        if raw is None:
            return None
        try:
            return pickle.loads(raw)
        except Exception:
            return None

    def set(self, key: str, value: Any, ttl: Optional[float] = None) -> None:
        effective_ttl = self.default_ttl if ttl is None else ttl
        if effective_ttl <= 0:
            return
        self._client.setex(self._k(key), int(max(1, round(effective_ttl))), pickle.dumps(value))

    def clear(self) -> None:
        keys = list(self._client.scan_iter(match=f"{self.prefix}*"))
        if keys:
            self._client.delete(*keys)
