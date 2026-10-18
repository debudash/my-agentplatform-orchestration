"""S3: runtime slots, warm OpenCode workspaces reused across Steps (ISS-070)

Revision ID: 0008_s3_runtime_slots
Revises: 0007_s6b_held_tool_calls
Create Date: 2026-10-18 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_s3_runtime_slots"
down_revision: str | None = "0007_s6b_held_tool_calls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "runtime_slots",
        sa.Column("token", sa.String(64), primary_key=True),
        sa.Column("config_hash", sa.String(64), nullable=False),
        sa.Column("slot", sa.Integer(), nullable=False),
        sa.Column("base_url", sa.String(200), nullable=False),
        sa.Column("directory", sa.Text(), nullable=False),
        sa.Column("step_id", sa.UUID(), nullable=True),
        sa.Column("session_id", sa.String(80), nullable=True),  # ISS-083: a stale slot's session to abort
        sa.Column("leased_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("config_hash", "slot"),
    )
    op.create_index("ix_runtime_slots_step_id", "runtime_slots", ["step_id"])


def downgrade() -> None:
    op.drop_index("ix_runtime_slots_step_id", table_name="runtime_slots")
    op.drop_table("runtime_slots")
