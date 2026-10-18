"""S5 channel inbox: run link and notifications on inbox rows, outbound delivery, least-privilege ingress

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
    # ISS-005: outbound messages are an outbox; a tick delivers them and retries failures.
    op.add_column("channel_messages", sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("channel_messages", sa.Column("delivery_attempts", sa.Integer(), nullable=False,
                                                server_default="0"))
    op.add_column("channel_messages", sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("channel_messages", sa.Column("delivery_error", sa.Text(), nullable=True))
    op.create_index("ix_channel_messages_undelivered", "channel_messages", ["created_at"],
                    postgresql_where=sa.text("direction = 'out' AND delivered_at IS NULL"))
    # A chat hears about its Run: the ChatReply ("reply") or status notes for a /triage Workflow ("notify").
    op.add_column("inbox_updates", sa.Column("run_kind", sa.String(length=8), nullable=True))
    op.add_column("inbox_updates", sa.Column("notified_status", sa.String(length=32), nullable=True))

    # Ingress runs as a role that can only write the inbox and rate counters (ADR 0001, T9), plus the
    # rate-limit event. RETURNING needs SELECT on the returned columns, so events gets column grants only.
    op.execute("""
        DO $$ BEGIN
          IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'yuno_ingress') THEN
            CREATE ROLE yuno_ingress LOGIN PASSWORD 'yuno_ingress';
          END IF;
        END $$;""")
    op.execute("GRANT SELECT, INSERT ON inbox_updates TO yuno_ingress")
    op.execute("GRANT SELECT, INSERT, UPDATE ON rate_counters TO yuno_ingress")
    op.execute("GRANT INSERT, SELECT (id, created_at) ON events TO yuno_ingress")
    op.execute("GRANT USAGE ON SEQUENCE events_id_seq TO yuno_ingress")


def downgrade() -> None:
    op.execute("REVOKE ALL ON inbox_updates, rate_counters, events FROM yuno_ingress")
    op.execute("REVOKE ALL ON SEQUENCE events_id_seq FROM yuno_ingress")
    op.drop_column("inbox_updates", "notified_status")
    op.drop_column("inbox_updates", "run_kind")
    op.drop_index("ix_channel_messages_undelivered", table_name="channel_messages")
    for col in ("delivery_error", "last_attempt_at", "delivery_attempts", "delivered_at"):
        op.drop_column("channel_messages", col)
    op.drop_index("ix_inbox_updates_run_id", table_name="inbox_updates")
    op.drop_column("inbox_updates", "run_id")
