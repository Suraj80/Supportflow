import asyncio
import json
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text, tuple_

from app.core.config import get_settings
from app.db.models import (
    ChatEvent,
    ChatRun,
    ChatSession,
    Conversation,
    Message,
    Organization,
    Ticket,
)
from app.db.session import SessionFactory
from app.modules.auth.service import set_tenant
from app.modules.chat.service import (
    SESSION_TTL,
    authenticate,
    limit,
    new_token,
    notify_worker,
    owned_conversation,
    parse_slug,
    token_hash,
)
from app.modules.handoff.service import handoff, schedule_summary

router = APIRouter(prefix="/chat", tags=["chat"])
AuthHeader = Annotated[str | None, Header(alias="Authorization")]


class SessionRequest(BaseModel):
    organization_slug: str = Field(min_length=1, max_length=40)


class SessionResponse(BaseModel):
    token: str
    session_id: uuid.UUID
    organization_name: str
    expires_at: datetime


class ConversationResponse(BaseModel):
    id: uuid.UUID


class SendRequest(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    client_message_id: uuid.UUID


class SendResponse(BaseModel):
    message_id: uuid.UUID
    run_id: uuid.UUID | None


class HandoffResponse(BaseModel):
    ticket_id: uuid.UUID
    owner_state: str


class MessageResponse(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    citations: list[dict] = Field(default_factory=list)
    created_at: datetime


class HistoryResponse(BaseModel):
    messages: list[MessageResponse]
    owner_state: str
    active_run_id: uuid.UUID | None
    next_before: uuid.UUID | None
    latest_error: str | None


@router.post("/sessions", response_model=SessionResponse, status_code=201)
async def create_session(body: SessionRequest, request: Request) -> SessionResponse:
    organization_id = parse_slug(body.organization_slug)
    address = request.client.host if request.client else "unknown"
    await limit(f"chat:ip:{address}:org:{organization_id}:sessions", 10, 3600)
    await limit(f"chat:org:{organization_id}:sessions", 100, 3600)
    session_id = uuid.uuid4()
    token = new_token(organization_id, session_id)
    expires_at = datetime.now(UTC) + SESSION_TTL
    async with SessionFactory() as session, session.begin():
        await set_tenant(session, organization_id)
        organization = await session.get(Organization, organization_id)
        if organization is None or organization.public_chat_slug != body.organization_slug:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat unavailable")
        session.add(
            ChatSession(
                id=session_id,
                organization_id=organization_id,
                token_hash=token_hash(token),
                expires_at=expires_at,
            )
        )
        name = organization.name
    return SessionResponse(
        token=token,
        session_id=session_id,
        organization_name=name,
        expires_at=expires_at,
    )


@router.post("/conversations", response_model=ConversationResponse, status_code=201)
async def create_conversation(authorization: AuthHeader = None) -> ConversationResponse:
    guest = await authenticate(authorization)
    await limit(f"chat:session:{guest.session_id}:conversations", 10, 3600)
    conversation_id = uuid.uuid4()
    async with SessionFactory() as session, session.begin():
        await set_tenant(session, guest.organization_id)
        session.add(
            Conversation(
                id=conversation_id,
                organization_id=guest.organization_id,
                chat_session_id=guest.session_id,
            )
        )
    return ConversationResponse(id=conversation_id)


@router.get("/conversations/{conversation_id}/messages", response_model=HistoryResponse)
async def history(
    conversation_id: uuid.UUID,
    authorization: AuthHeader = None,
    before: uuid.UUID | None = None,
    limit_messages: int = Query(50, ge=1, le=100),
) -> HistoryResponse:
    guest = await authenticate(authorization)
    async with SessionFactory() as session, session.begin():
        await set_tenant(session, guest.organization_id)
        conversation = await owned_conversation(session, guest, conversation_id)
        query = select(Message).where(
            Message.organization_id == guest.organization_id,
            Message.conversation_id == conversation_id,
        )
        if before is not None:
            marker = await session.scalar(
                select(Message).where(
                    Message.id == before,
                    Message.organization_id == guest.organization_id,
                    Message.conversation_id == conversation_id,
                )
            )
            if marker is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "History cursor unavailable")
            query = query.where(
                tuple_(Message.created_at, Message.id)
                < (
                    marker.created_at,
                    marker.id,
                )
            )
        rows = (
            await session.scalars(
                query.order_by(Message.created_at.desc(), Message.id.desc()).limit(
                    limit_messages + 1
                )
            )
        ).all()
        has_more = len(rows) > limit_messages
        rows = rows[:limit_messages]
        active = await session.scalar(
            select(ChatRun.id)
            .where(
                ChatRun.organization_id == guest.organization_id,
                ChatRun.conversation_id == conversation_id,
                ChatRun.status.in_(["queued", "running"]),
            )
            .order_by(ChatRun.created_at.desc())
            .limit(1)
        )
        latest_run = await session.scalar(
            select(ChatRun)
            .where(
                ChatRun.organization_id == guest.organization_id,
                ChatRun.conversation_id == conversation_id,
            )
            .order_by(ChatRun.created_at.desc(), ChatRun.id.desc())
            .limit(1)
        )
        latest_error = None
        if latest_run is not None and latest_run.status == "error":
            latest_error = await session.scalar(
                select(ChatEvent.content)
                .where(
                    ChatEvent.organization_id == guest.organization_id,
                    ChatEvent.run_id == latest_run.id,
                    ChatEvent.event_type == "error",
                )
                .order_by(ChatEvent.id.desc())
                .limit(1)
            )
        return HistoryResponse(
            messages=[
                MessageResponse.model_validate(row, from_attributes=True) for row in reversed(rows)
            ],
            active_run_id=active,
            owner_state=conversation.owner_state,
            next_before=rows[-1].id if has_more and rows else None,
            latest_error=latest_error,
        )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=SendResponse,
    status_code=202,
)
async def send(
    conversation_id: uuid.UUID,
    body: SendRequest,
    authorization: AuthHeader = None,
) -> SendResponse:
    guest = await authenticate(authorization)
    content = body.content.strip()
    if not content:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Message cannot be blank")
    await limit(f"chat:session:{guest.session_id}:messages", 20, 3600)
    await limit(f"chat:org:{guest.organization_id}:messages", 500, 3600)
    async with SessionFactory() as session, session.begin():
        await set_tenant(session, guest.organization_id)
        conversation = await owned_conversation(session, guest, conversation_id, lock=True)
        lock_key = int.from_bytes(guest.organization_id.bytes[:8], "big", signed=True)
        await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key})
        existing = await session.scalar(
            select(Message).where(
                Message.organization_id == guest.organization_id,
                Message.conversation_id == conversation_id,
                Message.client_message_id == body.client_message_id,
            )
        )
        if existing is not None:
            if existing.content != content:
                raise HTTPException(status.HTTP_409_CONFLICT, "Message ID already used")
            run_id = await session.scalar(
                select(ChatRun.id).where(ChatRun.customer_message_id == existing.id)
            )
            return SendResponse(message_id=existing.id, run_id=run_id)
        if conversation.owner_state == "resolved":
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "This conversation is resolved; start a new chat",
            )
        run_id: uuid.UUID | None = None
        if conversation.owner_state == "ai":
            active_count = await session.scalar(
                select(func.count())
                .select_from(ChatRun)
                .where(
                    ChatRun.organization_id == guest.organization_id,
                    ChatRun.status.in_(["queued", "running"]),
                )
            )
            if active_count >= 3:
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS, "Chat is busy; try again soon"
                )
            active_in_conversation = await session.scalar(
                select(ChatRun.id)
                .where(
                    ChatRun.organization_id == guest.organization_id,
                    ChatRun.conversation_id == conversation_id,
                    ChatRun.status.in_(["queued", "running"]),
                )
                .limit(1)
            )
            if active_in_conversation is not None:
                raise HTTPException(status.HTTP_409_CONFLICT, "Wait for the current reply")
        message_id = uuid.uuid4()
        session.add(
            Message(
                id=message_id,
                organization_id=guest.organization_id,
                conversation_id=conversation_id,
                role="customer",
                content=content,
                client_message_id=body.client_message_id,
            )
        )
        await session.flush()
        if conversation.owner_state == "ai":
            run_id = uuid.uuid4()
            session.add(
                ChatRun(
                    id=run_id,
                    organization_id=guest.organization_id,
                    conversation_id=conversation_id,
                    customer_message_id=message_id,
                    queue_name=get_settings().chat_queue,
                    status="queued",
                )
            )
        else:
            ticket = await session.scalar(
                select(Ticket).where(
                    Ticket.organization_id == guest.organization_id,
                    Ticket.conversation_id == conversation_id,
                )
            )
            if ticket is not None:
                ticket.updated_at = datetime.now(UTC)
    if run_id is not None:
        await notify_worker()
    return SendResponse(message_id=message_id, run_id=run_id)


