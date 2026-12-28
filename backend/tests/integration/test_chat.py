import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.db.session import engine as app_engine
from app.main import app
from app.modules.chat.worker import claim_run, maintain_runs, run_once


@pytest.mark.asyncio
async def test_guest_chat_isolation_idempotency_and_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_reply(_history):
        yield "I can help with general questions."

    monkeypatch.setattr("app.modules.chat.worker.stream_reply", fake_reply)
    monkeypatch.setattr(get_settings(), "chat_queue", f"test-{uuid.uuid4().hex}")
    owner_engine = create_async_engine(get_settings().database_url)
    created: list[tuple[uuid.UUID, uuid.UUID]] = []
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            guests = []
            for label in ("a", "b"):
                registered = await client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": f"chat-{uuid.uuid4()}@example.com",
                        "password": "a-long-local-test-password",
                        "organization_name": f"Chat tenant {label}",
                    },
                )
                assert registered.status_code == 201, registered.text
                user_id = uuid.UUID(registered.json()["user_id"])
                org_id = uuid.UUID(registered.json()["organization_id"])
                created.append((user_id, org_id))
                opened = await client.post(
                    "/api/v1/chat/sessions",
                    json={
                        "organization_slug": f"org-{org_id.hex}",
                    },
                )
                assert opened.status_code == 201, opened.text
                token = opened.json()["token"]
                headers = {"Authorization": f"Bearer {token}"}
                conversation = await client.post("/api/v1/chat/conversations", headers=headers)
                assert conversation.status_code == 201, conversation.text
                guests.append((org_id, token, headers, conversation.json()["id"]))

            org_a, token_a, headers_a, conversation_a = guests[0]
            org_b, token_b, headers_b, conversation_b = guests[1]
            another_session = await client.post(
                "/api/v1/chat/sessions",
                json={
                    "organization_slug": f"org-{org_a.hex}",
                },
            )
            assert another_session.status_code == 201
            another_headers = {"Authorization": f"Bearer {another_session.json()['token']}"}
            assert (
                await client.get(
                    f"/api/v1/chat/conversations/{conversation_a}/messages",
                    headers=another_headers,
                )
            ).status_code == 404
            assert (
                await client.get(
                    f"/api/v1/chat/conversations/{conversation_a}/messages",
                    headers=headers_b,
                )
            ).status_code == 404
            assert (
                await client.get(
                    f"/api/v1/chat/conversations/{conversation_b}/messages",
                    headers=headers_a,
                )
            ).status_code == 404
            assert (
                await client.get(
                    f"/api/v1/chat/conversations/{conversation_a}/messages",
                    headers={"Authorization": f"Bearer {token_a}tampered"},
                )
            ).status_code == 401

            client_id = str(uuid.uuid4())
            path = f"/api/v1/chat/conversations/{conversation_a}/messages"
            sent = await client.post(
                path,
                headers=headers_a,
                json={
                    "content": "Hello",
                    "client_message_id": client_id,
                },
            )
            assert sent.status_code == 202, sent.text
            repeated = await client.post(
                path,
                headers=headers_a,
                json={
                    "content": "Hello",
                    "client_message_id": client_id,
                },
            )
            assert repeated.status_code == 202
            assert repeated.json() == sent.json()
            assert (
                await client.post(
                    path,
                    headers=headers_a,
                    json={
                        "content": "Different",
                        "client_message_id": client_id,
                    },
                )
            ).status_code == 409
            assert (
                await client.post(
                    path,
                    headers=headers_b,
                    json={
                        "content": "No access",
                        "client_message_id": str(uuid.uuid4()),
                    },
                )
            ).status_code == 404

            async with app_engine.begin() as connection:
                assert (await connection.scalar(text("SELECT count(*) FROM conversations"))) == 0
                await connection.execute(
                    text("SELECT set_config('app.current_org', :org, true)"),
                    {"org": str(org_a)},
                )
                assert (await connection.scalar(text("SELECT count(*) FROM conversations"))) == 1
                assert (await connection.scalar(text("SELECT count(*) FROM messages"))) == 1
                changed = await connection.execute(
                    text(
                        "UPDATE conversations SET chat_session_id = chat_session_id WHERE id = :id"
                    ),
                    {"id": uuid.UUID(conversation_b)},
                )
                assert changed.rowcount == 0

            assert await claim_run("different-queue") is None
            claimed = await claim_run()
            assert claimed == (org_a, uuid.UUID(sent.json()["run_id"]))
            await run_once(*claimed)
            history = await client.get(path, headers=headers_a)
            assert history.status_code == 200, history.text
            assert [message["role"] for message in history.json()["messages"]] == [
                "customer",
                "assistant",
            ]
            assert history.json()["active_run_id"] is None
            event_path = f"/api/v1/chat/conversations/{conversation_a}/events"
            parameters = {"run_id": sent.json()["run_id"]}
            stream = await client.get(event_path, headers=headers_a, params=parameters)
            assert stream.status_code == 200
            assert "event: delta" in stream.text
            assert "event: done" in stream.text
            ids = [int(line[4:]) for line in stream.text.splitlines() if line.startswith("id: ")]
            assert ids == sorted(ids)
            replay = await client.get(
                event_path,
                headers=headers_a,
                params={
                    **parameters,
                    "after": ids[0],
                },
            )
            replay_ids = [
                int(line[4:]) for line in replay.text.splitlines() if line.startswith("id: ")
            ]
            assert replay_ids == ids[1:]
            assert (
                await client.get(event_path, headers=headers_b, params=parameters)
            ).status_code == 404
            assert (
                await client.get(
                    event_path, headers={"Authorization": f"Bearer {token_b}"}, params=parameters
                )
            ).status_code == 404

            async def failing_reply(_history):
                raise RuntimeError("model unavailable")
                yield "unreachable"

            monkeypatch.setattr("app.modules.chat.worker.stream_reply", failing_reply)
            failed = await client.post(
                path,
                headers=headers_a,
                json={
                    "content": "Another question",
                    "client_message_id": str(uuid.uuid4()),
                },
            )
            assert failed.status_code == 202
            claimed = await claim_run()
            assert claimed == (org_a, uuid.UUID(failed.json()["run_id"]))
            await run_once(*claimed)
            failed_stream = await client.get(
                event_path,
                headers=headers_a,
                params={
                    "run_id": failed.json()["run_id"],
                },
            )
            assert "event: error" in failed_stream.text
            assert "model unavailable" not in failed_stream.text

            interrupted = await client.post(
                path,
                headers=headers_a,
                json={
                    "content": "Interrupted question",
                    "client_message_id": str(uuid.uuid4()),
                },
            )
            assert interrupted.status_code == 202
            claimed = await claim_run()
            assert claimed == (org_a, uuid.UUID(interrupted.json()["run_id"]))
            async with owner_engine.begin() as connection:
                await connection.execute(
                    text("UPDATE chat_runs SET started_at = :old WHERE id = :id"),
                    {
                        "old": datetime.now(UTC) - timedelta(seconds=120),
                        "id": claimed[1],
                    },
                )
            await maintain_runs()
            interrupted_stream = await client.get(
                event_path,
                headers=headers_a,
                params={"run_id": interrupted.json()["run_id"]},
            )
            assert "event: error" in interrupted_stream.text
            assert "reply service was interrupted" in interrupted_stream.text

            stalled = await client.post(
                path,
                headers=headers_a,
                json={
                    "content": "Queued too long",
                    "client_message_id": str(uuid.uuid4()),
                },
            )
            assert stalled.status_code == 202
            async with owner_engine.begin() as connection:
                await connection.execute(
                    text("UPDATE chat_runs SET created_at = :old WHERE id = :id"),
                    {
                        "old": datetime.now(UTC) - timedelta(seconds=150),
                        "id": uuid.UUID(stalled.json()["run_id"]),
                    },
                )
            await maintain_runs()
            stalled_history = await client.get(path, headers=headers_a)
            assert stalled_history.json()["active_run_id"] is None
            assert "reply service was interrupted" in stalled_history.json()["latest_error"]

            async with owner_engine.begin() as connection:
                await connection.execute(
                    text("UPDATE chat_sessions SET expires_at = :expired WHERE id = :id"),
                    {
                        "expired": datetime.now(UTC) - timedelta(seconds=1),
                        "id": uuid.UUID(another_session.json()["session_id"]),
                    },
                )
            assert (
                await client.get(
                    f"/api/v1/chat/conversations/{conversation_a}/messages",
                    headers=another_headers,
                )
            ).status_code == 401
    finally:
        async with owner_engine.begin() as connection:
            for user_id, org_id in created:
                await connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
                await connection.execute(
                    text("DELETE FROM organizations WHERE id = :id"), {"id": org_id}
                )
        await owner_engine.dispose()
        await app_engine.dispose()
