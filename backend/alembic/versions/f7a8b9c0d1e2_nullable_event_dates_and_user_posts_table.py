"""Make core.events start_date/end_date nullable and add core.user_posts table

Revision ID: f7a8b9c0d1e2
Revises: e5f6a7b8c9d0
Create Date: 2026-12-25
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "f7a8b9c0d1e2"
down_revision: Union[str, None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Allow blank rooms without fabricated dates (Issue 3)
    op.alter_column(
        "events",
        "start_date",
        existing_type=sa.DateTime(timezone=True),
        nullable=True,
        schema="core",
    )
    op.alter_column(
        "events",
        "end_date",
        existing_type=sa.DateTime(timezone=True),
        nullable=True,
        schema="core",
    )

    # 2. Create missing core.user_posts table (added in PR #103)
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("user_posts", schema="core"):
        op.create_table(
            "user_posts",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("user_id", sa.String(), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("image_url", sa.Text(), nullable=True),
            sa.Column("location", sa.String(length=200), nullable=True),
            sa.Column("likes_json", sa.JSON(), nullable=True),
            sa.ForeignKeyConstraint(
                ["user_id"], ["core.users.id"], ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("id"),
            schema="core",
        )
        op.create_index(
            op.f("ix_core_user_posts_user_id"),
            "user_posts",
            ["user_id"],
            unique=False,
            schema="core",
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("user_posts", schema="core"):
        op.drop_index(
            op.f("ix_core_user_posts_user_id"),
            table_name="user_posts",
            schema="core",
        )
        op.drop_table("user_posts", schema="core")

    op.execute(
        sa.text(
            "UPDATE core.events SET start_date = CURRENT_TIMESTAMP WHERE start_date IS NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE core.events SET end_date = COALESCE(start_date, CURRENT_TIMESTAMP) WHERE end_date IS NULL"
        )
    )
    op.alter_column(
        "events",
        "end_date",
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
        schema="core",
    )
    op.alter_column(
        "events",
        "start_date",
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
        schema="core",
    )