@router.post("/conversations/{conversation_id}/handoff", response_model=HandoffResponse)
async def request_handoff(
    conversation_id: uuid.UUID,
    authorization: AuthHeader = None,
) -> HandoffResponse:
    guest = await authenticate(authorization)
    await limit(f"chat:session:{guest.session_id}:handoff", 5, 3600)
    async with SessionFactory() as session, session.begin():
        await set_tenant(session, guest.organization_id)
        conversation = await owned_conversation(session, guest, conversation_id, lock=True)
        if conversation.owner_state == "resolved":
            raise HTTPException(status.HTTP_409_CONFLICT, "Conversation is resolved")
        ticket = await handoff(session, conversation, "customer_request")
        ticket_id = ticket.id
    schedule_summary(guest.organization_id, ticket_id)
    return HandoffResponse(
        ticket_id=ticket_id,
        owner_state="pending_human" if conversation.owner_state == "pending_human" else "human",
    )


@router.get("/conversations/{conversation_id}/events")
async def events(
    conversation_id: uuid.UUID,
    run_id: uuid.UUID,
    authorization: AuthHeader = None,
    after: int = Query(0, ge=0),
) -> StreamingResponse:
    guest = await authenticate(authorization)
    async with SessionFactory() as session, session.begin():
        await set_tenant(session, guest.organization_id)
        await owned_conversation(session, guest, conversation_id)
        exists = await session.scalar(
            select(ChatRun.id).where(
                ChatRun.id == run_id,
                ChatRun.organization_id == guest.organization_id,
                ChatRun.conversation_id == conversation_id,
            )
        )
        if exists is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run unavailable")

    async def stream():
        cursor = after
        idle = 0
        while True:
            async with SessionFactory() as session, session.begin():
                await set_tenant(session, guest.organization_id)
                rows = (
                    await session.scalars(
                        select(ChatEvent)
                        .where(
                            ChatEvent.organization_id == guest.organization_id,
                            ChatEvent.conversation_id == conversation_id,
                            ChatEvent.run_id == run_id,
                            ChatEvent.id > cursor,
                        )
                        .order_by(ChatEvent.id)
                        .limit(100)
                    )
                ).all()
                events_to_send = [(row.id, row.event_type, row.content) for row in rows]
                run_status = await session.scalar(
                    select(ChatRun.status).where(
                        ChatRun.id == run_id,
                        ChatRun.organization_id == guest.organization_id,
                    )
                )
            for event_id, event_type, content in events_to_send:
                cursor = event_id
                data = json.dumps({"run_id": str(run_id), "content": content})
                yield f"id: {event_id}\nevent: {event_type}\ndata: {data}\n\n"
                if event_type in {"done", "error", "cancelled"}:
                    return
            if not events_to_send:
                if run_status in {"done", "error", "cancelled"}:
                    return
                idle += 1
                if idle >= 25:
                    idle = 0
                    yield ": heartbeat\n\n"
                await asyncio.sleep(0.4)
            else:
                idle = 0

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
