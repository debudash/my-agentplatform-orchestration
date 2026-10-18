"""S10 Skill soft delete: a deleted Skill keeps its versions for the Runs that pinned them

Revision ID: 0006_s10_skill_soft_delete
Revises: 0003_s2_approvals
Create Date: 2026-10-18 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_s10_skill_soft_delete"
down_revision: str | None = "0003_s2_approvals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ISS-066: deleting a Skill only marks it; its versions stay, so Run.skill_versions always resolves.
    op.add_column("skills", sa.Column("deleted", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("skills", "deleted")
