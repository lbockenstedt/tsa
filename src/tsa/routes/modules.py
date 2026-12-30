# TSA Feature Modules Router — public module status
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Request

from tsa.store import JsonStore

router = APIRouter(prefix="/api/modules", tags=["modules"])


@router.get("/status", response_model=Dict[str, bool])
async def modules_status(request: Request) -> Dict[str, bool]:
    """Return which feature modules are enabled for this deployment (public)."""
    store: JsonStore = request.app.state.store
    cfg = store.get_modules_config()
    return {key: bool(cfg.get(key, False)) for key in JsonStore.MODULE_KEYS}