"""Unit tests for TASK-309 AgentCheckpoint model, migration, Supavisor config, and Async DAL."""

from datetime import date, datetime, timezone
from decimal import Decimal
import importlib.util
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from sqlalchemy import UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql.dml import Delete, Update
from sqlalchemy.sql.selectable import Select

from app.ai_agents.dal import (
    AgentCheckpointDAL,
    CheckpointNotFoundError,
)
from app.ai_agents.schemas import build_budget_breakdown
from app.ai_agents.state import (
    AgentMessageDTO,
    AgentPhase,
    AgentState,
    DailyThemeDTO,
    PlaceStopDTO,
    TransitInfoDTO,
)
from app.core.database import (
    build_async_engine_connect_args,
    is_supavisor_transaction_pooler,
)
from app.models.checkpoint import AgentCheckpoint
from app.models.enums import (
    BudgetTier,
    EventScope,
    StopCategory,
    TimeSlot,
)
from app.schemas.consensus import BackupOption, CandidateOption


class _FakeScalarResult:
    def __init__(self, rows: List[AgentCheckpoint]) -> None:
        self._rows = rows

    def all(self) -> List[AgentCheckpoint]:
        return list(self._rows)


class _FakeExecuteResult:
    def __init__(
        self,
        *,
        scalar_value: Any = None,
        rows: Optional[List[AgentCheckpoint]] = None,
        rowcount: int = 0,
    ) -> None:
        self._scalar_value = scalar_value
        self._rows = rows or []
        self.rowcount = rowcount

    def scalar_one_or_none(self) -> Any:
        return self._scalar_value

    def scalars(self) -> _FakeScalarResult:
        return _FakeScalarResult(self._rows)


class _InMemoryCheckpointStore:
    def __init__(self) -> None:
        self.rows: List[AgentCheckpoint] = []


class _FakeAsyncSession:
    """Minimal AsyncSession double supporting AgentCheckpoint DAL SQL statements."""

    def __init__(self, store: _InMemoryCheckpointStore) -> None:
        self.store = store
        self.commit_count = 0
        self.flush_count = 0
        self.rollback_count = 0

    async def __aenter__(self) -> "_FakeAsyncSession":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    def add(self, obj: AgentCheckpoint) -> None:
        self.store.rows.append(obj)

    async def flush(self) -> None:
        self.flush_count += 1

    async def commit(self) -> None:
        self.commit_count += 1

    async def rollback(self) -> None:
        self.rollback_count += 1

    @staticmethod
    def _extract_event_id_and_version(stmt: Any) -> Dict[str, Any]:
        compiled = stmt.compile()
        params = dict(compiled.params)
        extracted: Dict[str, Any] = {}
        for key, value in params.items():
            if key.startswith("event_id"):
                extracted["event_id"] = value
            elif key.startswith("version"):
                extracted["version"] = value
        return extracted

    async def execute(self, stmt: Any) -> _FakeExecuteResult:
        if isinstance(stmt, Select):
            sql = str(stmt).lower()
            filters = self._extract_event_id_and_version(stmt)
            event_id = filters.get("event_id")
            matching = [r for r in self.store.rows if r.event_id == event_id]

            if "max(" in sql:
                max_ver = max((r.version for r in matching), default=None)
                return _FakeExecuteResult(scalar_value=max_ver)

            if "version" in filters:
                matching = [r for r in matching if r.version == filters["version"]]

            matching.sort(key=lambda r: r.version, reverse=True)
            limit = stmt._limit_clause
            if limit is not None and hasattr(limit, "value") and limit.value is not None:
                matching = matching[: int(limit.value)]
            return _FakeExecuteResult(
                scalar_value=matching[0] if matching else None,
                rows=matching,
            )

        if isinstance(stmt, Update):
            filters = self._extract_event_id_and_version(stmt)
            event_id = filters.get("event_id")
            updated = 0
            for row in self.store.rows:
                if row.event_id == event_id and row.is_latest:
                    row.is_latest = False
                    updated += 1
            return _FakeExecuteResult(rowcount=updated)

        if isinstance(stmt, Delete):
            filters = self._extract_event_id_and_version(stmt)
            event_id = filters.get("event_id")
            before = len(self.store.rows)
            self.store.rows = [r for r in self.store.rows if r.event_id != event_id]
            return _FakeExecuteResult(rowcount=before - len(self.store.rows))

        raise NotImplementedError(f"Unsupported statement in fake session: {type(stmt)}")


