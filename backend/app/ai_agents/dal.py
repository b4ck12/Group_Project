"""Typed JSONB state persistence DAL for TripMate AI checkpoints (TASK-309)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import logging
from typing import Any, Callable, Dict, List, Optional, Tuple
import uuid

from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_agents.state import AgentPhase, AgentState
from app.core.database import AsyncSessionLocal
from app.models.checkpoint import AgentCheckpoint

logger = logging.getLogger(__name__)


class CheckpointPersistenceError(RuntimeError):
    """Raised when saving, loading, or deleting a checkpoint fails."""


class CheckpointNotFoundError(LookupError):
    """Raised when a requested checkpoint for an event room does not exist."""


class CheckpointRecord(BaseModel):
    """Typed checkpoint envelope returned by `AgentCheckpointDAL`."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    event_id: str
    version: int
    phase: AgentPhase
    step_count: int
    macro_locked: bool
    final_locked: bool
    is_latest: bool
    created_at: datetime
    updated_at: datetime
    metadata: Optional[Dict[str, Any]] = None
    state: AgentState


def _row_to_record(row: AgentCheckpoint) -> CheckpointRecord:
    """Rehydrate a SQLAlchemy `AgentCheckpoint` row into a validated `CheckpointRecord`."""
    rehydrated_state = AgentState.from_checkpoint_dict(row.state_payload)
    now = datetime.now(timezone.utc)
    return CheckpointRecord(
        id=row.id,
        event_id=row.event_id,
        version=row.version,
        phase=AgentPhase(row.phase),
        step_count=row.step_count,
        macro_locked=row.macro_locked,
        final_locked=row.final_locked,
        is_latest=row.is_latest,
        created_at=row.created_at or now,
        updated_at=row.updated_at or now,
        metadata=row.checkpoint_metadata,
        state=rehydrated_state,
    )


