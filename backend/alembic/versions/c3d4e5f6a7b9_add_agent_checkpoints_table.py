"""Add checkpoints.agent_checkpoints table (TASK-309)

Revision ID: c3d4e5f6a7b9
Revises: b2c3d4e5f6a8
Create Date: 2026-12-20 10:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b9"
down_revision: Union[str, Sequence[str], None] = "b2c3d4e5f6a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create checkpoints schema and checkpoints.agent_checkpoints table."""
    op.execute("CREATE SCHEMA IF NOT EXISTS checkpoints;")
    op.create_table(
        "agent_checkpoints",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_id", sa.String(length=255), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("phase", sa.String(length=50), nullable=False),
        sa.Column("step_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("macro_locked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("final_locked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_latest", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "state_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "checkpoint_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_id", "version", name="uq_agent_checkpoints_event_version"),
        schema="checkpoints",
    )
    op.create_index(
        "ix_checkpoints_agent_checkpoints_event_id",
        "agent_checkpoints",
        ["event_id"],
        unique=False,
        schema="checkpoints",
    )
    op.create_index(
        "ix_checkpoints_agent_checkpoints_event_latest",
        "agent_checkpoints",
        ["event_id", "is_latest"],
        unique=False,
        schema="checkpoints",
    )


def downgrade() -> None:
    """Drop checkpoints.agent_checkpoints table and its indexes."""
    op.drop_index(
        "ix_checkpoints_agent_checkpoints_event_latest",
        table_name="agent_checkpoints",
        schema="checkpoints",
    )
    op.drop_index(
        "ix_checkpoints_agent_checkpoints_event_id",
        table_name="agent_checkpoints",
        schema="checkpoints",
    )
    op.drop_table("agent_checkpoints", schema="checkpoints")
