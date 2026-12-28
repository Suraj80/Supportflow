import hashlib
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import select, text

from app.core.config import get_settings
from app.db.models import Document
from app.modules.auth.dependencies import AuthContext, require_roles
from app.modules.knowledge.service import MAX_FILE_BYTES

router = APIRouter(prefix="/documents", tags=["documents"])
Admin = Annotated[AuthContext, Depends(require_roles("org_admin"))]
DocumentFile = Annotated[UploadFile, File()]


class DocumentResponse(BaseModel):
    id: uuid.UUID
    filename: str
    media_type: str
    byte_size: int
    status: str
    error: str | None
    active_generation: int
    created_at: datetime


def describe(document: Document) -> DocumentResponse:
    return DocumentResponse.model_validate(document, from_attributes=True)


async def notify() -> None:
    redis = Redis.from_url(get_settings().redis_url)
    try:
        await redis.publish("supportflow:knowledge", "queued")
    except Exception:
        pass
    finally:
        await redis.aclose()


@router.get("", response_model=list[DocumentResponse])
async def list_documents(context: Admin) -> list[DocumentResponse]:
    rows = (
        await context.session.scalars(
            select(Document)
            .where(Document.organization_id == context.organization_id)
            .order_by(Document.created_at.desc())
            .limit(200)
        )
    ).all()
    return [describe(row) for row in rows]


@router.post("", response_model=DocumentResponse, status_code=201)
async def upload_document(context: Admin, file: DocumentFile) -> DocumentResponse:
    filename = (file.filename or "").replace("\\", "/").split("/")[-1].strip()
    suffix = filename.rsplit(".", 1)[-1].lower()
    allowed = {"pdf": "application/pdf", "md": "text/markdown", "txt": "text/plain"}
    if not filename or len(filename) > 255 or suffix not in allowed:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Use a PDF, Markdown, or text file"
        )
    data = await file.read(MAX_FILE_BYTES + 1)
    if not data or len(data) > MAX_FILE_BYTES:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File must be 1 byte to 10 MB"
        )
    if suffix == "pdf" and not data.startswith(b"%PDF-"):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "File is not a PDF")
    if suffix != "pdf":
        try:
            data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Text must use UTF-8"
            ) from exc
        if b"\x00" in data:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Binary content is not supported"
            )
    checksum = hashlib.sha256(data).hexdigest()
    lock_key = int.from_bytes(context.organization_id.bytes[:8], "big", signed=True)
    await context.session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key})
    existing = await context.session.scalar(
        select(Document.id).where(
            Document.organization_id == context.organization_id,
            Document.content_hash == checksum,
        )
    )
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Document already uploaded: {existing}")
    document = Document(
        id=uuid.uuid4(),
        organization_id=context.organization_id,
        uploaded_by=context.user.id,
        filename=filename,
        media_type=allowed[suffix],
        file_bytes=data,
        byte_size=len(data),
        content_hash=checksum,
        queue_name=get_settings().knowledge_queue,
        status="queued",
        active_generation=0,
        target_generation=1,
        attempts=0,
    )
    context.session.add(document)
    await context.session.flush()
    await notify()
    return describe(document)


@router.delete("/{document_id}", status_code=204)
async def delete_document(document_id: uuid.UUID, context: Admin) -> None:
    document = await context.session.scalar(
        select(Document)
        .where(
            Document.id == document_id,
            Document.organization_id == context.organization_id,
        )
        .with_for_update()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document unavailable")
    await context.session.delete(document)


@router.post("/{document_id}/reindex", response_model=DocumentResponse, status_code=202)
async def reindex_document(document_id: uuid.UUID, context: Admin) -> DocumentResponse:
    document = await context.session.scalar(
        select(Document)
        .where(
            Document.id == document_id,
            Document.organization_id == context.organization_id,
        )
        .with_for_update()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document unavailable")
    if document.status in {"queued", "processing"}:
        raise HTTPException(status.HTTP_409_CONFLICT, "Document is already indexing")
    document.status = "queued"
    document.target_generation = document.active_generation + 1
    document.attempts = 0
    document.error = None
    document.started_at = None
    document.queued_at = datetime.now(UTC)
    await context.session.flush()
    await notify()
    return describe(document)
