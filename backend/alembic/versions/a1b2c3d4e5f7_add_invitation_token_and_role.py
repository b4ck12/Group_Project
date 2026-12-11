"""add_invitation_token_and_role

Revision ID: a1b2c3d4e5f7
Revises: f9a2b5c4d3e8
Create Date: 2026-12-06 20:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a1b2c3d4e5f7"
down_revision: Union[str, Sequence[str], None] = "f9a2b5c4d3e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "invitations",
        sa.Column("token", sa.String(length=128), nullable=True),
        schema="core",
    )
    op.add_column(
        "invitations",
        sa.Column(
            "role",
            postgresql.ENUM(
                "HOST",
                "MEMBER",
                "VIEWER",
                name="eventrole",
                schema="core",
                create_type=False,
            ),
            nullable=False,
            server_default="MEMBER",
        ),
        schema="core",
    )
    op.alter_column(
        "invitations",
        "expires_at",
        existing_type=sa.DateTime(),
        type_=sa.DateTime(timezone=True),
        existing_nullable=True,
        postgresql_using="expires_at AT TIME ZONE 'UTC'",
        schema="core",
    )
    op.create_index(
        op.f("ix_core_invitations_token"),
        "invitations",
        ["token"],
        unique=True,
        schema="core",
    )
    op.create_index(
        "ix_invitations_event_id",
        "invitations",
        ["event_id"],
        unique=False,
        schema="core",
    )
    op.drop_constraint("chk_invite_target_exists", "invitations", type_="check", schema="core")
    op.create_check_constraint(
        "chk_invite_target_exists",
        "invitations",
        "email IS NOT NULL OR invited_user_id IS NOT NULL OR token IS NOT NULL",
        schema="core",
    )

def downgrade() -> None:
    op.drop_constraint("chk_invite_target_exists", "invitations", type_="check", schema="core")
    op.create_check_constraint(
        "chk_invite_target_exists",
        "invitations",
        "email IS NOT NULL OR invited_user_id IS NOT NULL",
        schema="core",
    )
    op.drop_index("ix_invitations_event_id", table_name="invitations", schema="core")
    op.drop_index(op.f("ix_core_invitations_token"), table_name="invitations", schema="core")
    op.alter_column(
        "invitations",
        "expires_at",
        existing_type=sa.DateTime(timezone=True),
        type_=sa.DateTime(),
        existing_nullable=True,
        postgresql_using="expires_at AT TIME ZONE 'UTC'",
        schema="core",
    )
    op.drop_column("invitations", "role", schema="core")
    op.drop_column("invitations", "token", schema="core")