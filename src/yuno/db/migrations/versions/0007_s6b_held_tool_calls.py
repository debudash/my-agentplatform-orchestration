"""S6b Interaction Rules: a Proposed Action is a side effect or a held tool call (decision A24)

Revision ID: 0007_s6b_held_tool_calls
Revises: 0006_s10_skill_soft_delete
Create Date: 2026-10-18 16:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_s6b_held_tool_calls"
down_revision: str | None = "0006_s10_skill_soft_delete"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("proposed_actions", sa.Column("kind", sa.String(16), nullable=False, server_default="side_effect"))


def downgrade() -> None:
    op.drop_column("proposed_actions", "kind")
