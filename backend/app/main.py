"""FastAPI application entrypoint for Deep-Live-Cam."""

from __future__ import annotations

import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import (
    FRONTEND_DIST_DIR,
    TEMP_DIR,
    ensure_dlc_imported,
    ensure_workspace_dirs,
)
from .job_manager import job_manager
from .routers import faces, health, jobs, live, media, preview

ensure_dlc_imported()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_workspace_dirs()
    # Clean leftover per-job temp folders from prior crashes
    if TEMP_DIR.is_dir():
        for child in TEMP_DIR.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
    yield
    job_manager.shutdown()


app = FastAPI(
    title="Deep-Live-Cam Studio API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Frame-Width", "X-Frame-Height", "X-Frame-Number", "X-Total-Frames"],
)

app.include_router(health.router)
app.include_router(media.router)
app.include_router(faces.router)
app.include_router(preview.router)
app.include_router(jobs.router)
app.include_router(live.router)


assets_dir = FRONTEND_DIST_DIR / "assets"
if assets_dir.is_dir():
    app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")


@app.get("/{full_path:path}", include_in_schema=False)
async def serve_spa(full_path: str):
    if full_path.startswith("api/") or full_path == "api":
        raise HTTPException(status_code=404, detail="API endpoint not found")

    index_file = FRONTEND_DIST_DIR / "index.html"
    if index_file.is_file():
        candidate = (FRONTEND_DIST_DIR / full_path).resolve()
        if (
            full_path
            and candidate.is_file()
            and str(candidate).startswith(str(FRONTEND_DIST_DIR.resolve()))
        ):
            ext = candidate.suffix.lower()
            mime_override = {
                ".js": "application/javascript",
                ".mjs": "application/javascript",
                ".css": "text/css",
                ".svg": "image/svg+xml",
                ".json": "application/json",
            }.get(ext)
            return FileResponse(str(candidate), media_type=mime_override)
        return FileResponse(
            str(index_file),
            media_type="text/html",
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )

    return JSONResponse(
        {
            "service": "Deep-Live-Cam Studio API",
            "status": "ok",
            "frontend_built": False,
            "docs_url": "/docs",
        }
    )
