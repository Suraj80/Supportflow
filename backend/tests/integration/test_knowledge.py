import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.db.session import engine as app_engine
from app.main import app
from app.modules.chat.worker import claim_run, run_once
from app.modules.knowledge.grounded import REFUSAL
from app.modules.knowledge.retrieval import citations_still_active, retrieve
from app.modules.knowledge.worker import claim_document, index_document


@pytest.mark.asyncio
async def test_documents_index_citations_refusal_and_tenant_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "embedding_model", "fake")
    monkeypatch.setattr(settings, "chat_model", "fake")
    queue = f"test-{uuid.uuid4().hex}"
    monkeypatch.setattr(settings, "knowledge_queue", queue)
    monkeypatch.setattr(settings, "chat_queue", queue)
    owner_engine = create_async_engine(settings.database_url)
    created: list[tuple[str, str]] = []
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            tenants = []
            for label in ("alpha", "beta"):
                email = f"knowledge-{uuid.uuid4()}@example.com"
                registered = await client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": email,
                        "password": "a-long-local-test-password",
                        "organization_name": label,
                    },
                )
                assert registered.status_code == 201, registered.text
                identity = registered.json()
                created.append((identity["user_id"], identity["organization_id"]))
                login = await client.post(
                    "/api/v1/auth/login",
                    json={"email": email, "password": "a-long-local-test-password"},
                )
                assert login.status_code == 200, login.text
                headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
                guests = await client.post(
                    "/api/v1/chat/sessions",
                    json={"organization_slug": f"org-{uuid.UUID(identity['organization_id']).hex}"},
                )
                assert guests.status_code == 201, guests.text
                guest_headers = {"Authorization": f"Bearer {guests.json()['token']}"}
                conversation = await client.post(
                    "/api/v1/chat/conversations",
                    headers=guest_headers,
                )
                assert conversation.status_code == 201, conversation.text
                tenants.append((identity, headers, guest_headers, conversation.json()["id"]))

            alpha, alpha_headers, alpha_guest, alpha_conversation = tenants[0]
            beta, beta_headers, beta_guest, beta_conversation = tenants[1]
            policy = b"# Returns\nThe sapphire mug can be returned within 27 days of delivery."
            uploaded = await client.post(
                "/api/v1/documents",
                headers=alpha_headers,
                files={"file": ("returns.md", policy, "text/markdown")},
            )
            assert uploaded.status_code == 201, uploaded.text
            document_id = uploaded.json()["id"]
            assert uploaded.json()["status"] == "queued"
            duplicate = await client.post(
                "/api/v1/documents",
                headers=alpha_headers,
                files={"file": ("copy.md", policy, "text/markdown")},
            )
            assert duplicate.status_code == 409
            assert (await client.get("/api/v1/documents", headers=beta_headers)).json() == []
            assert (
                await client.delete(
                    f"/api/v1/documents/{document_id}",
                    headers=beta_headers,
                )
            ).status_code == 404
            assert (
                await client.post(
                    "/api/v1/documents",
                    headers=alpha_headers,
                    files={"file": ("invalid.pdf", b"not a pdf", "application/pdf")},
                )
            ).status_code == 415

            claimed = await claim_document(queue)
            assert claimed == (uuid.UUID(alpha["organization_id"]), uuid.UUID(document_id))
            await index_document(*claimed)
            listing = await client.get("/api/v1/documents", headers=alpha_headers)
            assert listing.json()[0]["status"] == "ready"
            question = "When can the sapphire mug be returned after delivery?"
            evidence = await retrieve(uuid.UUID(alpha["organization_id"]), question)
            assert evidence and evidence[0].section == "Returns"
            assert await retrieve(uuid.UUID(beta["organization_id"]), question) == []

            sent = await client.post(
                f"/api/v1/chat/conversations/{alpha_conversation}/messages",
                headers=alpha_guest,
                json={"content": question, "client_message_id": str(uuid.uuid4())},
            )
            assert sent.status_code == 202, sent.text
            run = await claim_run(queue)
            assert run and run[0] == uuid.UUID(alpha["organization_id"])
            await run_once(*run)
            history = await client.get(
                f"/api/v1/chat/conversations/{alpha_conversation}/messages",
                headers=alpha_guest,
            )
            answer = history.json()["messages"][-1]
            assert "27 days" in answer["content"]
            assert "[1]" in answer["content"]
            assert answer["citations"][0]["document_id"] == document_id
            assert answer["citations"][0]["section"] == "Returns"
            stream = await client.get(
                f"/api/v1/chat/conversations/{alpha_conversation}/events",
                headers=alpha_guest,
                params={"run_id": sent.json()["run_id"]},
            )
            assert "event: done" in stream.text and "[1]" in stream.text

            beta_policy = b"# Hours\nThe showroom opens at sunrise on Fridays."
            beta_upload = await client.post(
                "/api/v1/documents",
                headers=beta_headers,
                files={"file": ("hours.md", beta_policy, "text/markdown")},
            )
            assert beta_upload.status_code == 201, beta_upload.text
            beta_job = await claim_document(queue)
            assert beta_job and beta_job[0] == uuid.UUID(beta["organization_id"])
            await index_document(*beta_job)
            beta_question = await client.post(
                f"/api/v1/chat/conversations/{beta_conversation}/messages",
                headers=beta_guest,
                json={"content": question, "client_message_id": str(uuid.uuid4())},
            )
            assert beta_question.status_code == 202
            beta_run = await claim_run(queue)
            assert beta_run and beta_run[0] == uuid.UUID(beta["organization_id"])
            await run_once(*beta_run)
            beta_history = await client.get(
                f"/api/v1/chat/conversations/{beta_conversation}/messages",
                headers=beta_guest,
            )
            assert beta_history.json()["messages"][-1]["content"] == REFUSAL
            assert beta_history.json()["messages"][-1]["citations"] == []

            reindex = await client.post(
                f"/api/v1/documents/{document_id}/reindex",
                headers=alpha_headers,
            )
            assert reindex.status_code == 202
            assert reindex.json()["active_generation"] == 1
            assert await citations_still_active(
                uuid.UUID(alpha["organization_id"]),
                answer["citations"],
            )
            second = await claim_document(queue)
            assert second == claimed
            await index_document(*second)
            assert not await citations_still_active(
                uuid.UUID(alpha["organization_id"]),
                answer["citations"],
            )
            assert (
                await client.delete(
                    f"/api/v1/documents/{document_id}",
                    headers=alpha_headers,
                )
            ).status_code == 204
            assert await retrieve(uuid.UUID(alpha["organization_id"]), question) == []
            async with owner_engine.begin() as connection:
                await connection.execute(
                    text(
                        "UPDATE organization_members SET role = 'reviewer' "
                        "WHERE organization_id = :org AND user_id = :user"
                    ),
                    {"org": alpha["organization_id"], "user": alpha["user_id"]},
                )
            assert (await client.get("/api/v1/documents", headers=alpha_headers)).status_code == 403
            assert (
                await client.post(
                    "/api/v1/documents",
                    headers=alpha_headers,
                    files={"file": ("returns.md", policy, "text/markdown")},
                )
            ).status_code == 403
    finally:
        async with owner_engine.begin() as connection:
            for user_id, organization_id in created:
                await connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
                await connection.execute(
                    text("DELETE FROM organizations WHERE id = :id"),
                    {"id": organization_id},
                )
        await owner_engine.dispose()
        await app_engine.dispose()
