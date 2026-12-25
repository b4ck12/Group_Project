import pytest

from app.core.config import settings


@pytest.fixture(autouse=True)
def _disable_live_smtp_during_tests(monkeypatch: pytest.MonkeyPatch):
    """Ngăn pytest đọc SMTP thật từ local .env gửi mail ra ngoài tới các email giả (@tripmate.ai)."""
    monkeypatch.setattr(settings, "SMTP_USER", "")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "")
