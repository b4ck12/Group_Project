"""Add KV-cache telemetry and ReAct step metrics columns to core.agent_logs

Revision ID: f8b9c0d1e2f3
Revises: f7a8b9c0d1e2
Create Date: 2027-01-01
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "f8b9c0d1e2f3"
down_revision: Union[str, None] = "f7a8b9c0d1e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {
        col["name"] for col in inspector.get_columns("agent_logs", schema="core")
    }

    if "llm_calls" not in existing_cols:
        op.add_column(
            "agent_logs",
            sa.Column("llm_calls", sa.Integer(), nullable=False, server_default="1"),
            schema="core",
        )
    if "cached_input_tokens" not in existing_cols:
        op.add_column(
            "agent_logs",
            sa.Column("cached_input_tokens", sa.Integer(), nullable=False, server_default="0"),
            schema="core",
        )
    if "uncached_input_tokens" not in existing_cols:
        op.add_column(
            "agent_logs",
            sa.Column("uncached_input_tokens", sa.Integer(), nullable=False, server_default="0"),
            schema="core",
        )
    if "cache_hit_pct" not in existing_cols:
        op.add_column(
            "agent_logs",
            sa.Column("cache_hit_pct", sa.Float(), nullable=False, server_default="0"),
            schema="core",
        )
    if "cache_miss_pct" not in existing_cols:
        op.add_column(
            "agent_logs",
            sa.Column("cache_miss_pct", sa.Float(), nullable=False, server_default="0"),
            schema="core",
        )
    if "step_metrics_json" not in existing_cols:
        op.add_column(
            "agent_logs",
            sa.Column("step_metrics_json", sa.JSON(), nullable=True),
            schema="core",
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {
        col["name"] for col in inspector.get_columns("agent_logs", schema="core")
    }
    for col_name in (
        "step_metrics_json",
        "cache_miss_pct",
        "cache_hit_pct",
        "uncached_input_tokens",
        "cached_input_tokens",
        "llm_calls",
    ):
        if col_name in existing_cols:
            op.drop_column("agent_logs", col_name, schema="core")
