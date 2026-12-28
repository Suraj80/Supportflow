import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.v1.router import router as v1_router
from app.core.config import get_settings
from app.modules.chat.worker import main as run_chat_worker
from app.modules.knowledge.worker import main as run_knowledge_worker

settings = get_settings()
logger = logging.getLogger(__name__)


async def supervise_chat_worker() -> None:
    while True:
        try:
            await run_chat_worker()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Chat worker stopped; restarting")
            await asyncio.sleep(2)


async def supervise_knowledge_worker() -> None:
    while True:
        try:
            await run_knowledge_worker()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Knowledge worker stopped; restarting")
            await asyncio.sleep(2)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    worker = asyncio.create_task(supervise_chat_worker()) if settings.chat_embedded_worker else None
    knowledge_worker = (
        asyncio.create_task(supervise_knowledge_worker())
        if settings.knowledge_embedded_worker
        else None
    )
    try:
        yield
    finally:
        for task in (worker, knowledge_worker):
            if task is None:
                continue
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="SupportFlow API with tenant-scoped guest chat.",
    lifespan=lifespan,
)
app.include_router(v1_router, prefix="/api/v1")


@app.get("/health", tags=["health"])
async def health() -> dict[str, str]:
    """Report process liveness; dependency health is exposed separately by Compose."""
    return {"status": "ok", "service": "supportflow-api"}
