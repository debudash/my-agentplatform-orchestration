"""S12 status-endpoint indexes: Runs newest first, today's model spend, a Run's events after a cursor

Revision ID: 0009_s12_status_indexes
Revises: 0007_s6b_held_tool_calls
Create Date: 2026-10-18 18:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009_s12_status_indexes"
down_revision: str | None = "0007_s6b_held_tool_calls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_runs_created_at", "runs", ["created_at"])
    op.create_index("ix_model_calls_created_at", "model_calls", ["created_at"])
    op.create_index("ix_events_run_id_id", "events", ["run_id", "id"])


def downgrade() -> None:
    op.drop_index("ix_events_run_id_id", table_name="events")
    op.drop_index("ix_model_calls_created_at", table_name="model_calls")
    op.drop_index("ix_runs_created_at", table_name="runs")
