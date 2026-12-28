"""Create a temporary workspace and verify a live HTTP chat reply.

Run from backend: `python scripts/check_chat_end_to_end.py http://127.0.0.1:8001`.
"""

import asyncio
import sys
import uuid

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings


async def main(base_url: str) -> None:
    email = f"e2e-{uuid.uuid4().hex}@example.com"
    owner = create_async_engine(get_settings().database_url)
    organization_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    try:
        async with httpx.AsyncClient(base_url=base_url, timeout=90) as client:
            registered = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": email,
                    "password": "a-long-local-test-password",
                    "organization_name": "Live chat smoke test",
                },
            )
            registered.raise_for_status()
            organization_id = uuid.UUID(registered.json()["organization_id"])
            user_id = uuid.UUID(registered.json()["user_id"])
            opened = await client.post(
                "/api/v1/chat/sessions",
                json={
                    "organization_slug": f"org-{organization_id.hex}",
                },
            )
            opened.raise_for_status()
            headers = {"Authorization": f"Bearer {opened.json()['token']}"}
            conversation = await client.post("/api/v1/chat/conversations", headers=headers)
            conversation.raise_for_status()
            conversation_id = conversation.json()["id"]
            sent = await client.post(
                f"/api/v1/chat/conversations/{conversation_id}/messages",
                headers=headers,
                json={
                    "content": "What is a simple way to track an online order?",
                    "client_message_id": str(uuid.uuid4()),
                },
            )
            sent.raise_for_status()
            event_types: list[str] = []
            async with client.stream(
                "GET",
                f"/api/v1/chat/conversations/{conversation_id}/events",
                headers=headers,
                params={"run_id": sent.json()["run_id"]},
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if line.startswith("event: "):
                        event_types.append(line[7:])
            history = await client.get(
                f"/api/v1/chat/conversations/{conversation_id}/messages",
                headers=headers,
            )
            history.raise_for_status()
            replies = [
                message["content"]
                for message in history.json()["messages"]
                if message["role"] == "assistant"
            ]
            if "done" not in event_types or not replies:
                raise RuntimeError(f"Chat did not complete; events: {event_types}")
            print("Live HTTP reply:", replies[-1][:300])
    finally:
        if organization_id is not None and user_id is not None:
            async with owner.begin() as connection:
                await connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
                await connection.execute(
                    text("DELETE FROM organizations WHERE id = :id"),
                    {"id": organization_id},
                )
        await owner.dispose()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"))
