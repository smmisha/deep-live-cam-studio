"""Async job queue and WebSocket progress broadcaster."""

from __future__ import annotations

import asyncio
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .config import OUTPUTS_DIR, TEMP_DIR, ensure_dlc_imported, ensure_workspace_dirs
from .engine_adapter import build_processing_params
from .schemas import JobCreateRequest
from .storage import MediaStorage, media_storage

ensure_dlc_imported()

from modules import engine  # noqa: E402


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass
class JobRecord:
    job_id: str
    status: str
    target_kind: str
    output_path: str
    output_filename: str
    params: engine.ProcessingParams
    created_at: str
    progress_current: int = 0
    progress_total: int = 0
    progress_percent: float = 0.0
    stage_message: str = "Queued"
    logs: List[str] = field(default_factory=list)
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    elapsed_sec: Optional[float] = None
    error: Optional[str] = None
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def append_log(self, message: str) -> None:
        self.stage_message = message
        self.logs.append(f"[{datetime.now().strftime('%H:%M:%S')}] {message}")
        if len(self.logs) > 60:
            self.logs = self.logs[-60:]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "target_kind": self.target_kind,
            "progress_current": self.progress_current,
            "progress_total": self.progress_total,
            "progress_percent": round(self.progress_percent, 1),
            "stage_message": self.stage_message,
            "logs": list(self.logs),
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "elapsed_sec": self.elapsed_sec,
            "error": self.error,
            "output_filename": self.output_filename if self.status == "completed" else None,
            "result_url": f"/api/jobs/{self.job_id}/result" if self.status == "completed" else None,
        }


class JobManager:
    def __init__(self, storage: MediaStorage) -> None:
        ensure_workspace_dirs()
        self._storage = storage
        self._lock = threading.RLock()
        self._jobs: Dict[str, JobRecord] = {}
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dlc-job")
        self._subscribers: Dict[str, Set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}

    def _notify_subscribers(self, job: JobRecord) -> None:
        payload = job.to_dict()
        with self._lock:
            subs = list(self._subscribers.get(job.job_id, ()))
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(q.put_nowait, payload)
            except Exception:
                pass

    def subscribe(self, job_id: str, loop: asyncio.AbstractEventLoop) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        with self._lock:
            if job_id not in self._jobs:
                raise KeyError(f"Job '{job_id}' not found")
            self._subscribers.setdefault(job_id, set()).add((loop, q))
            q.put_nowait(self._jobs[job_id].to_dict())
        return q

    def unsubscribe(self, job_id: str, loop: asyncio.AbstractEventLoop, q: asyncio.Queue) -> None:
        with self._lock:
            subs = self._subscribers.get(job_id)
            if subs:
                subs.discard((loop, q))
                if not subs:
                    self._subscribers.pop(job_id, None)

    def create_job(self, req: JobCreateRequest) -> JobRecord:
        ensure_workspace_dirs()
        target_media = self._storage.get(req.target_media_id)
        if not req.options.map_faces:
            if not req.source_media_id:
                raise ValueError("source_media_id is required unless map_faces is enabled")
            src_media = self._storage.get(req.source_media_id)
            if src_media.kind != "image":
                raise ValueError("Source media must be an image")
        elif not req.options.face_mappings:
            raise ValueError("face_mappings cannot be empty when map_faces is enabled")

        job_id = uuid.uuid4().hex[:12]
        ext = os.path.splitext(target_media.file_path)[1].lower()
        out_filename = f"dlc_{job_id}{ext}"
        output_path = str(OUTPUTS_DIR / out_filename)

        params = build_processing_params(
            storage=self._storage,
            source_media_id=req.source_media_id,
            target_media_id=req.target_media_id,
            output_path=output_path,
            options=req.options,
        )

        job = JobRecord(
            job_id=job_id,
            status="queued",
            target_kind=target_media.kind,
            output_path=output_path,
            output_filename=out_filename,
            params=params,
            created_at=_utc_now(),
            progress_total=int(target_media.frame_count or 1),
        )
        job.append_log("Job queued")

        with self._lock:
            self._jobs[job_id] = job

        self._executor.submit(self._run_job, job_id)
        return job

    def _run_job(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs[job_id]
            if job.cancel_event.is_set():
                job.status = "cancelled"
                job.finished_at = _utc_now()
                job.append_log("Cancelled before start")
                self._notify_subscribers(job)
                return
            job.status = "running"
            job.started_at = _utc_now()
            job.append_log("Started processing")
            self._notify_subscribers(job)

        def on_progress(current: int, total: int) -> None:
            with self._lock:
                job.progress_current = int(current)
                job.progress_total = max(int(total), int(current), 1)
                job.progress_percent = min(100.0, (job.progress_current / job.progress_total) * 100.0)
                job.stage_message = f"Processing frame {job.progress_current}/{job.progress_total}"
            self._notify_subscribers(job)

        def on_status(msg: str) -> None:
            with self._lock:
                job.append_log(msg)
            self._notify_subscribers(job)

        job_temp_dir = str(TEMP_DIR / job_id)
        try:
            result = engine.run_media_job(
                job.params,
                temp_dir=job_temp_dir,
                progress_cb=on_progress,
                status_cb=on_status,
                cancel_event=job.cancel_event,
            )
            with self._lock:
                job.finished_at = _utc_now()
                job.elapsed_sec = result.get("elapsed_sec")
                if result.get("cancelled"):
                    job.status = "cancelled"
                    job.append_log("Job cancelled")
                elif result.get("success"):
                    job.status = "completed"
                    job.progress_percent = 100.0
                    job.progress_current = max(job.progress_current, job.progress_total or 1)
                    job.progress_total = max(job.progress_total, 1)
                    job.append_log(f"Completed in {job.elapsed_sec}s")
                else:
                    job.status = "failed"
                    job.error = "Processing failed to produce output file"
                    job.append_log(job.error)
        except Exception as exc:
            with self._lock:
                job.finished_at = _utc_now()
                if job.cancel_event.is_set():
                    job.status = "cancelled"
                    job.append_log("Job cancelled")
                else:
                    job.status = "failed"
                    job.error = str(exc)
                    job.append_log(f"Error: {exc}")

        self._notify_subscribers(job)

    def get(self, job_id: str) -> JobRecord:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(f"Job '{job_id}' not found")
            return job

    def list_all(self) -> List[Dict[str, Any]]:
        with self._lock:
            jobs = sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)
            return [j.to_dict() for j in jobs]

    def cancel(self, job_id: str) -> JobRecord:
        with self._lock:
            job = self.get(job_id)
            job.cancel_event.set()
            if job.status == "queued":
                job.status = "cancelled"
                job.finished_at = _utc_now()
                job.append_log("Cancelled in queue")
            else:
                job.append_log("Cancellation requested...")
        self._notify_subscribers(job)
        return job

    def shutdown(self) -> None:
        with self._lock:
            for job in self._jobs.values():
                job.cancel_event.set()
        self._executor.shutdown(wait=False)


job_manager = JobManager(media_storage)
