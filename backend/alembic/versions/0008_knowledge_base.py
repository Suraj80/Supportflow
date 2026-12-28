"""Tenant-scoped documents, chunks, and citation metadata.

Revision ID: 0008_knowledge_base
Revises: 0007_expire_stalled_chat_runs
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0008_knowledge_base"
down_revision: str | None = "0007_expire_stalled_chat_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column(
            "citations", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
    )
    op.create_table(
        "documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("uploaded_by", postgresql.UUID(as_uuid=True)),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("media_type", sa.String(40), nullable=False),
        sa.Column("file_bytes", sa.LargeBinary(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("queue_name", sa.String(40), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("active_generation", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("target_generation", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(300)),
        sa.Column(
            "queued_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("organization_id", "id", name="uq_documents_org_id"),
        sa.UniqueConstraint("organization_id", "content_hash", name="uq_documents_org_hash"),
        sa.CheckConstraint(
            "status IN ('queued', 'processing', 'ready', 'failed')", name="ck_documents_status"
        ),
        sa.CheckConstraint("byte_size > 0 AND byte_size <= 10485760", name="ck_documents_size"),
    )
    op.create_index(
        "ix_documents_org_status", "documents", ["organization_id", "status", "created_at"]
    )
    op.create_index("ix_documents_queue", "documents", ["queue_name", "status", "queued_at"])
    op.create_table(
        "document_chunks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("page_number", sa.Integer()),
        sa.Column("section", sa.String(200)),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(1536), nullable=False),
        sa.Column("embedding_model", sa.String(100), nullable=False),
        sa.Column("dimension", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["documents.organization_id", "documents.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "document_id",
            "generation",
            "ordinal",
            name="uq_document_chunks_position",
        ),
    )
    op.create_index(
        "ix_document_chunks_active",
        "document_chunks",
        ["organization_id", "document_id", "generation"],
    )
    op.create_index(
        "ix_document_chunks_embedding_hnsw",
        "document_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    for table in ("documents", "document_chunks"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant ON {table} "
            "USING (organization_id = nullif(current_setting('app.current_org', true), '')::uuid) "
            "WITH CHECK (organization_id = "
            "nullif(current_setting('app.current_org', true), '')::uuid)"
        )
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO supportflow_app")
    op.execute("""
        CREATE FUNCTION knowledge_claim(p_queue text)
        RETURNS TABLE(organization_id uuid, document_id uuid)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        BEGIN
            RETURN QUERY WITH next_job AS (
                SELECT d.id FROM documents d
                WHERE d.status = 'queued' AND d.queue_name = p_queue
                ORDER BY d.queued_at, d.id FOR UPDATE SKIP LOCKED LIMIT 1
            )
            UPDATE documents d SET status = 'processing', started_at = now(),
                attempts = attempts + 1
            FROM next_job WHERE d.id = next_job.id
            RETURNING d.organization_id, d.id;
        END $$
    """)
    op.execute("REVOKE ALL ON FUNCTION knowledge_claim(text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION knowledge_claim(text) TO supportflow_app")
    op.execute("""
        CREATE FUNCTION knowledge_recover() RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        DECLARE recovered integer;
        BEGIN
            UPDATE documents SET
                status = CASE WHEN attempts < 3 THEN 'queued' ELSE 'failed' END,
                error = CASE WHEN attempts < 3 THEN NULL ELSE 'Indexing was interrupted.' END,
                queued_at = now(), started_at = NULL
            WHERE status = 'processing' AND started_at < now() - interval '10 minutes';
            GET DIAGNOSTICS recovered = ROW_COUNT;
            RETURN recovered;
        END $$
    """)
    op.execute("REVOKE ALL ON FUNCTION knowledge_recover() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION knowledge_recover() TO supportflow_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION knowledge_recover()")
    op.execute("DROP FUNCTION knowledge_claim(text)")
    op.drop_table("document_chunks")
    op.drop_table("documents")
    op.drop_column("messages", "citations")
