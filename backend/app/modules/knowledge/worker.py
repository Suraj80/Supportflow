"""Run with `python -m app.modules.knowledge.worker` for a separate ingestion worker."""

import asyncio
import logging
import uuid
from datetime import UTC, datetime

import httpx
from redis.asyncio import Redis
from sqlalchemy import delete, text

from app.core.config import get_settings
from app.db.models import Document, DocumentChunk
from app.db.session import SessionFactory
from app.modules.auth.service import set_tenant
from app.modules.knowledge.service import ExtractionError, chunk_sources, embed_texts, extract

logger = logging.getLogger(__name__)


async def claim_document(queue_name: str | None = None) -> tuple[uuid.UUID, uuid.UUID] | None:
    async with SessionFactory() as session, session.begin():
        row = (
            await session.execute(
                text("SELECT * FROM knowledge_claim(:queue_name)"),
                {"queue_name": queue_name or get_settings().knowledge_queue},
            )
        ).first()
        return (row[0], row[1]) if row else None


async def recover_documents() -> None:
    async with SessionFactory() as session, session.begin():
        await session.execute(text("SELECT knowledge_recover()"))


def retryable(exc: Exception) -> bool:
    return isinstance(exc, (httpx.ConnectError, httpx.TimeoutException)) or (
        isinstance(exc, httpx.HTTPStatusError)
        and exc.response.status_code in {429, 500, 502, 503, 504}
    )


async def index_document(organization_id: uuid.UUID, document_id: uuid.UUID) -> None:
    async with SessionFactory() as session, session.begin():
        await set_tenant(session, organization_id)
        document = await session.get(Document, document_id)
        if document is None or document.status != "processing":
            return
        filename = document.filename
        data = document.file_bytes
        generation = document.target_generation
        attempts = document.attempts
    try:
        chunks = chunk_sources(extract(filename, data))
        vectors = await embed_texts([chunk.content for chunk in chunks])
        if len(vectors) != len(chunks):
            raise RuntimeError("Embedding provider returned an incomplete document")
        async with SessionFactory() as session, session.begin():
            await set_tenant(session, organization_id)
            document = await session.get(Document, document_id, with_for_update=True)
            if (
                document is None
                or document.status != "processing"
                or document.target_generation != generation
            ):
                return
            await session.execute(
                delete(DocumentChunk).where(
                    DocumentChunk.organization_id == organization_id,
                    DocumentChunk.document_id == document_id,
                    DocumentChunk.generation == generation,
                )
            )
            session.add_all(
                [
                    DocumentChunk(
                        id=uuid.uuid4(),
                        organization_id=organization_id,
                        document_id=document_id,
                        generation=generation,
                        ordinal=chunk.ordinal,
                        page_number=chunk.page_number,
                        section=chunk.section,
                        content=chunk.content,
                        embedding=vector,
                        embedding_model=get_settings().embedding_model,
                        dimension=len(vector),
                    )
                    for chunk, vector in zip(chunks, vectors, strict=True)
                ]
            )
            document.active_generation = generation
            document.status = "ready"
            document.error = None
            document.started_at = None
            await session.flush()
            await session.execute(
                delete(DocumentChunk).where(
                    DocumentChunk.organization_id == organization_id,
                    DocumentChunk.document_id == document_id,
                    DocumentChunk.generation != generation,
                )
            )
    except Exception as exc:
        logger.exception("Document indexing failed: %s", document_id)
        if retryable(exc) and attempts < 3:
            await asyncio.sleep(min(2**attempts, 8))
        async with SessionFactory() as session, session.begin():
            await set_tenant(session, organization_id)
            document = await session.get(Document, document_id, with_for_update=True)
            if (
                document is None
                or document.status != "processing"
                or document.target_generation != generation
            ):
                return
            if retryable(exc) and attempts < 3:
                document.status = "queued"
                document.queued_at = datetime.now(UTC)
                document.error = None
            else:
                document.status = "failed"
                document.error = (
                    str(exc)[:300]
                    if isinstance(exc, ExtractionError)
                    else "Indexing failed; retry this document."
                )
            document.started_at = None


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    redis = Redis.from_url(get_settings().redis_url)
    pubsub = redis.pubsub()
    subscribed = False
    last_recovery = 0.0
    try:
        while True:
            now = asyncio.get_running_loop().time()
            if now - last_recovery > 30:
                await recover_documents()
                last_recovery = now
            claimed = await claim_document()
            if claimed:
                await index_document(*claimed)
                continue
            try:
                if not subscribed:
                    await pubsub.subscribe("supportflow:knowledge")
                    subscribed = True
                await pubsub.get_message(ignore_subscribe_messages=True, timeout=1)
            except Exception:
                subscribed = False
                await asyncio.sleep(1)
    finally:
        await pubsub.aclose()
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
