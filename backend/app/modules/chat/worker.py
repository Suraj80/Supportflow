"""Run with `python -m app.modules.chat.worker` from the backend directory."""

import asyncio
import logging
import uuid
from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy import select, text

from app.core.config import get_settings
from app.db.models import ChatEvent, ChatRun, Conversation, Message
from app.db.session import SessionFactory
from app.modules.auth.service import set_tenant
from app.modules.chat.model import stream_reply
from app.modules.handoff.service import handoff, schedule_summary
from app.modules.knowledge.grounded import REFUSAL, answer_question
from app.modules.knowledge.retrieval import (
    citations_still_active,
    has_knowledge,
    retrieve,
)

logger = logging.getLogger(__name__)


class RunCancelled(Exception):
    pass


async def claim_run(
    queue_name: str | None = None,
) -> tuple[uuid.UUID, uuid.UUID] | None:
    async with SessionFactory() as session, session.begin():
        row = (
            await session.execute(
                text("SELECT * FROM chat_claim_run(:queue_name)"),
                {"queue_name": queue_name or get_settings().chat_queue},
            )
        ).first()
        return (row[0], row[1]) if row else None


async def maintain_runs() -> None:
    async with SessionFactory() as session, session.begin():
        await session.execute(text("SELECT chat_fail_abandoned()"))
        await session.execute(text("SELECT chat_purge_events()"))


async def run_once(organization_id: uuid.UUID, run_id: uuid.UUID) -> None:
    async with SessionFactory() as session, session.begin():
        await set_tenant(session, organization_id)
        run = await session.get(ChatRun, run_id)
        if run is None or run.status != "running":
            return
        conversation_id = run.conversation_id
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None or conversation.owner_state != "ai":
            return
        history = (
            await session.execute(
                select(Message.role, Message.content)
                .where(
                    Message.organization_id == organization_id,
                    Message.conversation_id == conversation_id,
                )
                .order_by(Message.created_at, Message.id)
            )
        ).all()

    answer = ""
    citations: list[dict] = []
    unsupported = False
    auto_ticket_id: uuid.UUID | None = None
    try:

        async def chunks():
            nonlocal citations, unsupported, auto_ticket_id
            question = history[-1][1]
            greeting = question.lower().strip(" .!?") in {
                "hi",
                "hello",
                "thanks",
                "thank you",
            }
            if not greeting and await has_knowledge(organization_id):
                evidence = await retrieve(organization_id, question)
                grounded = await answer_question(question, evidence)
                citations = grounded.citations
                if citations and not await citations_still_active(organization_id, citations):
                    citations = []
                    grounded = type(grounded)(REFUSAL, [])
                unsupported = grounded.text == REFUSAL
                if unsupported:
                    async with SessionFactory() as session, session.begin():
                        await set_tenant(session, organization_id)
                        conversation = await session.get(
                            Conversation, conversation_id, with_for_update=True
                        )
                        run = await session.get(ChatRun, run_id, with_for_update=True)
                        if (
                            conversation is None
                            or conversation.owner_state != "ai"
                            or run is None
                            or run.status != "running"
                        ):
                            raise RunCancelled()
                        if conversation.consecutive_failures >= 1:
                            ticket = await handoff(session, conversation, "unsupported_answer")
                            auto_ticket_id = ticket.id
                    if auto_ticket_id is not None:
                        return
                for position in range(0, len(grounded.text), 80):
                    yield grounded.text[position : position + 80]
            else:
                async for chunk in stream_reply([(row[0], row[1]) for row in history]):
                    yield chunk

        async with asyncio.timeout(75):
            async for chunk in chunks():
                if len(answer) + len(chunk) > 4000:
                    break
                answer += chunk
                async with SessionFactory() as session, session.begin():
                    await set_tenant(session, organization_id)
                    conversation = await session.get(
                        Conversation, conversation_id, with_for_update=True
                    )
                    run = await session.get(ChatRun, run_id, with_for_update=True)
                    if (
                        conversation is None
                        or conversation.owner_state != "ai"
                        or run is None
                        or run.status != "running"
                    ):
                        raise RunCancelled()
                    session.add(
                        ChatEvent(
                            organization_id=organization_id,
                            conversation_id=conversation_id,
                            run_id=run_id,
                            event_type="delta",
                            content=chunk,
                        )
                    )
        if auto_ticket_id is not None:
            schedule_summary(organization_id, auto_ticket_id)
            return
        if not answer:
            raise RuntimeError("Model returned an empty reply")
        async with SessionFactory() as session, session.begin():
            await set_tenant(session, organization_id)
            conversation = await session.get(Conversation, conversation_id, with_for_update=True)
            run = await session.get(ChatRun, run_id, with_for_update=True)
            if (
                conversation is None
                or conversation.owner_state != "ai"
                or run is None
                or run.status != "running"
            ):
                return
            session.add(
                Message(
                    organization_id=organization_id,
                    conversation_id=conversation_id,
                    role="assistant",
                    content=answer,
                    citations=citations,
                )
            )
            session.add(
                ChatEvent(
                    organization_id=organization_id,
                    conversation_id=conversation_id,
                    run_id=run_id,
                    event_type="done",
                    content="",
                )
            )
            run.status = "done"
            run.outcome = "unsupported" if unsupported else "answered"
            run.completed_at = datetime.now(UTC)
            conversation.consecutive_failures = (
                conversation.consecutive_failures + 1 if unsupported else 0
            )
    except RunCancelled:
        return
    except Exception:
        logger.exception("Chat run failed: %s", run_id)
        ticket_id: uuid.UUID | None = None
        async with SessionFactory() as session, session.begin():
            await set_tenant(session, organization_id)
            conversation = await session.get(Conversation, conversation_id, with_for_update=True)
            run = await session.get(ChatRun, run_id, with_for_update=True)
            if (
                conversation is None
                or conversation.owner_state != "ai"
                or run is None
                or run.status != "running"
            ):
                return
            conversation.consecutive_failures += 1
            if conversation.consecutive_failures >= 2:
                ticket = await handoff(session, conversation, "model_failure")
                ticket_id = ticket.id
            else:
                session.add(
                    ChatEvent(
                        organization_id=organization_id,
                        conversation_id=conversation_id,
                        run_id=run_id,
                        event_type="error",
                        content="The reply could not be completed. Please try again.",
                    )
                )
                run.status = "error"
                run.outcome = "failed"
                run.completed_at = datetime.now(UTC)
        if ticket_id is not None:
            schedule_summary(organization_id, ticket_id)


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    redis = Redis.from_url(get_settings().redis_url)
    pubsub = redis.pubsub()
    subscribed = False
    last_reconcile = 0.0
    try:
        while True:
            now = asyncio.get_running_loop().time()
            if now - last_reconcile > 15:
                await maintain_runs()
                last_reconcile = now
            claimed = await claim_run()
            if claimed:
                await run_once(*claimed)
                continue
            try:
                if not subscribed:
                    await pubsub.subscribe("supportflow:chat")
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
