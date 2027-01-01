"""
Unit Tests for TASK-403: Token & Latency Metrics Logger.
Owner: Ta Quang Huy (Backend Core Dev).

Covers:
- LatencyTracker: mark_first_token() records ttft_ms once; finish() records total_duration_ms >= ttft_ms
- MetricsLogger.log_agent_metrics: persists AgentLog with synced duration_ms, clamps negatives
- MetricsLogger.log_agent_metrics: fault-tolerant rollback & returns None on DB errors
- MetricsLogger.get_event_metrics_summary: aggregates counts/sums/avgs and handles empty events
"""

from decimal import Decimal
import time
from unittest.mock import AsyncMock, MagicMock
import pytest

from app.models.log import AgentLog
from app.services.metrics_logger import LatencyTracker, MetricsLogger


def test_latency_tracker_records_first_token_only_once_and_total_duration():
    """mark_first_token() locks ttft_ms on first call; finish() captures total_duration_ms."""
    tracker = LatencyTracker()
    assert tracker.ttft_ms is None

    time.sleep(0.015)
    first_ttft = tracker.mark_first_token()
    assert first_ttft >= 10
    assert tracker.ttft_ms == first_ttft

    time.sleep(0.015)
    second_call = tracker.mark_first_token()
    # Must NOT overwrite the first token's timestamp
    assert second_call == first_ttft

    total_ms = tracker.finish()
    assert total_ms >= first_ttft
    assert tracker.total_duration_ms == total_ms


@pytest.mark.asyncio
async def test_log_agent_metrics_persists_all_fields():
    """log_agent_metrics inserts AgentLog with all telemetry fields and synced duration_ms."""
    mock_db = MagicMock()
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock()
    mock_db.rollback = AsyncMock()

    entry = await MetricsLogger.log_agent_metrics(
        mock_db,
        agent_name="macro_planner",
        input_tokens=1250,
        cached_input_tokens=1000,
        output_tokens=840,
        llm_calls=3,
        step_metrics=[{"step": 1, "in": 1250, "hit": 1000, "miss": 250, "hit_pct": 80.0, "out": 840}],
        ttft_ms=780,
        total_duration_ms=4200,
        status="SUCCESS",
        user_id="user_huy",
        event_id="evt_403_1",
        plan_id="pln_v1",
    )

    assert isinstance(entry, AgentLog)
    assert entry.agent_name == "macro_planner"
    assert entry.llm_calls == 3
    assert entry.input_tokens == 1250
    assert entry.cached_input_tokens == 1000
    assert entry.uncached_input_tokens == 250
    assert entry.cache_hit_pct == 80.0
    assert entry.cache_miss_pct == 20.0
    assert entry.output_tokens == 840
    assert entry.ttft_ms == 780
    assert entry.total_duration_ms == 4200
    assert entry.duration_ms == 4200
    assert entry.step_metrics_json == [
        {"step": 1, "in": 1250, "hit": 1000, "miss": 250, "hit_pct": 80.0, "out": 840}
    ]
    assert entry.status == "SUCCESS"
    assert entry.event_id == "evt_403_1"
    mock_db.add.assert_called_once_with(entry)
    mock_db.commit.assert_awaited_once()
    mock_db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_log_agent_metrics_clamps_negative_values():
    """Negative token/latency values are safely clamped to 0."""
    mock_db = MagicMock()
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock()

    entry = await MetricsLogger.log_agent_metrics(
        mock_db,
        agent_name="chat_qa",
        input_tokens=-50,
        cached_input_tokens=-10,
        output_tokens=-10,
        llm_calls=-2,
        ttft_ms=-5,
        total_duration_ms=-100,
        status="ERROR",
    )

    assert entry is not None
    assert entry.llm_calls == 0
    assert entry.input_tokens == 0
    assert entry.cached_input_tokens == 0
    assert entry.uncached_input_tokens == 0
    assert entry.cache_hit_pct == 0.0
    assert entry.cache_miss_pct == 0.0
    assert entry.output_tokens == 0
    assert entry.ttft_ms == 0
    assert entry.total_duration_ms == 0
    assert entry.duration_ms == 0


@pytest.mark.asyncio
async def test_log_agent_metrics_graceful_on_db_error():
    """DB failures during telemetry logging trigger rollback and return None without raising."""
    mock_db = MagicMock()
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock(side_effect=RuntimeError("DB connection lost"))
    mock_db.rollback = AsyncMock()

    entry = await MetricsLogger.log_agent_metrics(
        mock_db,
        agent_name="macro_planner",
        input_tokens=500,
        output_tokens=200,
        ttft_ms=300,
        total_duration_ms=1200,
    )

    assert entry is None
    mock_db.rollback.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_event_metrics_summary_aggregates_and_handles_empty():
    """get_event_metrics_summary returns formatted aggregates and handles empty rooms cleanly."""
    mock_db = MagicMock()

    populated_res = MagicMock()
    populated_res.one.return_value = (3, 3000, 2400, 1500, Decimal("620.556"), Decimal("3400.251"))

    empty_res = MagicMock()
    empty_res.one.return_value = (0, 0, 0, 0, None, None)

    mock_db.execute = AsyncMock(side_effect=[populated_res, empty_res])

    summary = await MetricsLogger.get_event_metrics_summary(mock_db, "evt_403_1")
    assert summary == {
        "event_id": "evt_403_1",
        "total_calls": 3,
        "total_input_tokens": 3000,
        "total_cached_input_tokens": 2400,
        "total_uncached_input_tokens": 600,
        "cache_hit_pct": 80.0,
        "cache_miss_pct": 20.0,
        "total_output_tokens": 1500,
        "avg_ttft_ms": 620.56,
        "avg_total_duration_ms": 3400.25,
    }

    empty_summary = await MetricsLogger.get_event_metrics_summary(mock_db, "evt_empty")
    assert empty_summary == {
        "event_id": "evt_empty",
        "total_calls": 0,
        "total_input_tokens": 0,
        "total_cached_input_tokens": 0,
        "total_uncached_input_tokens": 0,
        "cache_hit_pct": 0.0,
        "cache_miss_pct": 0.0,
        "total_output_tokens": 0,
        "avg_ttft_ms": None,
        "avg_total_duration_ms": 0.0,
    }
