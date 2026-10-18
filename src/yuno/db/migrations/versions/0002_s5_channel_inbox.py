"""S5 channel inbox: run link on inbox rows

Revision ID: 0002_s5_channel_inbox
Revises: 0001
Create Date: 2026-10-18 08:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_s5_channel_inbox"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ISS-004: the Run a row started is written onto the row itself, in the claiming transaction.
    op.add_column("inbox_updates", sa.Column("run_id", sa.UUID(), sa.ForeignKey("runs.id"), nullable=True))
    op.create_index("ix_inbox_updates_run_id", "inbox_updates", ["run_id"], unique=True,
                    postgresql_where=sa.text("run_id IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("ix_inbox_updates_run_id", table_name="inbox_updates")
    op.drop_column("inbox_updates", "run_id")
