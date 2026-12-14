"""Add ttft_ms and total_duration_ms to core.agent_logs (TASK-403)

Revision ID: b2c3d4e5f6a8
Revises: a1b2c3d4e5f6, a1b2c3d4e5f7
Create Date: 2026-12-14 09:38:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a8"
down_revision: Union[str, Sequence[str], None] = ("a1b2c3d4e5f6", "a1b2c3d4e5f7")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add ttft_ms and total_duration_ms columns to core.agent_logs."""
    op.add_column(
        "agent_logs",
        sa.Column("ttft_ms", sa.Integer(), nullable=True),
        schema="core",
    )
    op.add_column(
        "agent_logs",
        sa.Column(
            "total_duration_ms",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        schema="core",
    )


def downgrade() -> None:
    """Remove ttft_ms and total_duration_ms columns from core.agent_logs."""
    op.drop_column("agent_logs", "total_duration_ms", schema="core")
    op.drop_column("agent_logs", "ttft_ms", schema="core")
