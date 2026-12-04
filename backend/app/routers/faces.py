"""Face detection and face crop endpoints for source-target mapping."""

from __future__ import annotations

import anyio
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from ..config import ensure_dlc_imported
from ..schemas import DetectedFaceResponse, DetectFacesRequest, DetectFacesResponse
from ..storage import media_storage

ensure_dlc_imported()

from modules import engine  # noqa: E402

router = APIRouter(prefix="/api/faces", tags=["faces"])


@router.post("/detect", response_model=DetectFacesResponse)
async def detect_faces(req: DetectFacesRequest) -> DetectFacesResponse:
    try:
        item = media_storage.get(req.media_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    try:
        raw_faces = await anyio.to_thread.run_sync(
            engine.detect_faces, item.file_path, req.max_video_samples
        )
        public_faces = await anyio.to_thread.run_sync(
            media_storage.store_detected_faces, req.media_id, raw_faces
        )
        return DetectFacesResponse(
            media_id=req.media_id,
            faces=[DetectedFaceResponse(**f) for f in public_faces],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Face detection failed: {exc}") from exc


@router.get("/{media_id}/{face_id}/thumbnail")
async def get_face_thumbnail(media_id: str, face_id: int) -> FileResponse:
    try:
        thumb = media_storage.get_face_thumb_path(media_id, face_id)
        return FileResponse(path=str(thumb), media_type="image/jpeg")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
