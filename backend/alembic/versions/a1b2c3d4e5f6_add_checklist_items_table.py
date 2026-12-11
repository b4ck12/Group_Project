"""Add core.checklist_items table (TASK-318)

Revision ID: a1b2c3d4e5f6
Revises: f9a2b5c4d3e8
Create Date: 2026-12-06 16:52:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "f9a2b5c4d3e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create core.checklist_items table for packing checklist."""
    op.create_table(
        "checklist_items",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_id", sa.String(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=True),
        sa.Column("is_checked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("assigned_to_user_id", sa.String(), nullable=True),
        sa.Column("created_by_id", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(["event_id"], ["core.events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["assigned_to_user_id"], ["core.users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by_id"], ["core.users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        schema="core",
    )
    op.create_index(
        op.f("ix_core_checklist_items_event_id"),
        "checklist_items",
        ["event_id"],
        unique=False,
        schema="core",
    )


def downgrade() -> None:
    """Drop core.checklist_items table."""
    op.drop_index(
        op.f("ix_core_checklist_items_event_id"),
        table_name="checklist_items",
        schema="core",
    )
    op.drop_table("checklist_items", schema="core")
