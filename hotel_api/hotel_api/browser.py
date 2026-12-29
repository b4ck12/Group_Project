"""Shared headless browser runtime (CloakBrowser + Playwright fallback) for browser-based providers.

All browser dependencies (`cloakbrowser`, `playwright`) are lazy-imported inside functions so that
importing `hotel_api` and using HTTP-only providers (`google_hotels`, `agoda`, `airbnb`, `trip_com`)
never requires any browser package to be installed.
"""
from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
import os
from pathlib import Path
import re
from typing import Any, AsyncIterator, Iterator, Literal, Optional

from pydantic import BaseModel, Field

BrowserEngine = Literal["auto", "cloakbrowser", "playwright"]

DEFAULT_DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class BrowserConfig(BaseModel):
    """Configuration for headless browser providers (Traveloka, Booking, Expedia, Hotels.com, TripAdvisor, AgodaBrowser)."""

    engine: BrowserEngine = Field(
        default="auto",
        description="'auto' prefers CloakBrowser when installed & licensed, falling back to Playwright.",
    )
    headless: bool = True
    humanize: bool = True
    license_key: Optional[str] = Field(
        default=None,
        description="CloakBrowser license key. If None, reads CLOAKBROWSER_LICENSE_KEY from environment or env_file.",
    )
    cache_dir: Optional[str] = Field(
        default=None,
        description="Optional CloakBrowser binary cache directory (sets CLOAKBROWSER_CACHE_DIR).",
    )
    env_file: Optional[str] = Field(
        default=None,
        description="Optional path to a .env file containing CLOAKBROWSER_LICENSE_KEY.",
    )
    proxy: Optional[str] = Field(
        default=None,
        description="Optional proxy URL passed to browser launch/context (e.g. http://user:pass@host:port).",
    )
    viewport_width: int = Field(default=1366, ge=320)
    viewport_height: int = Field(default=900, ge=240)
    timeout_ms: int = Field(default=45000, ge=5000)
    max_concurrent_tabs: int = Field(default=4, ge=1, le=16)
    max_browser_sessions: int = Field(
        default=1,
        ge=1,
        le=16,
        description="Max concurrent headless browser sessions in AsyncHotelClient (1 = safe for CloakBrowser free tier)",
    )

    def viewport(self) -> dict[str, int]:
        return {"width": self.viewport_width, "height": self.viewport_height}


def _read_key_from_dotenv(env_path: Path, key_name: str = "CLOAKBROWSER_LICENSE_KEY") -> str:
    if not env_path.is_file():
        return ""
    try:
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == key_name:
                return v.strip().strip('"').strip("'")
    except OSError:
        return ""
    return ""


def resolve_cloakbrowser_license_key(config: Optional[BrowserConfig] = None) -> Optional[str]:
    """Resolve CloakBrowser license key from config, environment, or .env file."""
    if config and config.license_key and config.license_key.strip():
        return config.license_key.strip()

    env_val = os.environ.get("CLOAKBROWSER_LICENSE_KEY", "").strip()
    if env_val:
        return env_val

    candidates: list[Path] = []
    if config and config.env_file:
        candidates.append(Path(config.env_file))
    candidates.append(Path.cwd() / ".env")

    for candidate in candidates:
        found = _read_key_from_dotenv(candidate)
        if found:
            return found
    return None


def _prepare_cloakbrowser_env(config: BrowserConfig) -> None:
    if config.cache_dir:
        cache_path = Path(config.cache_dir)
        cache_path.mkdir(parents=True, exist_ok=True)
        os.environ["CLOAKBROWSER_CACHE_DIR"] = str(cache_path)


def _select_engine(config: BrowserConfig) -> tuple[Literal["cloakbrowser", "playwright"], Optional[str]]:
    """Determine which browser engine to launch and return (engine, license_key)."""
    license_key = resolve_cloakbrowser_license_key(config)

    if config.engine == "cloakbrowser":
        if not license_key:
            raise RuntimeError(
                "CloakBrowser requires a license key. Pass BrowserConfig(license_key=...) "
                "or set CLOAKBROWSER_LICENSE_KEY in your environment / .env file."
            )
        return "cloakbrowser", license_key

    if config.engine == "playwright":
        return "playwright", None

    # engine == "auto": prefer CloakBrowser if installed and license key is present
    if license_key:
        try:
            import importlib.util

            if importlib.util.find_spec("cloakbrowser") is not None:
                return "cloakbrowser", license_key
        except Exception:
            pass
    return "playwright", None


