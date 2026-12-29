from fastapi import APIRouter

from app.api.v1.chat import router as chat_router
from app.api.v1.documents import router as documents_router
from app.api.v1.identity import router as identity_router
from app.api.v1.inbox import router as inbox_router

router = APIRouter()
router.include_router(identity_router)
router.include_router(chat_router)
router.include_router(documents_router)
router.include_router(inbox_router)


@router.get("/health", tags=["health"])
async def versioned_health() -> dict[str, str]:
    """Versioned API liveness endpoint for local setup and container checks."""
    return {"status": "ok", "api_version": "v1"}
