"""Thread-safe in-memory TTL cache for production web backends."""
from __future__ import annotations

from collections import OrderedDict
import threading
import time
from typing import Any, Optional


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