class AgentCheckpointDAL:
    """SQLAlchemy 2.0 Async DAL for versioned `AgentState` snapshots in `checkpoints.agent_checkpoints`.

    Designed for Supabase Supavisor Transaction Mode (port 6543): each call opens a short
    transaction when no external `session` is supplied, and flushes without committing when
    participating in a caller-managed transaction.
    """

    def __init__(
        self,
        session_factory: Optional[Callable[[], AsyncSession]] = None,
    ) -> None:
        self._session_factory = session_factory or AsyncSessionLocal

    @asynccontextmanager
    async def _session_scope(
        self,
        session: Optional[AsyncSession],
    ) -> AsyncIterator[Tuple[AsyncSession, bool]]:
        if session is not None:
            yield session, False
            return
        async with self._session_factory() as owned_session:
            try:
                yield owned_session, True
            except Exception:
                await owned_session.rollback()
                raise

    async def save_checkpoint(
        self,
        state: AgentState,
        *,
        metadata: Optional[Dict[str, Any]] = None,
        session: Optional[AsyncSession] = None,
    ) -> CheckpointRecord:
        """Persist a new versioned JSONB snapshot and mark it as `is_latest=True`."""
        now = datetime.now(timezone.utc)
        payload = state.to_checkpoint_dict()
        try:
            async with self._session_scope(session) as (active_session, owns_session):
                max_res = await active_session.execute(
                    select(func.max(AgentCheckpoint.version)).where(
                        AgentCheckpoint.event_id == state.event_id
                    )
                )
                current_max = max_res.scalar_one_or_none()
                next_version = int(current_max or 0) + 1

                await active_session.execute(
                    update(AgentCheckpoint)
                    .where(
                        AgentCheckpoint.event_id == state.event_id,
                        AgentCheckpoint.is_latest.is_(True),
                    )
                    .values(is_latest=False, updated_at=now)
                )

                row = AgentCheckpoint(
                    id=str(uuid.uuid4()),
                    event_id=state.event_id,
                    version=next_version,
                    phase=state.phase.value,
                    step_count=state.step_count,
                    macro_locked=state.macro_locked,
                    final_locked=state.final_locked,
                    is_latest=True,
                    state_payload=payload,
                    checkpoint_metadata=metadata,
                    created_at=now,
                    updated_at=now,
                )
                active_session.add(row)

                if owns_session:
                    await active_session.commit()
                else:
                    await active_session.flush()

                return _row_to_record(row)
        except SQLAlchemyError as exc:
            logger.exception("Failed saving checkpoint for event_id=%s", state.event_id)
            raise CheckpointPersistenceError(
                f"Failed to save checkpoint for event_id='{state.event_id}': {exc}"
            ) from exc

    async def load_latest_checkpoint(
        self,
        event_id: str,
        *,
        session: Optional[AsyncSession] = None,
    ) -> Optional[CheckpointRecord]:
        """Return the highest-version checkpoint record for `event_id`, or None."""
        try:
            async with self._session_scope(session) as (active_session, _owns):
                result = await active_session.execute(
                    select(AgentCheckpoint)
                    .where(AgentCheckpoint.event_id == event_id)
                    .order_by(AgentCheckpoint.version.desc())
                    .limit(1)
                )
                row = result.scalar_one_or_none()
                return _row_to_record(row) if row is not None else None
        except SQLAlchemyError as exc:
            logger.exception("Failed loading latest checkpoint for event_id=%s", event_id)
            raise CheckpointPersistenceError(
                f"Failed to load latest checkpoint for event_id='{event_id}': {exc}"
            ) from exc

    async def load_latest_state(
        self,
        event_id: str,
        *,
        session: Optional[AsyncSession] = None,
    ) -> Optional[AgentState]:
        """Return only the rehydrated latest `AgentState` for `event_id`, or None."""
        record = await self.load_latest_checkpoint(event_id, session=session)
        return record.state if record is not None else None

    async def load_checkpoint_by_version(
        self,
        event_id: str,
        version: int,
        *,
        session: Optional[AsyncSession] = None,
    ) -> Optional[CheckpointRecord]:
        """Return a specific historical checkpoint version for `event_id`, or None."""
        try:
            async with self._session_scope(session) as (active_session, _owns):
                result = await active_session.execute(
                    select(AgentCheckpoint)
                    .where(
                        AgentCheckpoint.event_id == event_id,
                        AgentCheckpoint.version == version,
                    )
                    .limit(1)
                )
                row = result.scalar_one_or_none()
                return _row_to_record(row) if row is not None else None
        except SQLAlchemyError as exc:
            logger.exception(
                "Failed loading checkpoint version=%s for event_id=%s", version, event_id
            )
            raise CheckpointPersistenceError(
                f"Failed to load checkpoint v{version} for event_id='{event_id}': {exc}"
            ) from exc

    async def list_checkpoints(
        self,
        event_id: str,
        *,
        limit: int = 20,
        session: Optional[AsyncSession] = None,
    ) -> List[CheckpointRecord]:
        """List recent checkpoints for `event_id` ordered newest-first."""
        safe_limit = max(1, limit)
        try:
            async with self._session_scope(session) as (active_session, _owns):
                result = await active_session.execute(
                    select(AgentCheckpoint)
                    .where(AgentCheckpoint.event_id == event_id)
                    .order_by(AgentCheckpoint.version.desc())
                    .limit(safe_limit)
                )
                rows = result.scalars().all()
                return [_row_to_record(row) for row in rows]
        except SQLAlchemyError as exc:
            logger.exception("Failed listing checkpoints for event_id=%s", event_id)
            raise CheckpointPersistenceError(
                f"Failed to list checkpoints for event_id='{event_id}': {exc}"
            ) from exc

    async def recover_or_initialize_state(
        self,
        event_id: str,
        *,
        default_factory: Callable[[], AgentState],
        session: Optional[AsyncSession] = None,
    ) -> Tuple[AgentState, bool]:
        """Recover persisted state across worker restarts, or initialize via `default_factory`.

        Returns `(state, recovered_from_db)`.
        """
        existing = await self.load_latest_state(event_id, session=session)
        if existing is not None:
            return existing, True
        return default_factory(), False

    async def sync_consensus_locks(
        self,
        event_id: str,
        *,
        macro_locked: Optional[bool] = None,
        final_locked: Optional[bool] = None,
        metadata: Optional[Dict[str, Any]] = None,
        session: Optional[AsyncSession] = None,
    ) -> CheckpointRecord:
        """Apply Host consensus lock updates onto the latest state and persist a new version."""
        latest = await self.load_latest_checkpoint(event_id, session=session)
        if latest is None:
            raise CheckpointNotFoundError(
                f"No agent checkpoint found for event_id='{event_id}'."
            )

        next_macro = latest.state.macro_locked if macro_locked is None else macro_locked
        next_final = latest.state.final_locked if final_locked is None else final_locked

        if next_final and not next_macro:
            raise ValueError("final_locked cannot be True while macro_locked is False.")

        if next_final:
            next_phase = AgentPhase.FINALIZED
        elif next_macro:
            next_phase = AgentPhase.MICRO_CURATION
        else:
            next_phase = AgentPhase.MACRO_PLANNING

        updated_state = latest.state.model_copy(
            update={
                "macro_locked": next_macro,
                "final_locked": next_final,
                "phase": next_phase,
            }
        )
        return await self.save_checkpoint(
            updated_state,
            metadata=metadata,
            session=session,
        )

    async def delete_checkpoints(
        self,
        event_id: str,
        *,
        session: Optional[AsyncSession] = None,
    ) -> int:
        """Delete all checkpoint versions for `event_id` and return the deleted row count."""
        try:
            async with self._session_scope(session) as (active_session, owns_session):
                result = await active_session.execute(
                    delete(AgentCheckpoint).where(AgentCheckpoint.event_id == event_id)
                )
                if owns_session:
                    await active_session.commit()
                else:
                    await active_session.flush()
                return int(result.rowcount or 0)
        except SQLAlchemyError as exc:
            logger.exception("Failed deleting checkpoints for event_id=%s", event_id)
            raise CheckpointPersistenceError(
                f"Failed to delete checkpoints for event_id='{event_id}': {exc}"
            ) from exc
