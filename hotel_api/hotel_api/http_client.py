"""Thread-safe curl_cffi HTTP client wrapper (zero Playwright dependency)."""
from __future__ import annotations

import threading
import time
from typing import Any, Optional

from curl_cffi import requests

DEFAULT_HEADERS = {
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
}

_RETRY_STATUSES = {429, 502, 503, 504}


class HttpClient:
    """Thread-safe HTTP client using one isolated curl_cffi Session per thread."""

    def __init__(
        self,
        timeout: float = 25.0,
        impersonate: str = "chrome",
        proxy: Optional[str] = None,
        max_retries: int = 1,
    ):
        self.timeout = timeout
        self.impersonate = impersonate
        self.proxies = {"http": proxy, "https": proxy} if proxy else None
        self.max_retries = max(0, max_retries)
        self._local = threading.local()
        self._sessions_lock = threading.Lock()
        self._all_sessions: list[requests.Session] = []

    @property
    def session(self) -> requests.Session:
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session(impersonate=self.impersonate)
            self._local.session = sess
            with self._sessions_lock:
                self._all_sessions.append(sess)
        return sess

    def _request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self.session.request(method, url, **kwargs)
                if resp.status_code in _RETRY_STATUSES and attempt < self.max_retries:
                    time.sleep(0.6 * (attempt + 1))
                    continue
                return resp
            except Exception as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def get(
        self,
        url: str,
        *,
        params: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> requests.Response:
        merged = {**DEFAULT_HEADERS, **(headers or {})}
        return self._request(
            "GET",
            url,
            params=params,
            headers=merged,
            proxies=self.proxies,
            timeout=timeout or self.timeout,
            allow_redirects=True,
        )

    def post(
        self,
        url: str,
        *,
        json: Optional[Any] = None,
        data: Optional[Any] = None,
        params: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> requests.Response:
        merged = {**DEFAULT_HEADERS, **(headers or {})}
        return self._request(
            "POST",
            url,
            json=json,
            data=data,
            params=params,
            headers=merged,
            proxies=self.proxies,
            timeout=timeout or self.timeout,
            allow_redirects=True,
        )

    def close(self) -> None:
        with self._sessions_lock:
            for sess in self._all_sessions:
                try:
                    sess.close()
                except Exception:
                    pass
            self._all_sessions.clear()
        if hasattr(self._local, "session"):
            delattr(self._local, "session")
