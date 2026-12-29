"""Conversation ownership and human support tickets.

Revision ID: 0009_handoff_inbox
Revises: 0008_knowledge_base
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0009_handoff_inbox"
down_revision: str | None = "0008_knowledge_base"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column("owner_state", sa.String(16), nullable=False, server_default="ai"),
    )
    op.add_column(
        "conversations",
        sa.Column("owner_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("conversations", sa.Column("assigned_user_id", postgresql.UUID(as_uuid=True)))
    op.add_column(
        "conversations",
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_foreign_key(
        "fk_conversations_assignee",
        "conversations",
        "users",
        ["assigned_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_conversations_owner",
        "conversations",
        "owner_state IN ('ai', 'pending_human', 'human', 'resolved')",
    )
    op.create_index(
        "ix_conversations_inbox",
        "conversations",
        ["organization_id", "owner_state", "created_at"],
    )
    op.add_column("messages", sa.Column("sender_user_id", postgresql.UUID(as_uuid=True)))
    op.create_foreign_key(
        "fk_messages_staff",
        "messages",
        "users",
        ["sender_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.drop_constraint("ck_messages_role", "messages", type_="check")
    op.create_check_constraint(
        "ck_messages_role", "messages", "role IN ('customer', 'assistant', 'human')"
    )
    op.add_column("chat_runs", sa.Column("outcome", sa.String(16)))
    op.drop_constraint("ck_chat_runs_status", "chat_runs", type_="check")
    op.create_check_constraint(
        "ck_chat_runs_status",
        "chat_runs",
        "status IN ('queued', 'running', 'done', 'error', 'cancelled')",
    )
    op.drop_constraint("ck_chat_events_type", "chat_events", type_="check")
    op.create_check_constraint(
        "ck_chat_events_type",
        "chat_events",
        "event_type IN ('delta', 'done', 'error', 'cancelled')",
    )
    op.create_table(
        "tickets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="open"),
        sa.Column("reason", sa.String(24), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "sources",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "attempted_actions",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["organization_id", "conversation_id"],
            ["conversations.organization_id", "conversations.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("organization_id", "conversation_id", name="uq_tickets_conversation"),
        sa.CheckConstraint("status IN ('open', 'claimed', 'resolved')", name="ck_tickets_status"),
    )
    op.create_index("ix_tickets_inbox", "tickets", ["organization_id", "status", "updated_at"])
    op.execute("ALTER TABLE tickets ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tickets FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tickets_tenant ON tickets "
        "USING (organization_id = nullif(current_setting('app.current_org', true), '')::uuid) "
        "WITH CHECK (organization_id = "
        "nullif(current_setting('app.current_org', true), '')::uuid)"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON tickets TO supportflow_app")
    op.execute("""
        CREATE OR REPLACE FUNCTION chat_claim_run(p_queue_name text)
        RETURNS TABLE(organization_id uuid, run_id uuid)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        BEGIN
            RETURN QUERY WITH next_run AS (
                SELECT r.id FROM chat_runs r
                JOIN conversations c ON c.id = r.conversation_id
                    AND c.organization_id = r.organization_id
                WHERE r.status = 'queued' AND r.queue_name = p_queue_name
                    AND c.owner_state = 'ai'
                ORDER BY r.created_at, r.id FOR UPDATE OF r SKIP LOCKED LIMIT 1
            )
            UPDATE chat_runs r SET status = 'running', started_at = now()
            FROM next_run WHERE r.id = next_run.id
            RETURNING r.organization_id, r.id;
        END $$
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION chat_claim_run(text)")
    op.execute("""
        CREATE FUNCTION chat_claim_run(p_queue_name text)
        RETURNS TABLE(organization_id uuid, run_id uuid)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        BEGIN
            RETURN QUERY WITH next_run AS (
                SELECT r.id FROM chat_runs r WHERE r.status = 'queued'
                    AND r.queue_name = p_queue_name
                ORDER BY r.created_at, r.id FOR UPDATE SKIP LOCKED LIMIT 1
            )
            UPDATE chat_runs r SET status = 'running', started_at = now()
            FROM next_run WHERE r.id = next_run.id
            RETURNING r.organization_id, r.id;
        END $$
    """)
    op.execute("REVOKE ALL ON FUNCTION chat_claim_run(text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION chat_claim_run(text) TO supportflow_app")
    op.drop_table("tickets")
    op.drop_constraint("ck_chat_events_type", "chat_events", type_="check")
    op.create_check_constraint(
        "ck_chat_events_type", "chat_events", "event_type IN ('delta', 'done', 'error')"
    )
    op.drop_constraint("ck_chat_runs_status", "chat_runs", type_="check")
    op.create_check_constraint(
        "ck_chat_runs_status",
        "chat_runs",
        "status IN ('queued', 'running', 'done', 'error')",
    )
    op.drop_column("chat_runs", "outcome")
    op.drop_constraint("ck_messages_role", "messages", type_="check")
    op.create_check_constraint("ck_messages_role", "messages", "role IN ('customer', 'assistant')")
    op.drop_constraint("fk_messages_staff", "messages", type_="foreignkey")
    op.drop_column("messages", "sender_user_id")
    op.drop_index("ix_conversations_inbox", table_name="conversations")
    op.drop_constraint("ck_conversations_owner", "conversations", type_="check")
    op.drop_constraint("fk_conversations_assignee", "conversations", type_="foreignkey")
    op.drop_column("conversations", "consecutive_failures")
    op.drop_column("conversations", "assigned_user_id")
    op.drop_column("conversations", "owner_version")
    op.drop_column("conversations", "owner_state")
