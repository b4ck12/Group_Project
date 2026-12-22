"""Add core.room_live_states, core.users.app_settings, and PREP_FORM enum value

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-21
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Bổ sung cột app_settings (JSON, nullable) cho core.users
    op.execute(
        sa.text(
            "ALTER TABLE core.users ADD COLUMN IF NOT EXISTS app_settings JSON"
        )
    )

    # 2. Bổ sung giá trị PREP_FORM vào Enum core.chatmessagetype (PostgreSQL cần autocommit_block)
    with op.get_context().autocommit_block():
        op.execute(
            sa.text(
                "ALTER TYPE core.chatmessagetype ADD VALUE IF NOT EXISTS 'PREP_FORM'"
            )
        )

    # 3. Tạo bảng core.room_live_states (nếu chưa tồn tại)
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("room_live_states", schema="core"):
        op.create_table(
            "room_live_states",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("event_id", sa.String(), nullable=False),
            sa.Column("invite_code", sa.String(length=24), nullable=False),
            sa.Column(
                "invite_policy",
                sa.String(length=32),
                nullable=False,
                server_default="APPROVAL_REQUIRED",
            ),
            sa.Column(
                "allow_guest_preview",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("true"),
            ),
            sa.Column("ready_members_json", sa.JSON(), nullable=False),
            sa.Column("prep_state_json", sa.JSON(), nullable=False),
            sa.Column("proposals_json", sa.JSON(), nullable=False),
            sa.Column(
                "plan_stage",
                sa.String(length=32),
                nullable=False,
                server_default="empty",
            ),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["event_id"], ["core.events.id"], ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("id"),
            schema="core",
        )
        op.create_index(
            op.f("ix_core_room_live_states_event_id"),
            "room_live_states",
            ["event_id"],
            unique=True,
            schema="core",
        )
        op.create_index(
            op.f("ix_core_room_live_states_invite_code"),
            "room_live_states",
            ["invite_code"],
            unique=True,
            schema="core",
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("room_live_states", schema="core"):
        op.drop_index(
            op.f("ix_core_room_live_states_invite_code"),
            table_name="room_live_states",
            schema="core",
        )
        op.drop_index(
            op.f("ix_core_room_live_states_event_id"),
            table_name="room_live_states",
            schema="core",
        )
        op.drop_table("room_live_states", schema="core")
    op.drop_column("users", "app_settings", schema="core")
    # Lưu ý: PostgreSQL không hỗ trợ xóa 1 giá trị đơn lẻ khỏi ENUM khi downgrade.
