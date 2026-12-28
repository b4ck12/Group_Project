"""Regression tests for Round 15 Issue 81 — Sync `start_date`/`end_date` into `prep_state.availableWindow`."""

from __future__ import annotations

from datetime import date
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.ai_agents.persistence import AgentPlanPersistenceService
from app.ai_agents.state import AgentState
from app.core.database import Base
from app.models.event import Event
from app.models.room_state import RoomLiveState


@pytest.mark.asyncio
async def test_issue_81_sync_confirmed_facts_populates_available_window_from_dates():
    """sync_confirmed_facts_to_room derives prep['availableWindow'] from start_date/end_date when omitted, and preserves explicit available_window."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        execution_options={"schema_translate_map": {"core": None, "checkpoints": None}},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ev_id = str(uuid.uuid4())
    async with session_factory() as db:
        db.add(Event(id=ev_id, name="Tam Đảo", destination=None))
        db.add(RoomLiveState(id=str(uuid.uuid4()), event_id=ev_id, invite_code="TEST81", prep_state_json={}))
        await db.commit()

    try:
        # 1. Same-year date range with NO explicit available_window -> "28/12 – 29/12/2026"
        state_same_year = AgentState(
            event_id=ev_id,
            destination="Tam Đảo",
            start_date=date(2026, 12, 28),
            end_date=date(2026, 12, 29),
            user_desires={
                "last_updated_facts": {
                    "destination": "Tam Đảo",
                    "start_date": "2026-12-28",
                    "end_date": "2026-12-29",
                }
            },
        )
        async with session_factory() as db:
            prep1 = await AgentPlanPersistenceService.sync_confirmed_facts_to_room(
                db, ev_id, state_same_year
            )
            assert prep1 is not None
            assert prep1["availableWindow"] == "28/12 – 29/12/2026"

        # 2. Cross-year date range updated without new available_window -> "28/12/2026 – 02/01/2027"
        state_cross_year = AgentState(
            event_id=ev_id,
            destination="Tam Đảo",
            start_date=date(2026, 12, 28),
            end_date=date(2027, 1, 2),
            user_desires={
                "last_updated_facts": {
                    "start_date": "2026-12-28",
                    "end_date": "2027-01-02",
                }
            },
        )
        async with session_factory() as db:
            prep2 = await AgentPlanPersistenceService.sync_confirmed_facts_to_room(
                db, ev_id, state_cross_year
            )
            assert prep2 is not None
            assert prep2["availableWindow"] == "28/12/2026 – 02/01/2027"

        # 3. Single-day trip -> "05/01/2027"
        state_single = AgentState(
            event_id=ev_id,
            destination="Tam Đảo",
            start_date=date(2027, 1, 5),
            end_date=date(2027, 1, 5),
            user_desires={"last_updated_facts": {"start_date": "2027-01-05"}},
        )
        async with session_factory() as db:
            prep3 = await AgentPlanPersistenceService.sync_confirmed_facts_to_room(
                db, ev_id, state_single
            )
            assert prep3 is not None
            assert prep3["availableWindow"] == "05/01/2027"

        # 4. Explicit available_window is preserved verbatim
        state_explicit = AgentState(
            event_id=ev_id,
            destination="Tam Đảo",
            start_date=date(2026, 12, 28),
            end_date=date(2026, 12, 29),
            user_desires={
                "available_window": "Sáng mai đi · 28/12 – 29/12/2026",
                "last_updated_facts": {
                    "start_date": "2026-12-28",
                    "end_date": "2026-12-29",
                    "available_window": "Sáng mai đi · 28/12 – 29/12/2026",
                },
            },
        )
        async with session_factory() as db:
            prep4 = await AgentPlanPersistenceService.sync_confirmed_facts_to_room(
                db, ev_id, state_explicit
            )
            assert prep4 is not None
            assert prep4["availableWindow"] == "Sáng mai đi · 28/12 – 29/12/2026"

            rls = (
                await db.execute(select(RoomLiveState).where(RoomLiveState.event_id == ev_id))
            ).scalar_one()
            assert rls.prep_state_json["availableWindow"] == "Sáng mai đi · 28/12 – 29/12/2026"
    finally:
        await engine.dispose()
