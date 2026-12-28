"""Lightweight curl_cffi HTTP client wrapper (zero Playwright dependency)."""
from __future__ import annotations

from typing import Any, Optional

from curl_cffi import requests


DEFAULT_HEADERS = {
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
}


class HttpClient:
    """Reusable HTTP session using browser TLS impersonation via curl_cffi."""

    def __init__(self, timeout: float = 25.0, impersonate: str = "chrome", proxy: Optional[str] = None):
        self.timeout = timeout
        self.impersonate = impersonate
        self.proxies = {"http": proxy, "https": proxy} if proxy else None
        self._session = requests.Session(impersonate=impersonate)

    def get(
        self,
        url: str,
        *,
        params: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> requests.Response:
        merged = {**DEFAULT_HEADERS, **(headers or {})}
        return self._session.get(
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
        return self._session.post(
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
        self._session.close()
