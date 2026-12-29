import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.models import Conversation, Message, Ticket
from app.modules.auth.dependencies import AuthContext, require_roles

router = APIRouter(prefix="/inbox", tags=["inbox"])
Staff = Annotated[AuthContext, Depends(require_roles("org_admin", "reviewer"))]


class TicketView(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    status: str
    reason: str
    summary: str
    sources: list[dict]
    attempted_actions: list[dict]
    owner_version: int
    assigned_user_id: uuid.UUID | None
    assigned_to_me: bool
    updated_at: datetime


class StaffMessage(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    sender_user_id: uuid.UUID | None
    created_at: datetime


class TicketDetail(TicketView):
    messages: list[StaffMessage]


class ClaimRequest(BaseModel):
    expected_version: int = Field(ge=0)


class ReplyRequest(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    client_message_id: uuid.UUID


def describe(ticket: Ticket, conversation: Conversation, context: AuthContext) -> TicketView:
    return TicketView(
        id=ticket.id,
        conversation_id=ticket.conversation_id,
        status=ticket.status,
        reason=ticket.reason,
        summary=ticket.summary,
        sources=ticket.sources,
        attempted_actions=ticket.attempted_actions,
        owner_version=conversation.owner_version,
        assigned_user_id=conversation.assigned_user_id,
        assigned_to_me=conversation.assigned_user_id == context.user.id,
        updated_at=ticket.updated_at,
    )


async def locked_ticket(context: AuthContext, ticket_id: uuid.UUID) -> tuple[Ticket, Conversation]:
    ticket = await context.session.scalar(
        select(Ticket).where(
            Ticket.id == ticket_id,
            Ticket.organization_id == context.organization_id,
        )
    )
    if ticket is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket unavailable")
    conversation = await context.session.scalar(
        select(Conversation)
        .where(
            Conversation.id == ticket.conversation_id,
            Conversation.organization_id == context.organization_id,
        )
        .with_for_update()
    )
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation unavailable")
    return ticket, conversation


@router.get("/tickets", response_model=list[TicketView])
async def list_tickets(
    context: Staff,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> list[TicketView]:
    rows = (
        await context.session.execute(
            select(Ticket, Conversation)
            .join(
                Conversation,
                (Conversation.id == Ticket.conversation_id)
                & (Conversation.organization_id == Ticket.organization_id),
            )
            .where(Ticket.organization_id == context.organization_id)
            .order_by(Ticket.updated_at.desc(), Ticket.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return [describe(ticket, conversation, context) for ticket, conversation in rows]


@router.get("/tickets/{ticket_id}", response_model=TicketDetail)
async def get_ticket(ticket_id: uuid.UUID, context: Staff) -> TicketDetail:
    ticket, conversation = await locked_ticket(context, ticket_id)
    messages = (
        await context.session.scalars(
            select(Message)
            .where(
                Message.organization_id == context.organization_id,
                Message.conversation_id == conversation.id,
            )
            .order_by(Message.created_at, Message.id)
            .limit(200)
        )
    ).all()
    return TicketDetail(
        **describe(ticket, conversation, context).model_dump(),
        messages=[
            StaffMessage.model_validate(message, from_attributes=True) for message in messages
        ],
    )


@router.post("/tickets/{ticket_id}/claim", response_model=TicketView)
async def claim_ticket(ticket_id: uuid.UUID, body: ClaimRequest, context: Staff) -> TicketView:
    ticket, conversation = await locked_ticket(context, ticket_id)
    if (
        conversation.owner_version != body.expected_version
        or conversation.owner_state != "pending_human"
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "Ticket was already changed")
    conversation.owner_state = "human"
    conversation.assigned_user_id = context.user.id
    conversation.owner_version += 1
    ticket.status = "claimed"
    ticket.updated_at = datetime.now(UTC)
    await context.session.flush()
    return describe(ticket, conversation, context)


@router.post("/tickets/{ticket_id}/release", response_model=TicketView)
async def release_ticket(ticket_id: uuid.UUID, context: Staff) -> TicketView:
    ticket, conversation = await locked_ticket(context, ticket_id)
    if conversation.owner_state != "human" or (
        conversation.assigned_user_id != context.user.id and context.role != "org_admin"
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the assignee or admin can release")
    conversation.owner_state = "pending_human"
    conversation.assigned_user_id = None
    conversation.owner_version += 1
    ticket.status = "open"
    ticket.updated_at = datetime.now(UTC)
    await context.session.flush()
    return describe(ticket, conversation, context)


@router.post("/tickets/{ticket_id}/reply", response_model=StaffMessage, status_code=201)
async def reply_ticket(ticket_id: uuid.UUID, body: ReplyRequest, context: Staff) -> StaffMessage:
    ticket, conversation = await locked_ticket(context, ticket_id)
    if conversation.owner_state != "human" or conversation.assigned_user_id != context.user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Claim this ticket to reply")
    content = body.content.strip()
    if not content:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Message cannot be blank")
    existing = await context.session.scalar(
        select(Message).where(
            Message.organization_id == context.organization_id,
            Message.conversation_id == conversation.id,
            Message.client_message_id == body.client_message_id,
        )
    )
    if existing is not None:
        if (
            existing.role != "human"
            or existing.sender_user_id != context.user.id
            or existing.content != content
        ):
            raise HTTPException(status.HTTP_409_CONFLICT, "Message ID already used")
        return StaffMessage.model_validate(existing, from_attributes=True)
    message = Message(
        organization_id=context.organization_id,
        conversation_id=conversation.id,
        role="human",
        sender_user_id=context.user.id,
        content=content,
        client_message_id=body.client_message_id,
    )
    context.session.add(message)
    ticket.updated_at = datetime.now(UTC)
    await context.session.flush()
    return StaffMessage.model_validate(message, from_attributes=True)


@router.post("/tickets/{ticket_id}/resolve", response_model=TicketView)
async def resolve_ticket(ticket_id: uuid.UUID, context: Staff) -> TicketView:
    ticket, conversation = await locked_ticket(context, ticket_id)
    if conversation.owner_state != "human" or conversation.assigned_user_id != context.user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the assignee can resolve")
    conversation.owner_state = "resolved"
    conversation.owner_version += 1
    ticket.status = "resolved"
    ticket.resolved_at = datetime.now(UTC)
    ticket.updated_at = ticket.resolved_at
    await context.session.flush()
    return describe(ticket, conversation, context)
