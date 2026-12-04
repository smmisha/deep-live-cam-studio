"""Media upload, download, thumbnail, and random face endpoints."""

from __future__ import annotations

import os
from typing import Literal

import anyio
import requests
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from modules.utilities import fetch_random_face_bytes

from ..schemas import MediaInfoResponse
from ..storage import media_storage

router = APIRouter(prefix="/api/media", tags=["media"])


@router.post("/upload", response_model=MediaInfoResponse)
async def upload_media(
    role: Literal["source", "target"] = Form("target"),
    file: UploadFile = File(...),
) -> MediaInfoResponse:
    try:
        stored = await media_storage.save_upload(file, role)
        return MediaInfoResponse(**stored.to_response_dict())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to store media: {exc}") from exc


@router.post("/random-face", response_model=MediaInfoResponse)
async def fetch_random_face() -> MediaInfoResponse:
    try:
        content = await anyio.to_thread.run_sync(fetch_random_face_bytes, 10)
        stored = await anyio.to_thread.run_sync(
            media_storage.save_bytes, content, "random_face.jpg", "source"
        )
        return MediaInfoResponse(**stored.to_response_dict())
    except (requests.RequestException, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Failed to fetch random face: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("", response_model=list[MediaInfoResponse])
async def list_media() -> list[MediaInfoResponse]:
    return [MediaInfoResponse(**item) for item in media_storage.list_all()]


@router.get("/{media_id}/file")
async def get_media_file(media_id: str) -> FileResponse:
    try:
        item = media_storage.get(media_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not os.path.isfile(item.file_path):
        raise HTTPException(status_code=404, detail="Media file missing on disk")
    return FileResponse(path=item.file_path, filename=item.filename)


@router.get("/{media_id}/thumbnail")
async def get_media_thumbnail(media_id: str) -> FileResponse:
    try:
        item = media_storage.get(media_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    path = item.thumb_path if os.path.isfile(item.thumb_path) else item.file_path
    return FileResponse(path=path, media_type="image/jpeg")


@router.delete("/{media_id}")
async def delete_media(media_id: str) -> dict:
    deleted = media_storage.delete(media_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Media '{media_id}' not found")
    return {"deleted": True, "media_id": media_id}
