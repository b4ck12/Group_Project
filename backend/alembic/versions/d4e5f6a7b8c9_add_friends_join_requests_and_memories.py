"""Add friendships, event_join_requests, trip_memories, memory_comments and event invite settings (TASK-216, TASK-416)

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b9
Create Date: 2026-12-21 19:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add invite settings to core.events and create social & memory tables."""
    op.add_column(
        "events",
        sa.Column("invite_policy", sa.String(length=32), nullable=False, server_default="INSTANT"),
        schema="core",
    )
    op.add_column(
        "events",
        sa.Column("allow_guest_preview", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        schema="core",
    )
    op.add_column(
        "events",
        sa.Column("invite_code", sa.String(length=32), nullable=True),
        schema="core",
    )
    op.create_index(
        op.f("ix_core_events_invite_code"),
        "events",
        ["invite_code"],
        unique=True,
        schema="core",
    )

    op.create_table(
        "friendships",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requester_id", sa.String(), nullable=False),
        sa.Column("addressee_id", sa.String(), nullable=True),
        sa.Column("target_name", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("target_email", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["requester_id"], ["core.users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["addressee_id"], ["core.users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("requester_id", "addressee_id", name="uq_friendship"),
        schema="core",
    )
    op.create_index(
        op.f("ix_core_friendships_requester_id"),
        "friendships",
        ["requester_id"],
        unique=False,
        schema="core",
    )
    op.create_index(
        op.f("ix_core_friendships_addressee_id"),
        "friendships",
        ["addressee_id"],
        unique=False,
        schema="core",
    )

    op.create_table(
        "event_join_requests",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=True),
        sa.Column("user_name", sa.String(length=255), nullable=False, server_default="Thành viên"),
        sa.Column("user_email", sa.String(length=255), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("reviewed_by", sa.String(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["event_id"], ["core.events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["core.users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reviewed_by"], ["core.users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        schema="core",
    )
    op.create_index(
        op.f("ix_core_event_join_requests_event_id"),
        "event_join_requests",
        ["event_id"],
        unique=False,
        schema="core",
    )
    op.create_index(
        op.f("ix_core_event_join_requests_user_id"),
        "event_join_requests",
        ["user_id"],
        unique=False,
        schema="core",
    )

    op.create_table(
        "trip_memories",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_id", sa.String(), nullable=False),
        sa.Column("author_id", sa.String(), nullable=True),
        sa.Column("author_name", sa.String(length=255), nullable=False, server_default="Thành viên"),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("stop_name", sa.String(length=255), nullable=True),
        sa.Column("image_url", sa.Text(), nullable=True),
        sa.Column("location_tag", sa.String(length=255), nullable=True),
        sa.Column("rating", sa.Float(), nullable=True),
        sa.Column("likes_json", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "rating IS NULL OR (rating >= 1 AND rating <= 5)",
            name="ck_trip_memories_rating_range",
        ),
        sa.ForeignKeyConstraint(["event_id"], ["core.events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["author_id"], ["core.users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        schema="core",
    )
    op.create_index(
        op.f("ix_core_trip_memories_event_id"),
        "trip_memories",
        ["event_id"],
        unique=False,
        schema="core",
    )
    op.create_index(
        op.f("ix_core_trip_memories_location_tag"),
        "trip_memories",
        ["location_tag"],
        unique=False,
        schema="core",
    )

    op.create_table(
        "memory_comments",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("memory_id", sa.String(), nullable=False),
        sa.Column("author_id", sa.String(), nullable=True),
        sa.Column("author_name", sa.String(length=255), nullable=False, server_default="Thành viên"),
        sa.Column("parent_comment_id", sa.String(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["memory_id"], ["core.trip_memories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["author_id"], ["core.users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["parent_comment_id"], ["core.memory_comments.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        schema="core",
    )
    op.create_index(
        op.f("ix_core_memory_comments_memory_id"),
        "memory_comments",
        ["memory_id"],
        unique=False,
        schema="core",
    )


def downgrade() -> None:
    """Drop social & memory tables and remove invite settings from core.events."""
    op.drop_index(op.f("ix_core_memory_comments_memory_id"), table_name="memory_comments", schema="core")
    op.drop_table("memory_comments", schema="core")

    op.drop_index(op.f("ix_core_trip_memories_location_tag"), table_name="trip_memories", schema="core")
    op.drop_index(op.f("ix_core_trip_memories_event_id"), table_name="trip_memories", schema="core")
    op.drop_table("trip_memories", schema="core")

    op.drop_index(op.f("ix_core_event_join_requests_user_id"), table_name="event_join_requests", schema="core")
    op.drop_index(op.f("ix_core_event_join_requests_event_id"), table_name="event_join_requests", schema="core")
    op.drop_table("event_join_requests", schema="core")

    op.drop_index(op.f("ix_core_friendships_addressee_id"), table_name="friendships", schema="core")
    op.drop_index(op.f("ix_core_friendships_requester_id"), table_name="friendships", schema="core")
    op.drop_table("friendships", schema="core")

    op.drop_index(op.f("ix_core_events_invite_code"), table_name="events", schema="core")
    op.drop_column("events", "invite_code", schema="core")
    op.drop_column("events", "allow_guest_preview", schema="core")
    op.drop_column("events", "invite_policy", schema="core")
