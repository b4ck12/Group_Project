"""Test suite configuration."""
import datetime as dt
import pytest


@pytest.fixture
def future_dates() -> tuple[str, str]:
    """Return a deterministic future check-in / check-out pair (2 nights)."""
    start = dt.date.today() + dt.timedelta(days=20)
    end = start + dt.timedelta(days=2)
    return start.isoformat(), end.isoformat()
