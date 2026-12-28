"""Bound persisted stream event retention.

Revision ID: 0004_chat_event_retention
Revises: 0003_streaming_chat
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004_chat_event_retention"
down_revision: str | None = "0003_streaming_chat"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION chat_purge_events() RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        DECLARE deleted_count integer;
        BEGIN
            DELETE FROM chat_events e USING chat_runs r
            WHERE e.run_id = r.id AND r.status IN ('done', 'error')
                AND e.created_at < now() - interval '7 days';
            GET DIAGNOSTICS deleted_count = ROW_COUNT;
            RETURN deleted_count;
        END $$
    """)
    op.execute("REVOKE ALL ON FUNCTION chat_purge_events() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION chat_purge_events() TO supportflow_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION chat_purge_events()")
