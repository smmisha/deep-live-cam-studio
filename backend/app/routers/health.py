"""Health, diagnostics, and server camera listing endpoints."""

from __future__ import annotations

import anyio
from fastapi import APIRouter

from ..config import ensure_dlc_imported
from ..schemas import HealthResponse

ensure_dlc_imported()

from modules import engine  # noqa: E402

router = APIRouter(prefix="/api", tags=["diagnostics"])


@router.get("/health", response_model=HealthResponse)
async def get_health() -> HealthResponse:
    diag = await anyio.to_thread.run_sync(engine.get_diagnostics)
    return HealthResponse(status="ok", **diag)


@router.get("/cameras")
async def get_cameras() -> dict:
    cams = await anyio.to_thread.run_sync(engine.list_cameras)
    return {"cameras": cams}