def _sample_state(
    event_id: str = "evt_309",
    *,
    phase: AgentPhase = AgentPhase.MACRO_PLANNING,
    macro_locked: bool = False,
    final_locked: bool = False,
    step_count: int = 2,
) -> AgentState:
    breakdown = build_budget_breakdown(
        total_budget=Decimal("16000000"),
        scope=EventScope.VACATION,
        transit_mode="FLIGHT",
    )
    return AgentState(
        event_id=event_id,
        phase=phase,
        step_count=step_count,
        macro_locked=macro_locked,
        final_locked=final_locked,
        scope=EventScope.VACATION,
        destination="Đà Nẵng",
        start_date=date(2026, 12, 18),
        end_date=date(2026, 12, 20),
        group_size=4,
        budget_tier=BudgetTier.MODERATE,
        transit_info=TransitInfoDTO(
            is_prebooked=False,
            transit_mode="FLIGHT",
            carrier_hint="Vietnam Airlines",
            origin_city="HAN",
            destination_city="DAD",
            roundtrip_cost_per_person=Decimal("1200000"),
            total_transit_cost=breakdown.intercity_transit_budget,
        ),
        budget_breakdown=breakdown,
        running_cost=Decimal("5200000"),
        daily_themes=[
            DailyThemeDTO(day=1, theme="Biển Mỹ Khê & Hải sản"),
            DailyThemeDTO(day=2, theme="Sơn Trà & Cafe"),
            DailyThemeDTO(day=3, theme="Chợ Hàn & Mua sắm"),
        ],
        plan_stops=[
            PlaceStopDTO(
                day_number=1,
                stop_date=date(2026, 12, 18),
                time_slot=TimeSlot.MORNING,
                order_index=1,
                start_time=datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc),
                end_time=datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc),
                duration_minutes=90,
                place_name="Bếp Cuốn Đà Nẵng",
                place_ref_id="ChIJ_dn_bep_cuon",
                address="31-33 Trần Bạch Đằng, Đà Nẵng",
                category=StopCategory.RESTAURANT,
                lat=16.0518,
                lng=108.2452,
                price_level=2,
                estimated_cost=Decimal("680000"),
                cost_per_person=Decimal("170000"),
                candidate_options=[
                    CandidateOption(
                        candidate_id="cand_bep_cuon",
                        place_name="Bếp Cuốn Đà Nẵng",
                        place_ref_id="ChIJ_dn_bep_cuon",
                        category=StopCategory.RESTAURANT,
                        estimated_cost=680000.0,
                    )
                ],
                backup_options=[
                    BackupOption(
                        option_index=2,
                        place_name="Mì Quảng Bà Mua",
                        place_ref_id="ChIJ_dn_mi_quang",
                        category=StopCategory.RESTAURANT,
                        estimated_cost=220000.0,
                        distance_km=0.9,
                    )
                ],
            )
        ],
        messages=[AgentMessageDTO(role="user", content="Lên lịch trình Đà Nẵng 3N2Đ")],
    )


def test_agent_checkpoint_model_schema_constraints_and_indexes():
    table = AgentCheckpoint.__table__
    assert table.name == "agent_checkpoints"
    assert table.schema == "checkpoints"

    pg_payload_type = table.c.state_payload.type.dialect_impl(postgresql.dialect())
    pg_meta_type = table.c.checkpoint_metadata.type.dialect_impl(postgresql.dialect())
    assert isinstance(pg_payload_type, postgresql.JSONB)
    assert isinstance(pg_meta_type, postgresql.JSONB)

    unique_names = {c.name for c in table.constraints if isinstance(c, UniqueConstraint)}
    assert "uq_agent_checkpoints_event_version" in unique_names

    index_names = {idx.name for idx in table.indexes}
    assert "ix_checkpoints_agent_checkpoints_event_latest" in index_names


def test_supavisor_transaction_pooler_connect_args():
    supavisor_url = (
        "postgresql+asyncpg://postgres.ref:pwd@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres"
    )
    direct_url = "postgresql+asyncpg://postgres:pwd@db.ref.supabase.co:5432/postgres"

    assert is_supavisor_transaction_pooler(supavisor_url) is True
    assert build_async_engine_connect_args(supavisor_url) == {
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
    }
    assert is_supavisor_transaction_pooler(direct_url) is False
    assert build_async_engine_connect_args(direct_url) == {}


@pytest.mark.asyncio
async def test_save_and_load_latest_checkpoint_roundtrip():
    store = _InMemoryCheckpointStore()
    dal = AgentCheckpointDAL(session_factory=lambda: _FakeAsyncSession(store))
    state = _sample_state()

    saved = await dal.save_checkpoint(state, metadata={"trigger": "macro_draft"})
    assert saved.version == 1
    assert saved.is_latest is True
    assert saved.metadata == {"trigger": "macro_draft"}
    assert saved.state.running_cost == Decimal("5200000")
    assert saved.state.plan_stops[0].estimated_cost == Decimal("680000")
    assert saved.state.plan_stops[0].backup_options[0].place_ref_id == "ChIJ_dn_mi_quang"

    loaded = await dal.load_latest_checkpoint("evt_309")
    assert loaded is not None
    assert loaded.id == saved.id
    assert loaded.state == state

    loaded_state = await dal.load_latest_state("evt_309")
    assert loaded_state == state


