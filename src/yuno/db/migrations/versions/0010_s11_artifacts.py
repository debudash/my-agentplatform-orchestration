"""S11: sandboxed artifacts, and the least-privilege role of the sandbox's MCP server (decision A26)

Revision ID: 0010_s11_artifacts
Revises: 0008_s3_runtime_slots
Create Date: 2026-10-18 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_s11_artifacts"
down_revision: str | None = "0009_s12_status_indexes"  # re-chained after S12 at merge
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "artifacts",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("run_id", sa.UUID(), sa.ForeignKey("runs.id"), nullable=False, index=True),
        sa.Column("step_id", sa.UUID(), sa.ForeignKey("steps.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="staged"),
        sa.Column("released_by_action", sa.UUID(), nullable=True),
        sa.Column("released_path", sa.Text(), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("step_id", "name", "sha256"),
    )

    # sandbox-tools (the only MCP server the sandbox reaches) gets exactly what a tool call in a Step needs:
    # resolve the slot's Step, count the call, stage an artifact, store a Handoff, record the call and its events,
    # and hold a call under an Interaction Rule (A24). It can't approve anything (no approvals INSERT), read
    # payments data, or change Agents, Workflows or Runs beyond the approval wait in their state.
    op.execute("""
        DO $$ BEGIN
          IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'yuno_sandbox_tools') THEN
            CREATE ROLE yuno_sandbox_tools LOGIN PASSWORD 'yuno_sandbox_tools';
          END IF;
        END $$;""")
    op.execute("GRANT SELECT ON runtime_slots, steps, agent_versions, runs, handoffs, tool_calls, approvals, "
               "artifacts, proposed_actions TO yuno_sandbox_tools")
    op.execute("GRANT INSERT ON artifacts, handoffs, tool_calls, events, proposed_actions TO yuno_sandbox_tools")
    op.execute("GRANT SELECT (id, run_id, step_id, type, created_at) ON events TO yuno_sandbox_tools")
    op.execute("GRANT USAGE ON SEQUENCE events_id_seq TO yuno_sandbox_tools")
    op.execute("GRANT UPDATE (tool_calls) ON steps TO yuno_sandbox_tools")
    op.execute("GRANT UPDATE (state) ON runs TO yuno_sandbox_tools")
    op.execute("GRANT UPDATE (status, executed_at, execution_attempts, result) ON proposed_actions "
               "TO yuno_sandbox_tools")


def downgrade() -> None:
    op.execute("REVOKE ALL ON runtime_slots, steps, agent_versions, runs, handoffs, tool_calls, approvals, artifacts, "
               "proposed_actions, events FROM yuno_sandbox_tools")
    op.execute("REVOKE ALL ON SEQUENCE events_id_seq FROM yuno_sandbox_tools")
    op.drop_table("artifacts")
