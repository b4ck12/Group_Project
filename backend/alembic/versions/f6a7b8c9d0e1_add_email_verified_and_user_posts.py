"""Add core.users.is_email_verified and missing core.user_posts table

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-25 10:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add is_email_verified to core.users (true for existing rows) and create core.user_posts."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    user_cols = {c["name"] for c in inspector.get_columns("users", schema="core")}
    if "is_email_verified" not in user_cols:
        op.add_column(
            "users",
            sa.Column(
                "is_email_verified",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("true"),
            ),
            schema="core",
        )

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
            sa.ForeignKeyConstraint(["user_id"], ["core.users.id"], ondelete="CASCADE"),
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
    """Drop core.user_posts and core.users.is_email_verified."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table("user_posts", schema="core"):
        op.drop_index(
            op.f("ix_core_user_posts_user_id"),
            table_name="user_posts",
            schema="core",
        )
        op.drop_table("user_posts", schema="core")

    user_cols = {c["name"] for c in inspector.get_columns("users", schema="core")}
    if "is_email_verified" in user_cols:
        op.drop_column("users", "is_email_verified", schema="core")
