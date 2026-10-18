"""S2/S7 approvals: the executor's claim lease and token on Proposed Actions; who created each schedule

Revision ID: 0003_s2_approvals
Revises: 0002_s5_channel_inbox
Create Date: 2026-10-18 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_s2_approvals"
down_revision: str | None = "0002_s5_channel_inbox"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("proposed_actions", sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("proposed_actions", sa.Column("claim_token", sa.UUID(), nullable=True))  # ISS-032
    op.add_column("schedules", sa.Column("created_by", sa.String(80), nullable=False, server_default="system"))


def downgrade() -> None:
    op.drop_column("schedules", "created_by")
    op.drop_column("proposed_actions", "claim_token")
    op.drop_column("proposed_actions", "lease_until")
