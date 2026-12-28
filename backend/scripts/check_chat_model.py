"""Check the configured chat provider without displaying credentials."""

import asyncio

import httpx

from app.core.config import get_settings
from app.modules.chat.model import stream_reply


async def main() -> None:
    settings = get_settings()
    if settings.chat_model == "fake":
        print("CHAT_MODEL is fake; configure a provider to check a live reply.")
        return
    if not settings.chat_model_api_key:
        print("CHAT_MODEL_API_KEY is missing.")
        return
    try:
        chunks = []
        async for chunk in stream_reply([("customer", "Say hello in one short sentence.")]):
            chunks.append(chunk)
        print("Live reply:", "".join(chunks)[:300])
    except httpx.HTTPStatusError as exc:
        print(f"Provider rejected the request (HTTP {exc.response.status_code}).")
    except (httpx.ConnectError, httpx.TimeoutException) as exc:
        print(f"Provider connection failed: {type(exc).__name__}.")


if __name__ == "__main__":
    asyncio.run(main())
