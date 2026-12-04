"""Single-frame preview rendering endpoint."""

from __future__ import annotations

import anyio
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from ..config import ensure_dlc_imported
from ..engine_adapter import build_processing_params
from ..schemas import PreviewRequest
from ..storage import media_storage

ensure_dlc_imported()

from modules import engine  # noqa: E402

router = APIRouter(prefix="/api/preview", tags=["preview"])


@router.post("")
async def render_preview(req: PreviewRequest) -> Response:
    try:
        params = build_processing_params(
            storage=media_storage,
            source_media_id=req.source_media_id,
            target_media_id=req.target_media_id,
            output_path=None,
            options=req.options,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        jpg_bytes, meta = await anyio.to_thread.run_sync(
            engine.render_preview_frame, params, req.frame_number
        )
        return Response(
            content=jpg_bytes,
            media_type="image/jpeg",
            headers={
                "X-Frame-Width": str(meta["width"]),
                "X-Frame-Height": str(meta["height"]),
                "X-Frame-Number": str(meta["frame_number"]),
                "X-Total-Frames": str(meta["total_frames"]),
                "Cache-Control": "no-store",
            },
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Preview rendering failed: {exc}") from exc
