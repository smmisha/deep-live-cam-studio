"""Async job creation, status, cancellation, result download, and WebSocket stream."""

from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect, status
from fastapi.responses import FileResponse

from ..job_manager import job_manager
from ..schemas import JobCreateRequest, JobResponse

router = APIRouter(prefix="/api", tags=["jobs"])


@router.post("/jobs", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_job(req: JobCreateRequest) -> JobResponse:
    try:
        job = job_manager.create_job(req)
        return JobResponse(**job.to_dict())
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to create job: {exc}") from exc


@router.get("/jobs", response_model=list[JobResponse])
async def list_jobs() -> list[JobResponse]:
    return [JobResponse(**item) for item in job_manager.list_all()]


@router.get("/jobs/{job_id}", response_model=JobResponse)
async def get_job(job_id: str) -> JobResponse:
    try:
        return JobResponse(**job_manager.get(job_id).to_dict())
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/jobs/{job_id}/cancel", response_model=JobResponse)
async def cancel_job(job_id: str) -> JobResponse:
    try:
        job = job_manager.cancel(job_id)
        return JobResponse(**job.to_dict())
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/jobs/{job_id}/result")
async def download_job_result(job_id: str) -> FileResponse:
    try:
        job = job_manager.get(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if job.status != "completed":
        raise HTTPException(status_code=409, detail=f"Job is not completed (status={job.status})")
    if not os.path.isfile(job.output_path):
        raise HTTPException(status_code=404, detail="Output file missing on disk")
    return FileResponse(path=job.output_path, filename=job.output_filename)


@router.websocket("/ws/jobs/{job_id}")
async def ws_job_progress(websocket: WebSocket, job_id: str) -> None:
    await websocket.accept()
    loop = asyncio.get_running_loop()
    try:
        queue = job_manager.subscribe(job_id, loop)
    except KeyError:
        await websocket.send_json({"error": f"Job '{job_id}' not found"})
        await websocket.close(code=1008)
        return

    try:
        while True:
            payload = await queue.get()
            await websocket.send_json(payload)
            if payload.get("status") in ("completed", "failed", "cancelled"):
                break
    except WebSocketDisconnect:
        pass
    finally:
        job_manager.unsubscribe(job_id, loop, queue)
