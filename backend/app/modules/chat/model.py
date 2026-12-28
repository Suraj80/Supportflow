import asyncio
import json
from collections.abc import AsyncIterator

import httpx

from app.core.config import get_settings

PROMPT_VERSION = "general-support-v1"
SYSTEM_INSTRUCTION = (
    "You are SupportFlow's general customer support assistant. "
    "You do not have access to this store's policies, orders, or account records. "
    "Answer general questions briefly. For store-specific facts, say you cannot verify them yet "
    "and suggest contacting the store. Never invent a policy, citation, order status, or refund."
)


async def stream_reply(history: list[tuple[str, str]]) -> AsyncIterator[str]:
    settings = get_settings()
    if settings.chat_model == "fake":
        for chunk in (
            "I can help with general questions. ",
            "For store-specific details, please contact the store directly.",
        ):
            await asyncio.sleep(settings.chat_fake_delay_ms / 1000)
            yield chunk
        return
    if not settings.chat_model_api_key:
        raise RuntimeError("Chat model API key is not configured")
    messages = [{"role": "system", "content": SYSTEM_INSTRUCTION}]
    messages.extend(
        {"role": "user" if role == "customer" else "assistant", "content": content}
        for role, content in history[-20:]
    )
    async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=10.0)) as client:
        async with client.stream(
            "POST",
            settings.chat_model_url,
            headers={"Authorization": f"Bearer {settings.chat_model_api_key}"},
            json={
                "model": settings.chat_model,
                "messages": messages,
                "stream": True,
                "max_tokens": 512,
            },
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                payload = line[6:]
                if payload == "[DONE]":
                    return
                data = json.loads(payload)
                delta = data.get("choices", [{}])[0].get("delta", {}).get("content")
                if isinstance(delta, str) and delta:
                    yield delta
