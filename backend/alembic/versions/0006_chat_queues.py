"""Route chat runs to the intended worker queue.

Revision ID: 0006_chat_queues
Revises: 0005_harden_chat_functions
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006_chat_queues"
down_revision: str | None = "0005_harden_chat_functions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "chat_runs",
        sa.Column("queue_name", sa.String(40), nullable=False, server_default="default"),
    )
    op.drop_index("ix_chat_runs_queue", table_name="chat_runs")
    op.create_index(
        "ix_chat_runs_queue", "chat_runs", ["queue_name", "status", "created_at"]
    )
    op.execute("REVOKE EXECUTE ON FUNCTION chat_claim_run() FROM supportflow_app")
    op.execute("""
        CREATE FUNCTION chat_claim_run(p_queue_name text)
        RETURNS TABLE(organization_id uuid, run_id uuid)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        BEGIN
            RETURN QUERY
            WITH next_run AS (
                SELECT r.id FROM chat_runs r
                WHERE r.status = 'queued' AND r.queue_name = p_queue_name
                ORDER BY r.created_at, r.id FOR UPDATE SKIP LOCKED LIMIT 1
            )
            UPDATE chat_runs r SET status = 'running', started_at = now()
            FROM next_run WHERE r.id = next_run.id
            RETURNING r.organization_id, r.id;
        END $$
    """)
    op.execute("REVOKE ALL ON FUNCTION chat_claim_run(text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION chat_claim_run(text) TO supportflow_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION chat_claim_run(text)")
    op.execute("GRANT EXECUTE ON FUNCTION chat_claim_run() TO supportflow_app")
    op.drop_index("ix_chat_runs_queue", table_name="chat_runs")
    op.create_index("ix_chat_runs_queue", "chat_runs", ["status", "created_at"])
    op.drop_column("chat_runs", "queue_name")