@pytest.mark.asyncio
async def test_versioned_checkpoints_preserve_history_and_flip_is_latest():
    store = _InMemoryCheckpointStore()
    dal = AgentCheckpointDAL(session_factory=lambda: _FakeAsyncSession(store))

    r1 = await dal.save_checkpoint(_sample_state(step_count=1))
    r2 = await dal.save_checkpoint(_sample_state(step_count=2))
    r3 = await dal.save_checkpoint(_sample_state(step_count=3))

    assert [r1.version, r2.version, r3.version] == [1, 2, 3]
    listed = await dal.list_checkpoints("evt_309", limit=10)
    assert [r.version for r in listed] == [3, 2, 1]
    assert [r.is_latest for r in listed] == [True, False, False]

    v2 = await dal.load_checkpoint_by_version("evt_309", 2)
    assert v2 is not None
    assert v2.state.step_count == 2
    assert v2.is_latest is False


@pytest.mark.asyncio
async def test_recover_or_initialize_state_across_worker_restarts():
    store = _InMemoryCheckpointStore()
    writer_dal = AgentCheckpointDAL(session_factory=lambda: _FakeAsyncSession(store))
    await writer_dal.save_checkpoint(_sample_state(event_id="evt_restart", step_count=4))

    # Simulate fresh worker process constructing a new DAL instance
    restarted_dal = AgentCheckpointDAL(session_factory=lambda: _FakeAsyncSession(store))
    recovered_state, recovered = await restarted_dal.recover_or_initialize_state(
        "evt_restart",
        default_factory=lambda: _sample_state(event_id="evt_restart", step_count=0),
    )
    assert recovered is True
    assert recovered_state.step_count == 4

    fresh_state, fresh_recovered = await restarted_dal.recover_or_initialize_state(
        "evt_new",
        default_factory=lambda: _sample_state(event_id="evt_new", step_count=0),
    )
    assert fresh_recovered is False
    assert fresh_state.event_id == "evt_new"


@pytest.mark.asyncio
async def test_sync_consensus_locks_updates_phase_and_rejects_invalid_or_missing():
    store = _InMemoryCheckpointStore()
    dal = AgentCheckpointDAL(session_factory=lambda: _FakeAsyncSession(store))

    with pytest.raises(CheckpointNotFoundError):
        await dal.sync_consensus_locks("evt_missing", macro_locked=True)

    await dal.save_checkpoint(_sample_state(event_id="evt_lock"))

    # Cannot final-lock while macro_locked is False
    with pytest.raises(ValueError, match="final_locked cannot be True"):
        await dal.sync_consensus_locks("evt_lock", final_locked=True)

    # Host macro lock -> MICRO_CURATION
    after_macro = await dal.sync_consensus_locks(
        "evt_lock",
        macro_locked=True,
        metadata={"actor": "host"},
    )
    assert after_macro.macro_locked is True
    assert after_macro.final_locked is False
    assert after_macro.phase == AgentPhase.MICRO_CURATION
    assert after_macro.version == 2

    # Host final lock -> FINALIZED
    after_final = await dal.sync_consensus_locks("evt_lock", final_locked=True)
    assert after_final.macro_locked is True
    assert after_final.final_locked is True
    assert after_final.phase == AgentPhase.FINALIZED
    assert after_final.version == 3


@pytest.mark.asyncio
async def test_delete_checkpoints_clears_event_snapshots():
    store = _InMemoryCheckpointStore()
    dal = AgentCheckpointDAL(session_factory=lambda: _FakeAsyncSession(store))
    await dal.save_checkpoint(_sample_state(event_id="evt_del"))
    await dal.save_checkpoint(_sample_state(event_id="evt_del", step_count=3))

    deleted = await dal.delete_checkpoints("evt_del")
    assert deleted == 2
    assert await dal.load_latest_state("evt_del") is None


@pytest.mark.asyncio
async def test_external_session_flushes_without_committing():
    store = _InMemoryCheckpointStore()
    ext_session = _FakeAsyncSession(store)
    dal = AgentCheckpointDAL()

    saved = await dal.save_checkpoint(_sample_state(event_id="evt_ext"), session=ext_session)
    assert saved.version == 1
    assert ext_session.flush_count == 1
    assert ext_session.commit_count == 0

    deleted = await dal.delete_checkpoints("evt_ext", session=ext_session)
    assert deleted == 1
    assert ext_session.flush_count == 2
    assert ext_session.commit_count == 0


def test_alembic_checkpoint_migration_chain():
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "c3d4e5f6a7b9_add_agent_checkpoints_table.py"
    )
    spec = importlib.util.spec_from_file_location("ckpt_migration", migration_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.revision == "c3d4e5f6a7b9"
    assert module.down_revision == "b2c3d4e5f6a8"
