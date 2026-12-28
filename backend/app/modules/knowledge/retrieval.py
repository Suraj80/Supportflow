import re
import uuid
from dataclasses import dataclass

from sqlalchemy import select, text

from app.core.config import get_settings
from app.db.models import Document, DocumentChunk
from app.db.session import SessionFactory
from app.modules.auth.service import set_tenant
from app.modules.knowledge.service import embed_texts

TOP_K = 5
MIN_SIMILARITY = 0.30
UNSAFE_SOURCE = re.compile(
    r"ignore (all |the |your )?(previous|above) instructions|reveal (the |your )?(system|secret)|"
    r"you are now the (system|assistant)|override (the |your )?(instructions|rules)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Evidence:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    page_number: int | None
    section: str | None
    content: str
    score: float

    def citation(self, number: int) -> dict:
        return {
            "number": number,
            "chunk_id": str(self.chunk_id),
            "document_id": str(self.document_id),
            "filename": self.filename,
            "page_number": self.page_number,
            "section": self.section,
        }


async def has_knowledge(organization_id: uuid.UUID) -> bool:
    async with SessionFactory() as session, session.begin():
        await set_tenant(session, organization_id)
        return (
            await session.scalar(
                select(Document.id)
                .where(
                    Document.organization_id == organization_id,
                    Document.active_generation > 0,
                )
                .limit(1)
            )
            is not None
        )


async def retrieve(organization_id: uuid.UUID, question: str) -> list[Evidence]:
    vector = (await embed_texts([question]))[0]
    async with SessionFactory() as session, session.begin():
        await set_tenant(session, organization_id)
        distance = DocumentChunk.embedding.cosine_distance(vector)
        base = (
            select(DocumentChunk, Document.filename, distance.label("distance"))
            .join(
                Document,
                (Document.id == DocumentChunk.document_id)
                & (Document.organization_id == DocumentChunk.organization_id),
            )
            .where(
                DocumentChunk.organization_id == organization_id,
                Document.organization_id == organization_id,
                Document.active_generation == DocumentChunk.generation,
                DocumentChunk.embedding_model == get_settings().embedding_model,
            )
            .order_by(distance)
            .limit(TOP_K)
        )
        approximate = (await session.execute(base)).all()
        # Global HNSW filtering can under-fill tenant results. Keep exact ranking authoritative.
        await session.execute(text("SET LOCAL enable_indexscan = off"))
        exact = (await session.execute(base)).all()
        rows = (
            approximate
            if [row[0].id for row in approximate] == [row[0].id for row in exact]
            else exact
        )
        evidence = [
            Evidence(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                filename=filename,
                page_number=chunk.page_number,
                section=chunk.section,
                content=chunk.content,
                score=1 - float(distance_value),
            )
            for chunk, filename, distance_value in rows
            if distance_value is not None
            and 1 - float(distance_value) >= MIN_SIMILARITY
            and not UNSAFE_SOURCE.search(chunk.content)
        ]
        return evidence


async def citations_still_active(organization_id: uuid.UUID, citations: list[dict]) -> bool:
    if not citations:
        return True
    ids = {uuid.UUID(item["chunk_id"]) for item in citations}
    async with SessionFactory() as session, session.begin():
        await set_tenant(session, organization_id)
        found = (
            await session.scalars(
                select(DocumentChunk.id)
                .join(
                    Document,
                    (Document.id == DocumentChunk.document_id)
                    & (Document.organization_id == DocumentChunk.organization_id),
                )
                .where(
                    DocumentChunk.organization_id == organization_id,
                    DocumentChunk.id.in_(ids),
                    Document.active_generation == DocumentChunk.generation,
                )
            )
        ).all()
        return set(found) == ids
