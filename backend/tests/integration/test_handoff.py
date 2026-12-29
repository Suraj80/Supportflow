import asyncio
import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.db.session import engine as app_engine
from app.main import app
from app.modules.chat.worker import claim_run, run_once


@pytest.mark.asyncio
async def test_handoff_inbox_ownership_and_failure_trigger(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    queue = f"test-{uuid.uuid4().hex}"
    monkeypatch.setattr(settings, "chat_queue", queue)
    monkeypatch.setattr(settings, "chat_model", "fake")
    owner_engine = create_async_engine(settings.database_url)
    created: list[tuple[str, str]] = []
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            tenants = []
            for label in ("a", "b"):
                email = f"handoff-{uuid.uuid4()}@example.com"
                registered = await client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": email,
                        "password": "a-long-local-test-password",
                        "organization_name": f"Handoff {label}",
                    },
                )
                assert registered.status_code == 201, registered.text
                identity = registered.json()
                created.append((identity["user_id"], identity["organization_id"]))
                login = await client.post(
                    "/api/v1/auth/login",
                    json={
                        "email": email,
                        "password": "a-long-local-test-password",
                    },
                )
                assert login.status_code == 200
                staff = {"Authorization": f"Bearer {login.json()['access_token']}"}
                session = await client.post(
                    "/api/v1/chat/sessions",
                    json={
                        "organization_slug": f"org-{uuid.UUID(identity['organization_id']).hex}",
                    },
                )
                assert session.status_code == 201
                guest = {"Authorization": f"Bearer {session.json()['token']}"}
                conversation = await client.post("/api/v1/chat/conversations", headers=guest)
                assert conversation.status_code == 201
                tenants.append((identity, staff, guest, conversation.json()["id"]))
            alpha, staff_a, guest_a, conversation_a = tenants[0]
            _, staff_b, guest_b, _ = tenants[1]
            path = f"/api/v1/chat/conversations/{conversation_a}"
            sent = await client.post(
                f"{path}/messages",
                headers=guest_a,
                json={
                    "content": "I need help with a return",
                    "client_message_id": str(uuid.uuid4()),
                },
            )
            assert sent.status_code == 202
            claimed_run = await claim_run(queue)
            assert claimed_run and claimed_run[1] == uuid.UUID(sent.json()["run_id"])
            first_chunk = asyncio.Event()
            continue_reply = asyncio.Event()

            async def slow_reply(_history):
                yield "Partial answer"
                first_chunk.set()
                await continue_reply.wait()
                yield " that must be discarded"

            monkeypatch.setattr("app.modules.chat.worker.stream_reply", slow_reply)
            running = asyncio.create_task(run_once(*claimed_run))
            await asyncio.wait_for(first_chunk.wait(), 5)
            requested = await client.post(f"{path}/handoff", headers=guest_a)
            assert requested.status_code == 200, requested.text
            ticket_id = requested.json()["ticket_id"]
            assert (await client.post(f"{path}/handoff", headers=guest_a)).json()[
                "ticket_id"
            ] == ticket_id
            continue_reply.set()
            await asyncio.wait_for(running, 5)
            history = await client.get(f"{path}/messages", headers=guest_a)
            assert history.json()["owner_state"] == "pending_human"
            assert [row["role"] for row in history.json()["messages"]] == ["customer"]
            events = await client.get(
                f"{path}/events", headers=guest_a, params={"run_id": sent.json()["run_id"]}
            )
            assert "event: cancelled" in events.text
            assert "event: delta" in events.text
            assert "event: done" not in events.text
            assert (await client.get(f"{path}/messages", headers=guest_b)).status_code == 404
            assert (
                await client.get(f"/api/v1/inbox/tickets/{ticket_id}", headers=staff_b)
            ).status_code == 404

            tickets = await client.get("/api/v1/inbox/tickets", headers=staff_a)
            assert tickets.status_code == 200
            assert len(tickets.json()) == 1
            version = tickets.json()[0]["owner_version"]
            claim_path = f"/api/v1/inbox/tickets/{ticket_id}/claim"
            claimed = await client.post(
                claim_path, headers=staff_a, json={"expected_version": version}
            )
            assert claimed.status_code == 200, claimed.text
            assert claimed.json()["assigned_to_me"] is True
            assert (
                await client.post(claim_path, headers=staff_a, json={"expected_version": version})
            ).status_code == 409
            pending_message = await client.post(
                f"{path}/messages",
                headers=guest_a,
                json={
                    "content": "Here are more details",
                    "client_message_id": str(uuid.uuid4()),
                },
            )
            assert pending_message.status_code == 202
            assert pending_message.json()["run_id"] is None
            staff_reply = await client.post(
                f"/api/v1/inbox/tickets/{ticket_id}/reply",
                headers=staff_a,
                json={
                    "content": "I can help with that return.",
                    "client_message_id": str(uuid.uuid4()),
                },
            )
            assert staff_reply.status_code == 201, staff_reply.text
            history = await client.get(f"{path}/messages", headers=guest_a)
            assert history.json()["owner_state"] == "human"
            assert history.json()["messages"][-1]["role"] == "human"
            assert "I can help" in history.json()["messages"][-1]["content"]
            released = await client.post(
                f"/api/v1/inbox/tickets/{ticket_id}/release", headers=staff_a
            )
            assert released.status_code == 200
            assert released.json()["status"] == "open"
            claimed = await client.post(
                claim_path,
                headers=staff_a,
                json={"expected_version": released.json()["owner_version"]},
            )
            assert claimed.status_code == 200
            resolved = await client.post(
                f"/api/v1/inbox/tickets/{ticket_id}/resolve", headers=staff_a
            )
            assert resolved.status_code == 200
            assert resolved.json()["status"] == "resolved"
            assert (
                await client.post(
                    f"{path}/messages",
                    headers=guest_a,
                    json={
                        "content": "Another question",
                        "client_message_id": str(uuid.uuid4()),
                    },
                )
            ).status_code == 409

            async def failing_reply(_history):
                raise RuntimeError("model unavailable")
                yield "unreachable"

            monkeypatch.setattr("app.modules.chat.worker.stream_reply", failing_reply)
            fresh = await client.post("/api/v1/chat/conversations", headers=guest_a)
            fresh_path = f"/api/v1/chat/conversations/{fresh.json()['id']}"
            for attempt in range(2):
                sent = await client.post(
                    f"{fresh_path}/messages",
                    headers=guest_a,
                    json={
                        "content": f"Question {attempt}",
                        "client_message_id": str(uuid.uuid4()),
                    },
                )
                assert sent.status_code == 202
                run = await claim_run(queue)
                assert run and run[0] == uuid.UUID(alpha["organization_id"])
                await run_once(*run)
            auto_history = await client.get(f"{fresh_path}/messages", headers=guest_a)
            assert auto_history.json()["owner_state"] == "pending_human"
            assert len((await client.get("/api/v1/inbox/tickets", headers=staff_a)).json()) == 2

            async def ready_knowledge(_organization_id):
                return True

            async def no_evidence(_organization_id, _question):
                return []

            monkeypatch.setattr("app.modules.chat.worker.has_knowledge", ready_knowledge)
            monkeypatch.setattr("app.modules.chat.worker.retrieve", no_evidence)
            unsupported_conversation = await client.post(
                "/api/v1/chat/conversations", headers=guest_a
            )
            unsupported_path = f"/api/v1/chat/conversations/{unsupported_conversation.json()['id']}"
            for attempt in range(2):
                sent = await client.post(
                    f"{unsupported_path}/messages",
                    headers=guest_a,
                    json={
                        "content": f"What is policy {attempt}?",
                        "client_message_id": str(uuid.uuid4()),
                    },
                )
                assert sent.status_code == 202
                run = await claim_run(queue)
                assert run
                await run_once(*run)
            unsupported_history = await client.get(f"{unsupported_path}/messages", headers=guest_a)
            assert unsupported_history.json()["owner_state"] == "pending_human"
            assert len((await client.get("/api/v1/inbox/tickets", headers=staff_a)).json()) == 3

            async with owner_engine.begin() as connection:
                await connection.execute(
                    text(
                        "UPDATE organization_members SET role = 'reviewer' "
                        "WHERE organization_id = :org AND user_id = :user"
                    ),
                    {"org": alpha["organization_id"], "user": alpha["user_id"]},
                )
            reviewer_tickets = await client.get("/api/v1/inbox/tickets", headers=staff_a)
            assert reviewer_tickets.status_code == 200
            review_ticket = next(row for row in reviewer_tickets.json() if row["status"] == "open")
            reviewer_claim = await client.post(
                f"/api/v1/inbox/tickets/{review_ticket['id']}/claim",
                headers=staff_a,
                json={"expected_version": review_ticket["owner_version"]},
            )
            assert reviewer_claim.status_code == 200
            reviewer_reply = await client.post(
                f"/api/v1/inbox/tickets/{review_ticket['id']}/reply",
                headers=staff_a,
                json={
                    "content": "A reviewer is here to help.",
                    "client_message_id": str(uuid.uuid4()),
                },
            )
            assert reviewer_reply.status_code == 201
            async with app_engine.begin() as connection:
                assert (await connection.scalar(text("SELECT count(*) FROM tickets"))) == 0
                await connection.execute(
                    text("SELECT set_config('app.current_org', :org, true)"),
                    {"org": alpha["organization_id"]},
                )
                assert (await connection.scalar(text("SELECT count(*) FROM tickets"))) == 3
    finally:
        async with owner_engine.begin() as connection:
            for user_id, organization_id in created:
                await connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
                await connection.execute(
                    text("DELETE FROM organizations WHERE id = :id"), {"id": organization_id}
                )
        await owner_engine.dispose()
        await app_engine.dispose()
