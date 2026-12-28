"""Tenant-scoped guest chat and durable stream events.

Revision ID: 0003_streaming_chat
Revises: 0002_identity_tenancy
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003_streaming_chat"
down_revision: str | None = "0002_identity_tenancy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def org_id() -> sa.Column:
    return sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False)


def created_at() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    op.add_column("organizations", sa.Column("public_chat_slug", sa.String(40)))
    op.execute("UPDATE organizations SET public_chat_slug = 'org-' || replace(id::text, '-', '')")
    op.alter_column("organizations", "public_chat_slug", nullable=False)
    op.create_unique_constraint(
        "uq_organizations_public_chat_slug", "organizations", ["public_chat_slug"]
    )

    op.create_table(
        "chat_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        org_id(),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        created_at(),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("organization_id", "id", name="uq_chat_sessions_org_id"),
        sa.UniqueConstraint("token_hash", name="uq_chat_sessions_token_hash"),
    )
    op.create_table(
        "conversations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        org_id(),
        sa.Column("chat_session_id", postgresql.UUID(as_uuid=True), nullable=False),
        created_at(),
        sa.ForeignKeyConstraint(
            ["organization_id", "chat_session_id"],
            ["chat_sessions.organization_id", "chat_sessions.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_conversations_org_id"),
    )
    op.create_index(
        "ix_conversations_session",
        "conversations",
        ["organization_id", "chat_session_id", "created_at"],
    )
    op.create_table(
        "messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        org_id(),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(12), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("client_message_id", postgresql.UUID(as_uuid=True)),
        created_at(),
        sa.ForeignKeyConstraint(
            ["organization_id", "conversation_id"],
            ["conversations.organization_id", "conversations.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_messages_org_id"),
        sa.UniqueConstraint(
            "organization_id", "conversation_id", "client_message_id", name="uq_messages_client_id"
        ),
        sa.CheckConstraint("role IN ('customer', 'assistant')", name="ck_messages_role"),
    )
    op.create_index(
        "ix_messages_history",
        "messages",
        ["organization_id", "conversation_id", "created_at", "id"],
    )
    op.create_table(
        "chat_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        org_id(),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("customer_message_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        created_at(),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["organization_id", "conversation_id"],
            ["conversations.organization_id", "conversations.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "customer_message_id"],
            ["messages.organization_id", "messages.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_chat_runs_org_id"),
        sa.UniqueConstraint("customer_message_id", name="uq_chat_runs_customer_message"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'done', 'error')", name="ck_chat_runs_status"
        ),
    )
    op.create_index("ix_chat_runs_queue", "chat_runs", ["status", "created_at"])
    op.create_table(
        "chat_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        org_id(),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(12), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        created_at(),
        sa.ForeignKeyConstraint(
            ["organization_id", "conversation_id"],
            ["conversations.organization_id", "conversations.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "run_id"],
            ["chat_runs.organization_id", "chat_runs.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("event_type IN ('delta', 'done', 'error')", name="ck_chat_events_type"),
    )
    op.create_index(
        "ix_chat_events_replay", "chat_events", ["organization_id", "conversation_id", "id"]
    )

    for table in ("chat_sessions", "conversations", "messages", "chat_runs", "chat_events"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant ON {table} "
            "USING (organization_id = nullif(current_setting('app.current_org', true), '')::uuid) "
            "WITH CHECK (organization_id = "
            "nullif(current_setting('app.current_org', true), '')::uuid)"
        )
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO supportflow_app")
    op.execute("GRANT USAGE, SELECT ON SEQUENCE chat_events_id_seq TO supportflow_app")
    op.execute("""
        CREATE FUNCTION chat_claim_run() RETURNS TABLE(organization_id uuid, run_id uuid)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        BEGIN
            RETURN QUERY
            WITH next_run AS (
                SELECT r.id FROM chat_runs r WHERE r.status = 'queued'
                ORDER BY r.created_at, r.id FOR UPDATE SKIP LOCKED LIMIT 1
            )
            UPDATE chat_runs r SET status = 'running', started_at = now()
            FROM next_run WHERE r.id = next_run.id
            RETURNING r.organization_id, r.id;
        END $$
    """)
    op.execute("REVOKE ALL ON FUNCTION chat_claim_run() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION chat_claim_run() TO supportflow_app")
    op.execute("""
        CREATE FUNCTION chat_fail_abandoned() RETURNS integer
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
                    'The reply was interrupted. Please send a new message.' FROM abandoned
                RETURNING id
            )
            SELECT count(*) INTO failed_count FROM events;
            RETURN failed_count;
        END $$
    """)
    op.execute("REVOKE ALL ON FUNCTION chat_fail_abandoned() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION chat_fail_abandoned() TO supportflow_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION chat_fail_abandoned()")
    op.execute("DROP FUNCTION chat_claim_run()")
    for table in ("chat_events", "chat_runs", "messages", "conversations", "chat_sessions"):
        op.drop_table(table)
    op.drop_constraint("uq_organizations_public_chat_slug", "organizations", type_="unique")
    op.drop_column("organizations", "public_chat_slug")
