"""The stable, documented /v1 API (brief 296). Include `router` in the app; nothing else in here is public."""
from fastapi import APIRouter

from .assets import router as assets_router
from .reads import router as reads_router
from .webhooks import router as webhooks_router

router = APIRouter()
router.include_router(reads_router)
router.include_router(assets_router)
router.include_router(webhooks_router)

__all__ = ["router"]
