import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import ChatSession, Conversation
from app.db.session import SessionFactory
from app.modules.auth.service import set_tenant

SESSION_TTL = timedelta(hours=24)


@dataclass(frozen=True)
class Guest:
    organization_id: uuid.UUID
    session_id: uuid.UUID


def public_slug(organization_id: uuid.UUID) -> str:
    return f"org-{organization_id.hex}"


def parse_slug(slug: str) -> uuid.UUID:
    if not slug.startswith("org-") or len(slug) != 36:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat unavailable")
    try:
        return uuid.UUID(hex=slug[4:])
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat unavailable") from exc


def new_token(organization_id: uuid.UUID, session_id: uuid.UUID) -> str:
    return f"{organization_id.hex}.{session_id.hex}.{secrets.token_urlsafe(32)}"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def authenticate(authorization: str | None) -> Guest:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Guest session required")
    token = authorization[7:]
    parts = token.split(".")
    if len(parts) != 3 or len(parts[2]) < 32 or len(token) > 256:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid guest session")
    try:
        organization_id = uuid.UUID(hex=parts[0])
        session_id = uuid.UUID(hex=parts[1])
    except ValueError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid guest session") from exc
    async with SessionFactory() as session, session.begin():
        await set_tenant(session, organization_id)
        record = await session.scalar(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.organization_id == organization_id,
            )
        )
        if (
            record is None
            or record.expires_at <= datetime.now(UTC)
            or not hmac.compare_digest(record.token_hash, token_hash(token))
        ):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Guest session expired or invalid")
    return Guest(organization_id, session_id)


async def owned_conversation(
    session: AsyncSession, guest: Guest, conversation_id: uuid.UUID, lock: bool = False
) -> Conversation:
    query = select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.organization_id == guest.organization_id,
        Conversation.chat_session_id == guest.session_id,
    )
    if lock:
        query = query.with_for_update()
    conversation = await session.scalar(query)
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation unavailable")
    return conversation


async def limit(key: str, maximum: int, period_seconds: int) -> None:
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, period_seconds)
    except Exception as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Chat temporarily unavailable"
        ) from exc
    finally:
        await redis.aclose()
    if count > maximum:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Chat rate limit reached")


async def notify_worker() -> None:
    # The worker polls PostgreSQL as well; Redis is only a low-latency wake-up hint.
    redis = Redis.from_url(get_settings().redis_url)
    try:
        await redis.publish("supportflow:chat", "queued")
    except Exception:
        pass
    finally:
        await redis.aclose()
