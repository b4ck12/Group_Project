"""Unit tests for TASK-216 & TASK-416 ORM models and Alembic migration."""

import importlib.util
from pathlib import Path
from sqlalchemy import UniqueConstraint

from app.models.enums import InvitePolicy
from app.models.event import Event
from app.models.friendship import EventJoinRequest, Friendship
from app.models.memory import MemoryComment, TripMemory
from app.models.social import (
    EventJoinRequest as ShimJoinRequest,
    Friendship as ShimFriendship,
    MemoryComment as ShimMemoryComment,
    TripMemory as ShimTripMemory,
)


def test_friendship_model_schema_and_unique_constraint():
    assert Friendship.__table__.schema == "core"
    assert Friendship.__tablename__ == "friendships"
    uq_names = {
        c.name for c in Friendship.__table__.constraints if isinstance(c, UniqueConstraint)
    }
    assert "uq_friendship" in uq_names


def test_event_join_request_model_and_event_invite_columns():
    assert EventJoinRequest.__table__.schema == "core"
    cols = EventJoinRequest.__table__.columns
    for col_name in ("event_id", "user_id", "user_name", "user_email", "message", "status", "reviewed_by"):
        assert col_name in cols

    ev_cols = Event.__table__.columns
    assert "invite_policy" in ev_cols
    assert "allow_guest_preview" in ev_cols
    assert "invite_code" in ev_cols
    assert InvitePolicy.INSTANT.value == "INSTANT"
    assert InvitePolicy.APPROVAL_REQUIRED.value == "APPROVAL_REQUIRED"


def test_trip_memory_and_memory_comments_models():
    assert TripMemory.__table__.schema == "core"
    assert MemoryComment.__table__.schema == "core"
    assert TripMemory.__tablename__ == "trip_memories"
    assert MemoryComment.__tablename__ == "memory_comments"
    assert "stop_name" in TripMemory.__table__.columns
    assert "comments" in TripMemory.__mapper__.relationships

    fks = list(MemoryComment.__table__.foreign_keys)
    assert any(
        fk.target_fullname in ("trip_memories.id", "core.trip_memories.id") and fk.ondelete == "CASCADE"
        for fk in fks
    )


def test_social_shim_backward_compatibility():
    assert ShimFriendship is Friendship
    assert ShimJoinRequest is EventJoinRequest
    assert ShimTripMemory is TripMemory
    assert ShimMemoryComment is MemoryComment


def test_migration_d4e5f6a7b8c9_links_to_head():
    mig_path = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "d4e5f6a7b8c9_add_friends_join_requests_and_memories.py"
    )
    assert mig_path.exists()
    spec = importlib.util.spec_from_file_location(mig_path.stem, mig_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "d4e5f6a7b8c9"
    assert mod.down_revision == "c3d4e5f6a7b9"
    assert callable(mod.upgrade) and callable(mod.downgrade)