@contextmanager
def launch_sync_browser(
    config: Optional[BrowserConfig] = None,
    *,
    require_cloakbrowser: bool = False,
) -> Iterator[Any]:
    """Context manager launching a synchronous headless browser (CloakBrowser or Playwright)."""
    cfg = config or BrowserConfig()
    if require_cloakbrowser and cfg.engine == "auto":
        cfg = cfg.model_copy(update={"engine": "cloakbrowser"})

    engine, license_key = _select_engine(cfg)

    if engine == "cloakbrowser":
        _prepare_cloakbrowser_env(cfg)
        try:
            from cloakbrowser import launch
        except ImportError as exc:
            raise RuntimeError(
                "CloakBrowser is not installed. Install with: pip install 'hotel-api[browser]' "
                "or pip install cloakbrowser"
            ) from exc

        kwargs: dict[str, Any] = {
            "headless": cfg.headless,
            "humanize": cfg.humanize,
            "license_key": license_key,
        }
        if cfg.proxy:
            kwargs["proxy"] = {"server": cfg.proxy}
        browser = launch(**kwargs)
        try:
            yield browser
        finally:
            browser.close()
        return

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Headless browser provider requires 'cloakbrowser' or 'playwright'. "
            "Install with: pip install 'hotel-api[browser]' (or 'hotel-api[booking]' && playwright install chromium)"
        ) from exc

    with sync_playwright() as p:
        launch_kwargs: dict[str, Any] = {"headless": cfg.headless}
        if cfg.proxy:
            launch_kwargs["proxy"] = {"server": cfg.proxy}
        browser = p.chromium.launch(**launch_kwargs)
        try:
            yield browser
        finally:
            browser.close()


@asynccontextmanager
async def launch_async_browser(
    config: Optional[BrowserConfig] = None,
    *,
    require_cloakbrowser: bool = False,
) -> AsyncIterator[Any]:
    """Async context manager launching a shared headless browser session for multi-tab parallelism."""
    cfg = config or BrowserConfig()
    if require_cloakbrowser and cfg.engine == "auto":
        cfg = cfg.model_copy(update={"engine": "cloakbrowser"})

    engine, license_key = _select_engine(cfg)

    if engine == "cloakbrowser":
        _prepare_cloakbrowser_env(cfg)
        try:
            from cloakbrowser import launch_async
        except ImportError as exc:
            raise RuntimeError(
                "CloakBrowser is not installed. Install with: pip install 'hotel-api[browser]' "
                "or pip install cloakbrowser"
            ) from exc

        kwargs: dict[str, Any] = {
            "headless": cfg.headless,
            "humanize": cfg.humanize,
            "license_key": license_key,
        }
        if cfg.proxy:
            kwargs["proxy"] = {"server": cfg.proxy}
        browser = await launch_async(**kwargs)
        try:
            yield browser
        finally:
            await browser.close()
        return

    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Headless browser provider requires 'cloakbrowser' or 'playwright'. "
            "Install with: pip install 'hotel-api[browser]' (or 'hotel-api[booking]' && playwright install chromium)"
        ) from exc

    async with async_playwright() as p:
        launch_kwargs: dict[str, Any] = {"headless": cfg.headless}
        if cfg.proxy:
            launch_kwargs["proxy"] = {"server": cfg.proxy}
        browser = await p.chromium.launch(**launch_kwargs)
        try:
            yield browser
        finally:
            await browser.close()


def detect_captcha(html: str) -> Optional[str]:
    """Detect common anti-bot CAPTCHA walls in rendered HTML."""
    low = (html or "").lower()
    if "geo.captcha-delivery.com" in low or "ct.captcha-delivery.com" in low:
        return "DataDome"
    if "cf-turnstile" in low or "challenge-platform" in low:
        return "Cloudflare"
    if "px-captcha" in low or "perimeterx" in low:
        return "PerimeterX"
    return None


def parse_price_number(text: Optional[str]) -> Optional[float]:
    """Parse formatted price strings like '1.250.000 ₫', 'VND 421.200', '$125.50' into float."""
    if not text:
        return None
    cleaned = re.sub(r"[^\d.,]", "", text)
    if not cleaned:
        return None
    if "." in cleaned and "," not in cleaned:
        parts = cleaned.split(".")
        if len(parts[-1]) == 3:
            cleaned = cleaned.replace(".", "")
    elif "," in cleaned and "." not in cleaned:
        parts = cleaned.split(",")
        if len(parts[-1]) == 3:
            cleaned = cleaned.replace(",", "")
        else:
            cleaned = cleaned.replace(",", ".")
    else:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_vnd_int(text: Optional[str]) -> Optional[int]:
    """Extract integer VND amount from display text (e.g. '1.250.000 ₫' -> 1250000)."""
    if not text:
        return None
    digits = re.sub(r"[^\d]", "", text)
    if not digits:
        return None
    try:
        return int(digits)
    except ValueError:
        return None
