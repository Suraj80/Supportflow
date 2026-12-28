import asyncio

import pytest

import app.main as main_module


@pytest.mark.asyncio
async def test_api_starts_embedded_chat_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    started = asyncio.Event()

    async def fake_worker() -> None:
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(main_module, "run_chat_worker", fake_worker)
    monkeypatch.setattr(main_module.settings, "chat_embedded_worker", True)
    async with main_module.lifespan(main_module.app):
        await asyncio.wait_for(started.wait(), timeout=1)
