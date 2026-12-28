"""Fail stale queued chat runs instead of leaving the composer blocked.

Revision ID: 0007_expire_stalled_chat_runs
Revises: 0006_chat_queues
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007_expire_stalled_chat_runs"
down_revision: str | None = "0006_chat_queues"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION chat_fail_abandoned() RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        DECLARE failed_count integer;
        BEGIN
            WITH abandoned AS (
                UPDATE chat_runs SET status = 'error', completed_at = now()
                WHERE (status = 'running' AND started_at < now() - interval '90 seconds')
                   OR (status = 'queued' AND created_at < now() - interval '120 seconds')
                RETURNING organization_id, conversation_id, id
            ), events AS (
                INSERT INTO chat_events
                    (organization_id, conversation_id, run_id, event_type, content)
                SELECT organization_id, conversation_id, id, 'error',
                    'The reply service was interrupted. Please send a new message.'
                FROM abandoned
                RETURNING id
            )
            SELECT count(*) INTO failed_count FROM events;
            RETURN failed_count;
        END $$
    """)


def downgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION chat_fail_abandoned() RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        DECLARE failed_count integer;
        BEGIN
            WITH abandoned AS (
                UPDATE chat_runs SET status = 'error', completed_at = now()
                WHERE status = 'running' AND started_at < now() - interval '90 seconds'
                RETURNING organization_id, conversation_id, id
            ), events AS (
                INSERT INTO chat_events
                    (organization_id, conversation_id, run_id, event_type, content)
                SELECT organization_id, conversation_id, id, 'error',
                    'The reply was interrupted. Please send a new message.'
                FROM abandoned
                RETURNING id
            )
            SELECT count(*) INTO failed_count FROM events;
            RETURN failed_count;
        END $$
    """)
